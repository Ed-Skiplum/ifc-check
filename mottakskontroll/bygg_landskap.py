"""Mottakskontroll, the landscape dashboard report: the Inntun «Dashbord · Mottakskontroll» as print.

Opt-in per project, krav.yaml:

    rapport:
      format: landskap          # the dashboard PDFs, beside the portrait reports
      historikk: rapport/bygg   # optional: where earlier rounds lie frozen (<dato>/data/beregnet.json),
                                # relative to krav.yaml; feeds «Mot <forrige runde>»

Outputs, in --ut, next to the portrait reports (which do not change):

    <kode>_Mottakskontroll_Dashbord.pdf          every model: the KPI row and Krav × modell, then
                                                 one tile per requirement with its readings per model
    <kode>_Mottakskontroll_Dashbord_<modell>.pdf one model: its KPI row, then one tile per
                                                 requirement (what it says, where it is read, the
                                                 reading and verdict), on as many sheets as needed

Rendered from the round's computed dict (`beregn()`, the same one the portrait PDFs and the
workbook read), so no number exists twice. The structure follows nettside-studio
components/site/inntun/Mottakskontroll.tsx and lib/inntun/mottakskontroll.ts: one verdict per
requirement and model (● OK, ◐ Kan brukes, ○ Ikke oppfylt; gjelder ikke and ikke konfigurert as
non-verdicts), worst-of over a column, readings Dekning / Gyldig / Mangler / Avvik. Words are the
engine's (`etiketter`, `verdiktord`, both languages); the look is rapport/landskap.css.

Every sheet is laid out here, not by the browser: tiles are balanced over the sheets so none is
left with a lone tile, and the build fails when anything on a sheet overflows its box.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

import bygg_mottakskontroll as B
import stier

CSS = stier.RAPPORT / "landskap.css"
FORMATER = ("landskap",)
# Above this many models the overview matrix has one column per discipline, each the worst of
# its models (the dashboard's «Alle» scope); at or below it one column per model.
MAKS_MODELLKOLONNER = 8
FRA_STATUS = {"ok": "oppfylt", "warn": "kan_brukes", "bad": "ikke_oppfylt"}
RANG = {"ikke_oppfylt": 4, "kan_brukes": 3, "oppfylt": 2, "ikke_konfigurert": 1, "gjelder_ikke": 0}
SYMBOL = {"oppfylt": "✓", "kan_brukes": "!", "ikke_oppfylt": "✕", "gjelder_ikke": "·", "ikke_konfigurert": "∅"}
LEGENDE = ("oppfylt", "kan_brukes", "ikke_oppfylt", "gjelder_ikke", "ikke_konfigurert")
DATO = re.compile(r"\d{4}-\d{2}-\d{2}")

esc, E, n_, p_ = B.esc, B.E, B.n_, B.p_


# ================================================================ config
def innstilling(reg) -> dict | None:
    """The project's `rapport` key: None when the landscape report is not asked for."""
    r = getattr(reg, "rapport", None) or {}
    if not r:
        return None
    if not isinstance(r, dict) or r.get("format") not in FORMATER:
        raise SystemExit(f"FEIL: rapport.format må være en av {', '.join(FORMATER)}, ikke {r!r}")
    return r


def forrige_runde(reg, inn: dict, dato: str) -> tuple[str, dict] | None:
    """The latest frozen round before this one under `historikk`: (dato, beregnet). Only folders
    named by a date count (a side round such as 2026-10-15_RIVeg does not)."""
    h = inn.get("historikk")
    if not h:
        return None
    rot = Path(h) if Path(h).is_absolute() else (reg.rot / h)
    if not rot.is_dir():
        raise SystemExit(f"FEIL: rapport.historikk {rot} finnes ikke")
    kandidater = sorted(p.name for p in rot.iterdir()
                        if DATO.fullmatch(p.name) and p.name < dato and (p / "data" / "beregnet.json").exists())
    if not kandidater:
        return None
    d = kandidater[-1]
    return d, json.loads((rot / d / "data" / "beregnet.json").read_text(encoding="utf-8"))


# ================================================================ the dashboard's model
def verst(vs) -> str:
    out = "gjelder_ikke"
    for v in vs:
        if RANG[v] > RANG[out]:
            out = v
    return out


def dømt(v: str) -> bool:
    return v in ("oppfylt", "kan_brukes", "ikke_oppfylt")


def verdikt_krav(c: dict) -> str:
    """A requirement outside the blocks has a status only: its verdict in the dashboard's words."""
    if c["status"] in FRA_STATUS:
        return FRA_STATUS[c["status"]]
    t = (c.get("tekst") or "").strip().lower()
    return "ikke_konfigurert" if t in {E("ikke_konfigurert").lower(), B.VERDIKT_ORD["ikke_konfigurert"].lower()} \
        else "gjelder_ikke"


def lesing(r_: dict) -> dict:
    """One location's readings, in the pipeline's own arithmetic (tilstede, gyldig)."""
    ut = {"tittel": r_.get("tittel") or "", "sted": r_.get("sted") or "", "nivaa": r_.get("nivaa") or "",
          "dekning": None, "gyldig": None, "mangler": None, "avvik": None,
          "telling": [(str(a), str(b)) for a, b in r_.get("telling") or []]}
    if r_.get("dekning") is None or "telling" in r_:
        return ut
    t = B.tilstede(r_)
    if t is not None and t[1]:
        ut["dekning"] = {"x": t[0], "n": t[1], "enhet": r_.get("grunnlag_tekst") or ""}
        ut["mangler"] = t[1] - t[0]
    g = B.gyldig(r_)
    if g is not None and g[1]:
        ut["gyldig"] = {"x": g[0], "n": g[1]}
        ut["avvik"] = g[1] - g[0]
    return ut


def tavle(R: dict, reg, forrige: tuple[str, dict] | None) -> dict:
    """The round as the dashboard reads it (lib/inntun/mottakskontroll.ts MottakRound): models,
    groups, one row per requirement with one cell per model, use cases."""
    labels = R["labels"]
    modeller = {m["label"]: m for m in R["modeller"]}
    blokker = {lab: {b["id"]: b for b in modeller[lab]["blokker"]} for lab in labels}
    hygiene = {lab: {h["id"]: h for h in modeller[lab]["hygiene"]} for lab in labels}
    hygiene_ids = {i for lab in labels for i in hygiene[lab]}
    for_status: dict[tuple[str, str], str] = {}
    if forrige:
        for rad in forrige[1].get("matrise") or []:
            for lab, c in (rad.get("celler") or {}).items():
                for_status[(lab, rad["id"])] = c.get("status")
    rader = []
    for rad in R["matrise"]:
        rid = rad["id"]
        forste = next((blokker[lab][rid] for lab in labels if rid in blokker[lab]), None) \
            if rad["type"] == "blokk" else None
        egenskap = None
        # Where it is read: the first model whose block read it (a model it does not apply to has none).
        lest = next((blokker[lab][rid] for lab in labels if (blokker[lab].get(rid) or {}).get("rader")), None)             if rad["type"] == "blokk" else None
        if lest:
            r0 = lest["rader"][0]
            egenskap = {"sted": r0.get("sted") or "", "nivaa": r0.get("nivaa") or ""}
        celler = {}
        for lab in labels:
            c = rad["celler"][lab]
            b = blokker[lab].get(rid) if rad["type"] == "blokk" else None
            h = hygiene[lab].get(rid)
            celler[lab] = {
                "verdikt": b["verdikt"] if b else verdikt_krav(c),
                "status": c["status"], "tekst": c.get("tekst") or "",
                "sub": [s for s in c.get("sub") or [] if s],
                "forrige": for_status.get((lab, rid)),
                "lesinger": [lesing(r_) for r_ in b.get("rader") or []] if b else [],
                "merknader": (b or h or {}).get("merknader") or [],
            }
        if rad["type"] == "blokk":
            gruppe = (forste or {}).get("seksjon") or "blokk"
            regel = (forste or {}).get("krav_tekst") or ""
        else:
            gruppe = "hygiene" if rid in hygiene_ids else "krav"
            regel = " ".join(str((reg.pr_id.get(rid) or {}).get("maaler") or "").split())
        rader.append({"id": rid, "type": rad["type"], "gruppe": gruppe, "tittel": rad["tittel"],
                      "kilde": rad.get("kilde") or "", "regel": regel, "egenskap": egenskap, "celler": celler})
    grupper = [{"id": s["id"], "tittel": s["tittel"]} for s in R.get("seksjoner") or []]
    grupper += [{"id": "krav", "tittel": E("dashbord_gruppe_krav")}, {"id": "hygiene", "tittel": E("seksjon_hygiene")}]
    brukt = {r["gruppe"] for r in rader}
    ukjent = brukt - {g["id"] for g in grupper}
    if ukjent:
        raise SystemExit(f"FEIL: rader i ukjente grupper: {sorted(ukjent)}")
    grupper = [g for g in grupper if g["id"] in brukt]
    tittel_id = {r["tittel"]: r["id"] for r in rader}
    bruk = [{"id": b["id"], "tittel": b["tittel"], "krav": [tittel_id[t] for t in b["rader"] if t in tittel_id],
             "celler": {lab: b["celler"][lab]["status"] for lab in labels}} for b in R.get("bruk") or []]
    return {"labels": labels, "modeller": modeller, "grupper": grupper, "rader": rader, "bruk": bruk,
            "forrige": forrige[0] if forrige else None}


def rad_verdikt(rad: dict, labels) -> str:
    return verst(rad["celler"][l]["verdikt"] for l in labels)


def ordnet(T: dict) -> list[dict]:
    """The rows in the report's order, group by group."""
    return [r for g in T["grupper"] for r in T["rader"] if r["gruppe"] == g["id"]]


def tellinger(rader, labels) -> dict:
    out = {v: 0 for v in RANG}
    for r in rader:
        for l in labels:
            out[r["celler"][l]["verdikt"]] += 1
    return out


def endringer(rader, labels) -> tuple[int, int]:
    """Cells newly flagged (Kan brukes or Ikke oppfylt now, OK before) and cells no longer flagged.
    A cell with no previous round counts as neither."""
    flagget = ("warn", "bad")
    ny = lukket = 0
    for r in rader:
        for l in labels:
            c = r["celler"][l]
            if c["forrige"] is None:
                continue
            ny += c["status"] in flagget and c["forrige"] not in flagget
            lukket += c["status"] not in flagget and c["forrige"] in flagget
    return ny, lukket


def rad_endring(r: dict, labels) -> str | None:
    ny, lukket = endringer([r], labels)
    return "ny" if ny else "lukket" if lukket else None


def klar(u: dict, labels) -> str:
    return verst(FRA_STATUS.get(u["celler"][l], "gjelder_ikke") for l in labels)


def dekning_over(r: dict, labels) -> dict | None:
    """Dekning over several models: each model's first reading that has one, summed."""
    x = n = 0
    enhet = ""
    funnet = False
    for l in labels:
        d = next((le["dekning"] for le in r["celler"][l]["lesinger"] if le["dekning"]), None)
        if not d:
            continue
        funnet = True
        x, n, enhet = x + d["x"], n + d["n"], enhet or d["enhet"]
    return {"x": x, "n": n, "enhet": enhet} if funnet else None


# ================================================================ marks
def chip(v: str) -> str:
    return f'<span class="chip {v}" aria-hidden="true">{SYMBOL[v]}</span>'


def pille(v: str) -> str:
    return f'<span class="pille {v}">{esc(B.VERDIKT_ORD[v])}</span>'


def andel(x: int, n: int) -> str:
    return p_(B.pct(x, n))


def av(x: int, n: int, enhet: str = "") -> str:
    return f'{n_(x)} {esc(E("av"))} {n_(n)}{(" " + esc(enhet)) if enhet else ""}'


def nivaa(n: str) -> str:
    return B.nivaa_etikett(n) if n in (B.konfig.STANDARD, B.konfig.PROSJEKT) else n


# ================================================================ the sheet
def dokument(tittel: str, sider: list[str]) -> str:
    return f"""<!doctype html>
<html lang="{B.SPRAAK['kode']}"><head><meta charset="utf-8"><title>{esc(tittel)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Schibsted+Grotesk:wght@400;600;700;800&display=swap" rel="stylesheet">
<style>
{B.TOKENS.read_text(encoding="utf-8")}
{CSS.read_text(encoding="utf-8")}
</style></head>
<body><main class="lk">
{"".join(sider)}
</main></body></html>
"""


def side(R: dict, omfang: str, nr: int, av_: int, kropp: str) -> str:
    topp = (f'<header class="topp">{B.merke_svg()}<span class="prosjekt">{esc(R["prosjekt"]["navn"])}</span>'
            f'<span class="modul">{esc(E("rapport_navn"))} · {esc(E("dashbord_navn"))}</span>'
            f'<span class="omfang">{esc(omfang)}</span>'
            f'<span class="meta">{esc(E("dashbord_runde"))} {esc(B.dato_no(R["dato"]))}</span>'
            f'<span class="meta">{esc(E("dashbord_side"))} {nr}/{av_}</span></header>')
    return f'<section class="side">{topp}{kropp}</section>'


def fordel(antall: int, kap1: int, kap: int) -> list[int]:
    """Tiles per sheet, balanced: the fewest sheets that hold them, then as even as the first
    sheet's smaller room allows, so no sheet is left with a lone tile."""
    if antall <= kap1:
        return [antall]
    sider_ = 1 + math.ceil((antall - kap1) / kap)
    første = min(kap1, math.ceil(antall / sider_))
    resten = antall - første
    p = sider_ - 1
    return [første] + [resten // p + (1 if i < resten % p else 0) for i in range(p)]


def rekker(n: int, maks: int) -> list[int]:
    """Tiles per row on one sheet: one row up to three tiles, else two rows, the first the fuller."""
    if n <= 3 and n <= maks:
        return [n]
    return [math.ceil(n / 2), n // 2]


def rutenett(fliser: list[str], maks: int) -> str:
    deler, i = [], 0
    for k in rekker(len(fliser), maks):
        # The list of requirements that do not apply is a narrow tile: names only.
        spor = " ".join("minmax(0,0.6fr)" if 'class="flis liste"' in f else "minmax(0,1fr)" for f in fliser[i:i + k])
        deler.append(f'<div class="rekke" style="grid-template-columns:{spor}">' + "".join(fliser[i:i + k]) + "</div>")
        i += k
    return (f'<div class="rutenett" style="grid-template-rows:repeat({len(deler)},minmax(0,1fr))">'
            + "".join(deler) + "</div>")


# ================================================================ KPI row
def kpi_rad(R: dict, T: dict, labels: list[str], rapport_linjer: list[str]) -> str:
    rader = T["rader"]
    t = tellinger(rader, labels)
    dømte = t["oppfylt"] + t["kan_brukes"] + t["ikke_oppfylt"]
    vo = B.VERDIKT_ORD
    fliser = [kpi("dashbord_krav_oppfylt", f'{n_(t["oppfylt"])}/{n_(dømte)}',
                  f'{n_(t["kan_brukes"])} {vo["kan_brukes"]} · {n_(t["ikke_oppfylt"])} {vo["ikke_oppfylt"]}')]
    if T["bruk"]:
        klare = [u for u in T["bruk"] if klar(u, labels) == "oppfylt"]
        fliser.append(kpi("dashbord_klar_for", f"{len(klare)}/{len(T['bruk'])}",
                          ", ".join(u["tittel"] for u in klare) or E("dashbord_ingen_klar"), flagg=not klare))
    else:
        fliser.append(kpi("dashbord_klar_for", "–", E("dashbord_ingen_bruk")))
    fliser.append(kpi("dashbord_mmi_frist", "–", E("dashbord_ingen_frister")))
    if T["forrige"]:
        ny, lukket = endringer(rader, labels)
        fliser.append(kpi(None, f'{n_(ny)} {E("dashbord_nytt" if ny == 1 else "dashbord_nye")}', f'{n_(lukket)} {E("dashbord_lukket")}',
                          flagg=ny > 0, etikett=f'{E("dashbord_mot")} {B.dato_no(T["forrige"])}'))
    else:
        fliser.append(kpi(None, "–", E("dashbord_ingen_forrige"), etikett=f'{E("dashbord_mot")} –'))
    v = verst(rad_verdikt(r, labels) for r in rader)
    linjer = "".join(f"<li>{esc(B.brytbar(x))}</li>" for x in rapport_linjer)
    fliser.append(f'<section class="flis rapport"><div class="hode"><span class="tittel">{esc(E("dashbord_rapport"))}'
                  f'</span>{pille(v)}</div><ul>{linjer}</ul></section>')
    return f'<div class="kpirad">{"".join(fliser)}</div>'


def kpi(nøkkel: str | None, verdi: str, under: str, flagg: bool = False, etikett: str | None = None) -> str:
    return (f'<section class="flis kpi"><span class="caps">{esc(etikett or E(nøkkel))}</span>'
            f'<div class="kv{" flagg" if flagg else ""}">{esc(verdi)}</div>'
            f'<div class="under">{esc(under)}</div></section>')


# ================================================================ Krav × modell
def kolonner(T: dict) -> list[dict]:
    """One column per model, or per discipline (the worst of its models) when there are many."""
    labels = T["labels"]
    m = T["modeller"]
    if len(labels) <= MAKS_MODELLKOLONNER:
        return [{"label": m[l]["kort"], "modeller": [l]} for l in labels]
    fag = list(dict.fromkeys(m[l]["fag"] for l in labels))
    return [{"label": f, "modeller": [l for l in labels if m[l]["fag"] == f]} for f in fag]


def kolonnesum(rader, labels) -> tuple[int, int, str]:
    ok = dømte = 0
    lys = "ok"
    for r in rader:
        v = rad_verdikt(r, labels)
        if not dømt(v):
            continue
        dømte += 1
        ok += v == "oppfylt"
        if v == "ikke_oppfylt":
            lys = "bad"
        elif v == "kan_brukes" and lys == "ok":
            lys = "warn"
    return ok, dømte, lys


def matrise_flis(T: dict, rader: list[dict], kol: list[dict]) -> str:
    """Krav × modell: a row per requirement under its group, a chip per column with the cell's
    reading beside it where the column is one model."""
    m = T["modeller"]
    celler = [f'<div class="hk krav caps">{esc(E("krav"))}</div>']
    for k in kol:
        ok, dømte, lys = kolonnesum(rader, k["modeller"])
        ms = [m[l] for l in k["modeller"]]
        sist = max(x["lastet_opp"] for x in ms)
        ver = f'{esc(ms[0]["versjon"])} · ' if len(ms) == 1 else ""
        celler.append(f'<div class="hk"><span class="navn">{esc(k["label"])}</span>'
                      f'<span class="ver">{ver}{esc(B.dato_no(sist))}</span>'
                      f'<span class="sum {lys}">{n_(ok)}/{n_(dømte)} {esc(E("dashbord_oppfylt"))}</span></div>')
    spor = ["auto"]
    alle = [l for k in kol for l in k["modeller"]]
    for g in T["grupper"]:
        g_rader = [r for r in rader if r["gruppe"] == g["id"]]
        if not g_rader:
            continue
        celler.append(f'<div class="gr caps">{esc(g["tittel"])}</div>')
        spor.append("auto")
        for r in g_rader:
            ch = rad_endring(r, alle)
            merke = (f'<span class="merke {ch}">{esc(E("dashbord_ny" if ch == "ny" else "dashbord_lukket_merke"))}</span>'
                     if ch else "")
            under = r["regel"] or r["kilde"]
            celler.append(f'<div class="rk"><span class="t">{esc(r["tittel"])}{merke}</span>'
                          + (f'<span class="s kutt">{esc(under)}</span>' if under else "") + "</div>")
            for k in kol:
                v = rad_verdikt(r, k["modeller"])
                if len(k["modeller"]) == 1:
                    tekst = r["celler"][k["modeller"][0]]["tekst"]
                    celler.append(f'<div class="c">{chip(v)}<span>{esc(B.brytbar(tekst))}</span></div>')
                else:
                    celler.append(f'<div class="c fag">{chip(v)}</div>')
            spor.append("minmax(0,1fr)")
    bredde = "52mm" if len(kol) <= 3 else "minmax(0,1fr)"
    navn = "minmax(0,1.6fr)" if len(kol) <= 5 else "minmax(62mm,1.2fr)"
    stil = f'grid-template-columns:{navn} repeat({len(kol)},{bredde});grid-template-rows:{" ".join(spor)}'
    legende = "".join(f'<span>{chip(v)}<span{" class=svak" if not dømt(v) else ""}>{esc(B.VERDIKT_ORD[v])}</span></span>'
                      for v in LEGENDE)
    return (f'<section class="flis matrise"><h2 class="tittel">{esc(E("seksjon_krav_modell"))}</h2>'
            f'<div class="mgrid" style="{stil}">{"".join(celler)}</div>'
            f'<div class="legende">{legende}</div></section>')


# ================================================================ the requirement tile
def kravhode(T: dict, r: dict, v: str) -> str:
    gruppe = next(g["tittel"] for g in T["grupper"] if g["id"] == r["gruppe"])
    over = " · ".join(x for x in (gruppe, r["kilde"]) if x)
    return (f'<div class="hode"><div><div class="caps">{esc(over)}</div><h3>{esc(r["tittel"])}</h3></div>'
            f'{pille(v)}</div>')


def hva(r: dict) -> str:
    if not r["regel"] and not r["egenskap"]:
        return ""
    ut = [f'<div class="del"><span class="caps">{esc(E("dashbord_hva"))}</span>']
    if r["regel"]:
        ut.append(f'<p>{esc(r["regel"])}</p>')
    if r["egenskap"]:
        e = r["egenskap"]
        ut.append(f'<div class="egenskap">{esc(E("egenskap"))} · {esc(nivaa(e["nivaa"]))} · {esc(B.brytbar(e["sted"]))}</div>')
    ut.append("</div>")
    return "".join(ut)


def merknader(ms: list[dict]) -> str:
    if not ms:
        return ""
    sett = list({(m.get("dato"), m.get("gjelder"), m.get("tekst", "").strip()): m for m in ms}.values())
    return (f'<div class="del"><span class="caps">{esc(E("seksjon_merknader"))}</span>'
            + "".join(f'<div class="merknad"><span class="nar">{esc(B.dato_no(str(m.get("dato") or "")))}'
                      f'{" · " + esc(m["gjelder"]) if m.get("gjelder") else ""}</span>{esc(m.get("tekst", "").strip())}</div>'
                      for m in sett) + "</div>")


def bruk_del(T: dict, r: dict, labels) -> str:
    u = [x for x in T["bruk"] if r["id"] in x["krav"]]
    if not u:
        return ""
    return (f'<div class="del bruk"><span class="caps">{esc(E("dashbord_bruksomraade"))}</span><ul class="linjer">'
            + "".join(f'<li><span>{esc(x["tittel"])}</span>{pille(klar(x, labels))}</li>' for x in u) + "</ul></div>")


def verdi_tekst(c: dict) -> str:
    return " · ".join(x for x in [c["tekst"], *c["sub"]] if x) or B.VERDIKT_ORD[c["verdikt"]]


def krav_alle(T: dict, r: dict, labels: list[str]) -> str:
    """A requirement over every model: the dashboard's requirement tile with the column «all»."""
    m = T["modeller"]
    v = rad_verdikt(r, labels)
    ut = [f'<section class="flis krav">{kravhode(T, r, v)}']
    dk = dekning_over(r, labels)
    if dk:
        ut.append(f'<div class="stor"><span class="kv">{andel(dk["x"], dk["n"])}</span>'
                  f'<span class="av">{av(dk["x"], dk["n"], dk["enhet"])}</span></div>')
    ut.append(hva(r))
    les = {l: next((x for x in r["celler"][l]["lesinger"] if x["dekning"]), None) for l in labels}
    hode = f'<th>{esc(E("modell"))}</th>'
    if any(les.values()):
        hode += "".join(f"<th>{esc(E(k))}</th>" for k in ("dekning", "gyldig", "dashbord_mangler", "dashbord_avvik"))
    else:
        hode += f'<th class="verdi">{esc(E("dashbord_verdi"))}</th>'
    kropp = []
    for l in labels:
        c = r["celler"][l]
        navn = f'<th><span class="m">{chip(c["verdikt"])}{esc(m[l]["kort"])}</span></th>'
        if any(les.values()):
            x = les[l]
            if x:
                g = x["gyldig"]
                kropp.append(f'<tr>{navn}<td>{andel(x["dekning"]["x"], x["dekning"]["n"])}</td>'
                             f'<td>{andel(g["x"], g["n"]) if g else "–"}</td>'
                             f'<td>{n_(x["mangler"]) if x["mangler"] is not None else "–"}</td>'
                             f'<td>{n_(x["avvik"]) if x["avvik"] is not None else "–"}</td></tr>')
            else:
                kropp.append(f'<tr>{navn}<td colspan="4" class="verdi">{esc(verdi_tekst(c))}</td></tr>')
        else:
            telling = " · ".join(f"{a} {b}" for x in c["lesinger"] for a, b in x["telling"])
            kropp.append(f'<tr>{navn}<td class="verdi">{esc(B.brytbar(telling or verdi_tekst(c)))}</td></tr>')
    ut.append(f'<div class="del bunn"><table><thead><tr>{hode}</tr></thead><tbody>{"".join(kropp)}</tbody></table></div>')
    ut.append(merknader([x for l in labels for x in r["celler"][l]["merknader"]]))
    ut.append(bruk_del(T, r, labels))
    ut.append("</section>")
    return "".join(ut)


def krav_modell(T: dict, r: dict, lab: str) -> str:
    """A requirement in one model: the verdict, what it says, where it is read, the reading."""
    c = r["celler"][lab]
    ut = [f'<section class="flis krav">{kravhode(T, r, c["verdikt"])}']
    les = c["lesinger"]
    med = [x for x in les if x["dekning"]]
    if len(med) == 1:
        d = med[0]["dekning"]
        ut.append(f'<div class="stor"><span class="kv">{andel(d["x"], d["n"])}</span>'
                  f'<span class="av">{av(d["x"], d["n"], d["enhet"])}</span></div>')
    ut.append(hva(r))
    if len(med) == 1:
        x = med[0]
        g = x["gyldig"]
        tre = [(E("gyldig"), andel(g["x"], g["n"]) if g else "–", av(g["x"], g["n"], E("objekter")) if g else ""),
               (E("dashbord_mangler"), n_(x["mangler"]), ""),
               (E("dashbord_avvik"), n_(x["avvik"]) if x["avvik"] is not None else "–", "")]
        ut.append('<div class="del bunn"><div class="tre">' + "".join(
            f'<div><span class="caps">{esc(a)}</span><div class="v">{b}</div><div class="x">{d}</div></div>'
            for a, b, d in tre) + "</div></div>")
    elif med:
        rad_ = "".join(f'<tr><th>{esc(x["tittel"] or x["sted"])}</th><td>{andel(x["dekning"]["x"], x["dekning"]["n"])}</td>'
                       f'<td>{andel(x["gyldig"]["x"], x["gyldig"]["n"]) if x["gyldig"] else "–"}</td>'
                       f'<td>{n_(x["mangler"])}</td><td>{n_(x["avvik"]) if x["avvik"] is not None else "–"}</td></tr>'
                       for x in med)
        ut.append(f'<div class="del bunn"><table><thead><tr><th>{esc(E("egenskap"))}</th>'
                  + "".join(f"<th>{esc(E(k))}</th>" for k in ("dekning", "gyldig", "dashbord_mangler", "dashbord_avvik"))
                  + f"</tr></thead><tbody>{rad_}</tbody></table></div>")
    else:
        linjer = [f"{a} {b}" for x in les for a, b in x["telling"]]
        if not linjer and c["verdikt"] == "ikke_konfigurert" and not c["sub"]:
            pass   # nothing was read: the pill says so
        elif linjer:
            ut.append(f'<div class="del bunn"><span class="caps">{esc(E("dashbord_verdi"))}</span><ul class="linjer">'
                      + "".join(f"<li>{esc(t)}</li>" for t in linjer) + "</ul></div>")
        else:
            ut.append(f'<div class="del bunn"><span class="caps">{esc(E("dashbord_verdi"))}</span>'
                      f'<div class="verdi-stor">{esc(B.brytbar(c["tekst"] or B.VERDIKT_ORD[c["verdikt"]]))}</div>'
                      + (f'<ul class="linjer">{"".join(f"<li>{esc(s)}</li>" for s in c["sub"])}</ul>' if c["sub"] else "")
                      + "</div>")
    ut.append(merknader(c["merknader"]))
    ut.append(bruk_del(T, r, [lab]))
    ut.append("</section>")
    return "".join(ut)


def gjelder_ikke_flis(rader: list[dict]) -> str:
    return (f'<section class="flis liste"><span class="tittel">{esc(E("dashbord_gjelder_ikke"))}</span><ul>'
            + "".join(f'<li>{chip("gjelder_ikke")}<span class="t">{esc(r["tittel"])}</span>'
                      f'<span class="s">{esc(r["kilde"])}</span></li>' for r in rader) + "</ul></section>")


# ================================================================ the two documents
def rapportlinjer_alle(R: dict, T: dict) -> list[str]:
    ut = [f'{E("dashbord_runde")} {B.dato_no(R["dato"])}']
    ms = [T["modeller"][l] for l in T["labels"]]
    if len(ms) <= 5:
        ut += [f'{m["fil"]} · {m["versjon"]} · {B.dato_no(m["lastet_opp"])}' for m in ms]
    else:
        ut.append(f'{E("modeller")} {len(ms)}')
    return ut


def html_oversikt(R: dict, T: dict) -> str:
    labels = T["labels"]
    rader = ordnet(T)
    kol = kolonner(T)
    # The matrix on the first sheet; with more rows than one sheet holds, it continues, balanced.
    plass1, plass = 21, 30
    deler = fordel(len(rader), plass1, plass)
    matrisesider, i = [], 0
    for k, n in enumerate(deler):
        kropp = (f'<div class="tavle med-kpi">{kpi_rad(R, T, labels, rapportlinjer_alle(R, T))}'
                 if k == 0 else '<div class="tavle uten-kpi">')
        matrisesider.append(kropp + matrise_flis(T, rader[i:i + n], kol) + "</div>")
        i += n
    # The detail tile for every requirement: the dashboard's selection, printed for each row.
    maks = 3 if len(labels) <= 6 else 2
    per_side = maks * (2 if len(labels) <= 8 else 1)
    fliser = [krav_alle(T, r, labels) for r in rader]
    detaljer, i = [], 0
    for n in fordel(len(fliser), per_side, per_side):
        detaljer.append(f'<div class="tavle uten-kpi">{rutenett(fliser[i:i + n], maks)}</div>')
        i += n
    alle = matrisesider + detaljer
    omfang = E("dashbord_alle_modeller")
    return dokument(f'{E("rapport_navn")} {E("dashbord_navn")}',
                    [side(R, omfang, k + 1, len(alle), kropp) for k, kropp in enumerate(alle)])


def html_modell(R: dict, T: dict, lab: str) -> str:
    m = T["modeller"][lab]
    rader = ordnet(T)
    aktuelle = [r for r in rader if r["celler"][lab]["verdikt"] != "gjelder_ikke"]
    ikke = [r for r in rader if r["celler"][lab]["verdikt"] == "gjelder_ikke"]
    fliser = [krav_modell(T, r, lab) for r in aktuelle]
    if ikke:
        fliser.append(gjelder_ikke_flis(ikke))
    linjer = [f'{E("dashbord_runde")} {B.dato_no(R["dato"])}', m["fil"],
              f'{m["versjon"]} · {B.dato_no(m["lastet_opp"])}',
              " · ".join(x for x in (m["fag"], m["firma"]) if x), m.get("schema") or ""]
    linjer = [x for x in linjer if x]
    maks = 5
    sider_, i = [], 0
    for k, n in enumerate(fordel(len(fliser), maks * 2, maks * 2)):
        start = f'<div class="tavle med-kpi">{kpi_rad(R, T, [lab], linjer)}' if k == 0 else '<div class="tavle uten-kpi">'
        sider_.append(start + rutenett(fliser[i:i + n], maks) + "</div>")
        i += n
    return dokument(f'{E("rapport_navn")} {E("dashbord_navn")} {lab}',
                    [side(R, m["kort"], k + 1, len(sider_), s) for k, s in enumerate(sider_)])


# ================================================================ checks and build
SJEKK_JS = """<script>
window.addEventListener('load', function () {
  var ut = [];
  document.querySelectorAll('.lk .side, .lk .flis, .lk .mgrid, .lk .rutenett').forEach(function (e) {
    if (e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1) {
      ut.push((e.className || e.tagName) + ' | ' + (e.textContent || '').trim().slice(0, 60) + ' | ' +
              e.scrollWidth + 'x' + e.scrollHeight + ' > ' + e.clientWidth + 'x' + e.clientHeight);
    }
  });
  document.querySelectorAll('.lk .flis *').forEach(function (e) {
    var cs = getComputedStyle(e);
    if (cs.display === 'inline' || cs.display === 'none' || e.classList.contains('kutt')) return;
    if (e.scrollWidth > e.clientWidth + 1) {
      ut.push((e.className || e.tagName) + ' | ' + (e.textContent || '').trim().slice(0, 60) +
              ' | ' + e.scrollWidth + ' > ' + e.clientWidth);
    }
  });
  var p = document.createElement('pre');
  p.id = 'overlop';
  p.textContent = JSON.stringify(ut);
  document.body.appendChild(p);
});
</script>"""


def overlop(html_sti: Path) -> list[str]:
    """Every sheet, tile and grid whose content is larger than its box, measured in the headless
    page at the sheet's own size. A tile clips (overflow: hidden), so this is the only place a
    clipped reading would show."""
    kopi = html_sti.with_name(html_sti.stem + ".overlop.html")
    kopi.write_text(html_sti.read_text(encoding="utf-8").replace("</body>", SJEKK_JS + "</body>"), encoding="utf-8")
    res = subprocess.run([str(B.chrome()), "--headless=new", "--disable-gpu", "--virtual-time-budget=8000",
                          "--window-size=1400,1000", "--dump-dom", kopi.as_uri()],
                         capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace")
    kopi.unlink(missing_ok=True)
    funn = re.search(r'<pre id="overlop">(.*?)</pre>', res.stdout, re.S)
    if not funn:
        return ["overløpssjekken fikk ikke svar fra siden"]
    import html as html_
    return json.loads(html_.unescape(funn.group(1)))


def bygg(R: dict, reg, ut: Path) -> tuple[list[Path], list[str]]:
    """The landscape PDFs of one round, when the project asks for them. Returns what was written
    and what failed; the caller fails the build on any failure."""
    inn = innstilling(reg)
    if inn is None:
        return [], []
    T = tavle(R, reg, forrige_runde(reg, inn, R["dato"]))
    kode = reg.prosjekt["kode"]
    jobber = [(f"{kode}_Mottakskontroll_Dashbord", html_oversikt(R, T))]
    jobber += [(f"{kode}_Mottakskontroll_Dashbord_{T['modeller'][l]['kort']}", html_modell(R, T, l))
               for l in T["labels"]]
    skrevet, feil = [], []
    for navn, dok in jobber:
        h = ut / "html" / f"{navn}.html"
        h.write_text(dok, encoding="utf-8")
        pdf = ut / f"{navn}.pdf"
        sider_ = dok.count('<section class="side">')
        skrevet_pdf = B.skriv_pdf(h, pdf)
        if skrevet_pdf != pdf:
            feil.append(f"{pdf.name} er låst (åpen i en leser); ny versjon ligger i {skrevet_pdf}")
        import fitz
        with fitz.open(str(skrevet_pdf)) as d:
            n = d.page_count
            liggende = all(p.rect.width > p.rect.height for p in d)
        print(f"{pdf.name}: {n} sider (landskap)")
        if n != sider_:
            feil.append(f"{pdf.name}: {n} sider i PDF-en, {sider_} lagt ut")
        if not liggende:
            feil.append(f"{pdf.name}: ikke liggende")
        feil += [f"{h.name}: overløp: {x}" for x in overlop(h)]
        skrevet += [h, pdf]
    return skrevet, feil
