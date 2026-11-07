"""Panel Task 7 (spec Amendment 2, Rulings P9-P12): 3D-printed slider caps, one outside for all 16, two bores (Bourns
PTA3043 DP blade, Bourns PTL30 lever), crush ribs, tight / loose test pieces; JLC3DP MJF PA11 rules from
panels/caps-3dp/README.md (step 1).

The design numbers come from panels/tools/printed_caps.py (pure Python, no CadQuery needed); the models it built are
measured back from the written STEP files with OCCT into panels/caps-3dp/printed_caps.json, which these tests compare
with the design and with the lever datasheets (panels/parts.json)."""
import hashlib
import json
import re
import struct
from pathlib import Path

import pytest

import printed_caps as pc
import stack

ROOT = Path(__file__).resolve().parents[2]
KNOBS = json.loads((ROOT / "panels" / "knobs.json").read_text())
PARTS = json.loads((ROOT / "panels" / "parts.json").read_text())
STACK = json.loads((ROOT / "panels" / "stack.json").read_text())
CAPS_DIR = ROOT / "panels" / "caps-3dp"
MEAS_PATH = CAPS_DIR / "printed_caps.json"
FAB = ROOT / "panels" / "sh101-panel-3u" / "fab"
KINDS = ("PTA", "PTL30")
FITS = ("nominal", "tight", "loose")
KEY = {"PTA": "slider_cap", "PTL30": "slider_cap_ptl"}
TOL = 0.02          # model read back vs design (mm)


@pytest.fixture(scope="module")
def rules():
    return pc.jlc_rules(CAPS_DIR / "README.md")


@pytest.fixture(scope="module")
def meas():
    return json.loads(MEAS_PATH.read_text())


def test_jlc_rules_read_from_the_readme(rules):
    """Step 1 numbers (JLC3DP design guideline, MJF): wall 1.2 for a ~10 mm part, thinnest part 0.8, details 0.8 x 0.8,
    +-0.3 tolerance, hole depth 3 : 1."""
    assert rules == {"wall": 1.2, "thinnest": 0.8, "detail": 0.8, "tol": 0.3, "depth_ratio": 3.0}


def test_outside_is_the_same_for_both_bores(meas):
    """16 along the travel x 10 x 11 (the 1300-F envelope, P9/P11), the line groove across the travel at mid-length, the
    full centre ridge >= 9.1 mm along the travel up to >= 10.6 mm (P11) and the low side wings - identical for both."""
    outs = [pc.design(k, f)["outside"] for k in KINDS for f in FITS]
    assert all(o == outs[0] for o in outs)
    o = outs[0]
    assert (o["L"], o["W"], o["H"]) == (16.0, 10.0, 11.0)
    assert o["ridge_l"] >= 9.1 and o["wing_roof"] < o["H"] - 4.0
    for kind in KINDS:
        m = meas["models"][kind]["measured"]
        assert m["length_y"] == pytest.approx(16.0, abs=TOL) and m["width_x"] == pytest.approx(10.0, abs=TOL)
        assert m["height"] == pytest.approx(11.0, abs=TOL) and m["z_min"] == pytest.approx(0.0, abs=TOL)
        x0, y0, z0, x1, y1, z1 = m["line_bbox"]                    # white line: across the travel (x) at mid-length
        assert (y0 + y1) / 2 == pytest.approx(0.0, abs=TOL) and y1 - y0 == pytest.approx(o["groove_w"], abs=TOL)
        assert x1 - x0 >= 0.85 * o["W"] and z1 == pytest.approx(11.0, abs=TOL)
        assert m["ridge_len_at_10_6"] >= 9.1 - TOL                 # full ridge up to 10.6
        assert m["wing_top"] == pytest.approx(o["wing_roof"], abs=TOL)
    a, b = (meas["models"][k]["measured"] for k in KINDS)
    for f in ("length_y", "width_x", "height", "line_bbox", "ridge_len_at_10_6", "wing_top", "outside_profile"):
        assert a[f] == b[f], f


def test_cap_gap_1_0_and_tops_level():
    """P10: 1.0 mm above the panel face at the nominal lever height for both levers, so the tops are level."""
    face = STACK["face"]
    assert face == pytest.approx(11.6) and pc.FACE == face
    tops = []
    for kind in KINDS:
        d = pc.design(kind)
        e = KNOBS[KEY[kind]]
        lever_top = PARTS[d["lever"]["mpn"]]["lever_top"]
        assert e["insert_depth"] == pytest.approx(d["insert_depth"]) == pytest.approx(lever_top - face - 1.0)
        assert e["slot_depth"] == pytest.approx(d["bore"]["depth"]) == pytest.approx(d["insert_depth"])   # tip bottoms
        tops.append(lever_top - e["insert_depth"] + e["h"])
    assert tops[0] == pytest.approx(tops[1]) == pytest.approx(face + 1.0 + 11.0)
    assert set(STACK["cap_gap"].values()) == {1.0}


def test_bore_follows_the_lever_datasheet(meas, rules):
    """Ribs reach onto the lever by the set interference (tight > nominal > loose >= 0); without the ribs the bore is
    wider than the lever plus the print tolerance; along the travel the bore is wider than the lever by the print
    tolerance at every depth (the stop is the bore end); the ribs sit on the lever face (PTL30: off the LED pocket)."""
    t = rules["tol"]
    for kind in KINDS:
        d = pc.design(kind)
        lv = d["lever"]
        e = PARTS[lv["mpn"]]
        assert lv["t"] == e["lever_t"] and lv["w"] == e["lever_w"] and lv["tip_w"] == e["lever_tip_w"]
        assert lv["taper_len"] == e["lever_taper_len"]
        b = d["bore"]
        assert b["w_x"] >= lv["t"] + lv["tol"] + 2 * t                     # no ribs: wider than the lever
        inter = {f: pc.design(kind, f)["ribs"]["interference"] for f in FITS}
        assert inter["tight"] > inter["nominal"] > inter["loose"] >= 0.0
        for f in FITS:
            r = pc.design(kind, f)["ribs"]
            assert r["crest_gap"] == pytest.approx(lv["t"] - r["interference"])
            assert r["crest_gap"] == pytest.approx(b["w_x"] - 2 * r["protrusion"])
        for i in range(0, 101):                                              # along the travel, every depth
            z = b["depth"] * i / 100
            lever = pc.lever_width(kind, b["depth"] - z)
            assert pc.bore_length(kind, z) >= lever + lv["tol"] + 2 * t - 1e-9, (kind, z)
            half = pc.lever_width(kind, b["depth"] - z) / 2
            r = d["ribs"]
            for yc in r["y"]:
                lo, hi = abs(yc) - r["w"] / 2, abs(yc) + r["w"] / 2
                assert hi <= min(half, lv.get("notch_half", half)) + 1e-9, (kind, z, yc)     # rib on the lever face
                assert lo >= lv.get("pocket_half", 0.0) - 1e-9, (kind, yc)                    # PTL30: off the LED pocket
        m = meas["models"][kind]["measured"]
        assert m["bore_depth"] == pytest.approx(b["depth"], abs=TOL)
        assert m["bore_w_x"] == pytest.approx(b["w_x"], abs=TOL)
        assert m["rib_crest_gap"] == pytest.approx(d["ribs"]["crest_gap"], abs=TOL)
        for z, ln in m["bore_len_y"]:
            assert ln == pytest.approx(pc.bore_length(kind, z), abs=TOL), (kind, z)


def test_walls_ribs_groove_meet_jlc_mjf(meas, rules):
    """Every wall >= 1.2 (JLC MJF, ~10 mm part) except the roof under the line groove >= 0.8 ('thinnest part', P11);
    ribs, groove and variant marks >= 0.8 x 0.8 (details); bore depth : narrow width <= 3 : 1 (hole guideline), which
    is why the bore is as wide across as the 1.2 mm walls allow."""
    for kind in KINDS:
        for f in FITS:
            d = pc.design(kind, f)
            w = d["walls"]
            assert w["min_y"] >= rules["wall"] - 1e-9 and w["min_x"] >= rules["wall"] - 1e-9, (kind, f, w)
            assert w["roof"] >= rules["wall"] - 1e-9 and w["roof_under_groove"] >= rules["thinnest"] - 1e-9
            assert w["wing"] >= rules["wall"] - 1e-9 and w["wing_under_mark"] >= rules["wall"] - 1e-9
            r = d["ribs"]
            assert r["w"] >= rules["detail"] and r["protrusion"] >= rules["detail"] - 1e-9
            o = d["outside"]
            assert o["groove_w"] >= rules["detail"] and o["groove_d"] >= rules["detail"]
            assert d["mark"]["d"] >= rules["detail"] and d["mark"]["depth"] >= rules["detail"]
            assert d["bore"]["depth"] / d["bore"]["w_x"] <= rules["depth_ratio"] + 1e-9
            assert d["bore"]["w_x"] == pytest.approx(o["boss_w"] - 2 * rules["wall"])    # as wide as the walls allow
        m = meas["models"][kind]["measured"]
        assert m["min_wall_y"] >= rules["wall"] - TOL and m["min_wall_x"] >= rules["wall"] - TOL, (kind, m)
        assert m["roof_under_groove"] >= rules["thinnest"] - TOL and m["roof"] >= rules["wall"] - TOL


def _stl(path):
    data = path.read_bytes()
    n = struct.unpack("<I", data[80:84])[0]
    assert len(data) == 84 + 50 * n, path
    xs, ys, zs = [], [], []
    for i in range(n):
        v = struct.unpack("<12f", data[84 + 50 * i: 84 + 50 * i + 48])
        xs += v[3::3]
        ys += v[4::3]
        zs += v[5::3]
    return n, (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def test_stl_order_files(meas):
    """One binary STL per bore and fit (black body, line groove empty), 16 x 10 x 11, < 5 MB; the README orders 13 + 1
    spare + 1 tight + 1 loose PTA caps and 3 + 1 + 1 + 1 PTL30 caps."""
    readme = (CAPS_DIR / "README.md").read_text()
    total = 0
    for kind in KINDS:
        for f in FITS:
            p = CAPS_DIR / pc.stl_name(kind, f)
            assert p.is_file() and p.stat().st_size < 5 * 1024 * 1024, p
            n, (x0, y0, z0, x1, y1, z1) = _stl(p)
            assert n > 100
            assert (x1 - x0, y1 - y0, z1 - z0) == pytest.approx((10.0, 16.0, 11.0), abs=0.02), p
            q = re.search(rf"\| `{re.escape(p.name)}` \|[^|]*\| (\d+) \|", readme)
            assert q, p.name
            total += int(q.group(1))
            assert int(q.group(1)) == pc.QTY[kind][f], p.name
    assert pc.QTY == {"PTA": {"nominal": 14, "tight": 1, "loose": 1}, "PTL30": {"nominal": 4, "tight": 1, "loose": 1}}
    assert total == 22
    for s in ("JLC3DP", "MJF", "PA11", "Black", "white", "test", "3 : 1"):
        assert s in readme, s


def test_knobs_json_printed_caps():
    """knobs.json: both slider-cap entries are the printed caps (same fields as the Davies entries, plus maker,
    variants and the Davies part as 'fallback'); the line runs across the travel on both."""
    for kind in KINDS:
        e = KNOBS[KEY[kind]]
        d = pc.design(kind)
        assert e["maker"] == "printed (JLC3DP MJF PA11 black)" and e["distributor"] == "JLC3DP"
        assert e["step"] == f"lib/3dmodels/sh101_made/knobs/SH101_cap_{kind}.step" and (ROOT / e["step"]).is_file()
        assert (e["body_w"], e["body_l"], e["h"]) == (10.0, 16.0, 11.0) and e["line"] == "across"
        assert e["slot_w"] == pytest.approx(d["bore"]["w_x"]) and e["slot_len"] == pytest.approx(d["bore"]["len_mouth"])
        assert set(e["variants"]) == {"tight", "loose"}
        assert e["qty"] == pc.QTY[kind]["nominal"] - 1                          # production caps; + 1 spare in the order
        fb = e["fallback"]
        assert fb["mpn"] == {"PTA": "1300-F", "PTL30": "1300-A"}[kind] and fb["distributor"] == "DigiKey"
        assert (ROOT / fb["step"]).is_file()


GERBER_DATE = re.compile(r"CreationDate|Created by KiCad|DRILL file KiCad")
# Date-normalised sha256 of the fab files approved in Task 6 (git 7cde87a, panels/sh101-panel-3u/fab/).
APPROVED = {
    "Edge_Cuts.gm1": "5491c3c93325a414bb1f4965e7183ddc8696b73568c5c1cd2e2f3611d911bd77",
    "NPTH.drl": "71c73e9534692989661fa03f3cef137cd2bc3caa975fa6c4bd158e659070743a",
    "PTH.drl": "a52e1c272499dde0c91f0a48a03d7da9a57cc90d2285fcf20a1f3ab762d2201b",
    "F_Mask.gts": "229cde620935eccb512434bbfaaaac79395c1cca4b4b10cfa703d455dcab24d6",
    "F_Cu.gtl": "d7f3b78cfbaf99533e71f8138e2348599926ff1387b26e45d5216319e82f2104",
}
APPROVED_SILK = "a3de559ac6892b3ccfa2a3598203e65eac8274819700155308b9ca121989d2b0"


def _norm_hash(path):
    text = path.read_text()
    return hashlib.sha256("".join(l for l in text.splitlines(keepends=True)
                                  if not GERBER_DATE.search(l)).encode()).hexdigest()


@pytest.mark.xfail(reason="Task 8: panel regenerated after slider alignment; new hashes after user approval",
                   strict=False)
def test_fab_unchanged_except_the_silkscreen():
    """Ruling P12: outline, drill, mask and copper identical to the approved Task 6 files except the header dates; only
    the silkscreen changes (the A/D/R scale ticks follow the 10 mm printed cap).  Task 8 moved the slider slots, so
    the approved hashes no longer match; they are updated only after the user approves the new panel."""
    for name, h in APPROVED.items():
        assert _norm_hash(FAB / f"sh101-panel-3u-{name}") == h, name
    assert _norm_hash(FAB / "sh101-panel-3u-F_Silkscreen.gto") != APPROVED_SILK


def test_variant_marks_hidden_on_the_underside():
    """Tight / loose test pieces carry engraved dots on the wing underside (facing the panel); production caps none."""
    assert pc.design("PTA")["mark"]["dots"] == 0
    assert pc.design("PTA", "tight")["mark"]["dots"] == 1 and pc.design("PTA", "loose")["mark"]["dots"] == 2
    for kind in KINDS:
        m = pc.design(kind, "tight")["mark"]
        o = pc.design(kind)["outside"]
        assert m["z"] == pytest.approx(o["base_z"])                          # the wing underside
        assert abs(m["y"]) > o["ridge_l"] / 2 + m["d"] / 2                   # under a wing, not in the ridge
