"""Per-element check of the project property set on delivered models.

The property set, its properties and the rule each one is held to are the project config's
`egenskapskontroll` or `prosjektpsett` (konfig.egenskapskontroll, one normalised shape); a project
without either gets the generic checks only.
Every check is a share of counted elements, so a model is greenlit by numbers, not by a glance.
Quantities and typing are what Reduzer and the QTO need, checked alongside.

    python bep_egenskapskontroll.py --prosjekt krav.yaml --runde runde.json --cache CACHE --ut UT
    python bep_egenskapskontroll.py ... LABEL                 # one model
    python bep_egenskapskontroll.py ... --ny                  # ignore the cache

The round -- source folder, models, firma, versjon -- is read from the round config.
Writes <cache>/bep/<dato>/<label>.json per model plus the aggregate <cache>/bep/<dato>/data.json,
then <kode>_BEP-egenskapskontroll_<dato>.xlsx and .md in --ut.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.element as ue
import openpyxl
import yaml
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HER = Path(__file__).resolve().parent
sys.path.insert(0, str(HER))
import konfig  # noqa: E402
import stier  # noqa: E402

# Counted set: every physical object carrying 3D geometry -- an IfcElement of none of the classes
# in standard.yaml `standard.ikke_telt` (konfig.FYSISK / konfig.IKKE_TELT: features, virtual and
# geographic elements, building element parts) with a Body, or with no Body but a 3D 'Surface'
# representation (HI90 engine, 2026-10-15). IfcSpace and the rest of the spatial structure are
# outside IfcElement.
BODY_ID = {"body", "body-fallback"}
SOLID_TYPE = {"Brep", "AdvancedBrep", "SweptSolid", "CSG", "Clipping", "SurfaceModel",
              "Tessellation", "SolidModel", "AdvancedSweptSolid"}
TRE_SIFRE = re.compile(r"^\d{3}$")

# Bumped whenever a check is added or its rule changes, so a cache written by an older set of
# checks is not a hit -- it would silently blank the new check in the report.
# 3 (2026-09-28): the counted set is ifcfast's `has_body` minus IfcFeatureElementSubtraction.
# 4 (2026-10-20/21): rules ns3451 / ns3457, a code in the standard's table; minus `standard.ikke_telt`.
# 5 (2026-10-27): physical objects only, IfcElement minus standard.yaml `standard.ikke_telt`.
# 6 (2026-10-27, HI90 engine port): plus products with no body whose 'Surface' representation holds
# 3D geometry (HI90 engine 4, 2026-10-15); property rules from konfig.egenskapskontroll.
# 7 (2026-10-27): 5 and 6 merged.
# 8 (2026-10-30): parts of an assembly (standard.yaml `standard.ikke_telt_del_av`) out of the counted
# set, their owner in, also when its 3D geometry sits in the parts only.
SJEKK_VERSJON = 8


def sjekker(ps: dict | None) -> list[tuple[str, str]]:
    """The checks in report order: the generic ones around the project property set's, which are
    there only when the project declares one."""
    ut = [("Type", "IfcRelDefinesByType til et IfcTypeObject med navn"),
          ("Typet", "IfcRelDefinesByType til et IfcTypeObject, med eller uten navn"),
          ("Plassert i etasje", "IfcRelContainedInSpatialStructure til en IfcBuildingStorey")]
    if ps:
        ut.append((ps["navn"], "egenskapssettet finnes på objektet eller typen"))
        ut += [(e["navn"], e["maaler"]) for e in ps.get("egenskaper") or []]
    return ut + [("Mengdesett", "IfcElementQuantity med NetVolume og areal eller lengde"),
                 ("Materiale", "IfcRelAssociatesMaterial; lagdelte med tykkelse"),
                 ("GUID unik", "ingen GlobalId forekommer to ganger i fila")]


def konfig_nokkel(ps: dict | None, fagkoder: list[str], rot: Path | None = None) -> str:
    """What the checks read from the project config, as a cache key: the normalised property set
    check, the fagkoder and the bytes of every code table it names."""
    h = hashlib.sha256(json.dumps([ps, fagkoder, konfig.IKKE_TELT_TYPER], ensure_ascii=False,
                                  sort_keys=True).encode())
    if konfig.IKKE_TELT_VERDI:
        h.update(json.dumps(konfig.IKKE_TELT_VERDI, ensure_ascii=False, sort_keys=True).encode())
    if konfig.KOPI:
        # copies out of the counted set (2026-11-27); absent when no marker is configured
        h.update(json.dumps(konfig.KOPI, ensure_ascii=False, sort_keys=True).encode())
    if konfig.SOM_DEL:
        # doors and windows in a curtain wall counted as objects of their own (2026-12-01, #21)
        h.update(json.dumps(sorted(konfig.SOM_DEL)).encode())
    for e in (ps or {}).get("egenskaper") or []:
        if e.get("kodetabell"):
            h.update(stier.tabell_sti(e["kodetabell"], rot).read_bytes())
            if "3451" in e["kodetabell"]:
                h.update(b"ns3451 trailing zeros 1")  # konfig.i_kodetabell, 2026-11-24
    return h.hexdigest()[:16]


def regler(ps: dict | None, rot: Path | None) -> list[dict]:
    """The normalised properties compiled for the per-element loop: `monster` as a regex, the
    accepted values (`godtatte`, or a `kodetabell`'s codes) as an upper-case set."""
    ut = []
    for e in (ps or {}).get("egenskaper") or []:
        godtatte = e.get("godtatte")
        if e.get("kodetabell"):
            rader = yaml.safe_load(stier.tabell_sti(e["kodetabell"], rot).read_text(encoding="utf-8"))
            godtatte = [r["kode"] for r in rader]
        ut.append({**e, "monster": re.compile(e["monster"]) if e.get("monster") else None,
                   "godtatte": {str(x).strip().upper() for x in godtatte} if godtatte is not None else None})
    return ut
FYLL = {"ok": "C6EFCE", "delvis": "FFEB9C", "mangler": "FFC7CE", "tom": "D9D9D9"}
HODE = PatternFill("solid", fgColor="1F3864")
HODE_FONT = Font(bold=True, color="FFFFFF")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def les_runde(cfg: Path, rot: Path, ifc: Path | None = None) -> dict:
    """The round config; each model's file resolved by stier.ifc_sti."""
    stier.finnes(cfg)
    runde = json.loads(cfg.read_text(encoding="utf-8"))
    for m in runde["modeller"]:
        m["sti"] = stier.ifc_sti(m, runde["kilde"], rot, ifc)
    runde["_cfg"] = str(cfg)
    return runde


def _rep_3d(sr, dybde: int = 0) -> bool:
    """True if this IfcShapeRepresentation is a 3D body. MappedRepresentation is resolved
    through Items[i].MappingSource.MappedRepresentation and gets the same test.
    Curve2D / Annotation2D / FootPrint / Axis alone do not count."""
    if sr is None or dybde > 4 or not sr.is_a("IfcShapeRepresentation"):
        return False
    ident = (sr.RepresentationIdentifier or "").strip().lower()
    if ident in BODY_ID:
        return True
    rt = (sr.RepresentationType or "").strip()
    if rt == "MappedRepresentation":
        return any(_rep_3d(i.MappingSource.MappedRepresentation, dybde + 1)
                   for i in (sr.Items or []) if i.is_a("IfcMappedItem"))
    return not ident and rt in SOLID_TYPE


def har_3d(p) -> bool:
    """The denominator rule: the product's shape holds at least one 3D body representation."""
    r = getattr(p, "Representation", None)
    if r is None or not r.is_a("IfcProductRepresentation"):
        return False
    return any(_rep_3d(sr) for sr in (r.Representations or []))


def _rep_flate(sr) -> bool:
    """A 'Surface' representation holding 3D geometry (a SOLID_TYPE representation type).
    edkjo 2026-10-15 (KNM RIVeg, Novapoint): the identifier is the exporter's label; when the product
    has no body, a 3D 'Surface' counts as its 3D geometry."""
    return (sr is not None and sr.is_a("IfcShapeRepresentation")
            and (sr.RepresentationIdentifier or "").strip().lower() == "surface"
            and (sr.RepresentationType or "").strip() in SOLID_TYPE)


def telte(sti: Path, f=None, label: str | None = None) -> tuple[list[int], dict]:
    """The counted set (2026-09-28, ifcfast #201-#203 resolved): every IfcProduct row in ifcfast's
    products table with `has_body` true, or with no body but a 3D 'Surface' representation, that is
    in scope: an IfcElement of none of the standard.yaml `standard.ikke_telt` classes (2026-10-27),
    and not a part of another element (`standard.ikke_telt_del_av`, 2026-10-30: an IfcElement
    decomposed through IfcRelAggregates from one of its owner classes). The owner of such parts is
    counted when it or any part below it has 3D geometry, so a Revit IfcStair or IfcCurtainWall, whose
    geometry sits in its parts, is the object checked. Read from the STEP representations without
    meshing. Returns the step ids, ascending, and the reasons the other rows were not counted: per
    left-out class first, then the parts, then not an IfcElement (IfcSpace, annotations, proxies),
    then no 3D body. IfcSite / IfcBuilding / IfcBuildingStorey have no row in that table. `har_3d`
    above is the earlier ifcopenshell rule and is no longer the denominator. The project's own rules
    (`ikke_telt_typer`, `ikke_telt_verdi`) and its copy marker (konfig.KOPI, read against model
    `label`'s owner names) leave objects out too; copies are returned in `info["kopier"]`."""
    import ifcfast
    from ifcfast.classify import subtypes_of
    if f is None:
        f = ifcopenshell.open(str(sti))
    m = ifcfast.open(str(sti))
    df = m.products_df
    rest = df.entity == df.entity
    utelatt_klasse = {}
    for k in konfig.IKKE_TELT:
        treff = rest & df.entity.isin(subtypes_of(k, m.schema))
        utelatt_klasse[k] = int(treff.sum())
        rest &= ~treff
    # Parts of an assembly: child step id -> owner step id, and owner -> its parts.
    eier_av: dict[int, int] = {}
    deler: dict[int, list[int]] = collections.defaultdict(list)
    for rel in f.by_type("IfcRelAggregates"):
        o = rel.RelatingObject
        if o is None or not any(o.is_a(k) for k in konfig.DEL_AV):
            continue
        for c in rel.RelatedObjects or []:
            if konfig.egen_som_del(c):
                continue   # a door or window in a curtain wall: an object of its own (`telt_som_del`)
            eier_av[c.id()] = o.id()
            deler[o.id()].append(c.id())
    fys = df.entity.isin(subtypes_of(konfig.FYSISK, m.schema))
    del_av = rest & fys & df.step_id.astype(int).isin(set(eier_av))
    rest &= ~del_av
    # Every object the project's own rules leave out, step id -> reason, so the reports can list them.
    prosjekt_ute: dict[int, str] = {}
    # The project's excluded types (krav.yaml `ikke_telt_typer`), per type name.
    utelatt_type = {}
    if konfig.IKKE_TELT_TYPER:
        forek: dict[str, set[int]] = collections.defaultdict(set)
        for rel in f.by_type("IfcRelDefinesByType"):
            t = rel.RelatingType
            if t is not None and (t.Name or "") in konfig.IKKE_TELT_TYPER:
                forek[t.Name].update(o.id() for o in rel.RelatedObjects or [])
        for navn in konfig.IKKE_TELT_TYPER:
            treff = rest & fys & df.step_id.astype(int).isin(forek.get(navn, set()))
            utelatt_type[navn] = int(treff.sum())
            for x in df[treff].step_id:
                prosjekt_ute[int(x)] = f"{navn}: {konfig.IKKE_TELT_TYPER[navn]}"
            rest &= ~treff
    # The project's excluded property values (krav.yaml `ikke_telt_verdi`), per «pset.egenskap».
    utelatt_verdi: dict[str, int] = {}
    if konfig.IKKE_TELT_VERDI:
        ute: set[int] = set()
        for x in df[rest & fys].step_id:
            r = konfig.utelatt_verdi(f.by_id(int(x)))
            if r:
                ute.add(int(x))
                nokkel = f"{r['pset']}.{r['egenskap']}"
                utelatt_verdi[nokkel] = utelatt_verdi.get(nokkel, 0) + 1
                prosjekt_ute[int(x)] = r["grunn"]
        rest &= ~df.step_id.astype(int).isin(ute)
    # The copy/reference objects of model `label` by the project's marker (konfig.KOPI, edkjo
    # 2026-11-27): out of the counted set of every requirement, step id -> marker value. Not listed
    # with the objects the project leaves out: the Kopiobjekt requirement reports their count.
    kopier: dict[int, str] = {}
    if konfig.KOPI:
        for x in df[rest & fys].step_id:
            v = konfig.kopi_verdi(f.by_id(int(x)))
            if konfig.er_kopi(v, label):
                kopier[int(x)] = v
        rest &= ~df.step_id.astype(int).isin(set(kopier))
    ids = [int(x) for x in df[rest & fys & df.has_body].step_id]
    body = {int(x) for x in df[df.has_body].step_id}

    def flate_3d(i: int) -> bool:
        r = getattr(f.by_id(i), "Representation", None)
        return r is not None and r.is_a("IfcProductRepresentation") and any(
            _rep_flate(sr) for sr in (r.Representations or []))

    def del_3d(i: int, dybde: int = 0) -> bool:
        """A part below owner `i` has 3D geometry (a body or a 3D 'Surface'), at any depth."""
        return dybde < 16 and any(d in body or flate_3d(d) or del_3d(d, dybde + 1) for d in deler.get(i, []))

    # No body, but a 3D 'Surface' representation (`_rep_flate`): counted too. No body of its own but
    # parts with 3D geometry: the owner of an assembly, counted.
    flate, sammensatt = [], []
    for x in df[rest & fys & ~df.has_body].step_id:
        if flate_3d(int(x)):
            flate.append(int(x))
        elif del_3d(int(x)):
            sammensatt.append(int(x))
    ids = sorted(ids + flate + sammensatt)
    grunnlag = f"ifcfast {ifcfast.__version__} has_body, {konfig.FYSISK} uten {', '.join(konfig.IKKE_TELT)}"
    if konfig.DEL_AV:
        grunnlag += f" og deler av {', '.join(konfig.DEL_AV)} (IfcRelAggregates)"
        if konfig.SOM_DEL:
            grunnlag += f", men {', '.join(konfig.SOM_DEL)} telles også som del"
    if konfig.IKKE_TELT_TYPER:
        grunnlag += f", uten typene {', '.join(konfig.IKKE_TELT_TYPER)} (prosjektet)"
    for r in konfig.IKKE_TELT_VERDI:
        grunnlag += f", uten {r['pset']}.{r['egenskap']} = {'/'.join(r['verdier'])} (prosjektet)"
    if konfig.KOPI:
        st = konfig.KOPI["sted"]
        grunnlag += (f", uten kopiobjekter ({st.get('pset') or st.get('pset_monster')}."
                     f"{st.get('egenskap') or st.get('egenskap_monster')}, prosjektet)")
    if flate:
        grunnlag += f", pluss {len(flate)} uten Body med 3D 'Surface'"
    if sammensatt:
        grunnlag += f", pluss {len(sammensatt)} sammensatte med 3D i delene"
    info = {"grunnlag": grunnlag,
            "rader": int(len(df)), "utelatt_klasse": utelatt_klasse,
            "del_av": int(del_av.sum()),
            "utelatt_type": utelatt_type,
            "utelatt_verdi": utelatt_verdi,
            "prosjekt_ute": prosjekt_ute,
            # the copy/reference objects (konfig.KOPI), step id -> marker value
            "kopier": kopier,
            "ikke_fysisk": int((rest & ~fys).sum()),
            "uten_3d": int((rest & fys & ~df.has_body).sum()) - len(flate) - len(sammensatt),
            "rad_ids": set(int(x) for x in df.step_id),
            # the counted products whose only 3D geometry is a 'Surface' (blokkdata body_geometri)
            "flate": set(flate),
            # the counted owners whose 3D geometry is in their parts only
            "sammensatt": set(sammensatt),
            # every part left out, step id -> its owner's step id
            "eier_av": eier_av}
    return ids, info


def prosjektinfo(psets: dict, navn: str) -> dict:
    """The properties of the set `navn`, matched without spaces and case; {} when absent."""
    n = navn.replace(" ", "").lower()
    for k, v in psets.items():
        if k.replace(" ", "").lower() == n:
            return v
    return {}


def hent(pi: dict, navn: str):
    """Property value, tolerant of spacing/case in the name («Kopi objekt» vs «KopiObjekt»)."""
    n = navn.replace(" ", "").lower()
    for k, v in pi.items():
        if k.replace(" ", "").lower() == n:
            return v
    return None


def finnes_nokkel(pi: dict, navn: str) -> bool:
    """The property key is present on the object, whatever its value -- blank included.

    hent() cannot answer this: it returns None both for an absent property and for one that
    is present with no value. Absent is «mangler», present-but-unusable is «avvik», and the
    report has to keep them apart."""
    n = navn.replace(" ", "").lower()
    return any(k.replace(" ", "").lower() == n for k in pi)


def kontroll(label: str, sti: Path, ps: dict | None, fagkoder: list[str], rot: Path | None = None) -> dict:
    f = ifcopenshell.open(str(sti))
    h = f.header
    ut: dict = {"label": label, "fil": sti.name, "sha256": sha(sti), "bytes": sti.stat().st_size,
                "schema": f.schema, "mvd": (h.file_description.description or ("",))[0][:80],
                "eksportert": h.file_name.time_stamp, "system": h.file_name.originating_system,
                "klasser": {}, "sjekk": {}, "verdier": {}, "funn": []}
    produkter = f.by_type("IfcProduct")
    ids, info = telte(sti, f, label)
    elementer: list = [f.by_id(i) for i in ids]
    n = len(elementer)
    ut["n"] = n
    ut["ikke_telt"] = len(produkter) - n
    ut["ikke_telt_grunn"] = {**{k: v for k, v in info["utelatt_klasse"].items() if v},
                             **({"del_av_element": info["del_av"]} if info["del_av"] else {}),
                             **{f"type:{k}": v for k, v in info["utelatt_type"].items() if v},
                             **{f"verdi:{k}": v for k, v in info["utelatt_verdi"].items() if v},
                             **({"kopiobjekt": len(info["kopier"])} if info["kopier"] else {}),
                             "ikke_fysisk": info["ikke_fysisk"], "uten_3d": info["uten_3d"],
                             "romlig_struktur": len(produkter) - info["rader"]}
    ut["tellegrunnlag"] = info["grunnlag"]
    # Products ifcfast has no row for, beyond the spatial structure it keeps in its own tables.
    # Any class here would be missing from every requirement (the ifcfast #201 failure), so the
    # run stops rather than report a smaller counted set.
    utenfor = collections.Counter(p.is_a() for p in produkter if p.id() not in info["rad_ids"]
                                  and not p.is_a("IfcSite") and not p.is_a("IfcBuilding")
                                  and not p.is_a("IfcBuildingStorey"))
    if utenfor:
        raise SystemExit(f"FEIL: {label}: IfcProduct uten rad i ifcfast: {dict(utenfor)}")
    egenskaper = regler(ps, rot)
    regel = {e["navn"]: e for e in egenskaper}
    kopi_navn = konfig.psett_egenskap(ps, "fagkode")
    type_navn = konfig.psett_egenskap(ps, "lik_typenavn")
    navnedel = str((ps or {}).get("navnedel") or "").lower()
    treff = collections.Counter()
    per_klasse: dict = collections.defaultdict(collections.Counter)
    verdier = {e["navn"]: collections.Counter() for e in egenskaper if e["samle"]}
    # Alongside sjekk (valid values): does the key exist at all, and is it filled in.
    finnes = collections.Counter()
    utfylt = collections.Counter()
    avvik = {e["navn"]: collections.Counter() for e in egenskaper}
    psetnavn = collections.Counter()
    guids = collections.Counter(e.GlobalId for e in elementer)
    guid_kopi: dict[str, str] = {}
    par = collections.Counter()  # (IfcTypeObject.Name, lik_typenavn value) -> elements, for the 1:1 check
    upar = collections.Counter()
    typebruk = collections.Counter()  # IfcTypeObject -> instances, for instances per type
    hierarki = collections.Counter()  # where in the spatial tree the elements hang
    for e in elementer:
        kl = e.is_a()
        per_klasse[kl]["n"] += 1
        psets = ue.get_psets(e) or {}
        for k in psets:
            if navnedel and navnedel in k.lower():
                psetnavn[k] += 1
        t = ue.get_type(e)
        type_name = (t.Name or "").strip() if t is not None else ""
        if t is not None:
            treff["Typet"] += 1
            per_klasse[kl]["Typet"] += 1
            typebruk[t.GlobalId] += 1
        if type_name:
            treff["Type"] += 1
            per_klasse[kl]["Type"] += 1
        plass = i_hierarkiet(e)
        hierarki[plass] += 1
        if plass == "etasje":
            treff["Plassert i etasje"] += 1
            per_klasse[kl]["Plassert i etasje"] += 1
        pi = prosjektinfo(psets, ps["navn"]) if ps else {}
        if pi:
            treff[ps["navn"]] += 1
            per_klasse[kl][ps["navn"]] += 1
        egen_type = ""
        for navn in regel:
            v = hent(pi, navn)
            s = str(v).strip() if v not in (None, "") else ""
            har = finnes_nokkel(pi, navn)
            if har:
                finnes[navn] += 1
                if s:
                    utfylt[navn] += 1
            if navn in verdier:
                verdier[navn][s or "(tom)"] += 1
            # lik_typenavn: same string as IfcTypeObject.Name (IfcRoot.Name), not merely non-empty.
            r = regel[navn]
            if r["monster"] is not None or r["godtatte"] is not None:
                ok = (bool(s) and (r["monster"] is None
                                   or r["monster"].match(konfig.les_kode(s, r.get("kodetabell"))) is not None)
                      and (r["godtatte"] is None or konfig.i_kodetabell(s, r["godtatte"], r.get("kodetabell"))))
            elif r["lik_typenavn"]:
                egen_type = s
                ok = bool(s) and bool(type_name) and s == type_name
            else:
                ok = bool(s)
            if ok:
                treff[navn] += 1
                per_klasse[kl][navn] += 1
            elif har and s:
                avvik[navn][s] += 1
        qto = [v for k, v in psets.items() if "Quantities" in k or k.lower().startswith("qto")]
        harvol = any("NetVolume" in q for q in qto) or any("GrossVolume" in q for q in qto)
        harflate = any(any(x in q for x in ("NetSideArea", "NetArea", "GrossSideArea", "GrossArea", "Length", "NetFootprintArea")) for q in qto)
        if harvol and harflate:
            treff["Mengdesett"] += 1
            per_klasse[kl]["Mengdesett"] += 1
        mat = ue.get_material(e)
        if mat is not None:
            treff["Materiale"] += 1
            per_klasse[kl]["Materiale"] += 1
            if mat.is_a("IfcMaterialLayerSetUsage") or mat.is_a("IfcMaterialLayerSet"):
                treff["Materiale_lag"] += 1
        kopi_v = hent(pi, kopi_navn) if kopi_navn else None
        guid_kopi[e.GlobalId] = str(kopi_v).strip() if kopi_v not in (None, "") else ""
        if type_navn is None:
            pass   # no type property configured: no Type 1:1 pairing
        elif type_name and egen_type:
            par[(type_name, egen_type)] += 1
        elif not type_name and not egen_type:
            upar["begge"] += 1
        else:
            upar["uten_verdi" if type_name else "uten_typenavn"] += 1
    dup = sum(c - 1 for c in guids.values() if c > 1)
    treff["GUID unik"] = n - dup
    ut["klasser"] = {k: dict(v) for k, v in sorted(per_klasse.items(), key=lambda x: -x[1]["n"])}
    ut["sjekk"] = {navn: treff.get(navn, 0) for navn, _ in sjekker(ps)}
    ut["sjekk"]["Materiale_lag"] = treff.get("Materiale_lag", 0)
    ut["verdier"] = {k: dict(v.most_common(12)) for k, v in verdier.items()}
    ut["finnes"] = {navn: finnes.get(navn, 0) for navn in regel}
    ut["utfylt"] = {navn: utfylt.get(navn, 0) for navn in regel}
    # The single most common value that exists but does not satisfy the rule, so the report can
    # name what is actually in the file instead of showing a bare 0 %.
    ut["vanligste_avvik"] = {navn: (list(c.most_common(1)[0]) if c else None) for navn, c in avvik.items()}
    ut["psetnavn"] = dict(psetnavn)
    ut["dupliserte_guid"] = dup
    ut["guid_kopi"] = guid_kopi
    ut["type_1til1"] = en_til_en(par, upar)
    ut["sjekk_versjon"] = SJEKK_VERSJON
    ut["konfig"] = konfig_nokkel(ps, fagkoder, rot)
    ut["hierarki"] = dict(hierarki)
    en_instans = sum(1 for c in typebruk.values() if c == 1)
    ut["typebruk"] = {"typer": len(typebruk), "instanser": sum(typebruk.values()),
                      "per_type": round(sum(typebruk.values()) / len(typebruk), 1) if typebruk else None,
                      "en_instans": en_instans,
                      "en_instans_andel": round(100 * en_instans / len(typebruk), 1) if typebruk else None}
    return ut


def en_til_en(par: collections.Counter, upar: collections.Counter, maks: int | None = 12) -> dict:
    """Cardinality between IfcTypeObject.Name and the project's type property (rule lik_typenavn),
    both directions.

    Aggregating on type only holds when each type name carries exactly one value
    (otherwise: splitt) and each value belongs to exactly one type name (otherwise: samling).
    Only elements that carry both sides can be paired; the rest are counted, never assumed 1:1.
    Grouping is case- and whitespace-insensitive, so «Vegg 200» and «vegg 200» are one name and
    the difference is reported as skrivemåte rather than as two names.
    `maks` caps the listed breaches (data.json keeps 12); None keeps every one, for the workbook.
    """
    def retning(fra: int, til: int) -> tuple[list, int, int]:
        kart: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        vist: dict[str, str] = {}
        for (a, b), antall in par.items():
            k = (a, b)[fra].strip().lower()
            vist.setdefault(k, (a, b)[fra])
            kart[k][(a, b)[til]] += antall
        brudd, skrivemate = [], 0
        for k, c in kart.items():
            if len(c) == 1:
                continue
            if len({x.strip().lower() for x in c}) == 1:
                skrivemate += 1
            brudd.append({"nokkel": vist[k], "motparter": dict(c.most_common()),
                          "objekter": sum(c.values()),
                          "kun_skrivemate": len({x.strip().lower() for x in c}) == 1})
        brudd.sort(key=lambda b: -b["objekter"])
        return brudd, len(kart), skrivemate

    splitt, typenavn, splitt_skrivemate = retning(0, 1)
    samling, verdier, samling_skrivemate = retning(1, 0)
    rene = typenavn - len(splitt)
    return {"parret": sum(par.values()), "typenavn": typenavn, "verdier": verdier,
            "splitt": splitt[:maks], "samling": samling[:maks],
            "splitt_n": len(splitt), "samling_n": len(samling),
            "splitt_skrivemate": splitt_skrivemate, "samling_skrivemate": samling_skrivemate,
            "rene_typenavn": rene, "uten_verdi": upar["uten_verdi"],
            "uten_typenavn": upar["uten_typenavn"], "mangler_begge": upar["begge"]}


def i_hierarkiet(e) -> str:
    """Where the element hangs in the spatial tree: etasje, bygg, tomt, rom or ingen.

    get_container climbs aggregation, so a part of an assembly inherits its parent's container.
    An IfcSpace is resolved to the storey it belongs to; a space is a place, not a level.
    «bygg» and «tomt» are the fork: the element is in the model's tree, but not on a storey.
    """
    c = ue.get_container(e)
    if c is None:
        return "ingen"
    if c.is_a("IfcSpace"):
        opp = ue.get_aggregate(c)
        return "etasje" if opp is not None and opp.is_a("IfcBuildingStorey") else "rom"
    if c.is_a("IfcBuildingStorey"):
        return "etasje"
    if c.is_a("IfcBuilding"):
        return "bygg"
    if c.is_a("IfcSite"):
        return "tomt"
    return "annet"


def andel(r: dict, navn: str) -> float:
    return (r["sjekk"].get(navn, 0) / r["n"]) if r["n"] else 0.0


def status(a: float) -> str:
    return "ok" if a >= 0.999 else "delvis" if a > 0 else "mangler"


def skriv(resultater: list, dato: str, ut: Path, kode: str, ps: dict | None) -> None:
    liste = sjekker(ps)
    type_navn = konfig.psett_egenskap(ps, "lik_typenavn")
    ut.mkdir(parents=True, exist_ok=True)
    xlsx = ut / f"{kode}_BEP-egenskapskontroll_{dato}.xlsx"
    md = ut / f"{kode}_BEP-egenskapskontroll_{dato}.md"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sammendrag"
    hdr = ["Modell", "Fag", "Versjon", "Elementer telt"] + [s for s, _ in liste]
    ws.append(hdr)
    for c in ws[1]:
        c.fill, c.font, c.alignment = HODE, HODE_FONT, Alignment(wrap_text=True, vertical="center")
    for r in resultater:
        fag, ver = r["firma"], r["versjon"]
        row = [r["label"], fag, ver, r["n"]] + [round(andel(r, s) * 100, 1) for s, _ in liste]
        ws.append(row)
        for i, (s, _) in enumerate(liste, start=5):
            cell = ws.cell(row=ws.max_row, column=i)
            cell.fill = PatternFill("solid", fgColor=FYLL[status(andel(r, s))])
            cell.number_format = "0.0"
    ws.append([])
    ws.append(["Tall er prosent av telte objekter (fysiske objekter med 3D-geometri, se «Telte objekter»). Grønn = 100 %, gul = delvis, rød = 0."])
    ws.append(["Krav", *[f"{s}: {k}" for s, k in liste]])
    ws.freeze_panes = "E2"
    for i in range(1, len(hdr) + 1):
        ws.column_dimensions[get_column_letter(i)].width = 16
    ws.column_dimensions["A"].width = 20
    # per model: per class
    for r in resultater:
        w2 = wb.create_sheet(r["label"][:28])
        hdr2 = ["IFC-klasse", "n"] + [s for s, _ in liste if s != "GUID unik"]
        w2.append(hdr2)
        for c in w2[1]:
            c.fill, c.font = HODE, HODE_FONT
        for kl, d in r["klasser"].items():
            w2.append([kl, d["n"]] + [round(100 * d.get(s, 0) / d["n"], 1) for s in hdr2[2:]])
            for i, s in enumerate(hdr2[2:], start=3):
                a = d.get(s, 0) / d["n"]
                w2.cell(row=w2.max_row, column=i).fill = PatternFill("solid", fgColor=FYLL[status(a)])
        w2.append([])
        w2.append(["Verdier"])
        for navn, vals in r["verdier"].items():
            w2.append([navn] + [f"{k}: {v}" for k, v in vals.items()])
        w2.append(["Pset-navn funnet"] + [f"{k}: {v}" for k, v in r["psetnavn"].items()])
        k1 = r.get("type_1til1") or {}
        if type_navn:
            w2.append([])
            w2.append(["Type 1:1", f"typenavn {k1.get('typenavn', 0)}", f"{type_navn} {k1.get('verdier', 0)}",
                       f"splitt {k1.get('splitt_n', 0)}", f"samling {k1.get('samling_n', 0)}",
                       f"parret {k1.get('parret', 0)}", f"uten {type_navn} {k1.get('uten_verdi', 0)}",
                       f"uten typenavn {k1.get('uten_typenavn', 0)}"])
        for retning, nokkel in (("ett typenavn, flere verdier", "splitt"),
                                ("én verdi, flere typenavn", "samling")):
            for b in (k1.get(nokkel, []) if type_navn else []):
                w2.append([retning, b["nokkel"], b["objekter"],
                           " | ".join(f"{v} ×{n}" for v, n in b["motparter"].items())])
        w2.append(["Fil", r["fil"], "sha256", r["sha256"], "schema", r["schema"], "eksportert", r["eksportert"], r["system"]])
        w2.freeze_panes = "C2"
        w2.auto_filter.ref = f"A1:{get_column_letter(len(hdr2))}{len(r['klasser']) + 1}"
        for i in range(1, len(hdr2) + 1):
            w2.column_dimensions[get_column_letter(i)].width = 15
        w2.column_dimensions["A"].width = 26
    wb.save(xlsx)

    L = [f"# BEP-egenskapskontroll {dato}", "",
         "Telte objekter: fysiske objekter med 3D-geometri (IfcElement uten åpninger, virtuelle og geografiske elementer og deler). Prosent = andel av telte objekter som oppfyller kravet.", "",
         "| Krav | " + " | ".join(r["label"].replace(f"{kode}_", "") for r in resultater) + " |",
         "|---|" + "--:|" * len(resultater)]
    for s, _ in liste:
        L.append(f"| {s} | " + " | ".join(f"{andel(r, s) * 100:.0f} %" for r in resultater) + " |")
    L.append("| Elementer telt | " + " | ".join(str(r["n"]) for r in resultater) + " |")
    L += ["", "## Verdier", ""]
    telles = [e["navn"] for e in (ps or {}).get("egenskaper") or [] if e["samle"]]
    for r in resultater:
        for navn in telles:
            v = r["verdier"].get(navn, {})
            L.append(f"- {r['label']} {navn}: " + ", ".join(f"{k} ×{n}" for k, n in v.items()))
    if type_navn:
        L += ["", "## Type 1:1", "",
              f"Ett IfcTypeObject.Name skal bære én {type_navn}-verdi, og én verdi skal høre til ett typenavn.", "",
              f"| Modell | Typenavn | {type_navn}-verdier | Ett navn, flere verdier | Én verdi, flere navn | Parret | Uten {type_navn} |",
              "|---|--:|--:|--:|--:|--:|--:|"]
    for r in (resultater if type_navn else []):
        k = r.get("type_1til1") or {}
        L.append(f"| {r['label']} | {k.get('typenavn', 0)} | {k.get('verdier', 0)} | "
                 f"{k.get('splitt_n', 0)} | {k.get('samling_n', 0)} | {k.get('parret', 0)} | "
                 f"{k.get('uten_verdi', 0)} |")
    L.append("")
    for r in (resultater if type_navn else []):
        k = r.get("type_1til1") or {}
        for retning, nokkel in (("flere verdier", "splitt"), ("flere typenavn", "samling")):
            for b in k.get(nokkel, [])[:5]:
                mot = list(b["motparter"].items())
                tekst = ", ".join(f"{v} ×{n}" for v, n in mot[:8])
                if len(mot) > 8:
                    tekst += f" … (+{len(mot) - 8}, se regnearket)"
                L.append(f"- {r['label']} {retning}: {b['nokkel']} → {tekst}")
    L += ["", "## Filer", "", "| Modell | Fil | sha256 | Schema | Eksportert | System |", "|---|---|---|---|---|---|"]
    for r in resultater:
        L.append(f"| {r['label']} | {r['fil']} | {r['sha256']} | {r['schema']} | {r['eksportert']} | {r['system'][:50]} |")
    md.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(xlsx)
    print(md)


def kjør(prosjekt: Path, runde_sti: Path, cache: Path, ut: Path, ifc: Path | None = None,
         valgte: list[str] | None = None, ny: bool = False) -> int:
    y = yaml.safe_load(prosjekt.read_text(encoding="utf-8"))
    konfig.sett_omfang(y)
    kode = y["prosjekt"]["kode"]
    ps = konfig.egenskapskontroll(y)
    fagkoder = [str(f) for f in y.get("fagkoder") or []]
    rot = prosjekt.resolve().parent
    nokkel = konfig_nokkel(ps, fagkoder, rot)
    runde = les_runde(runde_sti, prosjekt.resolve().parent, ifc)
    dato = runde["dato"]
    tmp = cache / "bep" / dato
    tmp.mkdir(parents=True, exist_ok=True)
    valgte = valgte or []
    modeller = [m for m in runde["modeller"] if not valgte or m["label"] in valgte]
    ukjent = set(valgte) - {m["label"] for m in runde["modeller"]}
    if ukjent:
        raise SystemExit(f"ukjent modell i runde {dato}: {', '.join(sorted(ukjent))}")
    print(f"runde {dato} ({runde['_cfg']}), {len(modeller)} modeller")
    resultater = []
    for m in modeller:
        label, sti = m["label"], m["sti"]
        cachefil = tmp / f"{label}.json"
        if cachefil.exists() and not ny:
            r = json.loads(cachefil.read_text(encoding="utf-8"))
            if (r.get("sha256") == sha(sti) and r.get("sjekk_versjon") == SJEKK_VERSJON
                    and r.get("konfig") == nokkel):
                r["firma"], r["versjon"], r["lastet_opp"] = m["firma"], m["versjon"], m["lastet_opp"]
                resultater.append(r)
                print(f"{label}: fra cache")
                continue
        print(f"{label}: leser {sti.name} ({sti.stat().st_size / 1e6:.1f} MB)")
        r = kontroll(label, sti, ps, fagkoder, rot)
        if r["sha256"] != m["sha16"]:
            print(f"   NB: sha256[:16] {r['sha256']} != konfig {m['sha16']}")
        r["firma"], r["versjon"], r["lastet_opp"] = m["firma"], m["versjon"], m["lastet_opp"]
        cachefil.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        resultater.append(r)
        print("   " + ", ".join(f"{s} {andel(r, s) * 100:.0f}%" for s, _ in sjekker(ps)))
    (tmp / "data.json").write_text(json.dumps(resultater, ensure_ascii=False, indent=1), encoding="utf-8")
    print(tmp / "data.json")
    skriv(resultater, dato, ut, kode, ps)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    stier.argumenter(ap)
    ap.add_argument("--ifc", type=Path, metavar="DIR", help="IFC folder of the round (replaces the round's `kilde`)")
    ap.add_argument("--ny", action="store_true", help="ignore the cache")
    ap.add_argument("modeller", nargs="*")
    a = ap.parse_args()
    return kjør(a.prosjekt, a.runde, a.cache, a.ut, a.ifc, a.modeller, a.ny)


if __name__ == "__main__":
    raise SystemExit(main())
