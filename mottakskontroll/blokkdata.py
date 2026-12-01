"""Per-object measurement of the ten blocks (docs/begreper.md) for one mottakskontroll round.

    python blokkdata.py --prosjekt krav.yaml --runde runde.json --cache CACHE [--ifc DIR]  # cached per file sha
    python blokkdata.py ... --ny                                                            # ignore the cache

Every rule, location and table this reads is declared in the merged configuration (konfig.py:
standard/standard.yaml with the project config on top) or in the two mengdetype tables; this module holds the procedures only, and no discipline name.
The counted set is bep_egenskapskontroll's `telte()`: ifcfast's `has_body`, minus
standard.yaml `standard.ikke_telt` (IfcElement only, plus 3D 'Surface' without Body), minus the
project's copy/reference objects (konfig.KOPI, 2026-11-27: counted in `kopier` only), so `n` here and `n` in <cache>/bep/<dato>/data.json are one number, and
the builder refuses to run when they differ. ifcopenshell reads properties, materials,
classifications and containment only; no geometry is processed here.

Output: <cache>/blokker/<dato>/<prosjekt|standard>/<label>.json, one per model. Per block: the objects in each bucket
(oppfylt / avvik / mangler / gjelder_ikke), the source that supplied the value (the cascade split),
and the value distribution. Plus the type register (types by name + IFC class, begreper §1), the
per-class counts, the storeys, and the full Type 1:1 breach lists.

Nothing is filled in to make a number look complete: an object whose value is not found in any
source of its cascade is «mangler», and a value that is there but not usable is «avvik».
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.element as ue
import ifcopenshell.util.unit as uu
import yaml

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HER = Path(__file__).resolve().parent
sys.path.insert(0, str(HER))
import bep_egenskapskontroll as B  # noqa: E402
import konfig  # noqa: E402
import stier  # noqa: E402

# Bumped when a procedure here changes, so an older cache is not a hit.
# 6 (2026-09-28): one location per requirement (`sted`), ifcfast counted set, material gallery,
# code tallies and per-element findings.
# 7 (2026-10-05): the opt-in requirements (standard.yaml `valgfri`), measured by location kind.
# 8 (2026-10-15): counted set includes products with only a 3D 'Surface' (bep_egenskapskontroll).
# 9 (2026-10-21): standard.yaml `standard.ikke_telt` kept out of every count here, the all-product
# type tally included (IfcGeographicElement and its type are not types in the register).
# (ifc-check carried 7 for the ikke_telt change; 7 to 9 above are the HI90 engine's numbers.)
# 10 (2026-10-27): the HI90 engine port into ifc-check: 7 to 9 on top of ifc-check's 7.
# 11 (2026-10-27): location kind {ifc: representasjon} (opt-in block body_geometri).
# 12 (2026-10-27): with Typeobjekt and the pset gallery over the objects in scope only
# (konfig.i_omfang: IfcElement minus `standard.ikke_telt`), from the live branch's 11.
# 13 (2026-10-30): parts of an assembly (`standard.ikke_telt_del_av`) out of the counted set and of
# the Typeobjekt scope; the owner counted instead (bep_egenskapskontroll.telte).
# 14 (2026-11-02): pset gallery keys IfcPreDefinedPropertySet by class, marked `fordefinert` (IFC).
# 15 (2026-11-04): an empty MMI / Kopiobjekt field is missing, not present with the value «(tom)».
BLOKK_VERSJON = 15

# The per-object log the type report reads (project `typerapport`, bygg_typer.py): written by mål
# only when the project asks for the report, so no other cache grows. Bumped when its shape changes.
PER_OBJEKT_VERSJON = 1

# Distinct values kept per property for the pset gallery's examples; beyond it only counts grow.
PSET_MAKS_VERDIER = 200

QTY_FOR_ENHET = {"m": ("IfcQuantityLength",), "m2": ("IfcQuantityArea",),
                 "m3": ("IfcQuantityVolume",), "kg": ("IfcQuantityWeight",)}
QTY_ALLE = ("IfcQuantityLength", "IfcQuantityArea", "IfcQuantityVolume", "IfcQuantityWeight")


def norm(s: str) -> str:
    return str(s).replace(" ", "").lower()


def tekst(v) -> str:
    return "" if v is None else str(v).strip()


def mmi_tall(v: str) -> int | None:
    """An MMI value as a whole number («300», «300.0»), or None when it is not one. An object
    whose MMI is None counts as due under `gjelder_fra_mmi`: it cannot be shown to be below."""
    m = re.fullmatch(r"\s*(\d+)(?:[.,]0*)?\s*", v or "")
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- register
def kildeetikett(spec: dict) -> str:
    """How a cascade source is named in data and print: pset.egenskap as declared in krav.yaml.
    A regex source is printed as its pattern without anchors, a wildcard or an open end as *."""
    def monster(m: str) -> str:
        s = m.replace(" ?", " ").replace("\\w*", "*").replace(".*", "*")
        s = s[1:] if s.startswith("^") else s
        return s[:-1] if s.endswith("$") else s + "*"
    if "pset" in spec or "pset_monster" in spec:
        ps = spec["pset"] if "pset" in spec else monster(spec["pset_monster"])
        eg = spec["egenskap"] if "egenskap" in spec else monster(spec["egenskap_monster"])
        return f"{ps}.{eg}"
    return spec["navn"]


class Oppslag:
    """One source in a block's lookup cascade, compiled from krav.yaml."""

    def __init__(self, spec: dict, gren: str = ""):
        self.spec = spec
        self.navn: str = (f"{gren}|" if gren else "") + kildeetikett(spec)
        self.nivaa: str = spec.get("nivaa", "")
        self.system_re = re.compile(spec["system_monster"], re.I) if "system_monster" in spec else None
        self.ifc: str | None = spec.get("ifc")
        self.pset = norm(spec["pset"]) if "pset" in spec else None
        self.egenskap = norm(spec["egenskap"]) if "egenskap" in spec else None
        self.pset_re = re.compile(spec["pset_monster"], re.I) if "pset_monster" in spec else None
        self.egenskap_re = re.compile(spec["egenskap_monster"], re.I) if "egenskap_monster" in spec else None
        self.lag_re = re.compile(spec["lag"]) if "lag" in spec else None

    def er_egenskap(self) -> bool:
        return bool(self.pset or self.pset_re)

    def verdi(self, e, psets: dict, f=None) -> str:
        """The value this source gives for the object: a property, a classification reference
        or a presentation layer."""
        if self.system_re is not None:
            for system, v in klassifikasjoner(e):
                if v and self.system_re.search(system):
                    return v
            return ""
        if self.lag_re is not None:
            for la in ue.get_layers(f, e) or []:
                mm = self.lag_re.search(la.Name or "")
                if mm:
                    return mm.group(1)
            return ""
        return self.les(psets)[1]

    def les(self, psets: dict) -> tuple[bool, str]:
        """(key present, value). Present-but-empty is (True, '')."""
        for pnavn, props in psets.items():
            if self.pset is not None and norm(pnavn) != self.pset:
                continue
            if self.pset_re is not None and not self.pset_re.search(pnavn):
                continue
            for k, v in props.items():
                if k == "id":
                    continue
                if self.egenskap is not None and norm(k) != self.egenskap:
                    continue
                if self.egenskap_re is not None and not self.egenskap_re.search(k.strip()):
                    continue
                return True, tekst(v)
        return False, ""


def klassifikasjoner(e) -> list[tuple[str, str]]:
    """(classification system, value) of every IfcClassificationReference on the object or its
    type, through IfcRelAssociatesClassification. The value is Identification (IFC4) or
    ItemReference (IFC2X3); the system is the Name of each ReferencedSource up to the
    IfcClassification."""
    ut = []
    kilder = [e]
    t = ue.get_type(e)
    if t is not None:
        kilder.append(t)
    for o in kilder:
        for rel in getattr(o, "HasAssociations", None) or []:
            if not rel.is_a("IfcRelAssociatesClassification"):
                continue
            c = rel.RelatingClassification
            if c is None or not c.is_a("IfcClassificationReference"):
                continue
            verdi = getattr(c, "Identification", None) if hasattr(c, "Identification") else None
            verdi = verdi or getattr(c, "ItemReference", None) or ""
            navn, src, dybde = [], getattr(c, "ReferencedSource", None), 0
            while src is not None and dybde < 8:
                if getattr(src, "Name", None):
                    navn.append(src.Name)
                if src.is_a("IfcClassification"):
                    break
                src, dybde = getattr(src, "ReferencedSource", None), dybde + 1
            ut.append((" ".join(navn), str(verdi).strip()))
    return ut


def les_register(prosjekt: Path, kun_standard: bool = False) -> dict:
    """The merged configuration (konfig.py), one location per requirement: each block's `sted`
    compiled to one Oppslag. Produkt and Materiale are measured together as `materialprodukt`,
    switched by mengdetype, each branch at its own requirement's one location."""
    y = konfig.last(prosjekt, kun_standard)
    per_id = {b["id"]: b for b in y["blokker"]}
    blokker = {}
    for b in y["blokker"]:
        if b["id"] in ("produkt", "materiale"):
            continue
        # `utelatt` (project layer): the requirement is out of the report, so it is not measured.
        blokker[b["id"]] = {**b, "_sted": Oppslag(b["sted"]) if b.get("sted") and not b.get("utelatt") else None}
    p, m = per_id["produkt"], per_id["materiale"]
    if (p.get("mengdetype") or []) != (m.get("mengdetype") or []):
        raise SystemExit("FEIL: Produkt og Materiale har ulik mengdetype-analyse i konfigurasjonen")
    blokker["materialprodukt"] = {
        "id": "materialprodukt", "ikke_konfigurert": p["ikke_konfigurert"] and m["ikke_konfigurert"],
        "_telle": Oppslag(p["sted"], "telleobjekt") if p.get("sted") and not p.get("utelatt") else None,
        "_mengde": Oppslag(m["sted"], "mengdeobjekt") if m.get("sted") and not m.get("utelatt") else None,
        "_mengdetype": [Oppslag(s, "mengdetype") for s in p.get("mengdetype") or []],
        "ikke_materiale": m.get("ikke_materiale") or [],
        "aapne": (p.get("aapne") or []) + (m.get("aapne") or []),
        # Each branch is gated by its own requirement's MMI threshold (konfig.mmi_terskler).
        "fra_mmi": {g: x["gjelder_fra_mmi"] for g, x in (("telleobjekt", p), ("mengdeobjekt", m))
                    if x.get("gjelder_fra_mmi") is not None and not x.get("utelatt")}}
    return {"y": y, "blokker": blokker, "kun_standard": kun_standard}


def tabell(navn: str, nokkel: str, rot: Path | None) -> dict:
    """A code table as named in the config (stier.tabell_sti), keyed by `nokkel`."""
    rader = yaml.safe_load(stier.tabell_sti(navn, rot).read_text(encoding="utf-8"))
    return {str(r[nokkel]): r for r in rader}


def kodetabell_koder(navn: str, rot: Path | None) -> set[str]:
    """The codes of a block's code table (`kodetabell`: a YAML list, key `kode`, found by
    stier.tabell_sti), upper case. A block's accepted values when it names one."""
    return {str(k).strip().upper() for k in tabell(navn, "kode", rot)}


def registerhash(reg: dict) -> str:
    """The cache key covers everything the procedures read besides the IFC file."""
    h = hashlib.sha256()
    h.update(json.dumps(reg["y"]["blokker"], ensure_ascii=False, sort_keys=True).encode())
    for k in ("mmi", "fase", "typenavn"):
        h.update(json.dumps(reg["y"]["forventet"].get(k), ensure_ascii=False, sort_keys=True).encode())
    h.update(json.dumps(konfig.egenskapskontroll(reg["y"]), ensure_ascii=False, sort_keys=True).encode())
    h.update(json.dumps(reg["y"].get("ikke_telt_typer") or {}, ensure_ascii=False, sort_keys=True).encode())
    if reg["y"].get("ikke_telt_verdi"):
        h.update(json.dumps(reg["y"]["ikke_telt_verdi"], ensure_ascii=False, sort_keys=True).encode())
    if konfig.KOPI:
        # copies out of the counted set, their tally in `kopier` (2026-11-27)
        h.update(json.dumps(konfig.KOPI, ensure_ascii=False, sort_keys=True).encode())
    # Assembly levels (2026-12-01, #21): doors and windows counted also as parts, physical
    # requirements read on an owner's parts, the exporter reason on an untyped Revit assembly.
    h.update(json.dumps(sorted(konfig.SOM_DEL)).encode() + b" sammensatt 1")
    if reg["y"].get("ikke_telt_typer") or reg["y"].get("ikke_telt_verdi"):
        # the list of the objects the project leaves out (`utelatt_objekter`, 2026-11-18)
        h.update(b"utelatt_objekter 1")
    tr = reg["y"].get("typerapport")
    if tr:
        # Only a project with the type report: its per-object log and the quantities it reads.
        h.update(json.dumps({"per_objekt": PER_OBJEKT_VERSJON, "mengder": tr.get("mengder") or []},
                            ensure_ascii=False, sort_keys=True).encode())
    rot = reg["y"]["_rot"]
    for b in reg["y"]["blokker"]:
        for s in b.get("mengdetype") or []:
            if s.get("tabell"):
                h.update(stier.tabell_sti(s["tabell"], rot).read_bytes())
        if b.get("kodetabell"):
            h.update(stier.tabell_sti(b["kodetabell"], rot).read_bytes())
            if "3451" in b["kodetabell"]:
                h.update(b"ns3451 trailing zeros 1")  # konfig.i_kodetabell, 2026-11-24
    return h.hexdigest()[:16]


# ---------------------------------------------------------------- per-object readers
def materialer(e, skala_mm: float = 1.0) -> tuple[str, str, list[str], dict[str, list[float]]]:
    """(kind, entity, names, layer thicknesses per name in mm) of the associated material.

    kind: «materiallag» when the association is a layer set with at least one layer thicker than
    zero, «material» for any other material entity, «» when nothing is associated. entity: the
    material definition as associated, a usage resolved to its set (IfcMaterialLayerSet,
    IfcMaterialProfileSet, IfcMaterialConstituentSet, IfcMaterialList, IfcMaterial)."""
    m = ue.get_material(e)
    if m is None:
        return "", "", [], {}
    navn: list[str] = []
    lag: dict[str, list[float]] = {}

    def legg(mat) -> None:
        if mat is not None and getattr(mat, "Name", None):
            n = mat.Name.strip()
            if n and n not in navn:
                navn.append(n)

    if m.is_a("IfcMaterialLayerSetUsage"):
        m = m.ForLayerSet
    if m.is_a("IfcMaterialProfileSetUsage"):
        m = m.ForProfileSet
    entitet = m.is_a()
    if m.is_a("IfcMaterialLayerSet"):
        lagliste = [l for l in (m.MaterialLayers or [])]
        for l in lagliste:
            legg(l.Material)
            if l.Material is not None and getattr(l.Material, "Name", None) and l.LayerThickness:
                lag.setdefault(l.Material.Name.strip(), []).append(round(float(l.LayerThickness) * skala_mm, 1))
        tykk = any((l.LayerThickness or 0) > 0 for l in lagliste)
        return ("materiallag" if tykk else "material"), entitet, navn, lag
    if m.is_a("IfcMaterialProfileSet"):
        for pr in m.MaterialProfiles or []:
            legg(pr.Material)
    elif m.is_a("IfcMaterialConstituentSet"):
        for c in m.MaterialConstituents or []:
            legg(c.Material)
    elif m.is_a("IfcMaterialList"):
        for x in m.Materials or []:
            legg(x)
    elif m.is_a("IfcMaterial"):
        legg(m)
    return "material", entitet, navn, lag


def utelatte_objekter(f, ute: dict[int, str]) -> list[dict]:
    """The objects the project leaves out (bep_egenskapskontroll.telte `prosjekt_ute`), one record
    each: «grunn», GlobalId «g», class «k», name «n», type name «t», type GlobalId «tg», storey «s»."""
    ut = []
    for i, grunn in sorted(ute.items()):
        e = f.by_id(i)
        t = ue.get_type(e)
        st = etasje(e)
        ut.append({"grunn": grunn, "g": e.GlobalId, "k": e.is_a(), "n": (getattr(e, "Name", None) or "").strip(),
                   "t": (t.Name or "").strip() if t is not None else "", "tg": t.GlobalId if t is not None else "",
                   "s": (st.Name or "").strip() if st is not None else ""})
    return ut


def etasje(e):
    """The storey an object is placed on, by the same climb as B.i_hierarkiet."""
    c = ue.get_container(e)
    if c is None:
        return None
    if c.is_a("IfcSpace"):
        opp = ue.get_aggregate(c)
        return opp if opp is not None and opp.is_a("IfcBuildingStorey") else None
    return c if c.is_a("IfcBuildingStorey") else None


# ---------------------------------------------------------------- opt-in requirements
# The generic procedures behind standard.yaml's opt-in blocks (`valgfri: true`), one per location
# kind. No requirement, property or project is named here: what is read, where and for which
# classes is the block's config.
_PSETTMAL: dict[tuple[str, str], set[str]] = {}


def _undertyper(røtter: set[str]) -> set[str]:
    """Every class of IFC4 or IFC2X3 that is one of `røtter` or a subtype of one, upper case."""
    ut: set[str] = set()
    for sch in ("IFC4", "IFC2X3"):
        for decl in ifcopenshell.ifcopenshell_wrapper.schema_by_name(sch).declarations():
            if not hasattr(decl, "supertype"):
                continue
            cur = decl
            while cur is not None:
                if cur.name() in røtter:
                    ut.add(decl.name().upper())
                    break
                cur = cur.supertype()
    return ut


def psettmal_klasser(pset_re: re.Pattern, egenskap: str) -> set[str]:
    """The classes whose IFC4 or IFC2X3 property set template (name matching `pset_re`) defines
    `egenskap`, subtypes included. The derivation KNM.ids uses (build_ids.common_pset_classes),
    without its IfcElement filter; an ApplicableEntity carrying a predefined type matches no class
    there and none here."""
    nokkel = (pset_re.pattern, egenskap)
    if nokkel not in _PSETTMAL:
        import ifcopenshell.util.pset as up
        røtter: set[str] = set()
        for sch in ("IFC4", "IFC2X3"):
            for ps in up.get_template(sch).templates[0].by_type("IfcPropertySetTemplate"):
                if pset_re.search(ps.Name or "") and any(x.Name == egenskap for x in ps.HasPropertyTemplates or []):
                    røtter |= {r.strip() for r in (ps.ApplicableEntity or "").split(",") if r.strip()}
        _PSETTMAL[nokkel] = _undertyper(røtter)
    return _PSETTMAL[nokkel]


def egenskaper_typet(e) -> dict[str, dict[str, tuple]]:
    """pset name -> property name -> (value, IFC value type), the type's sets first and the object's
    own on top, property by property (as ifcopenshell.util.element.get_psets merges them)."""
    ut: dict[str, dict[str, tuple]] = {}

    def les(defn) -> None:
        if isinstance(defn, (list, tuple)):
            for d in defn:
                les(d)
            return
        if defn is None or not defn.is_a("IfcPropertySet"):
            return
        d = ut.setdefault(defn.Name or "", {})
        for x in defn.HasProperties or []:
            if x.is_a("IfcPropertySingleValue"):
                nv = x.NominalValue
                d[x.Name] = (None, "") if nv is None else (nv.wrappedValue, nv.is_a())
            elif x.is_a("IfcPropertyEnumeratedValue"):
                vs = list(x.EnumerationValues or [])
                d[x.Name] = (", ".join(str(v.wrappedValue) for v in vs) if vs else None,
                             vs[0].is_a() if vs else "")
            elif x.is_a("IfcPropertyListValue"):
                vs = list(x.ListValues or [])
                d[x.Name] = (", ".join(str(v.wrappedValue) for v in vs) if vs else None,
                             vs[0].is_a() if vs else "")
            else:
                d[x.Name] = (f"({x.is_a()})", x.is_a())

    t = ue.get_type(e)
    if t is not None:
        for defn in getattr(t, "HasPropertySets", None) or []:
            les(defn)
    for rel in getattr(e, "IsDefinedBy", None) or []:
        if rel.is_a("IfcRelDefinesByProperties"):
            les(rel.RelatingPropertyDefinition)
    return ut


def generisk_oppsett(bdef: dict, rot: Path | None) -> dict | None:
    """An opt-in block compiled for the per-object loop; None when it has no location."""
    s = bdef.get("sted")
    if not s or bdef.get("ikke_konfigurert"):
        return None
    g = {"id": bdef["id"], "navn": kildeetikett(s), "art": s.get("ifc") or "egenskap",
         "datatype": str(bdef.get("datatype") or "").upper(),
         "gyldig": re.compile(bdef["gyldig"]) if bdef.get("gyldig") else None,
         "gyldige": {str(x).casefold() for x in bdef["gyldige"]} if bdef.get("gyldige") else None,
         "klasser": [str(k) for k in bdef.get("gjelder_klasser") or []], "psettmal": None,
         "utypet": bdef.get("utypet", "mangler"),
         "kodetabell": kodetabell_koder(bdef["kodetabell"], rot) if bdef.get("kodetabell") else None}
    if g["art"] == "egenskap":
        g["pset"] = norm(s["pset"]) if "pset" in s else None
        g["pset_re"] = re.compile(s["pset_monster"], re.I) if "pset_monster" in s else None
        g["egenskap"] = norm(s["egenskap"])
        if bdef.get("gjelder_psettmal"):
            g["psettmal"] = psettmal_klasser(g["pset_re"] or re.compile("^" + re.escape(s["pset"]) + "$", re.I),
                                             s["egenskap"])
    elif g["art"] == "gruppe":
        g["gruppe"] = s["klasse"]
        g["uten"] = list(s.get("unntatt_klasser") or [])
    elif g["art"] == "mengdesett":
        g["qto_re"] = re.compile(s["qto_monster"], re.I)
        g["mengder"] = {str(k): [str(q) for q in v] for k, v in (bdef.get("mengder") or {}).items()}
    elif g["art"] not in ("materiallag", "typenavn", "representasjon"):
        raise SystemExit(f"FEIL: {bdef['id']}: ukjent stedstype {s.get('ifc')!r}")
    return g


def generisk_les(g: dict, e, psets: dict, typet, ctx: dict | None = None) -> tuple[str, str, str]:
    """(bucket, value, reason) of one counted object for an opt-in block. Bucket oppfylt | avvik |
    mangler | gjelder_ikke; reason, for the avviksliste: mangler | tom | ugyldig, or ''.
    `typet` returns the object's typed properties (egenskaper_typet), computed once per object;
    `ctx["regel"]` is the project's type-naming rule for the object (forventet.typenavn, by its MMI);
    `ctx["kun_flate"]` says the object's only 3D geometry is a 'Surface' (bep_egenskapskontroll.telte)."""
    if g["klasser"] and not any(e.is_a(k) for k in g["klasser"]):
        return "gjelder_ikke", "", ""
    if g["psettmal"] is not None and e.is_a().upper() not in g["psettmal"]:
        return "gjelder_ikke", "", ""
    art = g["art"]
    if art == "egenskap":
        funnet = None
        for pnavn, props in typet().items():
            if g["pset"] is not None and norm(pnavn) != g["pset"]:
                continue
            if g["pset_re"] is not None and not g["pset_re"].search(pnavn):
                continue
            funnet = next((vt for k, vt in props.items() if norm(k) == g["egenskap"]), None)
            if funnet is not None:
                break
        if funnet is None:
            return "mangler", "", "mangler"
        v, typ = funnet
        t_ = tekst(v)
        if not t_:
            return "mangler", "", "tom"
        rett_type = not g["datatype"] or typ.upper() == g["datatype"]
        ok = rett_type and (g["gyldig"] is None or g["gyldig"].match(t_) is not None) \
            and (g["gyldige"] is None or t_.casefold() in g["gyldige"]) \
            and (g["kodetabell"] is None or t_.strip().upper() in g["kodetabell"])
        vis = t_ if rett_type else f"{t_} [{typ}]"
        return ("oppfylt", vis, "") if ok else ("avvik", vis, "ugyldig")
    if art == "typenavn":
        # The object's type name: the project's naming rule, and the code before the first «-» in
        # the block's code table. An untyped object is in scope (edkjo 2026-10-05: «gjelder ikke» only
        # when nothing is in scope): its type name is missing, unless the block says `utypet:
        # gjelder_ikke`.
        t = ue.get_type(e)
        if t is None:
            return ("gjelder_ikke", "", "") if g.get("utypet") == "gjelder_ikke" else ("mangler", "", "mangler")
        navn = (t.Name or "").strip()
        if not navn:
            return "mangler", "", "tom"
        rx = (ctx or {}).get("regel")
        ok = (rx is None or rx.match(navn) is not None) and \
            (g["kodetabell"] is None or navn.split("-")[0].strip().upper() in g["kodetabell"])
        return ("oppfylt", navn, "") if ok else ("avvik", navn, "ugyldig")
    if art == "representasjon":
        # Every counted object has 3D geometry: a body (ifcfast has_body) or, without one, a 3D
        # 'Surface' (telte). The second is missing its Body (Revit does not display it).
        return ("mangler", "Surface", "mangler") if (ctx or {}).get("kun_flate") else ("oppfylt", "Body", "")
    if art == "gruppe":
        navn = set()
        for rel in getattr(e, "HasAssignments", None) or []:
            if rel.is_a("IfcRelAssignsToGroup"):
                gr = rel.RelatingGroup
                if gr is not None and gr.is_a(g["gruppe"]) and not any(gr.is_a(u) for u in g["uten"]):
                    navn.add((gr.Name or "").strip() or gr.is_a())
        return ("oppfylt", " + ".join(sorted(navn)), "") if navn else ("mangler", "", "mangler")
    if art == "mengdesett":
        kreves = next((v for k, v in g["mengder"].items() if e.is_a(k)), None)
        if kreves is None:
            return "gjelder_ikke", "", ""
        sett = [(pn, props) for pn, props in psets.items() if g["qto_re"].search(pn)]
        if not sett:
            return "mangler", "", "mangler"
        har = {k for _, props in sett for k, v in props.items() if k != "id" and v is not None}
        mangler = [q for q in kreves if q not in har]
        navn = " + ".join(sorted({pn for pn, _ in sett}))
        return ("avvik", f"{navn} − {', '.join(mangler)}", "ugyldig") if mangler else ("oppfylt", navn, "")
    # materiallag: an IfcMaterialLayerSet on the object, else on its type
    ls = None
    for o in (e, ue.get_type(e)):
        if o is None:
            continue
        m = ue.get_material(o, should_skip_usage=True, should_inherit=False)
        if m is not None and m.is_a("IfcMaterialLayerSet"):
            ls = m
            break
    if ls is None:
        return "mangler", "", "mangler"
    lag = list(ls.MaterialLayers or [])
    navn = (getattr(ls, "LayerSetName", None) or "").strip() or " + ".join(
        (l.Material.Name or "").strip() for l in lag if l.Material is not None) or "–"
    ok = bool(lag) and all(l.Material is not None and (l.LayerThickness or 0) > 0 for l in lag)
    return ("oppfylt", navn, "") if ok else ("avvik", navn, "ugyldig")


class Blokk:
    """Buckets, location split and distribution for one requirement in one model. One location
    per requirement: `kildenavn` holds the location label (two for materialprodukt, one per
    branch)."""

    def __init__(self, kildenavn: list[str], ikke_konfigurert: bool = False):
        self.ikke_konfigurert = ikke_konfigurert
        self.bøtter = collections.Counter()           # oppfylt / avvik / mangler / gjelder_ikke
        self.kilder = collections.Counter()           # location label -> oppfylt objects
        self.kilder_alle = collections.Counter()      # location label -> objects that carry it
        self.verdier = collections.Counter()          # value -> objects
        self.verdi_status = {}                        # value -> oppfylt | avvik
        self.verdi_typer: dict[str, set] = {}         # value -> types (name + class) carrying it
        self.gren_verdier: dict[str, collections.Counter] = {}
        self.ekstra = collections.Counter()           # a block's additional reading
        self.mmi_utenfor = collections.Counter()      # branch -> objects below its MMI threshold
        self.kildenavn = kildenavn
        # The per-object log (type report): called as logg(bid, event) for every reading, so the
        # report can replay one object's readings into a Blokk of its own. None: no log.
        self.logg = None
        self.bid = ""

    def sett(self, botte: str, kilde: str | None = None, verdier=(), typenokkel=None, gren: str = "") -> None:
        if self.ikke_konfigurert:
            return
        if self.logg is not None:
            self.logg(self.bid, ["s", botte, kilde, list(verdier), gren])
        self.bøtter[botte] += 1
        if kilde:
            self.kilder_alle[kilde] += 1
            if botte == "oppfylt":
                self.kilder[kilde] += 1
        for v in verdier:
            self.verdier[v] += 1
            if gren:
                self.gren_verdier.setdefault(gren, collections.Counter())[v] += 1
            if typenokkel is not None:
                self.verdi_typer.setdefault(v, set()).add(typenokkel)
            else:
                self.verdi_typer.setdefault(v, set())
            if botte in ("oppfylt", "avvik"):
                if self.verdi_status.get(v) != "oppfylt":
                    self.verdi_status[v] = botte

    def pluss_ekstra(self, k: str) -> None:
        self.ekstra[k] += 1
        if self.logg is not None:
            self.logg(self.bid, ["e", k])

    def pluss_mmi_utenfor(self, gren: str) -> None:
        self.mmi_utenfor[gren] += 1
        if self.logg is not None:
            self.logg(self.bid, ["u", gren])

    def ut(self) -> dict:
        d = self._ut()
        if self.mmi_utenfor:
            d["mmi_utenfor"] = dict(self.mmi_utenfor)
        return d

    def _ut(self) -> dict:
        return {"botter": dict(self.bøtter), "kilder": dict(self.kilder),
                "kilder_alle": dict(self.kilder_alle), "kildenavn": self.kildenavn,
                "ekstra": dict(self.ekstra), "ikke_konfigurert": self.ikke_konfigurert,
                "verdier": [[v, n, self.verdi_status.get(v, "")] for v, n in self.verdier.most_common()],
                "verdier_gren": {g: [[v, n, self.verdi_status.get(v, "")] for v, n in c.most_common()]
                                 for g, c in self.gren_verdier.items()},
                "typer_per_verdi": {v: len(t) for v, t in self.verdi_typer.items()}}


# ---------------------------------------------------------------- the type report's per-object log
ENHETSTYPE = {"m3": "VOLUMEUNIT", "m2": "AREAUNIT", "m": "LENGTHUNIT"}
SI_PREFIKS = {"EXA": 1e18, "PETA": 1e15, "TERA": 1e12, "GIGA": 1e9, "MEGA": 1e6, "KILO": 1e3, "HECTO": 1e2,
              "DECA": 1e1, "DECI": 1e-1, "CENTI": 1e-2, "MILLI": 1e-3, "MICRO": 1e-6, "NANO": 1e-9,
              "PICO": 1e-12, "FEMTO": 1e-15, "ATTO": 1e-18}


def enhetsskala(f) -> dict[str, float]:
    """Scale to SI (m³, m², m) per unit type, from the file's IfcUnitAssignment. An SI prefix applies
    to the metre, so it is raised to the unit's dimension: DECI CUBIC_METRE is a litre (0.001 m³),
    not 0.1 m³ (ifcopenshell's calculate_unit_scale applies the prefix once). A conversion-based
    unit falls back to ifcopenshell."""
    ut = {}
    for art, dim in (("VOLUMEUNIT", 3), ("AREAUNIT", 2), ("LENGTHUNIT", 1)):
        u = next((x for ua in f.by_type("IfcUnitAssignment") for x in ua.Units or []
                  if getattr(x, "UnitType", None) == art), None)
        if u is not None and u.is_a("IfcSIUnit"):
            ut[art] = SI_PREFIKS[u.Prefix] ** dim if u.Prefix else 1.0
        else:
            ut[art] = uu.calculate_unit_scale(f, art)
    return ut


def mengder(psets: dict, spek: list[tuple[str, list[str], str]], skala: dict[str, float]) -> dict[str, float]:
    """The object's own quantities (`typerapport.mengder`): per quantity the first listed name that
    one of its quantity sets (Qto*, *Quantities) carries as a number, in SI units."""
    navn: dict[str, float] = {}
    for qn, q in psets.items():
        if "Quantities" not in qn and not qn.lower().startswith("qto"):
            continue
        for k, v in q.items():
            if k != "id" and isinstance(v, (int, float)) and not isinstance(v, bool):
                navn.setdefault(k, float(v))
    ut = {}
    for mid, kandidater, art in spek:
        v = next((navn[n] for n in kandidater if n in navn), None)
        if v is not None:
            ut[mid] = v * skala[art]
    return ut


def materiallag(m, skala_mm: float) -> list[list]:
    """[name, quantity, kind] per layer, verbatim: IfcMaterialLayer thickness in mm («tykkelse»),
    IfcMaterialConstituent fraction («andel»), else «ikke_definert»."""
    if m is None:
        return []
    if m.is_a("IfcMaterialLayerSetUsage"):
        m = m.ForLayerSet
    if m.is_a("IfcMaterialProfileSetUsage"):
        m = m.ForProfileSet
    nv = lambda x: (getattr(x, "Name", None) or "").strip() if x is not None else ""  # noqa: E731
    if m.is_a("IfcMaterialLayerSet"):
        ut = []
        for la in m.MaterialLayers or []:
            t_ = float(la.LayerThickness or 0) * skala_mm
            ut.append([nv(la.Material), round(t_, 3) if t_ > 0 else None, "tykkelse" if t_ > 0 else "ikke_definert"])
        return ut
    if m.is_a("IfcMaterialConstituentSet"):
        return [[nv(c.Material), float(c.Fraction) if c.Fraction is not None else None,
                 "andel" if c.Fraction is not None else "ikke_definert"] for c in m.MaterialConstituents or []]
    if m.is_a("IfcMaterialProfileSet"):
        return [[nv(x.Material), None, "ikke_definert"] for x in m.MaterialProfiles or []]
    if m.is_a("IfcMaterialList"):
        return [[nv(x), None, "ikke_definert"] for x in m.Materials or []]
    if m.is_a("IfcMaterial"):
        return [[nv(m), None, "ikke_definert"]]
    return []


def per_objekt(f, po: dict[int, dict], typemat: dict[str, list], info: dict) -> dict:
    """The log as cached: every object in scope with its readings (`b`, in the order mål made them),
    the types' material layers, and the parts of an assembly left out of the count
    (`standard.ikke_telt_del_av`) with their owner, for the type report's object list."""
    deler = []
    for barn, eier in sorted(info.get("eier_av", {}).items()):
        d, o = f.by_id(barn), f.by_id(eier)
        if not d.is_a(konfig.FYSISK):
            continue
        td, to = ue.get_type(d), ue.get_type(o)
        deler.append({"g": d.GlobalId, "k": d.is_a(), "t": (td.Name or "").strip() if td is not None else None,
                      "tg": td.GlobalId if td is not None else "", "eier": o.GlobalId, "eier_k": o.is_a(),
                      "eier_t": (to.Name or "").strip() if to is not None else None})
    return {"versjon": PER_OBJEKT_VERSJON, "objekter": list(po.values()), "typemateriale": typemat,
            "deler": deler}


# ---------------------------------------------------------------- one model
def mål(label: str, sti: Path, reg: dict) -> dict:
    y = reg["y"]
    bl = reg["blokker"]
    rot = y["_rot"]
    mp = bl["materialprodukt"]
    # The mengdetype tables are the ones the Produkt/Materiale config names, per analysis step.
    mt_tab = {o.ifc: o.spec.get("tabell") for o in mp["_mengdetype"]}
    klasse_tab = tabell(mt_tab["ifcklasse"], "klasse", rot) if mt_tab.get("ifcklasse") else {}
    kode_tab = tabell(mt_tab["komponentkode"], "kode", rot) if mt_tab.get("komponentkode") else {}
    funk_tab = bl["funksjonskode"].get("kodetabell")
    kodetabell_3457 = {str(k).strip().upper() for k in tabell(funk_tab, "kode", rot)} if funk_tab else set()
    ps = konfig.egenskapskontroll(y)
    type_egenskap = konfig.psett_egenskap(ps, "lik_typenavn")
    sk = bl["systemkode"]
    gyldig_3451 = re.compile(sk["gyldig"]) if sk.get("gyldig") else None
    # Each block's own code table (`kodetabell`), where it names one.
    sk_tab = kodetabell_koder(sk["kodetabell"], rot) if sk.get("kodetabell") else None
    ikke_mat = [re.compile(p, re.I) for p in mp["ikke_materiale"]]
    fase_via_mmi = bool(bl["fase"].get("mmi_fase"))
    fase_gyldig = {str(x).casefold() for x in bl["fase"].get("gyldige") or []}
    mmi_koder = {str(x) for x in ((y["forventet"].get("mmi") or {}).get("koder") or [])}
    mmi_fase = {str(k): v for k, v in (bl["fase"].get("mmi_fase") or {}).items()}
    # MMI-gated requirements (`gjelder_fra_mmi`): block id (or materialprodukt branch) -> threshold,
    # read at the MMI requirement's one location.
    fra_mmi = {bid: int(v["gjelder_fra_mmi"]) for bid, v in bl.items()
               if v.get("gjelder_fra_mmi") is not None and not v.get("utelatt")}
    mp_fra = {g: int(t) for g, t in (mp.get("fra_mmi") or {}).items()}
    mmi_sted = bl["mmi"].get("_sted") if (fra_mmi or mp_fra) else None

    f = ifcopenshell.open(str(sti))
    skala_mm = uu.calculate_unit_scale(f) * 1000.0
    ids, info = B.telte(sti, f, label)
    kun_flate = info["flate"]
    elementer = [f.by_id(i) for i in ids]
    n = len(elementer)
    # Revit writes no IfcElementAssemblyType for a beam system (12 of 12 measured, 2026-12-01, #21):
    # an untyped assembly from Revit is reported with that reason, so the designer is not sent
    # looking for a fix in the model. The requirement itself stays (owner ruling, #21).
    fn_ = f.header.file_name
    revit = "revit" in " ".join(str(x) for x in (getattr(fn_, "originating_system", ""),
                                                 getattr(fn_, "preprocessor_version", ""))).lower()

    def uten_type_aarsak(e_) -> str:
        return "eksport_uten_type" if revit and e_.is_a("IfcElementAssembly") and konfig.deler(e_) else "mangler"

    def navn_(b_: dict) -> str:
        return b_["_sted"].navn if b_.get("_sted") else ""

    b = {bid: Blokk([navn_(v)] if v.get("_sted") else [], v["ikke_konfigurert"])
         for bid, v in bl.items() if bid != "materialprodukt"}
    b["materialprodukt"] = Blokk([o.navn for o in (mp["_telle"], mp["_mengde"]) if o], mp["ikke_konfigurert"])
    generiske = [g for g in (generisk_oppsett(v, rot) for v in bl.values() if v.get("valgfri")) if g]
    # The type report's per-object log (project `typerapport`): every reading of every object in
    # scope, with the facts the report shows beside them. Off: nothing here runs.
    logg_paa = y.get("typerapport") or None
    po: dict[int, dict] = {}
    po_typemat: dict[str, list] = {}
    cur: list = [None]
    if logg_paa:
        def logg(bid_: str, ev: list) -> None:
            cur[0]["b"].append([bid_, *ev])
        for bid_, blk_ in b.items():
            blk_.bid, blk_.logg = bid_, logg
        mengder_tr = [(m["id"], [str(x) for x in m["navn"]], ENHETSTYPE[m["enhet"]])
                      for m in logg_paa.get("mengder") or []]
        skala_si = enhetsskala(f) if mengder_tr else {}

        def post(pr, tt) -> dict:
            if pr.id() not in po:
                po[pr.id()] = {"g": pr.GlobalId, "k": pr.is_a(),
                               "t": [tt.is_a(), (tt.Name or "").strip()] if tt is not None else None,
                               "tg": tt.GlobalId if tt is not None else "", "c": 0, "b": []}
            return po[pr.id()]
    per_klasse: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    typer: dict[tuple[str, str], dict] = {}
    etasjetall = collections.Counter()
    etasjenavn: dict[str, dict] = {}
    hierarki = collections.Counter()
    par = collections.Counter()
    upar = collections.Counter()
    mengde_klasse = collections.Counter()   # (klasse, mengdetype, ledeenhet) -> objects
    aapne_klasser = {k for a in mp.get("aapne", []) for k in a["klasser"]}
    # Per-element findings for the avviksliste: block -> [guid, value, reason]; reason is
    # mangler | tom | ugyldig | ikke_i_etasje. `objekter` names every GlobalId listed.
    funn: dict[str, list] = collections.defaultdict(list)
    objekter: dict[str, list] = {}
    mat_galleri: dict[str, dict] = {}

    def husk(e, typenavn: str, st) -> None:
        if e.GlobalId not in objekter:
            objekter[e.GlobalId] = [e.is_a(), (getattr(e, "Name", None) or "").strip(), typenavn,
                                    (st.Name or "").strip() if st is not None else ""]

    # 1 typeobjekt: over every object in scope, with or without 3D body, not only the counted set:
    # IfcElement minus standard.yaml `standard.ikke_telt` and minus the parts of an assembly
    # (`standard.ikke_telt_del_av`; konfig.i_omfang, 2026-10-27, 2026-10-30). The spatial structure
    # has no type to miss, and a part is typed through its owner.
    # Everything below (pset gallery included) reads this set; the rest of the file is out of scope.
    # The project's copy/reference objects (konfig.KOPI, edkjo 2026-11-27) are out of it as well.
    alle = [pr for pr in f.by_type("IfcProduct") if konfig.i_omfang(pr, label)]
    typbare = alle
    typer_alle = collections.Counter()
    utypet_klasse = collections.Counter()
    # Every property and quantity set on every IfcProduct, own or through its type, unfiltered.
    pset_tall: dict[str, collections.Counter] = {}
    pset_klasser: dict[str, collections.Counter] = {}
    # IfcPreDefinedPropertySet (IfcDoorPanelProperties etc.) is defined by the schema itself, so IFC in
    # the gallery. Keyed by its class: Revit names each one after the type and element id, one row per door.
    fordefinert: set[str] = set()
    egenskap_fylt: dict[str, collections.Counter] = {}
    egenskap_verdier: dict[tuple[str, str], collections.Counter] = {}
    psets_for: dict[int, dict] = {}
    telte_id = set(ids)
    for pr in alle:
        ps_ = ue.get_psets(pr) or {}
        if pr.id() in telte_id:
            psets_for[pr.id()] = ps_
        sett_her = set()
        for pnavn, props in ps_.items():
            if props.get("id") and f.by_id(props["id"]).is_a("IfcPreDefinedPropertySet"):
                pnavn = f.by_id(props["id"]).is_a()
                fordefinert.add(pnavn)
            if pnavn in sett_her:  # a second panel of the same door: the object is counted once
                continue
            sett_her.add(pnavn)
            pset_tall.setdefault(pnavn, collections.Counter())["n"] += 1
            pset_klasser.setdefault(pnavn, collections.Counter())[pr.is_a()] += 1
            fylt = egenskap_fylt.setdefault(pnavn, collections.Counter())
            for k, verdi in props.items():
                if k == "id":
                    continue
                t_ = tekst(verdi)
                fylt[k] += 0
                if t_:
                    fylt[k] += 1
                    c_ = egenskap_verdier.setdefault((pnavn, k), collections.Counter())
                    if t_ in c_ or len(c_) < PSET_MAKS_VERDIER:
                        c_[t_[:60]] += 1

    tb = b["typeobjekt"]
    for pr in typbare:
        tt = ue.get_type(pr)
        if logg_paa:
            cur[0] = post(pr, tt)
        if tt is None:
            tb.sett("mangler")
            utypet_klasse[pr.is_a()] += 1
            if tb.kildenavn:
                funn["typeobjekt"].append([pr.GlobalId, "", uten_type_aarsak(pr)])
                husk(pr, "", None)
            continue
        tn_ = (tt.Name or "").strip()
        typer_alle[(tt.is_a(), tn_)] += 1
        tb.sett("oppfylt" if tn_ else "avvik", tb.kildenavn[0] if tb.kildenavn else None)
        if not tn_ and tb.kildenavn:
            funn["typeobjekt"].append([pr.GlobalId, tt.is_a(), "tom"])
            husk(pr, "", None)

    # The project's declared type-naming rule (forventet.typenavn), stricter from a given MMI.
    tn = y["forventet"].get("typenavn")
    tn_regler = sorted(((int(r["mmi"]), re.compile(r["monster"])) for r in (tn or {}).get("fra_mmi", [])),
                       reverse=True)
    tn_standard = re.compile(tn["monster"]) if tn else None

    def navneregel(mmi: str):
        if mmi.isdigit():
            for fra, rx in tn_regler:
                if int(mmi) >= fra:
                    return rx
        return tn_standard

    def brukbar(v: str) -> bool:
        return bool(v) and not any(r.search(v) for r in ikke_mat)

    for e in elementer:
        kl = e.is_a()
        per_klasse[kl]["n"] += 1
        psets = psets_for[e.id()]
        t = ue.get_type(e)
        typenavn = (t.Name or "").strip() if t is not None else ""
        tk = (t.is_a(), typenavn) if t is not None else None
        rad: dict[str, str] = {}
        st = etasje(e)
        gid = e.GlobalId
        if logg_paa:
            cur[0] = post(e, t)
            cur[0]["c"] = 1

        if typenavn:
            per_klasse[kl]["typeobjekt"] += 1

        # The object's MMI, for the MMI-gated requirements: below a requirement's threshold, the
        # object is outside it (gjelder_ikke), as an out-of-scope class is.
        obj_mmi = mmi_tall(mmi_sted.les(psets)[1]) if mmi_sted is not None else None

        def under(terskel) -> bool:
            return terskel is not None and obj_mmi is not None and obj_mmi < terskel

        # 2 systemkode, at its one location: valid, carried but invalid (avvik), or absent/empty
        o = sk.get("_sted")
        if o is not None:
            v = o.verdi(e, psets, f)
            if under(fra_mmi.get("systemkode")):
                b["systemkode"].sett("gjelder_ikke")
                if v:
                    rad["systemkode"] = v
            elif v and (gyldig_3451 is None or gyldig_3451.match(konfig.les_kode(v, sk.get("kodetabell")))) and \
                    (sk_tab is None or konfig.i_kodetabell(v, sk_tab, sk.get("kodetabell"))):
                b["systemkode"].sett("oppfylt", o.navn, [v], tk)
                per_klasse[kl]["systemkode"] += 1
                rad["systemkode"] = v
            elif v:
                b["systemkode"].sett("avvik", o.navn, [v], tk)
                rad["systemkode"] = v
                funn["systemkode"].append([gid, v, "ugyldig"])
                husk(e, typenavn, st)
            else:
                b["systemkode"].sett("mangler")
                funn["systemkode"].append([gid, "", "mangler"])
                husk(e, typenavn, st)

        # 3 funksjonskode: present and not empty; validity against the code table is read by
        # the report from the distribution
        funk = None
        o = bl["funksjonskode"].get("_sted")
        if o is not None:
            v = o.verdi(e, psets, f)
            if under(fra_mmi.get("funksjonskode")):
                # Outside the requirement; the mengdetype analysis and the type register still read it.
                b["funksjonskode"].sett("gjelder_ikke")
                if v:
                    funk = (o.navn, v)
                    rad["funksjonskode"] = v
            elif v:
                funk = (o.navn, v)
                b["funksjonskode"].sett("oppfylt", o.navn, [v], tk)
                per_klasse[kl]["funksjonskode"] += 1
                rad["funksjonskode"] = v
                if funk_tab and v.strip().upper() not in kodetabell_3457:
                    funn["funksjonskode"].append([gid, v, "ugyldig"])
                    husk(e, typenavn, st)
            else:
                b["funksjonskode"].sett("mangler")
                funn["funksjonskode"].append([gid, "", "mangler"])
                husk(e, typenavn, st)

        # 6 Materiale / Produkt, switched by mengdetype (the analysis, not a requirement)
        mt = enhet = mt_kilde = None
        klasse_rad = klasse_tab.get(kl)
        for o in mp["_mengdetype"]:
            if o.ifc == "ifcklasse":
                if klasse_rad and klasse_rad["mengdetype"] in ("telleobjekt", "mengdeobjekt", "ikke_relevant"):
                    mt, enhet, mt_kilde = klasse_rad["mengdetype"], klasse_rad.get("ledeenhet"), o.navn
                    break
            elif o.ifc == "komponentkode" and funk:
                kode = funk[1].strip().upper()
                treff = None
                for lengde in (len(kode), 3, 2):
                    treff = kode_tab.get(kode[:lengde])
                    if treff:
                        break
                if treff and treff["mengdetype"] in ("telleobjekt", "mengdeobjekt", "ikke_relevant"):
                    mt, enhet, mt_kilde = treff["mengdetype"], treff.get("ledeenhet"), o.navn
                    break
        if mt is None:
            mt = klasse_rad["mengdetype"] if klasse_rad else "ukjent"
        if mt_kilde:
            b["materialprodukt"].pluss_ekstra(mt_kilde)
        mengde_klasse[(kl, mt, enhet or "")] += 1
        if logg_paa:
            cur[0]["mk"] = [kl, mt, enhet or "", kl in aapne_klasser]
        rad["mengdetype"] = mt + (f" · {enhet}" if enhet else "")

        kind, entitet, matnavn, lag = materialer(e, skala_mm)
        # An owner with no material of its own is a shell (#21: the parts are the physical objects):
        # its material is read on its parts, and it is met only when every part carries one.
        dl = konfig.deler(e)
        deler_uten_mat: list = []
        if not matnavn and dl:
            navn_d: list[str] = []
            for p_ in dl:
                k_, ent_, mn_, l_ = materialer(p_, skala_mm)
                if not mn_:
                    deler_uten_mat.append(p_)
                    continue
                if not entitet:
                    kind, entitet = k_, ent_
                for x_ in mn_:
                    if x_ not in navn_d:
                        navn_d.append(x_)
                for x_, v_ in l_.items():
                    lag.setdefault(x_, []).extend(v_)
            matnavn = navn_d
        if logg_paa:
            o_ = cur[0]
            o_["mn"] = list(matnavn)
            ml_ = materiallag(ue.get_material(e, should_inherit=False), skala_mm)
            if ml_:
                o_["ml"] = ml_
            if t is not None:
                tkey_ = f"{t.is_a()}|{typenavn}"
                if tkey_ not in po_typemat:
                    po_typemat[tkey_] = materiallag(ue.get_material(t), skala_mm)
            if mengder_tr:
                q_ = mengder(psets, mengder_tr, skala_si)
                if q_:
                    o_["q"] = q_
        for nv in matnavn:
            g_ = mat_galleri.setdefault(nv, {"navn": nv, "objekter": 0, "klasser": collections.Counter(),
                                             "typer": set(), "kilde": collections.Counter(), "lag_mm": set()})
            g_["objekter"] += 1
            g_["klasser"][kl] += 1
            if tk is not None:
                g_["typer"].add(tk)
            g_["kilde"][entitet] += 1
            g_["lag_mm"].update(lag.get(nv, []))

        mpb = b["materialprodukt"]
        if mt == "ikke_relevant":
            mpb.sett("gjelder_ikke")
        elif mt == "telleobjekt" and mp["_telle"] is not None:
            o = mp["_telle"]
            vv = o.verdi(e, psets, f)
            if under(mp_fra.get("telleobjekt")):
                mpb.sett("gjelder_ikke")
                mpb.pluss_mmi_utenfor("telleobjekt")
                if vv:
                    rad["produkt"] = vv
            elif vv:
                mpb.sett("oppfylt", o.navn, [vv], tk, "telleobjekt")
                per_klasse[kl]["materialprodukt"] += 1
                rad["produkt"] = vv
            else:
                mpb.sett("mangler")
                funn["produkt"].append([gid, "", "mangler"])
                husk(e, typenavn, st)
        elif mt == "mengdeobjekt" and mp["_mengde"] is not None:
            o = mp["_mengde"]
            if o.ifc == "materialtilknytning":
                verdier = matnavn
            else:
                vv = o.verdi(e, psets, f)
                verdier = [vv] if vv else []
            bra = [x for x in verdier if brukbar(x)]
            if under(mp_fra.get("mengdeobjekt")):
                mpb.sett("gjelder_ikke")
                mpb.pluss_mmi_utenfor("mengdeobjekt")
                if verdier:
                    rad["materiale"] = " + ".join(bra or verdier)
            elif bra and deler_uten_mat and o.ifc == "materialtilknytning":
                # a shell whose parts carry material, but not all of them: the owner is not met
                tekst_ = f"{len(deler_uten_mat)} av {len(dl)} deler uten materiale"
                mpb.sett("mangler")
                rad["materiale"] = " + ".join(bra)
                funn["materiale"].append([gid, tekst_, "mangler"])
                husk(e, typenavn, st)
            elif bra:
                mpb.sett("oppfylt", o.navn, bra, tk, "mengdeobjekt")
                per_klasse[kl]["materialprodukt"] += 1
                rad["materiale"] = " + ".join(bra)
            elif verdier:
                mpb.sett("avvik", o.navn, verdier, tk, "mengdeobjekt")
                rad["materiale"] = " + ".join(verdier)
                funn["materiale"].append([gid, " + ".join(verdier), "ugyldig"])
                husk(e, typenavn, st)
            else:
                mpb.sett("mangler")
                funn["materiale"].append([gid, "", "mangler"])
                husk(e, typenavn, st)
        else:
            # avhenger / ukjent, or no location for the branch: neither reading is there
            mpb.sett("mangler")

        # 7 MMI and 8 kopiobjekt: dekning is the field carrying a value, at the one location. An empty
        # field is missing, as for every other property (edkjo 2026-11-04: «Har verdi» = filled in).
        for bid in ("mmi", "kopiobjekt"):
            o = bl[bid].get("_sted")
            if o is None:
                continue
            if bid == "kopiobjekt" and under(fra_mmi.get("kopiobjekt")):
                b[bid].sett("gjelder_ikke")
                continue
            har, v = o.les(psets)
            if har and v:
                b[bid].sett("oppfylt", o.navn, [v], tk)
                per_klasse[kl][bid] += 1
                rad[bid] = v
            else:
                b[bid].sett("mangler")
            if bid == "mmi":
                if not har:
                    funn["mmi"].append([gid, "", "mangler"])
                elif not v:
                    funn["mmi"].append([gid, "", "tom"])
                elif mmi_koder and v not in mmi_koder:
                    funn["mmi"].append([gid, v, "ugyldig"])
                if fase_via_mmi:
                    if not har:
                        funn["fase"].append([gid, "", "mangler"])
                    elif not v:
                        funn["fase"].append([gid, "", "tom"])
                    elif v.strip() not in mmi_fase:
                        funn["fase"].append([gid, v, "ugyldig"])
                if not har or not v or (mmi_koder and v not in mmi_koder) or \
                        (fase_via_mmi and v.strip() not in mmi_fase):
                    husk(e, typenavn, st)

        # 9 fase at its own location (a run without MMI phasing): a value the standard accepts,
        # a carried value outside it (avvik), or absent
        o = bl["fase"].get("_sted")
        if o is not None and not fase_via_mmi:
            vv = o.verdi(e, psets, f)
            if vv and vv.casefold() in fase_gyldig:
                b["fase"].sett("oppfylt", o.navn, [vv], tk)
                per_klasse[kl]["fase"] += 1
                rad["fase"] = vv
            elif vv:
                b["fase"].sett("avvik", o.navn, [vv], tk)
                rad["fase"] = vv
                funn["fase"].append([gid, vv, "ugyldig"])
                husk(e, typenavn, st)
            else:
                b["fase"].sett("mangler")
                funn["fase"].append([gid, "", "mangler"])
                husk(e, typenavn, st)
        elif fase_via_mmi:
            rad["fase"] = mmi_fase.get(rad.get("mmi", "").strip(), "")

        # 3, in addition: type name against the declared rule, and its code part against the
        # object's component code (begreper §3). Only objects carrying both are compared.
        if tn_standard is not None and typenavn and funk:
            rx = navneregel(rad.get("mmi", ""))
            samsvar = bool(rx.match(typenavn)) and typenavn.split("-")[0].upper() == funk[1].strip().upper()
            b["funksjonskode"].pluss_ekstra("samsvar" if samsvar else "ikke_samsvar")

        # 10 etasjer
        plass = B.i_hierarkiet(e)
        hierarki[plass] += 1
        if logg_paa:
            cur[0]["h"] = plass
        eb = b["etasjer"]
        if (plass == "etasje") != (st is not None):
            raise SystemExit(f"FEIL: {label} {gid}: i_hierarkiet={plass}, etasje={st}")
        if st is not None:
            elev = round(float(st.Elevation) * skala_mm, 1) if st.Elevation is not None else None
            nokkel = f"{(st.Name or '').strip()}|{elev}"
            etasjetall[nokkel] += 1
            etasjenavn[nokkel] = {"navn": (st.Name or "").strip(), "elevation_mm": elev}
            if logg_paa:
                cur[0]["s"] = [(st.Name or "").strip(), elev]
            eb.sett("oppfylt", eb.kildenavn[0] if eb.kildenavn else None)
            per_klasse[kl]["etasjer"] += 1
        elif plass == "ingen":
            eb.sett("mangler")
            funn["etasjer"].append([gid, "", "mangler"])
            husk(e, typenavn, st)
        else:
            c = ue.get_container(e)
            eb.sett("avvik", eb.kildenavn[0] if eb.kildenavn else None)
            funn["etasjer"].append([gid, c.is_a() if c is not None else plass, "ikke_i_etasje"])
            husk(e, typenavn, st)

        # the opt-in requirements, each at its one location
        typet_: list = []

        def typet():
            if not typet_:
                typet_.append(egenskaper_typet(e))
            return typet_[0]

        for g in generiske:
            if under(fra_mmi.get(g["id"])):
                b[g["id"]].sett("gjelder_ikke")
                continue
            botte, verdi, arsak = generisk_les(g, e, psets, typet,
                                               {"regel": navneregel(rad.get("mmi", "")),
                                                "kun_flate": e.id() in kun_flate})
            if g["art"] == "typenavn" and arsak == "mangler":
                arsak = uten_type_aarsak(e)
            elif g["art"] in ("materiallag", "mengdesett") and botte in ("mangler", "avvik") and dl:
                # A physical requirement on a shell (#21): read on its parts, each by its own
                # class; the owner is met when every part in scope is. Parts out of scope are not
                # judged; with none in scope the owner's own reading stands.
                lest = [(p_, generisk_les(g, p_, ue.get_psets(p_) or {}, lambda p_=p_: egenskaper_typet(p_),
                                          {"kun_flate": False})) for p_ in dl]
                lest = [(p_, r_) for p_, r_ in lest if r_[0] != "gjelder_ikke"]
                if lest:
                    feil_ = [(p_, r_) for p_, r_ in lest if r_[0] in ("mangler", "avvik")]
                    if not feil_:
                        # the distribution shows what the parts carry, as for any other object
                        verdi = " + ".join(sorted({r_[1] for _, r_ in lest if r_[1]}))[:120]
                        botte, arsak = "oppfylt", ""
                    else:
                        botte = "mangler" if any(r_[0] == "mangler" for _, r_ in feil_) else "avvik"
                        arsak = "mangler" if botte == "mangler" else "ugyldig"
                        typer_ = sorted({(ue.get_type(p_).Name if ue.get_type(p_) else p_.is_a()) or p_.is_a()
                                         for p_, _ in feil_})
                        verdi = f"{len(feil_)} av {len(lest)} deler: " + ", ".join(typer_[:4]) + \
                            (" …" if len(typer_) > 4 else "")
            gb = b[g["id"]]
            if botte in ("oppfylt", "avvik"):
                gb.sett(botte, g["navn"], [verdi], tk)
                if botte == "oppfylt":
                    per_klasse[kl][g["id"]] += 1
            else:
                gb.sett(botte)
            if arsak:
                funn[g["id"]].append([gid, verdi, arsak])
                husk(e, typenavn, st)

        # type register: identity is name + IFC class of the type (begreper §1)
        if t is not None:
            tr = typer.setdefault(tk, {"klasse": t.is_a(), "navn": typenavn, "instanser": 0,
                                       "objektklasser": collections.Counter(),
                                       **{f_: collections.Counter() for f_ in
                                          ("systemkode", "funksjonskode", "materiale", "produkt",
                                           "mengdetype", "mmi", "fase")}})
            tr["instanser"] += 1
            tr["objektklasser"][kl] += 1
            for felt in ("systemkode", "funksjonskode", "materiale", "produkt", "mengdetype", "mmi", "fase"):
                tr[felt][rad.get(felt, "")] += 1

        # Type 1:1, the same pairing as bep_egenskapskontroll, kept whole for the workbook; only
        # with a project type property (konfig.egenskapskontroll: lik_typenavn)
        if type_egenskap:
            hv = B.hent(B.prosjektinfo(psets, ps["navn"]), type_egenskap)
            egen_type = str(hv).strip() if hv not in (None, "") else ""
            if logg_paa:
                cur[0]["tv"] = egen_type
            if typenavn and egen_type:
                par[(typenavn, egen_type)] += 1
            elif not typenavn and not egen_type:
                upar["begge"] += 1
            else:
                upar["uten_verdi" if typenavn else "uten_typenavn"] += 1

    cur[0] = None
    typeliste = []
    for tr_ in sorted(typer.values(), key=lambda x: (-x["instanser"], x["klasse"], x["navn"])):
        typeliste.append({k: (dict(v.most_common()) if isinstance(v, collections.Counter) else v)
                          for k, v in tr_.items()})
    typede = sum(tr["instanser"] for tr in typeliste)
    en = sum(1 for tr in typeliste if tr["instanser"] == 1)
    return {
        "label": label, "fil": sti.name, "sha256": B.sha(sti), "n": n, "n_alle": len(typbare),
        "tellegrunnlag": info["grunnlag"], "ett_sted": True,
        # objects out of scope by property value (`ikke_telt_verdi`), per «pset.egenskap»
        "utelatt_verdi": info["utelatt_verdi"],
        # every object the project's own rules leave out (`ikke_telt_typer`, `ikke_telt_verdi`), for
        # the reports' «holdt utenfor» list: reason, GlobalId, class, name, type, type GlobalId, storey
        "utelatt_objekter": utelatte_objekter(f, info["prosjekt_ute"]),
        # the copy/reference objects (konfig.KOPI): out of every block above, reported only here, as
        # their number and their marker values, for the Kopiobjekt requirement. Absent without a marker.
        **({"kopier": {"n": len(info["kopier"]),
                       "verdier": [[v, c] for v, c in collections.Counter(info["kopier"].values()).most_common()]}}
           if konfig.KOPI else {}),
        "typer_alle": [[k, nn, c] for (k, nn), c in typer_alle.most_common()],
        "psett": [{"navn": pn, "objekter": pset_tall[pn]["n"],
                   "klasser": dict(pset_klasser[pn].most_common()),
                   "fordefinert": pn in fordefinert,
                   "egenskaper": [{"navn": k, "fylt": egenskap_fylt[pn][k],
                                   "eksempler": egenskap_verdier.get((pn, k), collections.Counter()).most_common(5),
                                   "ulike": len(egenskap_verdier.get((pn, k), {})),
                                   "ulike_tak": len(egenskap_verdier.get((pn, k), {})) >= PSET_MAKS_VERDIER}
                                  for k in egenskap_fylt[pn]]}
                  for pn in sorted(pset_tall, key=lambda x: -pset_tall[x]["n"])],
        "utypet_klasse": dict(utypet_klasse.most_common()),
        "blokk_versjon": BLOKK_VERSJON, "register": registerhash(reg),
        "blokker": {k: v.ut() for k, v in b.items()},
        "mengdeklasser": [[kl, mt, en_, c, kl in aapne_klasser]
                          for (kl, mt, en_), c in mengde_klasse.most_common()],
        "per_klasse": {k: dict(v) for k, v in sorted(per_klasse.items(), key=lambda x: -x[1]["n"])},
        "hierarki": dict(hierarki),
        "etasjer": [{**etasjenavn[k], "objekter": c} for k, c in etasjetall.items()],
        "typeregister": {"typer": len(typeliste), "typede": typede,
                         "per_type": round(typede / len(typeliste), 1) if typeliste else None,
                         "en_instans": en,
                         "en_instans_andel": round(100 * en / len(typeliste), 1) if typeliste else None,
                         "liste": typeliste},
        "materialer": [{"navn": g_["navn"], "objekter": g_["objekter"], "klasser": dict(g_["klasser"].most_common()),
                        "typer": len(g_["typer"]), "kilde": g_["kilde"].most_common(1)[0][0],
                        "lag_mm": sorted(g_["lag_mm"])}
                       for g_ in sorted(mat_galleri.values(), key=lambda x: -x["objekter"])],
        "funn": dict(funn),
        "objekter": objekter,
        "type_1til1": B.en_til_en(par, upar, maks=None),
        **({"per_objekt": per_objekt(f, po, po_typemat, info)} if logg_paa else {}),
    }


def kjør(prosjekt: Path, runde_sti: Path, cache: Path, ifc: Path | None = None, ny: bool = False,
         valgte: list[str] | None = None, kun_standard: bool = False) -> dict[str, dict]:
    """Measure the round. `kun_standard` measures against the default layer alone (standard.yaml),
    cached separately, for comparing what the IFC default finds with what the project config adds."""
    reg = les_register(prosjekt, kun_standard)
    runde = B.les_runde(runde_sti, prosjekt.resolve().parent, ifc)
    ut = cache / "blokker" / runde["dato"] / ("standard" if kun_standard else "prosjekt")
    ut.mkdir(parents=True, exist_ok=True)
    rh = registerhash(reg)
    res: dict[str, dict] = {}
    for m in runde["modeller"]:
        if valgte and m["label"] not in valgte:
            continue
        cache = ut / f"{m['label']}.json"
        if cache.exists() and not ny:
            r = json.loads(cache.read_text(encoding="utf-8"))
            if (r.get("sha256") == m["sha16"] and r.get("blokk_versjon") == BLOKK_VERSJON
                    and r.get("register") == rh):
                res[m["label"]] = r
                print(f"{m['label']}: blokker fra cache")
                continue
        print(f"{m['label']}: måler {m['sti'].name}", flush=True)
        r = mål(m["label"], m["sti"], reg)
        if r["sha256"] != m["sha16"]:
            raise SystemExit(f"FEIL: {m['label']}: sha256[:16] {r['sha256']} ≠ runde {m['sha16']}")
        cache.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        res[m["label"]] = r
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    stier.argumenter(ap, ut=False)
    ap.add_argument("--ifc", type=Path, metavar="DIR", help="IFC folder of the round (replaces the round's `kilde`)")
    ap.add_argument("--ny", action="store_true")
    ap.add_argument("--kun-standard", action="store_true", help="the standard layer only (standard/standard.yaml)")
    ap.add_argument("modeller", nargs="*")
    a = ap.parse_args()
    kjør(a.prosjekt, a.runde, a.cache, a.ifc, a.ny, a.modeller, a.kun_standard)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
