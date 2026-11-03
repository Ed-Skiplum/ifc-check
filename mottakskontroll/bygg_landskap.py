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
import math

import numpy as np
import re
import subprocess
from pathlib import Path

import bygg_mottakskontroll as B
import modellbilde as MB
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
            ut.append({"m": l, "g": o["g"], "type": t[1] if t else "", "typeklasse": t[0] if t else "",
                       "typet": bool(t), "klasse": o.get("k") or "",
                       "etasje": (o.get("s") or [""])[0] or "",
                       "kote": (o.get("s") or [None, None])[1],
                       "systemkode": verdier.get("systemkode", ""), "funksjonskode": verdier.get("funksjonskode", ""),
                       "mmi": verdier.get("mmi", ""), "fase": verdier.get("fase", "")})
    return ut


def deler_av(bd: dict, labels) -> dict[str, str]:
    """The parts of an assembly drawn in the owner's place: part GlobalId -> owner GlobalId (the
    per-object log's `deler`; their 3D is the owner's)."""
    return {d["g"]: d["eier"] for l in labels for d in ((bd[l].get("per_objekt") or {}).get("deler") or [])}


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


def modellflis(modeller, bilde: str | None, legende: list[tuple[str, str]]) -> str:
    hoved = max(modeller, key=lambda m: (m["lastet_opp"], m["label"]))
    andre = []
    kropp = (f'<img class="modellbilde" src="{esc(bilde)}" alt="">' if bilde
             else f'<div class="bilde">{esc(E("dashbord_ingen_bilde"))}</div>')
    nokkel = ('<div class="legende lys">' + "".join(f'<span><i style="background:{f}"></i>{esc(t)}</span>'
                                                    for t, f in legende) + "</div>") if bilde and legende else ""
    return (f'<section class="flis modell"><div class="caps lys">{esc(E("dashbord_modell"))}</div>'
            f'<div class="fil">{esc(E("dashbord_alle_modeller") if len(modeller) > 1 else hoved["fil"] + " · " + hoved["versjon"])}</div>'
            + (f'<div class="andre">{esc(" · ".join(andre))}</div>' if andre else "")
            + kropp + nokkel + "</section>")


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


def etasjer(modeller, grupper: list[dict] | None, kort: dict) -> str:
    """The storey register against each model (the site's per-model rows) where one is configured;
    else the models' own storeys, as the exploded view on the Storeys sheet groups them."""
    konf = [m for m in modeller if (m.get("etasjematrise") or {}).get("konfigurert")]
    if not konf:
        return egne_etasjer(grupper, len(modeller) > 1, kort)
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


def toppfelt(R: dict, omfang: str) -> str:
    return (f'<header class="topp">{B.merke_svg()}<span class="prosjekt">{esc(R["prosjekt"]["navn"])}</span>'
            f'<span class="modul">{esc(E("rapport_navn"))} · {esc(E("dashbord_navn"))}</span>'
            f'<span class="omfang">{esc(omfang)}</span>'
            f'<span class="meta">{esc(E("dashbord_runde"))} {esc(B.dato_no(R["dato"]))}</span></header>')


def tavle(R: dict, reg, bd: dict, krav: list[dict], labels: list[str], omfang: str, tegner) -> str:
    """The board's sheet, then the NS 3451 and the NS 3457-8 sheet."""
    modeller = [m for m in R["modeller"] if m["label"] in labels]
    typer = typerader(bd, labels)
    obj = objekter(bd, labels)
    felt = felter(reg)
    kort = {m["label"]: m["kort"] for m in modeller}
    topp = toppfelt(R, omfang)
    # one camera for every picture of this PDF (BLIKK, the core frame), and the bounding-box inset
    deler = deler_av(bd, labels)
    tegner.kamera(labels, obj, deler)
    if obj is None:
        bilde, legende = None, []
    elif len(labels) == 1:
        bilde, legende = tegner(labels, {o["g"]: NOYTRAL_MODELL for o in obj}, deler, MODELLBILDE_MM, PAPIR_BLEKK,
                                blikk=BLIKK, ramme=tegner.kjerne, innfelt=True), []
    else:
        farge = {l: KATEGORI[i % len(KATEGORI)] for i, l in enumerate(labels)}
        bilde = tegner(labels, {o["g"]: farge[o["m"]] for o in obj}, deler, MODELLBILDE_MM, PAPIR_BLEKK,
                       blikk=BLIKK, ramme=tegner.kjerne, innfelt=True)
        legende = [(kort[l], farge[l]) for l in labels]
    grupper = etasjegrupper(obj, reg) if obj is not None else None
    if grupper:
        merk_geometri(grupper, tegner, labels, deler)
    panelramme = tegner.kjerne
    fliser = [nøkkeltall(R, reg, bd, krav, labels, modeller), modellflis(modeller, bilde, legende),
              egenskaper(obj, modeller, felt),
              versjoner(krav, modeller), klassifisering(typer), kravflis(krav, labels), mmi_flis(modeller, typer),
              forekomster(obj, felt, len(labels) > 1, kort), etasjer(modeller, grupper, kort), flest(typer, kort)]
    ark = [f'<section class="side">{topp}<div class="tavle">{"".join(fliser)}</div></section>']
    # the classification sheets: on a board over several models one set per discipline (edkjo
    # 2026-11-03: «split the classification views into one per discipline»), in the round's order,
    # each code one colour for the whole PDF; a single model's board names the model
    fagene = list(dict.fromkeys(m["fag"] for m in modeller))
    for bid, tittel in (("systemkode", E("dashbord_ns3451")), ("funksjonskode", E("dashbord_ns3457"))):
        kart = fargekart(reg, obj, bid) if obj is not None and bid in {b["id"] for b in reg.blokker} else None
        omfang_ = ([(f, [m["label"] for m in modeller if m["fag"] == f]) for f in fagene] if len(labels) > 1
                   else [(kort[labels[0]], labels)])
        for navn_, lf in omfang_:
            of = [o for o in obj if o["m"] in lf] if obj is not None else None
            gf = fag_grupper(grupper, of, [kort[l] for l in lf]) if grupper else grupper
            t = f"{tittel} · {navn_}"
            topp_f = toppfelt(R, navn_) if len(labels) > 1 else topp
            ark.append(f'<section class="side">{topp_f}{kodeark(reg, of, deler, bid, t, lf, tegner, kart)}</section>')
            ark += [f'<section class="side">{topp_f}{x}</section>'
                    for x in etasjekodeark(reg, of, deler, bid, t, lf, gf, bd, tegner, panelramme, kart)]
    brudd_m = float((getattr(reg, "rapport", None) or {}).get("etasje_brudd_m", ETASJE_BRUDD_M))
    ark.append(f'<section class="side">{topp}{etasjeark(grupper, obj, deler, labels, kort, tegner, brudd_m)}</section>')
    return "".join(ark)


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
    if (cs.display === 'inline' || cs.display === 'none' || e.closest('.tm') || e.closest('.kutt')) return;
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


def bygg(R: dict, reg, ut: Path, bd: dict, cache: Path) -> tuple[list[Path], list[str]]:
    """The dashboard PDFs of one round, when the project asks for them. Returns what was written and
    what failed; the caller fails the build on any failure."""
    if innstilling(reg) is None:
        return [], []
    krav = kravrader(R)
    kode = reg.prosjekt["kode"]
    (ut / "html" / "bilder").mkdir(parents=True, exist_ok=True)
    tegner = Tegner(R, cache, ut / "html" / "bilder")
    jobber = [(f"{kode}_Mottakskontroll_Dashbord",
               tavle(R, reg, bd, krav, R["labels"], E("dashbord_alle_modeller"), tegner))]
    jobber += [(f"{kode}_Mottakskontroll_Dashbord_{m['kort']}", tavle(R, reg, bd, krav, [m["label"]], m["kort"], tegner))
               for m in R["modeller"]]
    if tegner.uten:
        print(f"ADVARSEL: ingen maskefil for {', '.join(sorted(tegner.uten))}: modellbildet står tomt "
              "(kjør uten --kun-rendering én gang)")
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
        print(f"{pdf.name}: {n} sider, {r.width / 72 * 25.4:.0f} × {r.height / 72 * 25.4:.0f} mm")
        if n != side.count('<section class="side">'):
            feil.append(f"{pdf.name}: {n} sider, {side.count('<section class=\"side\">')} lagt ut")
        feil += [f"{h.name}: overløp: {x}" for x in overlop(h)]
        skrevet += [h, pdf]
    return skrevet, feil


# ================================================================ the pictures and the code sheets
NOYTRAL_MODELL = "#d9d8c7"     # the model tile's objects on ink
UKLASSIFISERT = "#a9aea4"      # an object with no code: neutral grey
PAPIR_BLEKK = (19, 58, 49, 255)
PAPIR_LYS = (246, 243, 234, 255)
DPI = 150
INNFELT_ANDEL = 0.22         # the bounding-box window's width, of the main picture's
MODELLBILDE_MM = (2 * KOL + LUFT - 2 * FLIS_INN, 2 * RAD + LUFT - 2 * FLIS_INN - 14)
KODEBILDE_MM = ((ARK_B - 2 * MARG - LUFT) * 0.6 - 2 * FLIS_INN, ARK_H - 2 * MARG - TOPP - LUFT - 2 * FLIS_INN - 8)
# the code sheet's colours: sixteen distinct, then the golden angle at lower saturation
PALETT = KATEGORI + ["#e0a63c", "#5f88b5", "#c26d8f", "#6b8f71", "#8c6d4f", "#2f7f86", "#b8a13a", "#7d5ba6"]


def palett(i: int) -> str:
    if i < len(PALETT):
        return PALETT[i]
    import colorsys
    r, g, b = colorsys.hls_to_rgb((i * 0.618034) % 1.0, 0.6, 0.4)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


def lysere(hex_: str, andel: float = 0.55) -> str:
    r, g, b = MB.hex_rgb(hex_)
    return "#" + "".join(f"{int(c + (255 - c) * andel):02x}" for c in (r, g, b))


class Tegner:
    """Renders a picture of the given models coloured per GlobalId, once: the PNG is cached under
    <cache>/maske by the meshes it reads, the colours and the size, and copied beside the HTML."""

    def __init__(self, R: dict, cache: Path, ut: Path):
        self.sha = {m["label"]: m["sha16"] for m in R["modeller"]}
        self.cache, self.ut, self.uten = cache, ut, set()
        self.kjerne = self.full = None
        self.innfelt_farge: dict[str, str] = {}
        self._mk: dict[str, dict] = {}

    def masker(self, label: str) -> dict | None:
        if label not in self._mk:
            f = MB.maskefil(self.cache, label, self.sha[label])
            if not f.exists():
                self.uten.add(label)
                return None
            self._mk[label] = MB.les(f)
        return self._mk[label]

    def hoyder(self, labels, deler: dict[str, str]) -> dict[str, tuple[float, float]]:
        """Each object's bottom and top (m); an owner whose geometry is its parts gets theirs."""
        ut: dict[str, tuple[float, float]] = {}
        for l in labels:
            mk = self.masker(l)
            if mk is not None:
                ut.update(MB.hoyder(mk))
        eier: dict[str, list] = {}
        for d, e in deler.items():
            if d in ut:
                eier.setdefault(e, []).append(ut[d])
        for e, hs in eier.items():
            ut.setdefault(e, (min(h[0] for h in hs), max(h[1] for h in hs)))
        return ut

    def toppflate(self, labels, deler: dict[str, str], guider: set):
        """The top surface of these objects (MB.toppflate); parts stand in for their owner."""
        guider = guider | {d for d, e in deler.items() if e in guider}
        return MB.toppflate([(mk, guider) for mk in (self.masker(l) for l in labels) if mk is not None])

    def kamera(self, labels, obj, deler: dict[str, str]) -> None:
        """This PDF's camera: the core frame every picture uses (MB.ramme at BLIKK) and the full
        frame the bounding-box inset draws in (MB.ramme_full), over every counted object; the
        inset's colours, light: one per model on a board over several, else neutral."""
        self.kjerne = self.full = None
        self.innfelt_farge = {}
        if obj is None:
            return
        alle = {o["g"]: "#000000" for o in obj}
        self.kjerne = self.ramme(labels, alle, deler, BLIKK)
        sett = [self.masker(l) for l in labels]
        if self.kjerne is None or any(mk is None for mk in sett):
            return
        alle = {**alle, **{d: "#000000" for d, e in deler.items() if e in alle}}
        self.full = MB.ramme_full([(mk, alle) for mk in sett], BLIKK)
        fm = {l: (KATEGORI[i % len(KATEGORI)] if len(labels) > 1 else NOYTRAL_ETASJE) for i, l in enumerate(labels)}
        self.innfelt_farge = {o["g"]: fm[o["m"]] for o in obj}

    def _innfelt(self, labels, sett, deler, bilde, bakgrunn):
        """Paste the bounding-box window into a main picture."""
        mork = bakgrunn[0] < 100
        bg = (36, 78, 67, 255) if mork else (234, 230, 217, 255)
        strek = (239, 236, 225, 255) if mork else (19, 58, 49, 255)
        kant = (88, 122, 110, 255) if mork else (205, 200, 184, 255)
        farge = {**self.innfelt_farge, **{d: self.innfelt_farge[e] for d, e in deler.items() if e in self.innfelt_farge}}
        lys = {g: tuple(int(c + (b - c) * 0.45) for c, b in zip(MB.hex_rgb(f), bg[:3])) for g, f in farge.items()}
        vindu = MB.innfelt([(mk, lys) for mk in sett], int(bilde.size[0] * INNFELT_ANDEL), BLIKK,
                           self.full, self.kjerne, bg, strek, kant)
        if vindu is None:
            return bilde
        if vindu.size[1] > bilde.size[1] * 0.42:
            skala = bilde.size[1] * 0.42 / vindu.size[1]
            vindu = MB.innfelt([(mk, lys) for mk in sett], int(vindu.size[0] * skala), BLIKK,
                               self.full, self.kjerne, bg, strek, kant)
        return MB.legg_inn(bilde, vindu, bakgrunn, max(6, bilde.size[0] // 80))

    def ramme(self, labels, farge: dict[str, str], deler: dict[str, str], blikk: float):
        """One frame for several pictures of these models (MB.ramme)."""
        farge = {**farge, **{d: farge[e] for d, e in deler.items() if e in farge}}
        sett = [self.masker(l) for l in labels]
        if any(mk is None for mk in sett):
            return None
        return MB.ramme([(mk, farge) for mk in sett], blikk)

    def __call__(self, labels, farge: dict[str, str], deler: dict[str, str], mm, bakgrunn,
                 rang: dict[str, int] | None = None, blikk: float | None = None, ramme=None,
                 innfelt: bool = False, nivaa_m: dict[str, float] | None = None, brudd: float = 8.0):
        import hashlib
        import shutil
        farge = {**farge, **{d: farge[e] for d, e in deler.items() if e in farge}}
        sett = []
        for l in labels:
            mk = self.masker(l)
            if mk is None:
                return None
            sett.append(mk)
        b, h = (int(round(x / 25.4 * DPI)) for x in mm)
        if rang is not None:
            rang = {**rang, **{d: rang[e] for d, e in deler.items() if e in rang}}
        if nivaa_m is not None:
            nivaa_m = {**nivaa_m, **{d: nivaa_m[e] for d, e in deler.items() if e in nivaa_m}}
        nokkel = hashlib.sha1(json.dumps([MB.VERSJON, MB.TEGNING, MB.AZIMUT, MB.HOYDE, [(l, self.sha[l]) for l in labels],
                                          sorted(farge.items()), b, h, list(bakgrunn),
                                          sorted((rang or {}).items()), blikk, ramme,
                                          [self.full, self.kjerne, sorted(self.innfelt_farge.items())] if innfelt else None,
                                          sorted((nivaa_m or {}).items()), brudd, MB.STABEL if rang else None,
                                          ]).encode()).hexdigest()[:16]
        png = self.cache / "maske" / f"bilde_{nokkel}.png"
        anker = png.with_suffix(".json")
        if not png.exists() or (rang is not None and not anker.exists()):
            rgb = {g: MB.hex_rgb(f) for g, f in farge.items()}
            bilde = MB.tegn([(mk, rgb) for mk in sett], b, h, bakgrunn, rang, blikk, ramme, nivaa_m, brudd)
            if bilde is None:
                return None
            if rang is not None:
                bilde, ankre = bilde
                if nivaa_m is None:
                    ankre = {"ankre": ankre, "brudd": []}
                anker.write_text(json.dumps({"ankre": {str(k): v for k, v in ankre["ankre"].items()},
                                             "brudd": ankre["brudd"]}), encoding="utf-8")
            if innfelt and self.full is not None:
                bilde = self._innfelt(labels, sett, deler, bilde, bakgrunn)
            bilde.save(png)
        shutil.copyfile(png, self.ut / png.name)
        if rang is None:
            return f"bilder/{png.name}"
        a = json.loads(anker.read_text(encoding="utf-8"))
        return f"bilder/{png.name}", {int(k): v for k, v in a["ankre"].items()}, a["brudd"]


def kodetabell(reg, bid: str) -> dict[str, str] | None:
    """The code table the block names (`kodetabell`): code (upper case) -> name; None without one."""
    b = next((x for x in reg.blokker if x["id"] == bid), None)
    if not b or not b.get("kodetabell"):
        return None
    import yaml
    rader = yaml.safe_load(stier.tabell_sti(b["kodetabell"], reg.rot).read_text(encoding="utf-8")) or []
    return {str(x["kode"]).strip().upper(): str(x.get("navn") or "") for x in rader}


def fra_typenavn(reg, navn: str) -> str | None:
    """The component code a type name carries by the project's naming rule (forventet.typenavn
    `monster`, «[Code]-[nn]»): the rule's first group where it has one, else the leading letters."""
    monster = ((reg.forventet or {}).get("typenavn") or {}).get("monster")
    if not monster or not navn:
        return None
    m = re.search(monster, navn.strip())
    if not m:
        return None
    if m.groups():
        return m.group(1)
    lede = re.match(r"[A-Za-zÆØÅæøå]+", navn.strip())
    return lede.group(0) if lede else None


def fargekart(reg, obj, bid: str) -> dict:
    """The code colours of a PDF: (code, kind) -> colour over every object, so sheets that show part
    of the objects (one discipline) colour each code alike."""
    liste, _, _ = koderader(reg, obj, bid)
    return {(r["kode"], r["art"]): r["farge"] for r in liste}


def farg_om(liste, kart: dict | None) -> dict:
    """Recolour a system's rows by the PDF's code colours; the colour per GlobalId."""
    if kart:
        for r in liste:
            r["farge"] = kart.get((r["kode"], r["art"]), r["farge"])
    return {g: r["farge"] for r in liste for g in r["g"]}


def kodeark(reg, obj, deler, bid: str, tittel: str, labels, tegner, kart: dict | None = None) -> str:
    """One classification system: the objects by the code they carry at the check's own location
    (the block's reading), the code table's name beside it, and the model coloured by the same rows.
    NS 3457-8 (`funksjonskode`) also takes the code from the type name where the object carries none,
    marked as derived."""
    if obj is None or bid not in {b["id"] for b in reg.blokker}:
        return (f'<div class="kodeside"><section class="flis kodebilde"><div class="flis-hode"><h2 class="tittel">'
                f'{esc(tittel)}</h2></div>{tom()}</section><section class="flis kodetabell">{tom()}</section></div>')
    liste, farge, tabell = koderader(reg, obj, bid)
    farge = farg_om(liste, kart)
    bilde = tegner(labels, farge, deler, KODEBILDE_MM, PAPIR_LYS, blikk=BLIKK, ramme=tegner.kjerne, innfelt=True)
    total = sum(r["n"] for r in liste)
    return kodeside(liste, tabell, bilde, total, tittel)


def koderader(reg, obj, bid: str):
    """A system's rows (code, kind, objects, types, GlobalIds, colour), in the sheet's order, the
    colour per GlobalId, and the code table."""
    tabell = kodetabell(reg, bid)
    rader: dict[tuple[str, str], dict] = {}
    for o in obj:
        kode, art = o[bid].strip(), "lest"
        if not kode and bid == "funksjonskode":
            d = fra_typenavn(reg, o["type"])
            if d and (tabell is None or d.strip().upper() in tabell):
                kode, art = d, "utledet"
        if not kode:
            art = "mangler"
        elif art == "lest" and tabell is not None and kode.upper() not in tabell:
            art = "ikke_i_tabell"
        r = rader.setdefault((kode, art), {"kode": kode, "art": art, "n": 0, "typer": set(), "g": []})
        r["n"] += 1
        r["g"].append(o["g"])
        if o["typet"]:
            r["typer"].add((o["m"], o["typeklasse"], o["type"]))
    # codes by their objects, a derived row right under the code it is derived as; then the codes
    # outside the table, then no code
    bak = {"ikke_i_tabell": 1, "mangler": 2}
    per_kode = collections.Counter()
    for r in rader.values():
        if r["art"] in ("lest", "utledet"):
            per_kode[r["kode"]] += r["n"]
    liste = sorted(rader.values(), key=lambda r: (bak.get(r["art"], 0), -per_kode.get(r["kode"], r["n"]), r["kode"],
                                                  r["art"] == "utledet", -r["n"]))
    # colours: a code its own, its derived row a lighter tint of the same; outside the table orange,
    # no code the neutral grey
    kodefarge = {k: palett(i) for i, k in enumerate(dict.fromkeys(
        r["kode"] for r in liste if r["art"] in ("lest", "utledet")))}
    for r in liste:
        r["farge"] = (kodefarge[r["kode"]] if r["art"] == "lest" else lysere(kodefarge[r["kode"]])
                      if r["art"] == "utledet" else ORANSJE if r["art"] == "ikke_i_tabell" else UKLASSIFISERT)
    return liste, {g: r["farge"] for r in liste for g in r["g"]}, tabell


def kodeside(liste, tabell, bilde, total, tittel) -> str:
    def navn(r):
        if r["art"] == "mangler":
            return f'<span class="flagg">{esc(E("dashbord_mangler_kode"))}</span>'
        if r["art"] == "ikke_i_tabell":
            return f'<span class="svak">{esc(E("ikke_i_tabellen"))}</span>'
        tekst = esc((tabell or {}).get(r["kode"].upper(), ""))
        return tekst + (f' <span class="merke-utledet">{esc(E("dashbord_utledet"))}</span>'
                        if r["art"] == "utledet" else "")
    # one column up to about 44 rows (the sheet's height), else the rows shared evenly over columns
    antall = max(1, math.ceil(len(liste) / 44))
    per_kolonne = max(1, math.ceil(len(liste) / antall))
    kolonner = [liste[i:i + per_kolonne] for i in range(0, len(liste), per_kolonne)] or [[]]
    hode = (f'<tr><th></th><th>{esc(E("kode"))}</th><th>{esc(E("navn"))}</th>'
            f'<th class="n">{esc(E("objekter_kolonne"))}</th><th class="n">{esc(E("typer"))}</th></tr>')
    tabeller = "".join(
        f'<table><thead>{hode}</thead><tbody>' + "".join(
            f'<tr><td><i class="sw" style="background:{r["farge"]}"></i></td>'
            f'<td class="tall"><b>{esc(r["kode"]) if r["kode"] else "–"}</b></td><td>{navn(r)}</td>'
            f'<td class="n tall">{n_(r["n"])}</td><td class="n tall">{n_(len(r["typer"]))}</td></tr>' for r in k)
        + "</tbody></table>" for k in kolonner)
    bildedel = (f'<img class="kodebilde-img" src="{esc(bilde)}" alt="">' if bilde
                else f'<div class="tom svak">{esc(E("dashbord_ingen_bilde"))}</div>')
    return (f'<div class="kodeside"><section class="flis kodebilde"><div class="flis-hode"><h2 class="tittel">'
            f'{esc(tittel)}</h2><span class="svak tall">{n_(total)} {esc(E("dashbord_forekomster_smaa"))}</span></div>'
            f'{bildedel}</section><section class="flis kodetabell"><div class="flis-hode"><h2 class="tittel">'
            f'{esc(E("dashbord_koder"))}</h2><span class="svak tall">{n_(len(liste))}</span></div>'
            f'<div class="kodekolonner" style="grid-template-columns:repeat({len(kolonner)},minmax(0,1fr))">'
            f'{tabeller}</div></section></div>')


def forbered(reg, r, labels, cache: Path) -> None:
    """Tessellate each model once into the mesh cache (modellbilde.masker), one file at a time,
    when the project asks for the dashboard. Stops before a file when the machine has under 3 GB
    free: the largest KNM model peaked at 0.8 GB, its picture at 1.4 GB."""
    if innstilling(reg) is None:
        return
    for l in labels:
        sha = r.cfg[l]["sha16"]
        if MB.maskefil(cache, l, sha).exists():
            continue
        try:
            import psutil
            fri = psutil.virtual_memory().available / 1e9
        except ImportError:
            fri = None
        if fri is not None and fri < 3.0:
            raise SystemExit(f"FEIL: {fri:.1f} GB ledig minne, under 3 GB: tesselerer ikke {l}")
        print(f"Maske {l}: {r.ifc_sti(l).name}")
        MB.masker(r.ifc_sti(l), l, sha, cache)


# ================================================================ storeys: the model's own, exploded
ETASJE_PLATE_MM = 0.0          # only storeys at the same stated level (any model) share a plate: the data as
                               # presented (edkjo 2026-11-03); project override `rapport.etasje_plate_mm`
ETASJE_BRUDD_M = 8.0           # above this height over its storey an object's empty height is cut (rapport.etasje_brudd_m)
ETASJE_AVVIK_M = 3.0           # a plate whose geometry sits further than this from its level says so
BLIKK = 42.0                   # degrees down, every picture of a PDF (azimuth MB.AZIMUT): one camera
NOYTRAL_ETASJE = "#b9b39b"     # the per-model stack's objects on paper
ETASJEBILDE_MM = (ARK_B - 2 * MARG - 2 * FLIS_INN - 80, ARK_H - 2 * MARG - TOPP - LUFT - 2 * FLIS_INN - 14)


def etasjegrupper(obj: list[dict], reg) -> list[dict]:
    """The model's own storeys (each object's containing IfcBuildingStorey, from the per-object log),
    lowest first. Storeys of several models at the same level within the tolerance are one group;
    objects in no storey are their own group, below the rest. Each group: rank, names, level (mm),
    objects per model and their GlobalIds."""
    tol = float((getattr(reg, "rapport", None) or {}).get("etasje_plate_mm", ETASJE_PLATE_MM))
    nivaaer = sorted({(float(o["kote"]), o["etasje"]) for o in obj if o["etasje"] and o["kote"] is not None})
    klynger: list[dict] = []
    for kote, navn in nivaaer:
        if klynger and kote - klynger[-1]["kote"] <= tol:
            if navn not in klynger[-1]["navn"]:
                klynger[-1]["navn"].append(navn)
        else:
            klynger.append({"kote": kote, "navn": [navn]})
    hvor = {}
    for i, k in enumerate(klynger):
        for navn in k["navn"]:
            hvor.setdefault(navn, []).append((k["kote"], i))
    uten = [o for o in obj if not o["etasje"] or o["kote"] is None]
    forskyv = 1 if uten else 0
    grupper = [{"rang": i + forskyv, "navn": k["navn"], "kote": k["kote"], "per": collections.Counter(), "g": []}
               for i, k in enumerate(klynger)]
    if uten:
        grupper.insert(0, {"rang": 0, "navn": [E("dashbord_uten_etasje")], "kote": None, "uten": True,
                           "per": collections.Counter(), "g": []})
    flere = len({o["m"] for o in obj}) > 1
    for o in obj:
        if not o["etasje"] or o["kote"] is None:
            g = grupper[0]
        else:
            kote = float(o["kote"])
            i = min(hvor[o["etasje"]], key=lambda x: abs(x[0] - kote))[1]
            g = grupper[i + forskyv]
        g["per"][o["m"]] += 1
        g["g"].append(o["g"])
        if flere and o["etasje"]:
            # which model each storey name comes from (edkjo 2026-11-03: label what belongs to what model)
            ms = g.setdefault("navn_m", {}).setdefault(o["etasje"], [])
            k = B.kort_label(o["m"], reg)
            if k not in ms:
                ms.append(k)
    return grupper


def etasjenavn(g: dict) -> str:
    """The plate's storey names as plain text, each with the models it comes from on a shared board."""
    nm = g.get("navn_m") or {}
    return " / ".join(f'{n} ({", ".join(nm[n])})' if nm.get(n) else n for n in g["navn"])


def etasjenavn_html(g: dict) -> str:
    """The plate's storey names, each followed by its models as a tag on a shared board."""
    nm = g.get("navn_m") or {}
    return " / ".join(esc(n) + (f' <span class="mtag">{esc(" · ".join(nm[n]))}</span>' if nm.get(n) else "")
                      for n in g["navn"])


def kote_tekst(mm) -> str:
    return "–" if mm is None else B.m_(mm)


def egne_etasjer(grupper: list[dict] | None, flere: bool, kort: dict) -> str:
    if not grupper:
        return (f'<section class="flis etasjer"><div class="flis-hode"><h2 class="tittel">'
                f'{esc(E("dashbord_etasjer"))}</h2></div>{tom()}</section>')
    hode = (f'<th>{esc(E("dashbord_etasje"))}</th><th class="n">{esc(E("dashbord_kote"))}</th>'
            + (f'<th>{esc(E("dashbord_modell"))}</th>' if flere else "")
            + f'<th class="n">{esc(E("dashbord_antall"))}</th>')
    # the models as swatches in the board's discipline colours (the model tile's key)
    fm = {l: KATEGORI[i % len(KATEGORI)] for i, l in enumerate(kort)}
    rader = []
    for g in reversed(grupper):     # top storey first, as the stack reads
        navn = etasjenavn(g)
        # one line a storey: merged names are cut here and written out on the Storeys sheet
        rader.append(f'<tr><td class="kutt" title="{esc(navn)}"><b class="{"svak" if g.get("uten") else ""}">{etasjenavn_html(g)}</b></td>'
                     f'<td class="n tall">{kote_tekst(g["kote"])}</td>'
                     + (f'<td class="modeller">{"".join(f'<i class="sw" style="background:{fm[m]}" title="{esc(kort[m])}"></i>' for m in kort if m in g["per"])}</td>' if flere else "")
                     + f'<td class="n tall">{n_(sum(g["per"].values()))}</td></tr>')
    return (f'<section class="flis etasjer"><div class="flis-hode"><h2 class="tittel">{esc(E("dashbord_etasjer"))}'
            f'</h2><span class="svak tall">{n_(sum(1 for g in grupper if not g.get("uten")))}</span></div>'
            f'<table class="etasjeliste"><thead><tr>{hode}</tr></thead><tbody>{"".join(rader)}</tbody></table></section>')


def etasjeark(grupper, obj, deler, labels, kort, tegner, brudd_m: float = 8.0) -> str:
    """The exploded storey view on its own sheet: the stack, each storey labelled in a column on the
    right with its name and level, a hairline from the label to its storey."""
    tittel = f'<div class="flis-hode"><h2 class="tittel">{esc(E("dashbord_etasjer"))}</h2></div>'
    if not grupper:
        return f'<div class="etasjeside"><section class="flis">{tittel}{tom()}</section></div>'
    if len(labels) > 1:
        fm = {l: KATEGORI[i % len(KATEGORI)] for i, l in enumerate(labels)}
        farge = {o["g"]: fm[o["m"]] for o in obj}
        legende = "".join(f'<span><i style="background:{fm[l]}"></i>{esc(kort[l])}</span>' for l in labels)
    else:
        farge, legende = {o["g"]: NOYTRAL_ETASJE for o in obj}, ""
    rang = {g_: g["rang"] for g in grupper for g_ in g["g"]}
    # each object at its height above its own storey's stated level (o["kote"], mm); objects in no
    # storey stand on their plate
    nivaa_m = {o["g"]: float(o["kote"]) / 1000.0 for o in obj if o["etasje"] and o["kote"] is not None}
    svar = tegner(labels, farge, deler, ETASJEBILDE_MM, PAPIR_LYS, rang, blikk=BLIKK, innfelt=True,
                  nivaa_m=nivaa_m, brudd=brudd_m)
    if not svar:
        return (f'<div class="etasjeside"><section class="flis">{tittel}'
                f'<div class="tom svak">{esc(E("dashbord_ingen_bilde"))}</div></section></div>')
    bilde, ankre, brudd = svar
    b_mm, h_mm = ETASJEBILDE_MM
    px_mm = 25.4 / DPI
    # labels in the right column at their storey's height, pushed apart where they would touch
    # top storey first: the labels keep the stack's order, each as near its storey's height as it fits
    merker = [(ankre[g["rang"]][1] * px_mm, ankre[g["rang"]][0] * px_mm, g) for g in reversed(grupper)
              if g["rang"] in ankre]
    plass, steg = [], 7.0
    for y, _, _ in merker:
        plass.append(max(y, plass[-1] + steg) if plass else max(y, 3.0))
    over = (plass[-1] - (h_mm - 4)) if plass else 0
    if over > 0:
        plass = [max(3.0 + i * steg, y - over) for i, y in enumerate(plass)]
    linjer, tekster = [], []
    for (y, x, g), yl in zip(merker, plass):
        linjer.append(f'<line x1="{x:.2f}" y1="{y:.2f}" x2="{b_mm + 2:.2f}" y2="{yl:.2f}"/>')
        tekster.append(f'<div class="etasjemerke" style="top:{yl:.2f}mm"><b class="{"svak" if g.get("uten") else ""}">'
                       f'{etasjenavn_html(g)}</b><span class="tall">{kote_tekst(g["kote"])} · {n_(sum(g["per"].values()))}'
                       f'{geometri_tekst(g)}</span></div>')
    # the cut empty height: a zig-zag between the plate and its band, the real heights beside it
    brudd_svg, brudd_tekst = [], []
    for _, x, y, side, fra, til in brudd:
        x, y = x * px_mm, y * px_mm
        brudd_svg.append(f'<path class="brudd" d="M{x - 4:.2f} {y:.2f} l1.3 -1.2 l1.3 2.4 l1.3 -2.4 l1.3 2.4 '
                         f'l1.3 -2.4 l1.3 2.4 l0.2 -0.6"/>')
        tegn_ = "+" if side == "over" else "−"
        brudd_tekst.append(f'<div class="bruddmerke tall" style="left:{x + 5:.2f}mm;top:{y:.2f}mm">'
                           f'{tegn_}{B.m_(abs(fra if side == "over" else til) * 1000)}–'
                           f'{B.m_(abs(til if side == "over" else fra) * 1000)} m</div>')
    svg = (f'<svg class="ledere" viewBox="0 0 {b_mm + 78:.2f} {h_mm:.2f}" style="width:{b_mm + 78:.2f}mm;'
           f'height:{h_mm:.2f}mm">{"".join(linjer)}{"".join(brudd_svg)}</svg>')
    return (f'<div class="etasjeside"><section class="flis">{tittel}'
            f'<div class="stabel" style="width:{b_mm + 78:.2f}mm;height:{h_mm:.2f}mm">'
            f'<img src="{esc(bilde)}" alt="" style="width:{b_mm:.2f}mm;height:{h_mm:.2f}mm">{svg}'
            f'<div class="merker" style="left:{b_mm + 3:.2f}mm">{"".join(tekster)}</div>{"".join(brudd_tekst)}</div>'
            + (f'<div class="legende">{legende}</div>' if legende else "") + '</section></div>')


# ================================================================ a system per storey: small multiples
BLIKK_ETASJE = BLIKK
PANEL_MAKS = 11          # panels on a sheet; the legend takes the twelfth cell of a 4 × 3 grid
PANEL_KOL = 4


def etasjekodeark(reg, obj, deler, bid, tittel, labels, grupper, bd, tegner, ramme,
                  kart: dict | None = None) -> list[str]:
    """One picture per storey (the exploded stack's storeys), only that storey's objects, coloured by
    the system's rows as on its sheet. One view and one plan scale for every panel of the system,
    the storeys in their order bottom to top; past eleven panels the rest go on the next sheet, the
    panels shared evenly. Storeys of the models with no counted object are left out and counted."""
    if obj is None or not grupper or bid not in {b["id"] for b in reg.blokker}:
        return []
    liste, farge, _ = koderader(reg, obj, bid)
    farge = farg_om(liste, kart)
    paneler = [g for g in grupper if g["g"]]
    egne = {navn for l in labels for e in (bd[l].get("etasjer") or []) for navn in [e.get("navn")] if navn}
    brukt = {n for g in paneler for n in g["navn"]}
    tomme = len(egne - brukt)
    ark_n = math.ceil(len(paneler) / PANEL_MAKS)
    per_ark = math.ceil(len(paneler) / ark_n)
    rader = math.ceil((per_ark + 1) / PANEL_KOL)
    b_mm = (ARK_B - 2 * MARG - (PANEL_KOL - 1) * LUFT) / PANEL_KOL
    h_mm = (ARK_H - 2 * MARG - TOPP - LUFT - (rader - 1) * LUFT) / rader
    bilde_mm = (b_mm - 2 * FLIS_INN, h_mm - 2 * FLIS_INN - 9)
    tellelinje = (f'{n_(len(paneler))} {E("dashbord_etasjer").lower()}'
                  + (f' · {n_(tomme)} {E("dashbord_uten_objekter")}' if tomme else ""))
    ut = []
    for a in range(ark_n):
        utvalg = paneler[a * per_ark:(a + 1) * per_ark]
        celler = []
        for g in utvalg:
            mine = set(g["g"])
            bilde = tegner(labels, {k: v for k, v in farge.items() if k in mine}, deler, bilde_mm, PAPIR_LYS,
                           blikk=BLIKK_ETASJE, ramme=ramme)
            kropp = (f'<img class="panelbilde" src="{esc(bilde)}" alt="" style="width:{bilde_mm[0]:.2f}mm;'
                     f'height:{bilde_mm[1]:.2f}mm">' if bilde else tom(E("dashbord_ingen_bilde")))
            celler.append(f'<section class="flis panel"><div class="panelhode"><b class="kutt" title="{esc(etasjenavn(g))}">{etasjenavn_html(g)}</b>'
                          f'<span class="tall svak">{kote_tekst(g["kote"])} · {n_(len(g["g"]))}{geometri_tekst(g)}</span>'
                          f'</div>{kropp}</section>')
        # the legend: the sheet's codes in the system sheet's order and colours, in the cells left over
        mine = {k for g in utvalg for k in g["g"]}
        rest = PANEL_KOL * rader - len(utvalg)
        celler.append(f'<section class="flis panel-legende" style="grid-column:span {rest}">'
                      f'<div class="flis-hode"><h2 class="tittel">{esc(tittel)}</h2>'
                      f'<span class="svak tall">{esc(tellelinje)}{f" · {a + 1}/{ark_n}" if ark_n > 1 else ""}</span></div>'
                      f'{legende_koder(liste, mine)}</section>')
        ut.append(f'<div class="panelark" style="grid-template-columns:repeat({PANEL_KOL},minmax(0,1fr));'
                  f'grid-template-rows:repeat({rader},minmax(0,1fr))">{"".join(celler)}</div>')
    return ut


def legende_koder(liste, mine: set) -> str:
    """The rows of the system's sheet that have objects among `mine`: swatch and code; a derived row
    marked «*»; outside the table and no code once each."""
    deler_, utenfor, mangler, utledet = [], False, False, False
    for r in liste:
        if not mine.intersection(r["g"]):
            continue
        if r["art"] == "ikke_i_tabell":
            utenfor = True
        elif r["art"] == "mangler":
            mangler = True
        else:
            utledet |= r["art"] == "utledet"
            deler_.append(f'<span><i class="sw" style="background:{r["farge"]}"></i>{esc(r["kode"])}'
                          f'{"*" if r["art"] == "utledet" else ""}</span>')
    if utenfor:
        deler_.append(f'<span><i class="sw" style="background:{ORANSJE}"></i>{esc(E("ikke_i_tabellen"))}</span>')
    if mangler:
        deler_.append(f'<span><i class="sw" style="background:{UKLASSIFISERT}"></i>{esc(E("dashbord_mangler_kode"))}</span>')
    fot = f'<div class="fot svak">* {esc(E("dashbord_utledet"))}</div>' if utledet else ""
    return f'<div class="kodenokkel">{"".join(deler_)}</div>{fot}'


def merk_geometri(grupper: list[dict], tegner, labels, deler) -> None:
    """Mark where each plate's geometry is, without moving it. The plates stay in the order of their
    stated levels, objects on the storey they are hosted in: the data as presented, a storey fault
    included (edkjo 2026-11-03: «not a showoff of beautiful renderings, but a revealing of messy data
    and poor spatial hierarchies»). A plate whose geometry (its objects' 5th percentile bottom to
    95th percentile top) does not reach within ETASJE_AVVIK_M of its stated level says where its top
    is. In place."""
    hoyde = tegner.hoyder(labels, deler)
    for g in grupper:
        bunn = sorted(hoyde[x][0] for x in g["g"] if x in hoyde)
        topp = sorted(hoyde[x][1] for x in g["g"] if x in hoyde)
        g["z"] = topp[min(len(topp) - 1, int(0.95 * len(topp)))] if topp else None
        b = bunn[int(0.05 * len(bunn))] if bunn else None
        g["avvik_z"] = (g["z"] is not None and g["kote"] is not None
                        and not (b - ETASJE_AVVIK_M <= g["kote"] / 1000.0 <= g["z"] + ETASJE_AVVIK_M))
    for i, g in enumerate(grupper):
        g["rang"] = i


def geometri_tekst(g: dict) -> str:
    return f' · {esc(E("dashbord_geometri_ved"))} {B.m_(g["z"] * 1000)}' if g.get("avvik_z") else ""


def fag_grupper(grupper: list[dict], obj: list[dict], kort_f: list[str]) -> list[dict]:
    """The plates as one discipline sees them: its objects only, its storey names; plates it has no
    object on are left out."""
    mine = {o["g"] for o in obj}
    ut = []
    for g in grupper:
        gg = [x for x in g["g"] if x in mine]
        if not gg:
            continue
        nm = g.get("navn_m") or {}
        navn = [n for n in g["navn"] if not nm.get(n) or any(k in kort_f for k in nm[n])] or g["navn"]
        ut.append({**g, "g": gg, "navn": navn,
                   "navn_m": {n: [k for k in nm.get(n, []) if k in kort_f] for n in navn} if nm else nm})
    return ut
