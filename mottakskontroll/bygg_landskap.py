"""Mottakskontroll, the landscape dashboard: the Inntun «Dashbord · Oversikt» board as print.

Opt-in per project, krav.yaml:

    rapport:
      format: landskap

Outputs, in --ut, beside the portrait reports (which do not change), one A3 landscape sheet each:

    <kode>_Mottakskontroll_Dashbord.pdf          the board over every model of the round
    <kode>_Mottakskontroll_Dashbord_<modell>.pdf the board over one model

The board is nettside-studio components/site/inntun/OversiktModell.tsx (owner canvas
`OversiktModellTest.dc.html`, 2560 × 1440, six columns), as drawn:

    row 1     Nøkkeltall: Typer, Uten type, Proxy, Krav oppfylt, Mottak
    rows 2-3  the model (2 × 2), Egenskaper (1 × 2), Versjoner (2 × 1) over Klassifisering
              (2 × 1), Krav over MMI og fase
    row 4     Forekomster (3), Etasjer (1), Flest forekomster (2)

Read from what the round already measured, nothing parsed again: the computed dict (`beregn()`:
the matrix, verdicts, storeys, the MMI block) and the block files (`blokkdata`: the types over
every IfcProduct, the type register with each type's codes, and, where the project config has
`typerapport`, the per-object log behind Forekomster and Egenskaper). The numbers follow the site's
own reading of the same round (tools/inntun/export_dashbord.py, lib/inntun/dashbord.ts, modell.ts,
mmi-treemap.ts, egenskaper.ts), so the board and the page cannot disagree.

Print has no lead, no 3D and no clicks: the model tile says it has no picture, Egenskaper shows the
board's state with no lead (the whole scope's objects), Forekomster lists the objects folded by
identical values, and every tile is drawn in its default state. Words are the engine's
(`etiketter` `dashbord_*`, `verdiktord`); look in rapport/landskap.css. The build fails when
anything on the sheet overflows its box.
"""
from __future__ import annotations

import collections
import json
import re
import subprocess
from pathlib import Path

import bygg_mottakskontroll as B
import stier

CSS = stier.RAPPORT / "landskap.css"
FORMATER = ("landskap",)
FRA_STATUS = {"ok": "oppfylt", "warn": "kan_brukes", "bad": "ikke_oppfylt"}
RANG = {"ikke_oppfylt": 4, "kan_brukes": 3, "oppfylt": 2, "ikke_konfigurert": 1, "gjelder_ikke": 0}
PROXY = "IfcBuildingElementProxy"

# The sheet, A3 landscape, in mm (rapport/landskap.css says the same): what the treemaps lay out in.
ARK_B, ARK_H, MARG, LUFT, TOPP, STRIPE, FLIS_INN = 420.0, 297.0, 8.0, 3.0, 7.0, 15.0, 3.4
KOL = (ARK_B - 2 * MARG - 5 * LUFT) / 6
RAD = (ARK_H - 2 * MARG - TOPP - LUFT - STRIPE - 3 * LUFT) / 3

# The site's palette for the charts (lib/brand.ts): the MMI ramp, the phases, the categories.
MMI_RAMPE = {"100": "#d6e2ee", "200": "#a3bdd8", "300": "#5f88b5", "350": "#3a6593", "400": "#1d4470"}
FASEFARGE = {"EK": "#c8971f", "R": "#4c8a3f", "EW": "#b5322a"}
KATEGORI = ["#d9774a", "#86c1d6", "#a9c25e", "#d08fc0", "#3fb58f", "#9a7fe0", "#f2a5a0", "#4a8fd0"]
NOYTRAL, SALVIE, ORANSJE = "#5c6a54", "#dcd9c9", "#a5521f"
CELLER_MAKS = 8          # treemap cells before «Øvrige» (OversiktModell CELL_MAX)
TOPP_TYPER = 5           # Flest forekomster (modell.ts scopeTypes top)
FORDELING_MAKS = 3       # values per field on Egenskaper before the rest is counted
STOREY_MERKE = {"som_registeret": ("oppfylt", "✓"), "feil_navn": ("kan_brukes", "N"),
                "koteavvik": ("kan_brukes", "K"), "andre_nivaaer": ("kan_brukes", "·"),
                "null_nivaa": ("kan_brukes", "·"), "mangler": ("ikke_oppfylt", "–")}

esc, E, n_, p_ = B.esc, B.E, B.n_, B.p_


# ================================================================ config
def innstilling(reg) -> dict | None:
    """The project's `rapport` key: None when the dashboard is not asked for."""
    r = getattr(reg, "rapport", None) or {}
    if not r:
        return None
    if not isinstance(r, dict) or r.get("format") not in FORMATER:
        raise SystemExit(f"FEIL: rapport.format må være en av {', '.join(FORMATER)}, ikke {r!r}")
    return r


# ================================================================ verdicts (the Krav matrix)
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


def kravrader(R: dict) -> list[dict]:
    """Krav × modell as the board reads it: per requirement its group and its verdict per model."""
    labels = R["labels"]
    blokker = {m["label"]: {b["id"]: b for b in m["blokker"]} for m in R["modeller"]}
    hygiene = {h["id"] for m in R["modeller"] for h in m.get("hygiene") or []}
    seksjon = {s["id"]: s["tittel"] for s in R.get("seksjoner") or []}
    ut = []
    for rad in R["matrise"]:
        rid = rad["id"]
        if rad["type"] == "blokk":
            forste = next(blokker[l][rid] for l in labels if rid in blokker[l])
            gruppe = seksjon.get(forste.get("seksjon"), "")
            celler = {l: blokker[l][rid]["verdikt"] for l in labels}
        else:
            gruppe = E("seksjon_hygiene") if rid in hygiene else E("dashbord_gruppe_krav")
            celler = {l: verdikt_krav(rad["celler"][l]) for l in labels}
        ut.append({"id": rid, "tittel": rad["tittel"], "gruppe": gruppe, "celler": celler})
    return ut


def kravtelling(rader, labels) -> tuple[int, int]:
    ok = dømte = 0
    for r in rader:
        for l in labels:
            v = r["celler"][l]
            if dømt(v):
                dømte += 1
                ok += v == "oppfylt"
    return ok, dømte


def modellverdikt(rader, label: str) -> str:
    return verst(r["celler"][label] for r in rader)


# ================================================================ the scope's numbers
def typerader(bd: dict, labels) -> list[dict]:
    """The type register of the scope's models (blokkdata `typeregister.liste`), each with its model."""
    return [{**t, "m": l} for l in labels for t in (bd[l].get("typeregister") or {}).get("liste") or []]


def sum_felt(typer: list[dict], felt: str) -> list[tuple[str, int]]:
    """Instances per value of a type field over the types, most first, the empty value last among equals."""
    acc: collections.Counter = collections.Counter()
    for t in typer:
        for v, n in (t.get(felt) or {}).items():
            acc[str(v).strip()] += int(n)
    return sorted(acc.items(), key=lambda x: (-x[1], x[0] == "", x[0]))


def objekter(bd: dict, labels) -> list[dict] | None:
    """Every counted object of the scope from the per-object log (blokkdata `per_objekt`, written when
    the project has `typerapport`): model, type, class, storey and the board's field values. None
    when a model has no log."""
    ut = []
    for l in labels:
        po = bd[l].get("per_objekt")
        if not po:
            return None
        for o in po["objekter"]:
            if not o.get("c"):
                continue
            # a reading is ["<block>", "s", status, location, values, …]; "e" entries are notes
            verdier = {x[0]: " · ".join(str(v) for v in (x[4] or [])) for x in o.get("b") or [] if x[1] == "s"}
            t = o.get("t")
            ut.append({"m": l, "type": t[1] if t else "", "typet": bool(t), "klasse": o.get("k") or "",
                       "etasje": (o.get("s") or [""])[0] or "",
                       "systemkode": verdier.get("systemkode", ""), "funksjonskode": verdier.get("funksjonskode", ""),
                       "mmi": verdier.get("mmi", ""), "fase": verdier.get("fase", "")})
    return ut


def felter(reg) -> list[tuple[str, str]]:
    """The field values the board reads, (block id, label), those the register measures."""
    ids = {b["id"] for b in reg.blokker}
    alle = [("systemkode", E("dashbord_ns3451")), ("funksjonskode", E("dashbord_komponent")),
            ("mmi", E("dashbord_mmi")), ("fase", E("dashbord_fase"))]
    return [(f, t) for f, t in alle if f in ids]


def mmi_lesing(m: dict) -> dict | None:
    """The MMI block's values over its grunnlag (export_dashbord.py `mmi`)."""
    b = next((x for x in m["blokker"] if x["id"] == "mmi"), None)
    if not b or b.get("verdikt") in ("gjelder_ikke", "ikke_konfigurert"):
        return None
    d = b.get("dekning") or {}
    n = int(d.get("grunnlag") or 0)
    if not n:
        return None
    verdier = [(str(x.get("raa", x["verdi"])).strip(), int(x["n"]), not x.get("flagg"))
               for x in b.get("fordeling_alle") or [] if not x.get("andre")]
    mangler = int(d.get("mangler") or 0)
    if sum(v[1] for v in verdier) + mangler != n:
        raise SystemExit(f"FEIL: {m['label']}: MMI-fordelingen + mangler != grunnlag ({n})")
    return {"n": n, "mangler": mangler, "verdier": verdier}


# ================================================================ colours
def fase_av(mmi: str) -> str | None:
    if not re.fullmatch(r"\d{3}", mmi.strip()):
        return None
    v = int(mmi)
    return "N" if v <= 600 else "EK" if v < 800 and v >= 700 else "R" if 800 <= v < 900 else "EW" if v >= 900 else None


def mmi_farge(kode: str) -> str:
    """lib/inntun/chart-colour.ts `mmiClass`: the blue ramp by band for 0-600, the phase colour for
    7xx-9xx, else the neutral."""
    f = fase_av(kode)
    if f == "N":
        v = int(kode)
        return MMI_RAMPE["100" if v < 200 else "200" if v < 300 else "300" if v < 350 else "350" if v < 400 else "400"]
    return FASEFARGE.get(f or "", NOYTRAL)


def mmi_baand(kode: str) -> str | None:
    f = fase_av(kode)
    if f == "N":
        v = int(kode)
        return "100" if v < 200 else "200" if v < 300 else "300" if v < 350 else "350" if v < 400 else "400"
    return f


def lys_tekst(hex_: str) -> bool:
    """Whether a ground needs light text: by its luminance."""
    r, g, b = (int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.5


# ================================================================ the treemap
def squarify(verdier: list[float], x: float, y: float, b: float, h: float) -> list[tuple[float, float, float, float]]:
    """Squarified treemap (Bruls, Huizing, van Wijk 2000): rectangles for the values, largest first,
    in the box (x, y, b, h). The values must be sorted, largest first."""
    tot = sum(verdier)
    if tot <= 0:
        return [(x, y, 0, 0)] * len(verdier)
    skala = b * h / tot
    arealer = [v * skala for v in verdier]
    ut: list[tuple[float, float, float, float]] = []

    def verste(rad, side):
        s = sum(rad)
        return max(max(side * side * a / (s * s), (s * s) / (side * side * a)) for a in rad)

    i = 0
    while i < len(arealer):
        side = min(b, h)
        rad = [arealer[i]]
        i += 1
        while i < len(arealer) and verste(rad + [arealer[i]], side) <= verste(rad, side):
            rad.append(arealer[i])
            i += 1
        s = sum(rad)
        if b >= h:          # a column on the left
            w = s / h
            yy = y
            for a in rad:
                hh = a / w
                ut.append((x, yy, w, hh))
                yy += hh
            x, b = x + w, b - w
        else:               # a row on top
            hh = s / b
            xx = x
            for a in rad:
                w = a / hh
                ut.append((xx, y, w, hh))
                xx += w
            y, h = y + hh, h - hh
    return ut


def treemap(celler: list[dict], b: float, h: float) -> str:
    """Cells {navn, n, farge, under, flagg} in a box of b × h mm, drawn as % so the box may stretch.
    A label shows where the cell has room for it (name and share, the name, or nothing)."""
    celler = [c for c in celler if c["n"] > 0]
    if not celler:
        return f'<div class="tm-tom svak">{esc(E("dashbord_tom"))}</div>'
    celler.sort(key=lambda c: -c["n"])
    ut = []
    for c, (x, y, w, hh) in zip(celler, squarify([c["n"] for c in celler], 0, 0, b, h)):
        navn = c["navn"]
        bredde_navn = len(navn) * 1.45 + 2.4
        bredde_under = len(c["under"]) * 1.25 + 2.4
        if w >= max(bredde_navn, bredde_under) and hh >= 8.5:
            merke = (f'<span class="tm-merke"><b class="{"flagg" if c["flagg"] else ""}">{esc(navn)}</b>'
                     f'<span>{esc(c["under"])}</span></span>')
        elif w >= bredde_navn and hh >= 5:
            merke = f'<span class="tm-merke"><b class="{"flagg" if c["flagg"] else ""}">{esc(navn)}</b></span>'
        else:
            merke = ""
        ut.append(f'<div class="tm-celle" style="left:{100 * x / b:.3f}%;top:{100 * y / h:.3f}%;'
                  f'width:{100 * w / b:.3f}%;height:{100 * hh / h:.3f}%;background:{c["farge"]}">{merke}</div>')
    return f'<div class="tm">{"".join(ut)}</div>'


# ================================================================ tiles
def flis(klasse: str, tittel: str, kropp: str, høyre: str = "") -> str:
    return (f'<section class="flis {klasse}"><div class="flis-hode"><h2 class="tittel">{esc(tittel)}</h2>'
            f'{høyre}</div>{kropp}</section>')


def pille(v: str) -> str:
    return f'<span class="pille {v}">{esc(B.VERDIKT_ORD[v])}</span>'


def tom(tekst: str | None = None) -> str:
    return f'<div class="tom svak">{esc(tekst or E("dashbord_tom"))}</div>'


def nøkkeltall(R, reg, bd, krav, labels, modeller) -> str:
    typer = set()
    for l in labels:
        typer |= {(k, n) for k, n, _ in bd[l]["typer_alle"]}
    elementer = sum(int(bd[l]["n_alle"]) for l in labels)
    utypede = sum(sum(bd[l]["utypet_klasse"].values()) for l in labels)
    telte = sum(int(m["n"]) for m in modeller)
    proxy = sum(int((m.get("per_klasse") or {}).get(PROXY, {}).get("n") or 0) for m in modeller)
    terskel = (reg.kpi_terskler or {}).get("utypede_instanser")
    lys = B.kpi_lys(B.pct(utypede, elementer) if elementer else None, terskel)
    flagg = ({"bad": f'<span class="flagg-pille bad">{esc(E("dashbord_over_krav"))}</span>',
              "warn": f'<span class="flagg-pille warn">{esc(E("dashbord_folg_med"))}</span>'}.get(lys, ""))
    under_typet = f'{n_(utypede)} {E("av")} {n_(elementer)}'
    if terskel:
        under_typet += f' · {E("dashbord_terskel")} {terskel["gronn"]}/{terskel["gul"]} %'
    ok, dømte = kravtelling(krav, labels)
    verdikt = verst(modellverdikt(krav, l) for l in labels)
    hoved = max(modeller, key=lambda m: (m["lastet_opp"], m["label"]))
    celler = [
        (E("dashbord_typer"), "", n_(len(typer)), f'{n_(elementer)} {E("dashbord_forekomster_smaa")}', False),
        (E("dashbord_uten_type"), flagg, B.p_(B.pct(utypede, elementer)) if elementer else "–", under_typet, lys == "bad"),
        (E("dashbord_proxy"), "", B.p_(B.pct(proxy, telte)) if telte else "–", f'{n_(proxy)} {E("av")} {n_(telte)}', False),
        (E("dashbord_krav_oppfylt"), "", f"{n_(ok)}/{n_(dømte)}", E("dashbord_krav_celler"), ok < dømte),
        (f'{E("dashbord_mottak")} {hoved["versjon"]}'.strip(), "", B.VERDIKT_ORD[verdikt],
         f'{hoved["kort"]} · {E("dashbord_mottatt")} {B.dato_no(hoved["lastet_opp"])}', verdikt == "ikke_oppfylt"),
    ]
    deler = "".join(
        f'<div class="kpi"><div class="kpi-hode"><span class="caps">{esc(a)}</span>{f}</div>'
        f'<div class="kpi-linje"><span class="kv{" flagg" if bad else ""}{" liten" if i == 4 else ""}">{esc(v)}</span>'
        f'<span class="under">{esc(u)}</span></div></div>'
        for i, (a, f, v, u, bad) in enumerate(celler))
    return f'<section class="flis stripe">{deler}</section>'


def modellflis(modeller) -> str:
    hoved = max(modeller, key=lambda m: (m["lastet_opp"], m["label"]))
    andre = [m["kort"] for m in modeller if m is not hoved]
    return (f'<section class="flis modell"><div class="caps lys">{esc(E("dashbord_modell"))}</div>'
            f'<div class="fil">{esc(hoved["fil"])} · {esc(hoved["versjon"])}</div>'
            + (f'<div class="andre">{esc(" · ".join(andre))}</div>' if andre else "")
            + f'<div class="bilde">{esc(E("dashbord_ingen_bilde"))}</div></section>')


def fordeling(par: list[tuple[str, int]], mangler_flagg: bool) -> str:
    """A distribution as the Egenskaper tile's value: the one value, or the values with their
    counts, the rest counted."""
    par = sorted(par, key=lambda x: (-x[1], x[0]))
    vis, rest = par[:FORDELING_MAKS], par[FORDELING_MAKS:]

    def tekst(v):
        if v == "":
            return (f'<span class="flagg">{esc(E("dashbord_mangler_verdi"))}</span>' if mangler_flagg
                    else '<span class="svak">–</span>')
        return esc(v)
    if len(par) == 1:
        return f"<span>{tekst(par[0][0])}</span>"
    ut = "".join(f'<li><span>{tekst(v)}</span><span class="tall">{n_(n)}</span></li>' for v, n in vis)
    if rest:
        ut += (f'<li class="svak tall">+{n_(len(rest))} {esc(E("dashbord_verdier"))} · '
               f'{n_(sum(n for _, n in rest))}</li>')
    return f'<ul class="ford">{ut}</ul>'


def egenskaper(obj, modeller, felt) -> str:
    if obj is None:
        return flis("egenskaper", E("dashbord_utvalg"), tom())
    fil = {m["label"]: m["fil"] for m in modeller}
    teller = lambda f: list(collections.Counter(f(o) for o in obj).items())  # noqa: E731
    typer = {(o["m"], o["klasse"], o["type"]) for o in obj if o["typet"]}
    rader = [(E("dashbord_forekomster"), f'<span class="tall">{n_(len(obj))}</span>'),
             (E("dashbord_typer"), f'<span class="tall">{n_(len(typer))}</span>'),
             (E("dashbord_uten_type"), f'<span class="tall">{n_(sum(1 for o in obj if not o["typet"]))}</span>'),
             (E("dashbord_modell"), fordeling(teller(lambda o: fil[o["m"]]), False)),
             (E("dashbord_ifc_klasse"), fordeling(teller(lambda o: o["klasse"]), False)),
             (E("dashbord_etasje"), fordeling(teller(lambda o: o["etasje"]), True))]
    rader += [(t, fordeling(teller(lambda o, f=f: o[f]), True)) for f, t in felt]
    dl = "".join(f'<dt class="caps">{esc(a)}</dt><dd>{b}</dd>' for a, b in rader)
    return (f'<section class="flis egenskaper"><div class="flis-hode"><h2 class="tittel">'
            f'{esc(E("dashbord_utvalg"))}</h2></div><dl class="kv-liste">{dl}</dl></section>')


def versjoner(krav, modeller) -> str:
    ms = sorted(modeller, key=lambda m: (m["lastet_opp"], m["label"]))
    ut = []
    for m in ms:
        ok, dømte = kravtelling(krav, [m["label"]])
        p = B.pct(ok, dømte) if dømte else 0
        v = modellverdikt(krav, m["label"])
        ut.append(f'<li><span class="stang"><i class="linje {v}" style="height:{p:.2f}%"></i>'
                  f'<i class="prikk {v}" style="bottom:{p:.2f}%"></i>'
                  f'<span class="andel" style="bottom:{p:.2f}%">{B.p_(p) if dømte else "–"}</span></span>'
                  f'<span class="navn">{esc(m["kort"])} · {esc(m["versjon"])}</span>'
                  f'<span class="dato svak">{esc(B.dato_no(m["lastet_opp"]))}</span></li>')
    return (f'<section class="flis versjoner"><div class="flis-hode"><h2 class="tittel">'
            f'{esc(E("dashbord_versjoner"))}</h2></div><ol>{"".join(ut)}</ol></section>')


def klassifisering(typer) -> str:
    """Instances per code over the scope's types, NS 3451 and NS 3457-8 side by side (the site shows
    one at a time behind a switch)."""
    deler = []
    b = (2 * KOL + LUFT - 2 * FLIS_INN - 3) / 2
    h = RAD - 2 * FLIS_INN - 6 - 4 - 4 - 3
    for felt, tittel, gruppe in (("systemkode", E("dashbord_ns3451"), lambda v: (re.sub(r"\D", "", v)[:3] or v[:3])),
                                 ("funksjonskode", E("dashbord_ns3457"), lambda v: v.strip()[:2])):
        tellinger = sum_felt(typer, felt)
        kodet = [(c, n) for c, n in tellinger if c and n > 0]
        mangler = sum(n for c, n in tellinger if not c)
        # colour by the code's group, ranked by objects (chart-presets.ts `codePaint`)
        grupper: collections.Counter = collections.Counter()
        for c, n in kodet:
            grupper[gruppe(c)] += n
        rang = [g for g, _ in sorted(grupper.items(), key=lambda x: (-x[1], x[0]))]
        farge = {g: KATEGORI[i] if i < len(KATEGORI) else SALVIE for i, g in enumerate(rang)}
        total = sum(n for _, n in tellinger)
        celler = [{"navn": c, "n": n, "farge": farge[gruppe(c)], "under": B.p_(B.pct(n, total)), "flagg": False}
                  for c, n in kodet[:CELLER_MAKS]]
        rest = sum(n for _, n in kodet[CELLER_MAKS:])
        if rest:
            celler.append({"navn": E("dashbord_ovrige"), "n": rest, "farge": SALVIE, "under": B.p_(B.pct(rest, total)),
                           "flagg": False})
        if mangler:
            celler.append({"navn": E("dashbord_mangler_kode"), "n": mangler, "farge": ORANSJE,
                           "under": B.p_(B.pct(mangler, total)), "flagg": False})
        fot = (f'{B.p_(B.pct(total - mangler, total))} {E("dashbord_har_kode")}' if total else "")
        deler.append(f'<div class="tm-del"><span class="caps">{esc(tittel)}</span>{treemap(celler, b, h)}'
                     f'<span class="fot svak">{esc(fot)}</span></div>')
    return (f'<section class="flis klass"><div class="flis-hode"><h2 class="tittel">'
            f'{esc(E("dashbord_klassifisering"))}</h2></div><div class="tm-par">{"".join(deler)}</div></section>')


def kravflis(krav, labels) -> str:
    rader = [(r, verst(r["celler"][l] for l in labels)) for r in krav]
    rader = [(r, v) for r, v in rader if dømt(v)]
    if not rader:
        return flis("krav", E("dashbord_krav"), tom())
    # One line per requirement: the site's second line (the group) does not fit a printed 1 × 1 tile.
    li = "".join(f'<li><span class="t"><b>{esc(r["tittel"])}</b></span>{pille(v)}</li>' for r, v in rader)
    return (f'<section class="flis krav"><div class="flis-hode"><h2 class="tittel">'
            f'{esc(E("dashbord_krav"))}</h2></div><ul class="kravliste">{li}</ul></section>')


def mmi_flis(modeller, typer) -> str:
    acc: dict[str, list] = {}
    for m in modeller:
        r = mmi_lesing(m)
        if not r:
            continue
        for kode, n, ok in r["verdier"]:
            g = acc.setdefault(kode, [0, True])
            g[0] += n
            g[1] = g[1] and ok and kode != ""
        if r["mangler"]:
            g = acc.setdefault("", [0, False])
            g[0] += r["mangler"]
            g[1] = False
    # Each value's fase, off the types that carry exactly one MMI value (mmi-treemap.ts `faseByMmi`).
    sett: dict[str, set] = {}
    for t in typer:
        mmi = [v for v, n in (t.get("mmi") or {}).items() if n]
        if len(mmi) != 1:
            continue
        sett.setdefault(str(mmi[0]).strip(), set()).update(str(v).strip() for v, n in (t.get("fase") or {}).items() if n)
    fase = {k: next(iter(s)) for k, s in sett.items() if len(s) == 1 and next(iter(s))}
    total = sum(g[0] for g in acc.values())
    celler = []
    for kode, (n, ok) in acc.items():
        navn = kode or E("dashbord_mangler_verdi")
        celler.append({"navn": navn + (f" · {fase[kode]}" if kode in fase else ""), "n": n,
                       "farge": mmi_farge(kode) if ok else NOYTRAL, "under": B.p_(B.pct(n, total)), "flagg": not ok})
    b = KOL - 2 * FLIS_INN
    h = RAD - 2 * FLIS_INN - 6 - 4 - 3
    tegnet = []
    for kode, (n, ok) in acc.items():
        bd_ = mmi_baand(kode) if ok else None
        if bd_ and bd_ not in [x for x, _ in tegnet]:
            tegnet.append((bd_, MMI_RAMPE.get(bd_) or FASEFARGE.get(bd_)))
    if any(not ok for _, ok in acc.values()):
        tegnet.append(("neutral", NOYTRAL))
    rekke = ["100", "200", "300", "350", "400", "EK", "R", "EW", "neutral"]
    tegnet.sort(key=lambda x: rekke.index(x[0]))
    navn = {"400": "400+", "EK": "EK · 7xx", "R": "R · 8xx", "EW": "EW · 9xx", "neutral": E("dashbord_noytral")}
    legende = "".join(f'<span><i style="background:{f}"></i>{esc(navn.get(k, k))}</span>' for k, f in tegnet)
    return (f'<section class="flis mmi"><div class="flis-hode"><h2 class="tittel">'
            f'{esc(E("dashbord_mmi_fase"))}</h2></div>{treemap(celler, b, h) if celler else tom()}'
            f'<div class="legende">{legende}</div></section>')


def forekomster(obj, felt, flere_modeller: bool, kort: dict) -> str:
    """Every counted object, folded: objects with identical values in every column are one row with
    their count (the site lists one row per object with its GlobalId)."""
    if obj is None:
        return flis("forekomster", E("dashbord_forekomster"), tom())
    kol = ([("m", E("dashbord_modell"))] if flere_modeller else []) + [("type", E("dashbord_type"))]
    # the site's columns in its order: type, NS 3451, storey, MMI, phase, component
    kol += [(f, t) for f, t in felt if f == "systemkode"] + [("etasje", E("dashbord_etasje"))]
    kol += [(f, t) for f, t in felt if f in ("mmi", "fase")] + [(f, t) for f, t in felt if f == "funksjonskode"]
    grupper = collections.Counter(tuple(o[k] for k, _ in kol) for o in obj)
    rader = sorted(grupper.items(), key=lambda x: (-x[1], x[0]))
    plass = int((RAD - 2 * FLIS_INN - 6 - 5 - 4.5) / 4.15)
    vis = rader if len(rader) <= plass else rader[:plass - 1]
    hode = "".join(f"<th>{esc(t)}</th>" for _, t in kol) + f'<th class="n">{esc(E("dashbord_antall"))}</th>'
    kropp = []
    for verdier, n in vis:
        celler = []
        for (k, _), v in zip(kol, verdier):
            v = kort.get(v, v) if k == "m" else v
            celler.append(f'<td>{esc(v)}</td>' if v else
                          (f'<td class="flagg">{esc(E("dashbord_mangler_verdi"))}</td>' if k != "type" else '<td class="svak">–</td>'))
        kropp.append(f'<tr>{"".join(celler)}<td class="n tall">{n_(n)}</td></tr>')
    rest = rader[len(vis):]
    fot = (f'<div class="fot svak">+{n_(len(rest))} {esc(E("dashbord_rader"))} · {n_(sum(n for _, n in rest))} '
           f'{esc(E("dashbord_forekomster_smaa"))}</div>' if rest else "")
    return (f'<section class="flis forekomster"><div class="flis-hode"><h2 class="tittel">'
            f'{esc(E("dashbord_forekomster"))}</h2><span class="svak tall">{n_(len(obj))}</span></div>'
            f'<table><thead><tr>{hode}</tr></thead><tbody>{"".join(kropp)}</tbody></table>{fot}</section>')


def etasjer(modeller) -> str:
    """The storey register against each model (the site's per-model rows); not configured: says so."""
    konf = [m for m in modeller if (m.get("etasjematrise") or {}).get("konfigurert")]
    if not konf:
        return (f'<section class="flis etasjer"><div class="flis-hode"><h2 class="tittel">'
                f'{esc(E("dashbord_etasjer"))}</h2></div>{tom(B.VERDIKT_ORD["ikke_konfigurert"])}</section>')
    register: dict[str, float | None] = {}
    for m in konf:
        for r in m["etasjematrise"]["rader"]:
            if r.get("k_navn"):
                register[r["k_navn"]] = r.get("k_kote")
    avvik = 0
    rader = []
    for navn in sorted(register, key=lambda x: register[x] or 0):
        per = [(m, next((r for r in m["etasjematrise"]["rader"] if r.get("k_navn") == navn), None)) for m in konf]
        per = [(m, r) for m, r in per if r]
        for i, (m, r) in enumerate(per):
            v, sym = STOREY_MERKE.get(r["kode"], ("gjelder_ikke", "·"))
            avvik += r["kode"] != "som_registeret"
            kote = "–" if r.get("m_kote") is None else B.m_(r["m_kote"])
            rader.append(f'<tr class="{"" if i else "skille"}"><td><b>{esc(navn) if not i else ""}</b></td>'
                         f'<td class="tall">{esc(m["kort"])}</td><td>{esc(r.get("m_navn") or "–")}</td>'
                         f'<td class="n tall">{kote}</td><td class="n"><span class="chip {v}">{sym}</span></td></tr>')
    høyre = f'<span class="svak tall">{n_(avvik)} {esc(E("dashbord_avvik_smaa"))}</span>' if avvik else ""
    hode = (f'<th>{esc(E("dashbord_liste"))}</th><th>{esc(E("dashbord_modell"))}</th><th>{esc(E("dashbord_etasje"))}</th>'
            f'<th class="n">{esc(E("dashbord_kote"))}</th><th></th>')
    return (f'<section class="flis etasjer"><div class="flis-hode"><h2 class="tittel">'
            f'{esc(E("dashbord_etasjer"))}</h2>{høyre}</div><table><thead><tr>{hode}</tr></thead>'
            f'<tbody>{"".join(rader)}</tbody></table></section>')


def flest(typer, kort: dict) -> str:
    topp = sorted(typer, key=lambda t: (-int(t["instanser"]), t["navn"]))[:TOPP_TYPER]
    if not topp:
        return flis("flest", E("dashbord_flest"), tom())
    maks = int(topp[0]["instanser"]) or 1
    # the site names the type and gives model and class on hover; print writes them under the name
    li = "".join(f'<li><span class="navn">{esc(t["navn"])}<span class="svak tall">{esc(kort[t["m"]])} · '
                 f'{esc(t["klasse"])}</span></span><span class="spor"><i style="width:'
                 f'{100 * int(t["instanser"]) / maks:.2f}%"></i></span><span class="tall">{n_(t["instanser"])}</span></li>'
                 for t in topp)
    return (f'<section class="flis flest"><div class="flis-hode"><h2 class="tittel">'
            f'{esc(E("dashbord_flest"))}</h2></div><ul>{li}</ul></section>')


# ================================================================ the sheet
def dokument(tittel: str, kropp: str) -> str:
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
{kropp}
</main></body></html>
"""


def tavle(R: dict, reg, bd: dict, krav: list[dict], labels: list[str], omfang: str) -> str:
    modeller = [m for m in R["modeller"] if m["label"] in labels]
    typer = typerader(bd, labels)
    obj = objekter(bd, labels)
    felt = felter(reg)
    kort = {m["label"]: m["kort"] for m in modeller}
    topp = (f'<header class="topp">{B.merke_svg()}<span class="prosjekt">{esc(R["prosjekt"]["navn"])}</span>'
            f'<span class="modul">{esc(E("rapport_navn"))} · {esc(E("dashbord_navn"))}</span>'
            f'<span class="omfang">{esc(omfang)}</span>'
            f'<span class="meta">{esc(E("dashbord_runde"))} {esc(B.dato_no(R["dato"]))}</span></header>')
    fliser = [nøkkeltall(R, reg, bd, krav, labels, modeller), modellflis(modeller), egenskaper(obj, modeller, felt),
              versjoner(krav, modeller), klassifisering(typer), kravflis(krav, labels), mmi_flis(modeller, typer),
              forekomster(obj, felt, len(labels) > 1, kort), etasjer(modeller), flest(typer, kort)]
    return f'<section class="side">{topp}<div class="tavle">{"".join(fliser)}</div></section>'


# ================================================================ checks and build
SJEKK_JS = """<script>
window.addEventListener('load', function () {
  var ut = [];
  document.querySelectorAll('.lk .side, .lk .flis, .lk .tavle').forEach(function (e) {
    if (e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1) {
      ut.push((e.className || e.tagName) + ' | ' + (e.textContent || '').trim().slice(0, 60) + ' | ' +
              e.scrollWidth + 'x' + e.scrollHeight + ' > ' + e.clientWidth + 'x' + e.clientHeight);
    }
  });
  document.querySelectorAll('.lk .flis *').forEach(function (e) {
    var cs = getComputedStyle(e);
    if (cs.display === 'inline' || cs.display === 'none' || e.closest('.tm')) return;
    if (e.scrollWidth > e.clientWidth + 1) {
      ut.push((e.className || e.tagName) + ' | ' + (e.textContent || '').trim().slice(0, 60) +
              ' | ' + e.scrollWidth + ' > ' + e.clientWidth);
    }
  });
  document.querySelectorAll('.lk .tm-merke').forEach(function (e) {
    var c = e.parentElement;
    if (e.offsetWidth > c.clientWidth || e.offsetHeight > c.clientHeight) {
      ut.push('tm-merke | ' + e.textContent.trim().slice(0, 40) + ' | ' + e.offsetWidth + 'x' + e.offsetHeight +
              ' > ' + c.clientWidth + 'x' + c.clientHeight);
    }
  });
  var p = document.createElement('pre');
  p.id = 'overlop';
  p.textContent = JSON.stringify(ut);
  document.body.appendChild(p);
});
</script>"""


def overlop(html_sti: Path) -> list[str]:
    """Every sheet, tile and element whose content is larger than its box, and every treemap label
    larger than its cell, measured in the headless page at the sheet's own size."""
    kopi = html_sti.with_name(html_sti.stem + ".overlop.html")
    kopi.write_text(html_sti.read_text(encoding="utf-8").replace("</body>", SJEKK_JS + "</body>"), encoding="utf-8")
    res = subprocess.run([str(B.chrome()), "--headless=new", "--disable-gpu", "--virtual-time-budget=8000",
                          "--window-size=1800,1300", "--dump-dom", kopi.as_uri()],
                         capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace")
    kopi.unlink(missing_ok=True)
    funn = re.search(r'<pre id="overlop">(.*?)</pre>', res.stdout, re.S)
    if not funn:
        return ["overløpssjekken fikk ikke svar fra siden"]
    import html as html_
    return json.loads(html_.unescape(funn.group(1)))


def bygg(R: dict, reg, ut: Path, bd: dict) -> tuple[list[Path], list[str]]:
    """The dashboard PDFs of one round, when the project asks for them. Returns what was written and
    what failed; the caller fails the build on any failure."""
    if innstilling(reg) is None:
        return [], []
    krav = kravrader(R)
    kode = reg.prosjekt["kode"]
    jobber = [(f"{kode}_Mottakskontroll_Dashbord", tavle(R, reg, bd, krav, R["labels"], E("dashbord_alle_modeller")))]
    jobber += [(f"{kode}_Mottakskontroll_Dashbord_{m['kort']}", tavle(R, reg, bd, krav, [m["label"]], m["kort"]))
               for m in R["modeller"]]
    skrevet, feil = [], []
    import fitz
    for navn, side in jobber:
        h = ut / "html" / f"{navn}.html"
        h.write_text(dokument(f'{E("rapport_navn")} {E("dashbord_navn")}', side), encoding="utf-8")
        pdf = ut / f"{navn}.pdf"
        skrevet_pdf = B.skriv_pdf(h, pdf)
        if skrevet_pdf != pdf:
            feil.append(f"{pdf.name} er låst (åpen i en leser); ny versjon ligger i {skrevet_pdf}")
        with fitz.open(str(skrevet_pdf)) as d:
            n, r = d.page_count, d[0].rect
        print(f"{pdf.name}: {n} side, {r.width / 72 * 25.4:.0f} × {r.height / 72 * 25.4:.0f} mm")
        if n != 1:
            feil.append(f"{pdf.name}: {n} sider, tavla er ett ark")
        feil += [f"{h.name}: overløp: {x}" for x in overlop(h)]
        skrevet += [h, pdf]
    return skrevet, feil
