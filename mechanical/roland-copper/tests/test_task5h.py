"""Task 5h (user decisions 2026-11-07): part A - J7, J8, J20 leave the control board (the 1U tile cables go straight
to synth J7 / J8); part B - all 16 sliders at RV24's level (spec Amendment 3, rulings R59).

Part A, checked here:
  * the schematic and the PCB carry no J7 / J8 / J20 and no /SWB_* net; every other byte is as at BASE_REV (the
    schematic loses whole blocks only: 3 symbols, 32 labels, the ribbon note, the 2 lib symbols nothing else uses);
  * the schematic netlist loses exactly the J7 / J8 / J20 pins (kicad-cli);
  * check_fit: 51 contacts (no J7 / J8 pair), 7 holes, 0.000 mm;
  * COMPARE: nothing but the declared differences: split 2 (S3, as before), merged 0, missing S1, J7, J8;
  * the contact rows P26-P33 / P49-P56 are no net sources (assign_nets / drc_triage);
  * verify.sh expects the new numbers.
Part B:
  * rc.axes computes every shift from RV24's level (only RV24's is typed: the H6 decision);
  * on the board all 16 mid-travel points sit at one height (spread <= 0.01 mm) = RV24's (RV24 unchanged), each on
    its original axis (<= 0.114 mm, as in Task 5d);
  * slider courtyards: no new overlap, none with H1-H7; slider pads >= the board clearance from any other pad
    (KiCad's own shape collision, tools/pad_clearance.py);
  * the two tight spots (R59): RV10 / RV18 get the 2.2 mm lug land (0.25 mm ring on the 1.7 mm hole) - exactly the
    sliders that need it -, and R185 moves along its own axis by the smallest step that clears RV18's lug.
The board / schematic tests read the working project (T5H_PROJ names another one, e.g. the candidate), except the
PCB diff and courtyard tests: Task 13 replaced the working PCB, so they read Task 5h's own board (POST_5H_REV, R71).
"""
import functools
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
from rc.axes import LEVEL_REF, SLIDER_SHIFT, axis_line_err, kicad_rotate, level_shift, slider_axis, slider_level  # noqa: E402
from lock_footprints import lock_all  # noqa: E402
from splice import blocks_by_ref, iter_blocks  # noqa: E402
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import r45_control  # noqa: E402

PROJ = pathlib.Path(os.environ.get("T5H_PROJ", REPO / "sh101-control"))
TILE = REPO / "sh101-sw-1u"
BASE_REV = "6f2bb3e"            # last commit before Task 5h (its sh101-control files = Task 5g, 4ff5d0a)
POST_5H_REV = "6b9c8f2"         # Task 5h's own PCB (R71): Task 13 has since put fitted copper on the working board
PCB, SCH = "sh-101_control_board.kicad_pcb", "sh-101_control_board.kicad_sch"
KICAD_CLI = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")
KPY = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3")
SMC = REPO / "mechanical" / "service-manual-check"
LIBFP = REPO / "lib" / "footprints" / "sh-101.pretty"
CURATED = json.loads((ROOT / "holes-curated.json").read_text())

REMOVED = ("J7", "J8", "J20")
UNUSED_LIB = ("sh-101:Conn_01x08_SW_BOARD", "Connector_Generic:Conn_02x08_Odd_Even")   # J7's and J20's only
SLIDERS = [f"RV{i}" for i in range(10, 26)]
PTA = [f"RV{i}" for i in list(range(10, 22)) + [24]]
PTA_FP = "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5"
LUG_FP = "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5_Lug2.2"
TIGHT = {"RV10": "R14", "RV18": "R185"}         # R59: the two tight spots of the controller's pre-check
MOVED_R = "R185"                                # the one resistor that had to move (RV18's lug)
LUG_HOLE, LUG_BIG, LUG_SMALL, RING_MIN = 1.7, 2.5, 2.2, 0.25
AXIS_TOL = 0.114                                # Task 5d's largest axis error (RV16)
needs_kicad = pytest.mark.skipif(not (KICAD_CLI.exists() and KPY.exists()), reason="needs KiCad")


@functools.lru_cache(maxsize=None)
def git_base(path, rev=BASE_REV):
    try:
        return subprocess.run(["git", "show", f"{rev}:{path}"], cwd=ROOT, check=True, capture_output=True,
                              text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


needs_base = pytest.mark.skipif(git_base(f"sh101-control/{PCB}") is None, reason=f"needs git and {BASE_REV}")


@pytest.fixture(scope="module")
def sch():
    return (PROJ / SCH).read_text()


@pytest.fixture(scope="module")
def pcb():
    return (PROJ / PCB).read_text()


# ------------------------------------------------------------------------------- schematic text helpers
def sym_ref(block):
    m = re.search(r'\n\t\t\(property "Reference" "([^"]*)"', block)
    return m.group(1) if m else None


def lib_symbol_span(text, name):
    i = text.find(f'\n\t\t(symbol "{name}"\n')
    return None if i < 0 else (i, text.find("\n\t\t)", i + 1) + 4)


def removed_spans(text):
    """What part A deletes from the schematic, found independently of the tool: the J7 / J8 / J20 symbols, every
    SWB_ label, the ribbon note, the lib symbols only J7 / J20 used."""
    sp = {"symbol": [], "label": [], "text": [], "lib": []}
    for i, j in iter_blocks(text, "symbol"):
        if sym_ref(text[i:j]) in REMOVED:
            sp["symbol"].append((i, j))
    for i, j in iter_blocks(text, "label"):
        if text[i:j].startswith('\n\t(label "SWB_'):
            sp["label"].append((i, j))
    for i, j in iter_blocks(text, "text"):
        if "sh101-sw-1u J1" in text[i:j]:
            sp["text"].append((i, j))
    for name in UNUSED_LIB:
        s = lib_symbol_span(text, name)
        if s:
            sp["lib"].append(s)
    return sp


def cut(text, spans):
    out, pos = [], 0
    for i, j in sorted(spans):
        out.append(text[pos:i])
        pos = j
    return "".join(out) + text[pos:]


def footprint_field(text, ref, value=None):
    """The schematic Footprint field of `ref`, or the text with it set to `value`."""
    for i, j in iter_blocks(text, "symbol"):
        if sym_ref(text[i:j]) == ref:
            b = text[i:j]
            m = re.search(r'\n\t\t\(property "Footprint" "([^"]*)"', b)
            if value is None:
                return m.group(1)
            return text[:i] + b.replace(m.group(0), f'\n\t\t(property "Footprint" "{value}"', 1) + text[j:]
    raise KeyError(ref)


# ------------------------------------------------------------------------------- A1. schematic
def test_schematic_has_no_j7_j8_j20_nor_swb(sch):
    refs = {sym_ref(sch[i:j]) for i, j in iter_blocks(sch, "symbol")}
    assert not refs & set(REMOVED)
    assert "SWB_" not in sch and "sh101-sw-1u J1" not in sch
    for name in UNUSED_LIB:
        assert f'(lib_id "{name}")' not in sch and lib_symbol_span(sch, name) is None, name
    assert '(lib_id "Connector_Generic:Conn_01x08")' in sch          # still used by other connectors


@needs_base
def test_schematic_is_the_base_minus_whole_blocks(sch):
    """Whole blocks out, every other byte as at BASE_REV; part B changes only the Footprint field of RV10 / RV18."""
    old = git_base(f"sh101-control/{SCH}")
    sp = removed_spans(old)
    assert {k: len(v) for k, v in sp.items()} == {"symbol": 3, "label": 32, "text": 1, "lib": 2}
    want = cut(old, [s for v in sp.values() for s in v])
    for ref in TIGHT:
        assert footprint_field(old, ref) == f"sh-101:{PTA_FP}"
        assert footprint_field(sch, ref) == f"sh-101:{LUG_FP}", ref
        want = footprint_field(want, ref, f"sh-101:{LUG_FP}")
    assert r45_control.undo_sch(sch) == want                    # R45, 16 December 2026: two power symbols


def netlist(sch_text, proj, tmp):
    tmp.mkdir(parents=True, exist_ok=True)
    for f in ("sh-101_control_board.kicad_pro", "sym-lib-table", "fp-lib-table"):
        if (proj / f).exists():
            shutil.copy(proj / f, tmp / f)
    (tmp / SCH).write_text(sch_text)
    out = tmp / "net.xml"
    subprocess.run([str(KICAD_CLI), "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out),
                    str(tmp / SCH)], check=True, capture_output=True)
    return out


def pin_nets(xml):
    pins = {}
    for net in ET.parse(xml).getroot().iter("net"):
        for node in net.iter("node"):
            pins[(node.get("ref"), node.get("pin"))] = net.get("name")
    return pins


@needs_kicad
@needs_base
def test_schematic_netlist_loses_only_the_three_connectors(sch, tmp_path):
    before = pin_nets(netlist(git_base(f"sh101-control/{SCH}"), PROJ, tmp_path / "old"))
    after = pin_nets(netlist(sch, PROJ, tmp_path / "new"))
    gone = {k: v for k, v in before.items() if k[0] in REMOVED}
    assert len(gone) == 32 and all(v.startswith("/SWB_") for v in gone.values())
    assert after == r45_control.with_r45({k: v for k, v in before.items() if k[0] not in REMOVED})
    assert not any(v.startswith("/SWB_") for v in after.values())


# ------------------------------------------------------------------------------- A2. PCB
def test_pcb_has_no_j7_j8_j20_nor_swb(pcb):
    assert blocks_by_ref(pcb, set(REMOVED)) == {}
    assert "/SWB_" not in pcb


@needs_base
def test_pcb_is_the_base_minus_blocks():
    """J7 / J8 / J20 deleted; the slider blocks (part B) and R185 (R59) replaced in place; nothing else changes."""
    old, new = git_base(f"sh101-control/{PCB}"), git_base(f"sh101-control/{PCB}", POST_5H_REV)
    gone = blocks_by_ref(old, set(REMOVED))
    assert set(gone) == set(REMOVED)
    for b in gone.values():
        assert old.count(b) == 1
        old = old.replace(b, "")
    changed = SLIDERS + [MOVED_R]
    ob, nb = blocks_by_ref(old, set(changed)), blocks_by_ref(new, set(changed))
    for ref in changed:
        assert old.count(ob[ref]) == 1 and new.count(nb[ref]) == 1, ref
        old, new = old.replace(ob[ref], f"<{ref}>"), new.replace(nb[ref], f"<{ref}>")
    assert old == new


# ------------------------------------------------------------------------------- A3. check_fit
def test_check_fit_pairs_have_no_j7_j8():
    text = (ROOT / "tools" / "check_fit.py").read_text()
    pairs = re.search(r"\nPAIRS = (\[[^\]]*\])", text).group(1)
    assert eval(pairs) == [("J15", "J1"), ("J5", "J2"), ("J3", "J4"), ("J2", "J5"), ("J1", "J6"), ("J11", "J11")]


@needs_kicad
def test_check_fit_51_contacts_7_holes(tmp_path):
    r = subprocess.run([str(KPY), str(ROOT / "tools" / "check_fit.py"), str(REPO), str(PROJ)], capture_output=True,
                       text=True, check=True)
    d = json.loads(r.stdout)
    assert d["contacts"] == 51
    assert all(not p.get("missing") and p["max_xy_error_mm"] == 0 and p["synth_pins"] == p["control_pins"]
               for p in d["pairs"])
    holes = {k: v for k, v in d["holes"].items() if "error_mm" in v}
    assert sorted(holes) == [f"H{i}" for i in range(1, 8)] and all(v["error_mm"] == 0 for v in holes.values())


# ------------------------------------------------------------------------------- A4. COMPARE
def test_union_joins_the_boards_without_a_ribbon():
    from verify_summary import union_netlists
    ctl = {"parts": {"J1": {}, "R1": {}}, "nets": {"GNDPWR": ["J1.3", "R1.1"], "/X": ["R1.2"]}}
    tile = {"parts": {"J1": {}, "D40": {}, "SW8": {}},
            "nets": {"/SWB_J7_49": ["D40.2", "J1.1"], "/K": ["SW8.1", "D40.1"]}}
    m = union_netlists(ctl, tile)
    assert set(m["parts"]) == {"J1", "R1", "D40", "SW8", "J1_tile"} and m["parts"]["J1"] is ctl["parts"]["J1"]
    assert m["nets"]["GNDPWR"] == ["J1.3", "R1.1"] and m["nets"]["/X"] == ["R1.2"]
    assert m["nets"]["sw1u:/SWB_J7_49"] == ["D40.2", "J1_tile.1"]     # tile J1 = the cable end, renamed
    assert m["nets"]["sw1u:/K"] == ["D40.1", "SW8.1"]
    with pytest.raises(ValueError, match="R1"):
        union_netlists(ctl, {"parts": {"R1": {}}, "nets": {}})


@needs_kicad
def test_compare_shows_only_the_declared_differences(sch, tmp_path):
    """verify.sh's COMPARE on this schematic and the tile: split 2 (S3, as before), merged 0, missing S1 (wired
    out) and J7 / J8 (the contacts P49-P56 / P26-P33 are on the synth now, Task 5h).  Since 16 Dec 2026 the sheet is read
    with decision R45 (the lower ends of VR15 / VR18 are swapped on it): without it the plain compare.py shows exactly
    two more differences, RV15.1 and RV18.1."""
    from verify_summary import netlist as to_json, union
    ctl = netlist(sch, PROJ, tmp_path / "ctl")
    tile = tmp_path / "tile.xml"
    subprocess.run([str(KICAD_CLI), "sch", "export", "netlist", "--format", "kicadxml", "-o", str(tile),
                    str(TILE / "sh101-sw-1u.kicad_sch")], check=True, capture_output=True)
    cmp = tmp_path / "cmp"
    cmp.mkdir()
    shutil.copy(SMC / "cmp" / "compare.py", cmp / "compare.py")
    (tmp_path / "scan").symlink_to(SMC / "scan")
    to_json(ctl, tmp_path / "ctl.json")
    to_json(tile, tmp_path / "tile.json")
    union(tmp_path / "ctl.json", tmp_path / "tile.json", cmp / "control.json")
    plain = subprocess.run([sys.executable, "compare.py", "--swap17", "."], cwd=cmp, capture_output=True, text=True,
                           check=True).stdout
    assert re.search(r"split 4 +merged 0 +unmatched 0 ", plain), plain
    more = [s["kicad"] for s in json.loads((cmp / "diff.json").read_text())["split"] if "S3." not in json.dumps(s)]
    odd = sorted(m for k in more for net, m in k.items() if len(m) == 1)
    assert odd == [["VR15.END_BOTTOM"], ["VR18.END_BOTTOM"]], more
    assert ('compare_orig.py" --contacts current --netlist-in "$T/cmp/control.json"'
            in (ROOT / "tools" / "verify.sh").read_text())
    r = subprocess.run([sys.executable, str(SMC / "cmp" / "compare_orig.py"), "--contacts", "current", "--netlist-in",
                        str(cmp / "control.json"), "--output", str(cmp / "diff.json")], capture_output=True, text=True,
                       check=True)
    line = next(x for x in r.stdout.splitlines() if x.startswith("scan groups "))
    assert re.search(r"split 2 +merged 0 +unmatched 0 ", line), line
    missing = re.findall(r"'([^']*)'", re.search(r"missing parts (\[.*?\])", line).group(1))
    assert [n for n in missing if re.fullmatch(r"[A-Z]+[0-9]+", n)] == ["J7", "J8", "S1"]
    diff = json.loads((cmp / "diff.json").read_text())
    assert [sorted(s["kicad"]) for s in diff["split"]] == [
        ["Net-(J11-Pin_3)", "unconnected-(S3-NC_1-Pad2)", "unconnected-(S3-NO_1-Pad3)"],
        ["Net-(J11-Pin_4)", "unconnected-(S3-NC_2-Pad6)", "unconnected-(S3-NO_5-Pad8)"]]


def test_verify_expects_the_new_numbers():
    v = (ROOT / "tools" / "verify.sh").read_text()
    assert '"FIT contacts=51 holes=7 max=0.000"' in v and "contacts=67" not in v
    assert "\"COMPARE split=2 merged=0 missing=['J7', 'J8', 'S1']\"" in v
    assert "J20" not in re.sub(r"#[^\n]*", "", v.split("# --- COMPARE")[1])          # no ribbon merge any more


# ------------------------------------------------------------------------------- A5. net sources
def test_sw_board_contact_rows_are_no_net_sources():
    import assign_nets
    import drc_triage
    rows = assign_nets.CONTACT_NET
    assert {r[0] for r in rows.values()} == {"J1", "J11", "J2", "J4", "J5", "J6"}
    assert sum(last - first + 1 for _, first, last, _ in rows.values()) == 51
    assert drc_triage.CONTACT_ROWS == rows
    assert not {"J7", "J8", "J20"} & drc_triage.CONNECTORS
    pads = [{"ref": "J1", "num": "1", "net": "A"}, {"ref": "J11", "num": "1", "net": "B"}]
    cur = {"contacts": {"P1": [1.0, 2.0], "P30": [3.0, 4.0], "P42": [5.0, 6.0], "P50": [7.0, 8.0]}}
    got = assign_nets.virtual_contacts(cur, pads)
    assert [(c["num"], c["net"], c["from"]) for c in got] == [("1", "A", "J1.1"), ("42", "B", "J11.1")]


# ------------------------------------------------------------------------------- B1. level, computed
def test_shifts_are_computed_from_rv24s_level():
    assert LEVEL_REF == "RV24" and SLIDER_SHIFT == {"RV24": -1.14}         # the one typed shift (H6)
    level = slider_level(CURATED)
    for ref in SLIDERS:
        ax = slider_axis(ref, CURATED)
        b = CURATED["bodies"]["parts"][ref]
        u = np.array([math.cos(math.radians(b["direction_deg"])), math.sin(math.radians(b["direction_deg"]))])
        assert ax["target"][1] == pytest.approx(level, abs=1e-9), ref
        d = np.subtract(ax["target"], b["centre"])
        assert abs(u[0] * d[1] - u[1] * d[0]) < 1e-9, ref                # on its own axis
        if ref != LEVEL_REF:
            assert ax["shift"] == pytest.approx(level_shift(b["centre"], b["direction_deg"], level)), ref
            assert -1.7 < ax["shift"] < -0.9, (ref, ax["shift"])        # spec: 0.97-1.62 mm towards pin 1
    assert slider_axis("RV10", CURATED, level=190.0)["target"][1] == pytest.approx(190.0)


# ------------------------------------------------------------------------------- B2. board placement
def fp_at(block):
    m = re.search(r"\n\t\t\(at (-?[\d.]+) (-?[\d.]+)(?: (-?[\d.]+))?\)", block)
    return float(m.group(1)), float(m.group(2)), float(m.group(3) or 0)


def travel(block):
    lines = [tuple(float(v) for v in m.groups()) for m in re.finditer(
        r"\n\t\t\(fp_line\n\t\t\t\(start (-?[\d.]+) (-?[\d.]+)\)\n\t\t\t\(end (-?[\d.]+) (-?[\d.]+)\)\n"
        r"(?:\t\t\t[^\n]*\n)*?\t\t\t\(layer \"F\.Fab\"\)", block)]
    (a, b, c, d), = [ln for ln in lines if abs(math.dist(ln[:2], ln[2:]) - 30.0) < 1e-6]
    x, y, r = fp_at(block)
    A, B = kicad_rotate([(a, b), (c, d)], r) + (x, y)
    return A, B, (A + B) / 2


@needs_base
def test_all_mid_travel_points_at_rv24s_height_on_their_axes(pcb):
    blocks = blocks_by_ref(pcb, set(SLIDERS))
    old = lock_all(git_base(f"sh101-control/{PCB}"))[0]                 # 4466c2c, 9 Nov 2026: all footprints locked
    old24 = blocks_by_ref(old, {LEVEL_REF})[LEVEL_REF]
    assert blocks[LEVEL_REF] == old24                                   # RV24 stays where it is
    level = travel(old24)[2][1]
    ys = []
    for ref in SLIDERS:
        A, B, M = travel(blocks[ref])
        ax = slider_axis(ref, CURATED)
        ys.append(M[1])
        assert axis_line_err(ax["centre"], ax["direction"], M, B - A) <= AXIS_TOL, ref
        assert math.dist(M, ax["target"]) <= 1e-3, ref
    assert max(ys) - min(ys) <= 0.01 and abs(np.mean(ys) - level) <= 0.005


# ------------------------------------------------------------------------------- B3. courtyards, pad gaps
@pytest.fixture(scope="module")
def geom(tmp_path_factory):
    if not KPY.exists():
        pytest.skip("needs KiCad")
    t = tmp_path_factory.mktemp("geom")
    out = {}
    for name, text in (("new", (PROJ / PCB).read_text()), ("old", git_base(f"sh101-control/{PCB}")),
                       ("post", git_base(f"sh101-control/{PCB}", POST_5H_REV))):
        if text is None:
            continue
        (t / name).mkdir()
        (t / name / PCB).write_text(text)
        for f in ("sh-101_control_board.kicad_pro", "sh-101_control_board.kicad_dru"):    # the design rules
            shutil.copy(PROJ / f, t / name / f)
        subprocess.run([str(KPY), str(ROOT / "tools" / "board_geom.py"), "dump", str(t / name / PCB),
                        str(t / f"{name}.json")], check=True, capture_output=True)
        subprocess.run([str(KPY), str(ROOT / "tools" / "pad_clearance.py"), str(t / name / PCB),
                        str(t / f"{name}_pc.json"), ",".join(SLIDERS + [MOVED_R])], check=True, capture_output=True)
        out[name] = (json.loads((t / f"{name}.json").read_text()), json.loads((t / f"{name}_pc.json").read_text()))
    return out


def courtyard_overlaps(g):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    cy = {f["ref"]: unary_union([Polygon(r) for r in f["courtyard"] if len(r) >= 3]) for f in g["footprints"]
          if f["courtyard"]}
    out = {}
    for a in SLIDERS:
        for b, pb in cy.items():
            if b != a and not (b in SLIDERS and b < a) and cy[a].intersects(pb):
                out[(a, b)] = cy[a].intersection(pb).area
    return out


def test_slider_courtyards_no_new_overlap(geom):
    new = courtyard_overlaps(geom["post"][0])
    assert not [k for k in new if k[1].startswith("H")]
    if "old" in geom:
        old = courtyard_overlaps(geom["old"][0])
        assert set(new) <= set(old), set(new) - set(old)               # RV16/R183, RV18/R187 since the 20 mm parts
        assert all(new[k] <= old[k] + 1e-6 for k in new)
    assert set(new) <= {("RV16", "R183"), ("RV18", "R187")}


def test_slider_and_r185_pads_clear_every_other_pad(geom):
    pc = geom["new"][1]
    rule = json.loads((PROJ / "sh-101_control_board.kicad_pro").read_text())["board"]["design_settings"]["rules"][
        "min_clearance"]
    assert rule == pc["rule_mm"] == 0.4
    low = [p for p in pc["pairs"] if p["gap_mm"] < rule]
    assert not low, low[:4]


# ------------------------------------------------------------------------------- B4. the two tight spots (R59)
def lug_pads(block):
    """[(x, y, size, drill)] of the unnumbered lug pads of a slider block, board coordinates."""
    x, y, r = fp_at(block)
    out = []
    for m in re.finditer(r'\n\t\t\(pad "" thru_hole circle\n\t\t\t\(at (-?[\d.]+) (-?[\d.]+)[^\n]*\n\t\t\t'
                         r'\(size ([\d.]+) [\d.]+\)\n\t\t\t\(drill ([\d.]+)\)', block):
        p = kicad_rotate([(float(m.group(1)), float(m.group(2)))], r)[0] + (x, y)
        out.append((p[0], p[1], float(m.group(3)), float(m.group(4))))
    return out


def circle_pads(block):
    x, y, r = fp_at(block)
    out = []
    for m in re.finditer(r'\n\t\t\(pad "(\d+)" thru_hole circle\n\t\t\t\(at (-?[\d.]+) (-?[\d.]+)[^\n]*\n\t\t\t'
                         r'\(size ([\d.]+) [\d.]+\)', block):
        p = kicad_rotate([(float(m.group(2)), float(m.group(3)))], r)[0] + (x, y)
        out.append((m.group(1), p[0], p[1], float(m.group(4))))
    return out


def min_lug_gap(slider_block, other_block, land=None):
    return min(math.dist((lx, ly), (px, py)) - (land or s) / 2 - ps / 2
               for lx, ly, s, _ in lug_pads(slider_block) for _, px, py, ps in circle_pads(other_block))


def test_lug_variant_footprint():
    import make_footprints as mf
    big, small = mf.FOOTPRINTS[PTA_FP](), mf.FOOTPRINTS[LUG_FP]()
    assert (LIBFP / f"{LUG_FP}.kicad_mod").read_text() == small
    assert small.count(f"(size {LUG_SMALL} {LUG_SMALL})\n\t\t(drill {LUG_HOLE})") == 4
    assert (LUG_SMALL - LUG_HOLE) / 2 == pytest.approx(RING_MIN)
    silk = r'\n\t\(fp_line\n\t\t\(start [^\n]*\n\t\t\(end [^\n]*\n(?:\t\t[^\n]*\n)*?\t\t\(layer "F\.SilkS"\)'
    strip = lambda t: re.sub(silk, "", re.sub(r'\(descr "[^"]*"\)', "", t.replace(LUG_FP, "N").replace(PTA_FP, "N")  # noqa: E731
                             .replace(f"(size {LUG_SMALL} {LUG_SMALL})", "(size L L)")
                             .replace(f"(size {LUG_BIG} {LUG_BIG})", "(size L L)")))
    assert strip(small) == strip(big)              # only the lug land, the descr and the silk gaps round the lugs differ
    assert len(re.findall(silk, small)) == len(re.findall(silk, big)) > 0
    assert "Task 5h" in small and "0.25 mm ring" in small


@needs_base
def test_tight_spots_resolved_smaller_lugs_first_then_the_minimal_resistor_move(pcb):
    old = lock_all(git_base(f"sh101-control/{PCB}"))[0]                 # 4466c2c, 9 Nov 2026: all footprints locked
    nb = blocks_by_ref(pcb, set(SLIDERS) | set(TIGHT.values()) | {"R184", "R190"})
    ob = blocks_by_ref(old, {MOVED_R, "R14"})
    # the variant goes to exactly the sliders whose 2.5 mm lug land would be closer than 0.4 to a resistor pad
    others = {r: b for r, b in blocks_by_ref(pcb, {f"R{i}" for i in range(1, 300)}).items()}
    for ref in PTA:
        near = [o for o in others.values() if min(math.dist(lp[:2], cp[1:3]) for lp in lug_pads(nb[ref])
                                                    for cp in circle_pads(o)) < 4] if others else []
        gap_big = min(min_lug_gap(nb[ref], o, LUG_BIG) for o in near) if near else 9
        if ref in TIGHT:
            assert nb[ref].startswith(f'\n\t(footprint "sh-101:{LUG_FP}"'), ref
            assert all(s == LUG_SMALL and d == LUG_HOLE for *_, s, d in lug_pads(nb[ref])), ref
            assert gap_big < 0.4, (ref, gap_big)
        else:
            assert nb[ref].startswith(f'\n\t(footprint "sh-101:{PTA_FP}"'), ref
            assert gap_big >= 0.4, (ref, gap_big)
    # RV10 / R14: the smaller land is enough, R14 stays
    assert nb["R14"] == ob["R14"]
    assert min_lug_gap(nb["RV10"], nb["R14"]) >= 0.4
    # RV18 / R185: still short with 2.2 -> R185 moves along its own axis, by the smallest 0.01 mm step that clears
    (x0, y0, r0), (x1, y1, r1) = fp_at(ob[MOVED_R]), fp_at(nb[MOVED_R])
    assert r1 == r0 == 90 and x1 == x0 and y1 != y0                   # rot 90: the axis is board y
    assert nb[MOVED_R] == ob[MOVED_R].replace(f"(at {x0:g} {y0:g} 90)", f"(at {x1:g} {y1:g} 90)", 1)
    assert min_lug_gap(nb["RV18"], nb[MOVED_R]) >= 0.4
    n = round(abs(y1 - y0) / 0.01)
    assert abs(y1 - y0) < 0.6 and n * 0.01 == pytest.approx(abs(y1 - y0))
    for k in range(1, n + 1):                                          # no smaller step clears, either way
        for s in (1, -1):
            if k == n and s == (1 if y1 > y0 else -1):
                continue
            moved = ob[MOVED_R].replace(f"(at {x0:g} {y0:g} 90)", f"(at {x0:g} {round(y0 + s * k * 0.01, 4):g} 90)", 1)
            assert min_lug_gap(nb["RV18"], moved) < 0.4, (s, k)
