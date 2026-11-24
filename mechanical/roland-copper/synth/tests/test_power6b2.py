"""Task 6b2-route: placement and routing of the 6b-2 power block on synth orig (sc.power6b2, data/power-place.json).

Fast checks on data/power-place.json; checks on the built board (work/task-6b2-route/orig) are skipped when it is not
built (python -m sc.origboard build --out work/task-6b2-route/orig)."""
import json
import pathlib
import re

import pytest
from shapely.geometry import LineString, Point, Polygon

from sc import origboard as O, power6b2 as P

SYN = pathlib.Path(__file__).resolve().parents[1]
BUILT = SYN / "work" / "task-6b2-route" / "orig"
REAL_DRU = SYN.parents[2] / "sh101-synth-rb-orig" / "sh101-synth-rb-orig.kicad_dru"


def _pp():
    return json.loads(P.POWER_PLACE.read_text())


def _need_built(*names):
    for n in names:
        if not (BUILT / n).exists():
            pytest.skip(f"not built: {BUILT / n}")


def test_all_52_parts_placed_on_f_once():
    pp = _pp()
    refs = [p["ref"] for p in pp["parts"]]
    assert sorted(refs) == sorted(P.power_refs()) and len(refs) == 52
    assert all(p["side"] == "F" and len(p["xy"]) == 2 and p["rot"] in (0, 90, 180, 270) for p in pp["parts"])
    assert {r for rs in P.MODULES.values() for r in rs} == set(refs)


def test_u204_without_thermal_vias_keeps_schematic_fpid():
    u = next(p for p in _pp()["parts"] if p["ref"] == "U204")
    assert u["lib"] == "Package_SO:HTSSOP-16-1EP_4.4x5mm_P0.65mm_EP3.4x5mm_Mask2.66x2.46mm"
    assert u["fpid"].endswith("_ThermalVias")                      # the board footprint name stays the schematic's


def test_track_widths_from_the_board_set_and_power_nets_wide():
    pp = _pp()
    rt = pp["route"]
    assert rt["tracks"], "no tracks"
    narrow = []
    for t in rt["tracks"]:
        assert t["w"] in P.WIDTHS, t
        if P.NET_W.get(t["net"], P.SIGNAL_W) >= 0.5 and not t["id"].startswith("esc-"):   # esc-: necks at DFN pins
            if t["w"] < P.POWER_MIN_W:
                narrow.append(t)
            else:
                assert t["w"] >= P.POWER_MIN_W, t
        assert len(t["pts"]) >= 2
    # R31: 0.25 mm only for the named (net, pad) pairs, one track each, ending on that pad
    assert len(narrow) <= len(P.NARROW_OK), narrow
    libs = BUILT / "libs.json"
    if not libs.exists():
        pytest.skip(f"not built: {libs}")
    facts = json.loads(libs.read_text())
    parts = {p["ref"]: p for p in pp["parts"]}
    for t in narrow:
        assert t["w"] >= 0.25, t
        ok = False
        for net, ref, num in P.NARROW_OK:
            if net != t["net"]:
                continue
            p = parts[ref]
            q = next(q for q in P.fp_pads(facts[p.get("lib") or p["fpid"]], {"xy": p["xy"], "rot": p["rot"]}) if q["num"] == num)
            ok |= any(q["poly"].buffer(1e-6).contains(Point(*e)) for e in (t["pts"][0], t["pts"][-1]))
        assert ok, t


def test_vias_and_escapes_well_formed():
    rt = _pp()["route"]
    for v in rt["vias"]:
        assert v["d"] - v["drill"] >= 2 * 0.15 - 1e-9 and v["drill"] >= 0.3 - 1e-9
    esc = [z for z in rt["zones"] if z["id"].startswith("esc-")]
    assert any(z["net"] == "GNDPWR" and z["id"] == "gnd-pour" for z in rt["zones"])
    assert all(Polygon(z["outline"]).is_valid and Polygon(z["outline"]).area > 0 for z in esc)


def test_undrilled_holes_are_bare_and_not_j_ends():
    rt = _pp()["route"]
    und = set(rt["undrilled_holes"])
    assert und, "R26: holes under the block are not drilled"
    assert not und & set(rt.get("transitions", []))


def test_hvssop_rule_only_in_generated_dru():
    r = P.dru_rules()
    assert "memberOfFootprint('U202')" in r and "memberOfFootprint('U203')" in r and "0.15mm" in r
    assert "6b2 HVSSOP" not in REAL_DRU.read_text()                # the real project rules are unchanged


def test_built_board_undrilled_holes_are_b_smd_pads():
    _need_built("orig.doc.json")
    doc = json.loads((BUILT / "orig.doc.json").read_text())
    und = set(_pp()["route"]["undrilled_holes"])
    seen = set()
    for f in doc["footprints"]:
        if f["kind"] != "hole":
            continue
        q = f["pads"][0]
        if q.get("id") in und:
            assert not q["drill"] and q["layer"] == "B.Cu" and q["d"] > 0, f
            seen.add(q["id"])
    assert seen == und
    j_ends = set()
    for t in doc["tracks"]:
        if str(t["id"]).startswith("J:"):
            j_ends |= {tuple(round(v, 2) for v in t["start"]), tuple(round(v, 2) for v in t["end"])}
    for f in doc["footprints"]:
        if f["kind"] == "hole" and f["pads"][0].get("id") in und:
            assert all(Point(*f["xy"]).distance(Point(*e)) > 0.35 for e in j_ends)


def test_built_board_has_block_copper_and_dru_rule():
    _need_built("orig.doc.json", "orig.kicad_dru")
    doc = json.loads((BUILT / "orig.doc.json").read_text())
    t6 = [t for t in doc["tracks"] if str(t["id"]).startswith("6b2:")]
    assert t6 and all(t["layer"] == "F.Cu" for t in t6)
    assert any(z.get("layer") == "F.Cu" and z["net"] == "GNDPWR" for z in doc["zones"])
    dru = (BUILT / "orig.kicad_dru").read_text()
    assert "6b2 HVSSOP-8 pin gap" in dru and "6b2 block track width" in dru      # R27: 0.25 mm only for the block
    assert "6b2 block track width" not in REAL_DRU.read_text()
    u = next(f for f in doc["footprints"] if f["ref"] == "U204")
    assert u["lib"].endswith("Mask2.66x2.46mm") and u["fpid"].endswith("_ThermalVias")


def test_built_board_power_group_clean():
    _need_built("result.json")
    res = json.loads((BUILT / "result.json").read_text())
    pw = res["drc"]["power"]
    assert pw.get("error", 0) == 0, pw
    assert res["drc"]["parity"] == 0
    # The only allowed unconnected items of the power group: the draft parts R162 and JP1 (before Task 13b; since 13b-D R162
    # stands on its Roland place -- c4180_2349 and the predicted lower hole -- and JP1 on B on Roland copper, R35 A)
    _need_built("drc-classified.json")
    items = [v for v in json.loads((BUILT / "drc-classified.json").read_text())
             if v["group"] == "power" and v["section"] == "unconnected"]
    draft = [v for v in items if any(re.search(r"\bof (R162|JP1)\b", i) for i in v["items"])]
    assert len(items) == pw.get("unconnected", 0)
    assert items == draft, [(v["place"], v["nets"], v["items"]) for v in items if v not in draft]
    assert len(draft) <= 4, draft
