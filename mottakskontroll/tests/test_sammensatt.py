"""Assemblies and their parts (ifc-check #21, 2026-12-01).

    python -m pytest mottakskontroll/tests -q

One synthetic IFC4 file, exported "by Revit" (header), on one storey:
    CW  IfcCurtainWall, typed, no body       parts: 2 IfcPlate (body, material), 1 IfcMember
                                             (body, no material), 1 IfcDoor (body), 1 IfcWindow (body)
    EA  IfcElementAssembly, untyped, no body parts: 2 IfcBeam (body, material)
    W   IfcWall, typed, body, material       no parts
The model, its objects and the values are made up for the test; no project data.

Expected:
  - counted: CW, EA, W, the door and the window (doors and windows are objects of their own also as
    parts, `telt_som_del`); the plates, the member and the beams are parts, not counted.
  - CW's material is read on its parts: one part has none, so CW misses Material, with the count.
  - EA has no type: the Typeobjekt finding carries the exporter reason, not a plain «mangler».
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml

HER = Path(__file__).resolve().parent
sys.path.insert(0, str(HER.parent))

import bep_egenskapskontroll as B  # noqa: E402
import blokkdata  # noqa: E402
import konfig  # noqa: E402


@pytest.fixture(scope="module")
def arbeid() -> Path:
    d = HER / "_tmp_sammensatt"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    return d


@pytest.fixture(scope="module")
def ifc(arbeid: Path) -> Path:
    import ifcopenshell.api as api
    f = api.run("project.create_file", version="IFC4")
    f.header.file_name.originating_system = "Autodesk Revit 2026 (ENU)"
    prj = api.run("root.create_entity", f, ifc_class="IfcProject", name="T")
    api.run("unit.assign_unit", f)
    ctx = api.run("context.add_context", f, context_type="Model")
    body = api.run("context.add_context", f, context_type="Model", context_identifier="Body",
                   target_view="MODEL_VIEW", parent=ctx)
    site = api.run("root.create_entity", f, ifc_class="IfcSite", name="S")
    bygg = api.run("root.create_entity", f, ifc_class="IfcBuilding", name="B")
    et = api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="E1")
    et.Elevation = 0.0
    api.run("aggregate.assign_object", f, relating_object=prj, products=[site])
    api.run("aggregate.assign_object", f, relating_object=site, products=[bygg])
    api.run("aggregate.assign_object", f, relating_object=bygg, products=[et])
    glass = api.run("material.add_material", f, name="Glass")
    stål = api.run("material.add_material", f, name="Steel")

    def objekt(klasse: str, navn: str, kropp: bool = True, mat=None):
        o = api.run("root.create_entity", f, ifc_class=klasse, name=navn)
        if kropp:
            rep = api.run("geometry.add_wall_representation", f, context=body, length=1.0, height=1.0,
                          thickness=0.1)
            api.run("geometry.assign_representation", f, product=o, representation=rep)
        if mat is not None:
            api.run("material.assign_material", f, products=[o], material=mat)
        return o

    def typ(o, klasse: str, navn: str):
        t = api.run("root.create_entity", f, ifc_class=klasse, name=navn)
        api.run("type.assign_type", f, related_objects=[o], relating_type=t)

    cw = objekt("IfcCurtainWall", "CW", kropp=False)
    typ(cw, "IfcCurtainWallType", "AGZ-001")
    deler_cw = [objekt("IfcPlate", "P1", mat=glass), objekt("IfcPlate", "P2", mat=glass),
                objekt("IfcMember", "M1"), objekt("IfcDoor", "D1"), objekt("IfcWindow", "V1")]
    typ(deler_cw[3], "IfcDoorType", "DIZ-001")
    typ(deler_cw[4], "IfcWindowType", "DVZ-001")
    api.run("aggregate.assign_object", f, relating_object=cw, products=deler_cw)
    ea = objekt("IfcElementAssembly", "Structural Beam System", kropp=False)
    api.run("aggregate.assign_object", f, relating_object=ea,
            products=[objekt("IfcBeam", "B1", mat=stål), objekt("IfcBeam", "B2", mat=stål)])
    w = objekt("IfcWall", "W", mat=stål)
    typ(w, "IfcWallType", "AVD-001")
    api.run("spatial.assign_container", f, products=[cw, ea, w], relating_structure=et)
    sti = arbeid / "T_ARK.ifc"
    f.write(str(sti))
    return sti


def krav(arbeid: Path) -> Path:
    y = {"prosjekt": {"kode": "T", "navn": "T"}, "fagkoder": ["ARK"],
         "modeller": {"T_ARK": {"fagkode": "ARK"}},
         "krav": [], "kpi": [], "bruk": [], "forventet": {}}
    sti = arbeid / "krav.yaml"
    sti.write_text(yaml.safe_dump(y, allow_unicode=True), encoding="utf-8")
    return sti


def test_deler_og_eier(ifc):
    import ifcopenshell
    f = ifcopenshell.open(str(ifc))
    cw = f.by_type("IfcCurtainWall")[0]
    assert sorted(p.Name for p in konfig.deler(cw)) == ["M1", "P1", "P2"]     # door and window are not parts
    assert konfig.eier(f.by_type("IfcDoor")[0]) is None
    assert konfig.eier(f.by_type("IfcPlate")[0]) == cw
    assert konfig.deler(f.by_type("IfcWall")[0]) == []


def test_telte(ifc):
    import ifcopenshell
    f = ifcopenshell.open(str(ifc))
    ids, info = B.telte(ifc, f, "T_ARK")
    navn = sorted(f.by_id(i).Name for i in ids)
    assert navn == ["CW", "D1", "Structural Beam System", "V1", "W"]
    assert info["del_av"] == 5                                                 # P1, P2, M1, B1, B2


def test_maal(arbeid, ifc):
    reg = blokkdata.les_register(krav(arbeid))
    bd = blokkdata.mål("T_ARK", ifc, reg)
    funn = bd["funn"]
    navn = {g: v[1] for g, v in bd["objekter"].items()}
    # the untyped Revit assembly: the exporter reason
    ty = {navn[g]: a for g, _, a in funn.get("typeobjekt", [])}
    assert ty == {"Structural Beam System": "eksport_uten_type"}
    # Material on the curtain wall read on its parts: one of three has none
    mat = {navn[g]: (v, a) for g, v, a in funn.get("materiale", [])}
    assert mat["CW"] == ("1 av 3 deler uten materiale", "mangler")
    # the beam assembly takes its material from its beams, all of which carry one
    assert "Structural Beam System" not in mat
