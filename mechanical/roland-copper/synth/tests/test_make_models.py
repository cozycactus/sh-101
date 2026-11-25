"""tools/make_models.py: own coloured STEP models of the orig-board parts (Task 13b-models, 25.11.2026).
Pure Python (no KiCad, no FreeCAD): the committed files models-fit/*.step are parsed as text."""
import hashlib
import json
import math
import pathlib
import re
import sys

import pytest

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN / "tools"))
import make_models as mm  # noqa: E402

CFG = json.load(open(SYN / "data" / "model_fit.json"))["profiles"]
FIT = SYN / "models-fit"
MAN = json.load(open(FIT / "manifest.json"))
TABLE = {"synth": ["RV3", "RV6", "RV7", "RV2", "RV4", "RV8"], "control": ["S1", "C61"]}


def test_config_refs_unique_and_complete():
    for prof, refs in TABLE.items():
        got = [j["ref"] for j in CFG[prof]["generic"]]
        assert sorted(got) == sorted(refs)
        assert len(got) == len(set(got))
        for j in CFG[prof]["generic"]:
            assert j["kind"] in mm.KINDS
    # a part is fitted by fit_models.py OR given its own model, never both
    for prof in CFG:
        fitted = set(CFG[prof].get("two_lead", [])) | {j["ref"] for j in CFG[prof].get("inline", [])} | {j["ref"] for j in CFG[prof].get("model_swap", [])}
        assert not fitted & {j["ref"] for j in CFG[prof]["generic"]}


def test_manifest_matches_files():
    keys = [(p["profile"], p["ref"]) for p in MAN["parts"]]
    assert len(keys) == len(set(keys)) == 8
    for p in MAN["parts"]:
        f = FIT / p["file"]
        assert f.exists(), p["file"]
        data = f.read_bytes()
        assert hashlib.sha256(data).hexdigest() == p["sha256"]
        assert len(data) < 130_000      # the S1 housing of our SPDT model alone is ~85 kB of STEP text
        assert p["file"] == f"{p['profile']}_{p['ref']}_{p['kind']}.step"
        assert p["generic"] is True and p["source"] and p["pins"]
    assert {p["file"] for p in MAN["parts"]} == {f.name for f in FIT.glob("*.step")}


@pytest.mark.parametrize("part", MAN["parts"], ids=lambda p: p["ref"])
def test_step_solids_and_colours(part):
    txt = (FIT / part["file"]).read_text()
    rep = mm.step_report(txt)
    assert len(rep["solids"]) == rep["styled_items"] == len(rep["styled"]) == len(part["solids"])
    assert set(rep["solids"]) == {s["name"] for s in part["solids"]}
    for s in part["solids"]:
        rgb = rep["styled"][rep["solids"][s["name"]]]
        assert all(0.0 <= c <= 1.0 for c in rgb)
        assert rgb == pytest.approx(s["rgb"], abs=1e-4)
    assert len({tuple(v) for v in rep["styled"].values()}) >= 2          # more than one colour


def _points(st, root):
    """CARTESIAN_POINTs of vertices, and centres of circles, reachable from a solid"""
    seen, stack, verts, circles = set(), [root], [], []
    while stack:
        i = stack.pop()
        if i in seen:
            continue
        seen.add(i)
        t, a = st[i]
        if t == "VERTEX_POINT":
            stack += mm._refs(a)
        elif t == "CARTESIAN_POINT":
            nums = [float(x) for x in re.findall(r"[-+]?\d+\.?\d*(?:[eE][-+]?\d+)?", a.split(",", 1)[1])]
            verts.append(tuple(nums))
        elif t == "CIRCLE":
            ax = st[mm._refs(a)[0]]
            circles.append(st[mm._refs(ax[1])[0]])
            stack += mm._refs(a)
        else:
            stack += mm._refs(a)
    return verts, circles


def _xyz(pt):
    return tuple(float(x) for x in re.findall(r"[-+]?\d+\.?\d*(?:[eE][-+]?\d+)?", pt[1].split(",", 1)[1]))


@pytest.mark.parametrize("part", MAN["parts"], ids=lambda p: p["ref"])
def test_leads_stand_at_the_manifest_positions(part):
    """every lead of the manifest is a solid of the file whose section at z = -1 sits at the lead position (manifest, from the FreeCAD
    re-import) and whose own geometry in the STEP text (circle centres / vertices) agrees; the tip reaches z = -3 (-3.835 for the switch)"""
    txt = (FIT / part["file"]).read_text()
    st = mm.split_statements(txt)
    names = mm.brep_names(txt)
    for pin in part["pins"]:
        sec = part["lead_sections"][pin["name"]]
        assert math.hypot(sec[0] - pin["x"], sec[1] - pin["y"]) <= 0.02
        cand = [n for n in names if n in (f"pin_{pin['name']}", f"terminal_{pin['name']}", f"lead_{part['pins'].index(pin) + 1}")]
        assert len(cand) == 1, (pin, sorted(names))
        verts, circles = _points(st, names[cand[0]])
        zs = [v[2] for v in verts]
        assert min(zs) == pytest.approx(-3.835 if part["kind"] == "slide_switch_dpdt" else mm.Z_BOTTOM, abs=1e-3)
        centres = [_xyz(cc)[:2] for cc in circles]
        if centres:      # round lead: a circle centre at the lead position
            assert min(math.hypot(cx - pin["x"], cy - pin["y"]) for cx, cy in centres) <= 0.02
        else:            # blade: the vertices are the corners of the rectangle
            xs, ys = [v[0] for v in verts], [v[1] for v in verts]
            assert math.hypot((min(xs) + max(xs)) / 2 - pin["x"], (min(ys) + max(ys)) / 2 - pin["y"]) <= 0.02


def test_leads_are_thin_enough_for_the_holes():
    for p in MAN["parts"]:
        for s in p["solids"]:
            if s["name"].startswith(("pin_", "lead_", "terminal_")):
                bb = s["bbox"]
                assert min(bb[1] - bb[0], bb[3] - bb[2]) <= 1.3 and (bb[1] - bb[0]) <= 1.3


def test_c61_body_lies_at_2_to_13_2_mm_towards_footprint_plus_y():
    p = next(q for q in MAN["parts"] if q["ref"] == "C61")
    body = [s["bbox"] for s in p["solids"] if s["name"] in ("seal", "sleeve", "cap")]
    ymin, ymax = min(b[2] for b in body), max(b[3] for b in body)
    assert (-ymax, -ymin) == pytest.approx((2.0, 13.2), abs=0.01)     # model y = - footprint y
    assert max(b[5] for b in body) == pytest.approx(6.3, abs=0.01) and min(b[4] for b in body) == pytest.approx(0.0, abs=0.01)


# ------------------------------------------------------------------------------------------------ board text (synthetic)
FP_WITH = ('\t(footprint "T:Trim"\n\t\t(layer "F.Cu")\n\t\t(at 100 50 -90)\n\t\t(descr "text ( with paren")\n'
           '\t\t(property "Reference" "RV1"\n\t\t\t(at 0 0 0)\n\t\t\t(layer "F.SilkS")\n\t\t)\n'
           '\t\t(pad "1" thru_hole circle\n\t\t\t(at 0 0)\n\t\t\t(size 1.6 1.6)\n\t\t\t(drill 0.8)\n\t\t)\n'
           '\t\t(pad "2" thru_hole circle\n\t\t\t(at -5.08 2.54)\n\t\t\t(size 1.6 1.6)\n\t\t\t(drill 0.8)\n\t\t)\n'
           '\t\t(pad "3" thru_hole circle\n\t\t\t(at 0 5.08)\n\t\t\t(size 1.6 1.6)\n\t\t\t(drill 0.8)\n\t\t)\n'
           '\t\t(model "x/old.step"\n\t\t\t(offset\n\t\t\t\t(xyz -7.3 2.3 5)\n\t\t\t)\n\t\t\t(scale\n\t\t\t\t(xyz 1 1 1)\n\t\t\t)\n'
           '\t\t\t(rotate\n\t\t\t\t(xyz 180 0 0)\n\t\t\t)\n\t\t)\n\t)\n')
FP_NONE = FP_WITH.replace("RV1", "RV2").replace(FP_WITH[FP_WITH.index('\t\t(model'):FP_WITH.rindex("\t)\n")], "")
BOARD = "(kicad_pcb\n" + FP_WITH + FP_NONE + ")\n"


def test_edit_board_is_idempotent_and_replaces_or_adds_the_entry():
    parts = [{"ref": "RV1", "file": "synth_RV1_piher_pt10.step"}, {"ref": "RV2", "file": "synth_RV2_piher_pt10.step"}]
    once = mm.edit_board(BOARD, parts)
    assert mm.edit_board(once, parts) == once
    for ref in ("RV1", "RV2"):
        a, b = mm.fm.find_footprint(once, ref)
        fp = once[a:b]
        assert fp.count("(model ") == 1
        assert f'"{mm.MODEL_PREFIX}synth_{ref}_piher_pt10.step"' in fp
        assert mm.fm.entry_values(fp) == {"offset": (0, 0, 0), "scale": (1, 1, 1), "rotate": (0, 0, 0)}
        assert fp.rstrip().endswith(")")
    assert "old.step" not in once
    # everything outside the two model entries is unchanged
    strip = lambda t: re.sub(r"\t\t\(model .*?\n\t\t\)\n", "", t, flags=re.S)
    assert strip(once) == strip(BOARD)


def test_plan_pins_from_text_and_pad_selection():
    job = {"ref": "RV1", "kind": "piher_pt10", "variant": "V05", "pads": [0, 1, 2]}
    (pl,) = mm.plan(BOARD, "synth", [job])
    assert [(p["name"], p["x"], p["y"]) for p in pl["pins"]] == [("1", 0.0, 0.0), ("2", -5.08, -2.54), ("3", 0.0, -5.08)]
    assert pl["file"] == "synth_RV1_piher_pt10.step" and pl["params"]["row_to_wiper"] == 5.0
    with pytest.raises(ValueError):
        mm.plan(BOARD, "synth", [dict(job, pads=[0, 1])])
    with pytest.raises(ValueError, match="twice"):
        mm.plan(BOARD, "synth", [job, job])


def test_extra_hole_is_found_through_the_footprint_rotation():
    hole = ('\t(footprint "T:Hole"\n\t\t(layer "F.Cu")\n\t\t(at {x} {y})\n\t\t(property "Reference" "H1"\n\t\t\t(at 0 0 0)\n\t\t)\n'
            '\t\t(pad "1" thru_hole circle\n\t\t\t(at 0 0)\n\t\t\t(size 1.6 1.6)\n\t\t\t(drill 0.8)\n\t\t)\n\t)\n')
    # RV1 at (100, 50), rotated -90: local (0, 5.08) -> board (100 + 0*c + 5.08*s, 50 - 0*s + 5.08*c) with theta = -90 deg -> (94.92, 50)
    org = (100.0, 50.0, -90.0)
    q = mm.local_to_board(org, (0.0, 5.08))
    assert q == pytest.approx((94.92, 50.0), abs=1e-9)
    assert mm.board_to_local(org, q) == pytest.approx((0.0, 5.08), abs=1e-9)
    text = "(kicad_pcb\n" + FP_WITH + hole.format(x=q[0], y=q[1]) + ")\n"
    job = {"ref": "RV1", "kind": "piher_pt10", "variant": "V10", "pads": [0, 1], "extra_holes": [{"name": "3", "hole_of": "H1"}]}
    (pl,) = mm.plan(text, "synth", [job])
    assert pl["pins"][2]["name"] == "3"
    assert (pl["pins"][2]["x"], pl["pins"][2]["y"]) == pytest.approx((0.0, -5.08), abs=1e-5)


def test_kicad_rotation_convention_against_a_real_pad():
    # RV8 of the synth board: footprint (372.776574, 287.107488, 89.13094616), pad 2 local (10.109028, -2.619002) is the board pad (370.3112, 276.9599)
    org = (372.776574, 287.107488, 89.13094616)
    assert mm.local_to_board(org, (10.109028, -2.619002)) == pytest.approx((370.3112, 276.9599), abs=2e-3)


def test_inject_colours_roundtrip_on_a_synthetic_step():
    step = ("ISO-10303-21;\nHEADER;\nFILE_NAME('x','2000-01-01T00:00:00',('A'),(''),'','','');\nENDSEC;\nDATA;\n"
            "#1 = PRODUCT('a','a','',(#9));\n#2 = PRODUCT_DEFINITION_FORMATION('','',#1);\n#3 = PRODUCT_DEFINITION('design','',#2,#8);\n"
            "#4 = PRODUCT_DEFINITION_SHAPE('','',#3);\n#5 = SHAPE_DEFINITION_REPRESENTATION(#4,#6);\n#6 = ADVANCED_BREP_SHAPE_REPRESENTATION('',(#10,#7),#11);\n"
            "#7 = MANIFOLD_SOLID_BREP('',#12);\n#8 = PRODUCT_DEFINITION_CONTEXT('c',#11,'design');\n#9 = PRODUCT_CONTEXT('',#11,'m');\n"
            "#10 = AXIS2_PLACEMENT_3D('',#12,#12,#12);\n#11 = X('');\n#12 = Y('');\nENDSEC;\nEND-ISO-10303-21;\n")
    out = mm.fix_header(mm.inject_colours(step, {"a": (0.1, 0.2, 0.3)}))
    assert mm.inject_colours(step, {"a": (0.1, 0.2, 0.3)}).count("STYLED_ITEM") == 1
    rep = mm.step_report(out)
    assert rep["solids"] == {"a": 7} and rep["styled"] == {7: pytest.approx((0.1, 0.2, 0.3))} and rep["styled_items"] == 1
    assert mm.STEP_DATE in out
    with pytest.raises(KeyError):
        mm.inject_colours(step, {})
