"""Task 5f (user decision 2026-11-07, panel heights; re-scoped by ruling P5 for the 12.0 mm panel face): taller C&K
actuators, RV9 with a 25 mm shaft, light pipes and panel standoffs in the BOM.

Checked here:
  * MPN and footprint of the five parts, in the schematic and on the PCB: SW4, SW5, S7 L203031MS02Q (actuator 03; the
    02 actuator L203021MS02Q is not stocked), S6 L102021MS02Q (actuator 02) on its L102 footprint, RV9
    PTV09A-4025F-B104 - all on the footprints they had (no L202 footprint: P5);
  * the 3D models L203031MS02Q / L102021MS02Q / PTV09A-4025F-B104 are in their footprints' frames (offset 0,
    rotate 0) and have the datasheet heights: C&K actuator 03 = .375, 02 = .335 above the housing top, housing top
    .358 above the seating plane; PTV09A-4025F L = 25 with the F-type flat F = 12;
  * outside the five blocks the PCB is byte-identical to the last board before Task 5f (git BASE_REV), inside them
    only model, descr and MPN change; the schematic changes only the MPN of the five symbols, and the schematic
    netlist (what COMPARE reads) is unchanged;
  * C63 / C64 (ruling C1): 4 x 7 mm low-profile electrolytics (Panasonic EEA-GA1H2R2 2.2 uF / KEMET ESS105M050AB2AA
    1 uF, 50 V >= 2 x the +5V / +14V rail on their nets; no stocked 5 x 7 or 4 x 7 part with a 2.0 mm pitch) with the
    leads formed from 1.5 to 2.0 mm on today's CP_Radial_D5.0mm_P2.00mm footprint: footprint and pads unchanged,
    MPN / Description (assembly note) / Datasheet in schematic and PCB, 3D model KiCad's CP_Radial_D4.0mm_P2.00mm
    (4 mm can, 7 mm, 2.0 mm leads, same pin-1 origin, offset 0);
  * C61 (ruling C2): the bi-polar ECE-A1HN100U (6.3 x 11.2) stays and is mounted lying on its side on the same 2.5 mm
    holes: footprint sh-101:C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying (KiCad C_Radial_D6.3mm_H7.0mm_P2.50mm pads, body and
    courtyard on +y), the KiCad 6.3 x 11 model laid down; pads, place and nets unchanged; the lying body clears every
    other courtyard, the panel openings and standoffs;
  * the replaced-part net gate keeps the Task 5 S6 map;
  * candidates.json / bom.csv / bom.md carry the approved parts with product-page stock of 2026-11-07, and the light
    pipes (PLP2-125) and the 10 mm standoffs as mechanical items.
"""
import csv
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import make_footprints as mf  # noqa: E402
from lock_footprints import lock_all  # noqa: E402
from splice import blocks_by_ref  # noqa: E402
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import r45_control  # noqa: E402

PROJ = pathlib.Path(os.environ.get("T5F_PROJ", REPO / "sh101-control"))
BASE_REV = "d92154f"              # Task 5e working PCB: the last board before Task 5f
PCB, SCH = "sh-101_control_board.kicad_pcb", "sh-101_control_board.kicad_sch"
LIBFP = REPO / "lib" / "footprints" / "sh-101.pretty"
MADE_DIR = REPO / "lib" / "3dmodels" / "sh101_made"
MADE = "${KIPRJMOD}/../lib/3dmodels/sh101_made/"
KICAD_CLI = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")

L203_SP3T = "SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T"
L203_EG = "SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap"
L102 = "SW_Slide_CK_L102011MS02Q_SPDT"
PTV = "Potentiometer_Bourns_PTV09A-4_Single_RearMount"
PART = {"SW4": ("L203031MS02Q", L203_SP3T), "SW5": ("L203031MS02Q", L203_SP3T), "S7": ("L203031MS02Q", L203_EG),
        "S6": ("L102021MS02Q", L102), "RV9": ("PTV09A-4025F-B104", PTV)}
REFS = tuple(PART)
CAPS = {"C63": ("EEA-GA1H2R2", "2.2u 50V", "+5V", 50.0), "C64": ("ESS105M050AB2AA", "1u 50V", "+14V", 50.0)}
CP_FP = "Capacitor_THT:CP_Radial_D5.0mm_P2.00mm"
CP_MODEL = "${KICAD10_3DMODEL_DIR}/Capacitor_THT.3dshapes/CP_Radial_D4.0mm_P2.00mm.step"
C61_FP = "C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying"
ALL = REFS + tuple(CAPS) + ("C61",)
LATER = ("S2", "S3")              # changed after Task 5f: Task 5g (Grayhill 56DP30-01-2-AJN, tests/test_task5g.py)
# Task 5h: J7 / J8 / J20 deleted (whole blocks, taken out of the base by tools/apply_5h); sliders and R185 moved;
# RV10 / RV18 Footprint field (tests/test_task5h.py)
LATER_BLOCKS_5H = tuple(f"RV{i}" for i in range(10, 26)) + ("R185",)
LATER_SYMBOLS_5H = ("RV10", "RV18")
MODEL = {L203_SP3T: "L203031MS02Q.step", L203_EG: "L203031MS02Q.step", L102: "L102021MS02Q.step",
         PTV: "PTV09A-4025F-B104.step"}

IN = 25.4
COL, ROW, DRILL = 0.225 * IN, 0.181 * IN, 0.065 * IN       # catalog page I-21 (MS PC thru-hole)
HOUSING_TOP = 0.358 * IN                                   # .288 housing + .070 stand-off (2 pos.) = .358 (3 pos.)
ACTUATOR = {"01": 0.200 * IN, "02": 0.335 * IN, "03": 0.375 * IN}   # page I-20: actuator height above the housing
PTV_L, PTV_F = 25.0, 12.0                                  # PTV09 datasheet p.2 F-type table, L 25 -> F 12


# ------------------------------------------------------------------------------- helpers
def git_show(rev, path):
    try:
        return subprocess.run(["git", "-C", str(REPO), "show", f"{rev}:{path}"], capture_output=True, text=True,
                              check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def sym_blocks(text):
    out = {}
    for m in re.finditer(r"\n\t\(symbol\n", text):
        i = m.start()
        j = text.find("\n\t)", i + 1) + 3
        r = re.search(r'\n\t\t\(property "Reference" "([^"]*)"', text[i:j])
        if r:
            out[r.group(1)] = text[i:j]
    return out


def prop(block, name):
    m = re.search(r'\n\t\t\(property "' + re.escape(name) + r'" "((?:[^"\\]|\\.)*)"', block)
    return m.group(1) if m else None


_MODEL = re.compile(r'\n(\t+)\(model "([^"]*)"\n\t+\(offset\n\t+\(xyz ([^)]*)\)\n\t+\)\n\t+\(scale\n\t+\(xyz ([^)]*)\)'
                    r'\n\t+\)\n\t+\(rotate\n\t+\(xyz ([^)]*)\)\n\t+\)\n\t+\)')


def models(text):
    return [(m.group(2), m.group(3), m.group(4), m.group(5)) for m in _MODEL.finditer(text)]


def step_vertices(path):
    t = path.read_text(errors="ignore")
    pts = {m.group(1): m.group(2) for m in
           re.finditer(r"#(\d+)\s*=\s*CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(([^)]*)\)\s*\)", t)}
    ids = re.findall(r"=\s*VERTEX_POINT\s*\(\s*'[^']*'\s*,\s*#(\d+)\s*\)", t)
    return [tuple(float(v) for v in pts[i].replace("\n", "").split(",")) for i in ids]


@pytest.fixture(scope="module")
def board():
    return (PROJ / PCB).read_text()


@pytest.fixture(scope="module")
def old_board():
    old = git_show(BASE_REV, f"sh101-control/{PCB}")
    if old is None:
        pytest.skip(f"needs git and commit {BASE_REV}")
    import apply_5h
    return apply_5h.remove_pcb(old)[0]                                 # Task 5h deletions taken out


@pytest.fixture(scope="module")
def old_sch():
    old = git_show(BASE_REV, f"sh101-control/{SCH}")
    if old is None:
        pytest.skip(f"needs git and commit {BASE_REV}")
    import apply_5h
    return apply_5h.remove_sch(old)[0]                                 # Task 5h deletions taken out


# ------------------------------------------------------------------------------- 1. MPN and footprint
def test_mpn_and_footprint_in_schematic_and_pcb(board):
    syms = sym_blocks((PROJ / SCH).read_text())
    fps = blocks_by_ref(board, set(REFS))
    for ref, (mpn, fp) in PART.items():
        s, f = syms[ref], fps[ref]
        assert prop(s, "Footprint") == f"sh-101:{fp}", ref
        assert f.startswith(f'\n\t(footprint "sh-101:{fp}"'), ref
        assert prop(s, "MPN") == mpn and prop(f, "MPN") == mpn, ref
        for name in ("Value", "Description", "Datasheet"):
            assert prop(s, name) == prop(f, name), (ref, name)


def test_no_l202_footprint_or_model():
    """Ruling P5: S6 stays on the L102 footprint; the DPDT L202 of the first 5f scope is not in the library."""
    assert not list(LIBFP.glob("*L202*")) and not list(MADE_DIR.glob("L202*"))
    assert not hasattr(mf, "l202")


@pytest.mark.parametrize("fp", sorted(MODEL))
def test_library_models_are_the_5f_models(fp):
    text = (LIBFP / f"{fp}.kicad_mod").read_text()
    assert text == mf.FOOTPRINTS[fp]()                                # the file is the generator's output
    assert models(text) == [(MADE + MODEL[fp], "0 0 0", "1 1 1", "0 0 0")], fp
    assert (MADE_DIR / MODEL[fp]).exists()
    mpn = MODEL[fp].replace(".step", "")
    assert mpn in re.search(r'\(descr "([^"]*)"', text).group(1), fp


# ------------------------------------------------------------------------------- 2. models and heights
def zmax(path):
    return max(v[2] for v in step_vertices(path))


@pytest.mark.parametrize("name,act,cols,rows", [("L203031MS02Q.step", "03", 2, [-3, -1, 1, 3]),
                                               ("L102021MS02Q.step", "02", 1, [-2, 0, 2])])
def test_ck_actuator_heights(name, act, cols, rows):
    v = step_vertices(MADE_DIR / name)
    top = max(z for _, _, z in v)
    assert top == pytest.approx(HOUSING_TOP + ACTUATOR[act], abs=0.01)       # 03: 18.62, 02: 17.60 above the seat
    assert any(abs(z - HOUSING_TOP) < 1e-3 for _, _, z in v)                   # housing top 9.09
    act_xy = [(x, y) for x, y, z in v if z > HOUSING_TOP + 0.5]
    assert max(abs(x) for x, _ in act_xy) <= 0.125 * IN / 2 + 1e-3          # actuator .125 across the slide
    terms = [(x, -y) for x, y, z in v if z < -1.0]                      # terminal tips, footprint frame
    sides = [s for s in (-1, 1) if any(x * s > 0 for x, _ in terms)]
    assert len(sides) == cols
    for side in sides:                                                  # columns at +-.225/2 (SP: the right one)
        xs = [x for x, _ in terms if x * side > 0]
        assert (min(xs) + max(xs)) / 2 == pytest.approx(side * COL / 2, abs=0.01), side
    assert cols == 2 or sides == [1]
    assert sorted({round(2 * y / ROW) for _, y in terms}) == rows          # half-row units


def test_ck_old_models_kept_at_actuator_01():
    for name in ("L203011MS02Q.step", "L102011MS02Q.step"):
        assert zmax(MADE_DIR / name) == pytest.approx(HOUSING_TOP + ACTUATOR["01"], abs=0.01)


def test_ptv09a_4025f_shaft():
    v = step_vertices(MADE_DIR / "PTV09A-4025F-B104.step")
    shaft = [(x, y, z) for x, y, z in v if math.hypot(x, y) <= 3.05 and z > 8.5]
    assert max(z for *_, z in shaft) == pytest.approx(PTV_L, abs=0.01)       # L = 25 (+-0.5) above the seat
    assert any(abs(z - (PTV_L - PTV_F)) < 0.01 for *_, z in shaft)          # the flat runs 12 mm from the tip
    old = step_vertices(MADE_DIR / "PTV09A-4020F-B104.step")
    below = lambda vs: sorted((round(x, 3), round(y, 3), round(z, 3)) for x, y, z in vs if z < 8.0)  # noqa: E731
    assert below(v) == below(old)                                 # body, bracket and pins as the 4020F model


# ------------------------------------------------------------------------------- 3. nothing else changed
def test_board_identical_outside_the_5f_blocks(old_board):
    board = git_show("6b9c8f2", f"sh101-control/{PCB}")       # Task 13 replaced the working copper (same as R71)
    keys = tuple(ALL) + LATER + tuple(r for r in LATER_BLOCKS_5H if r not in ALL)
    ob, nb = blocks_by_ref(old_board, set(keys)), blocks_by_ref(board, set(keys))
    old, new = old_board, board
    for ref in keys:
        assert old.count(ob[ref]) == 1 and new.count(nb[ref]) == 1, ref
        old, new = old.replace(ob[ref], f"<{ref}>"), new.replace(nb[ref], f"<{ref}>")
    assert old == new


def test_five_blocks_change_only_model_descr_and_mpn(board, old_board):
    old_board = lock_all(old_board)[0]                                 # 4466c2c, 9 Nov 2026: all footprints locked
    ob, nb = blocks_by_ref(old_board, set(REFS)), blocks_by_ref(board, set(REFS))

    def bare(b):
        b = _MODEL.sub("", b)
        b = re.sub(r'\n\t\t\(descr "(?:[^"\\]|\\.)*"\)', "", b)
        return re.sub(r'(\n\t\t\(property "MPN" )"[^"]*"', r'\1""', b)
    for ref in REFS:
        assert bare(ob[ref]) == bare(nb[ref]), ref
        lib = (LIBFP / f"{PART[ref][1]}.kicad_mod").read_text()
        assert re.search(r'\(descr "((?:[^"\\]|\\.)*)"\)', nb[ref]).group(1) == \
            re.search(r'\(descr "((?:[^"\\]|\\.)*)"\)', lib).group(1), ref
        assert models(nb[ref]) == [(MADE + MODEL[PART[ref][1]], "0 0 0", "1 1 1", "0 0 0")], ref


def test_schematic_changes_only_the_mpn_of_the_five(old_sch):
    o_text, n_text = old_sch, r45_control.undo_sch((PROJ / SCH).read_text())
    old, new = sym_blocks(o_text), sym_blocks(n_text)
    blank = lambda t: re.sub(r'(\n\t\t\(property "MPN" )"[^"]*"', r'\1""', t)  # noqa: E731
    for ref in REFS:
        assert blank(old[ref]) == blank(new[ref]), ref
        o_text, n_text = o_text.replace(old[ref], f"<{ref}>"), n_text.replace(new[ref], f"<{ref}>")
    for ref in CAPS:                                  # C63 / C64: Description, Datasheet set, MPN added (no other change)
        assert strip_fields(old[ref]) == strip_fields(new[ref]), ref
        o_text, n_text = o_text.replace(old[ref], f"<{ref}>"), n_text.replace(new[ref], f"<{ref}>")
    blank_fp = lambda t: re.sub(r'(\n\t\t\(property "Footprint" )"[^"]*"', r'\1""', t)  # noqa: E731
    for ref in ("C61",):                              # C61 (C2): also the Footprint field
        assert blank_fp(strip_fields(old[ref])) == blank_fp(strip_fields(new[ref])), ref
        o_text, n_text = o_text.replace(old[ref], f"<{ref}>"), n_text.replace(new[ref], f"<{ref}>")
    for ref in LATER + LATER_SYMBOLS_5H:
        o_text, n_text = o_text.replace(old[ref], f"<{ref}>"), n_text.replace(new[ref], f"<{ref}>")
    assert o_text == n_text


def strip_fields(block):
    """A symbol / footprint block without its MPN property and with Description / Datasheet values blanked."""
    block = re.sub(r'\n(\t+)\(property "MPN" "[^"]*"\n(?:\1\t[^\n]*\n)*?\1\)', "", block)
    return re.sub(r'(\n\t\t\(property "(?:Description|Datasheet)" )"[^"]*"', r'\1""', block)


KICAD_FP = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints/Capacitor_THT.pretty")
PANELS = REPO / "panels"
_PADLINE = re.compile(r'\(pad "([^"]*)" thru_hole (\w+)\n\t+\(at (-?[\d.]+) (-?[\d.]+)(?: -?[\d.]+)?\)\n\t+'
                      r'\(size ([\d.]+) ([\d.]+)\)\n\t+\(drill ([\d.]+)\)')


def pad_list(text):
    return sorted(m.groups() for m in _PADLINE.finditer(text))


def fp_at(block):
    m = re.search(r"\n\t\t\(at (-?[\d.]+) (-?[\d.]+)(?: (-?[\d.]+))?\)", block)
    return float(m.group(1)), float(m.group(2)), float(m.group(3) or 0)


def crtyd_bbox(block):
    """Board-frame bounding box of a footprint's F.CrtYd shapes (rect / line / circle / poly), or None."""
    x0, y0, rot = fp_at(block)
    a = math.radians(rot)
    pts = []
    for m in re.finditer(r"\n\t\t\(fp_(rect|line|circle|poly)\n(.*?)\n\t\t\)", block, re.S):
        if '(layer "F.CrtYd")' not in m.group(2):
            continue
        xy = [(float(u), float(v)) for u, v in re.findall(r"\((?:start|end|center|xy) (-?[\d.]+) (-?[\d.]+)\)", m.group(2))]
        if m.group(1) == "circle":
            (cx, cy), (ex, ey) = xy[:2]
            r = math.dist((cx, cy), (ex, ey))
            xy = [(cx - r, cy - r), (cx + r, cy + r), (cx - r, cy + r), (cx + r, cy - r)]
        elif m.group(1) == "rect":
            (ax, ay), (bx, by) = xy[:2]
            xy = [(ax, ay), (bx, by), (ax, by), (bx, ay)]
        pts += [(x0 + x * math.cos(a) + y * math.sin(a), y0 - x * math.sin(a) + y * math.cos(a)) for x, y in xy]
    if not pts:
        return None
    return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)


def test_c61_lying_library_footprint():
    text = (LIBFP / f"{C61_FP}.kicad_mod").read_text()
    assert text == mf.FOOTPRINTS[C61_FP]()
    if (KICAD_FP / "C_Radial_D6.3mm_H7.0mm_P2.50mm.kicad_mod").exists():   # the same holes as KiCad's standing part
        assert pad_list(text) == pad_list((KICAD_FP / "C_Radial_D6.3mm_H7.0mm_P2.50mm.kicad_mod").read_text())
    body = re.search(r'\(fp_rect\n\t\t\(start (-?[\d.]+) (-?[\d.]+)\)\n\t\t\(end (-?[\d.]+) (-?[\d.]+)\)'
                     r'(?:\n\t\t[^\n]*)*?\n\t\t\(layer "F.Fab"\)', text)
    x0, y0, x1, y1 = (float(v) for v in body.groups())
    assert (x1 - x0, y1 - y0) == (pytest.approx(6.3), pytest.approx(11.2)) and y0 >= 1.5    # D x L, beside the holes
    assert (x0 + x1) / 2 == pytest.approx(1.25)
    assert models(text) == [("${KICAD10_3DMODEL_DIR}/Capacitor_THT.3dshapes/C_Radial_D6.3mm_H11.0mm_P2.50mm.step",
                             "0 -2 3.15", "1 1 1", "-90 0 0")]
    assert "LYING" in text and "ECE-A1HN100U" in text


def test_c61_lies_on_its_old_holes_and_clears_its_neighbours(board, old_board):
    syms = sym_blocks((PROJ / SCH).read_text())
    s, f = syms["C61"], blocks_by_ref(board, {"C61"})["C61"]
    o = blocks_by_ref(old_board, {"C61"})["C61"]
    assert prop(s, "Footprint") == f"sh-101:{C61_FP}" and f.startswith(f'\n\t(footprint "sh-101:{C61_FP}"')
    assert prop(s, "MPN") == prop(f, "MPN") == "ECE-A1HN100U" and prop(s, "Value") == "10u 16V BP"
    assert "lying" in prop(s, "Description") and prop(s, "Description") == prop(f, "Description")
    assert fp_at(f) == fp_at(o)                                         # same place and rotation
    assert pad_list(f) == pad_list(o)                                  # same holes, pads
    nets = lambda b: sorted(re.findall(r'\(pad "([^"]+)"[^\n]*\n(?:\t\t\t[^\n]*\n)*?\t\t\t\(net "([^"]*)"\)', b))  # noqa: E731
    assert nets(f) == nets(o)
    mine = crtyd_bbox(f)
    others = {}
    for m in re.finditer(r'\n\t\(footprint "[^"]+"\n.*?\n\t\)', board, re.S):
        r = re.search(r'\(property "Reference" "([^"]*)"', m.group(0)).group(1)
        if r != "C61":
            others[r] = crtyd_bbox(m.group(0))
    for r, bb in others.items():
        if bb:
            assert bb[2] <= mine[0] or bb[0] >= mine[2] or bb[3] <= mine[1] or bb[1] >= mine[3], r
    for so in json.loads((PANELS / "standoffs.json").read_text()):            # standoff heads (washer 7 mm)
        dx = max(mine[0] - so["x"], 0, so["x"] - mine[2])
        dy = max(mine[1] - so["y"], 0, so["y"] - mine[3])
        assert math.hypot(dx, dy) > 3.5, so["id"]
    for c in json.loads((PANELS / "stack.json").read_text())["controls"]:       # nothing under a panel opening
        mx, my = c["mid"]
        half = (3.0, 18.0) if c["kind"] in ("slider", "slide_switch") else (7.0, 7.0)
        assert mine[2] <= mx - half[0] or mine[0] >= mx + half[0] or mine[3] <= my - half[1] or mine[1] >= my + half[1], c["ref"]


def test_c63_c64_low_profile_parts_on_the_same_footprint(board, old_board):
    """Ruling C1: same footprint and pads, 50 V >= 2 x the rail on the cap's nets, MPN + assembly note, 4 x 7 model."""
    syms = sym_blocks((PROJ / SCH).read_text())
    old_board = lock_all(old_board)[0]                                 # 4466c2c, 9 Nov 2026: all footprints locked
    nb, ob = blocks_by_ref(board, set(CAPS)), blocks_by_ref(old_board, set(CAPS))
    for ref, (mpn, value, rail, rating) in CAPS.items():
        s, f = syms[ref], nb[ref]
        assert prop(s, "Footprint") == CP_FP and f.startswith(f'\n\t(footprint "{CP_FP}"'), ref
        assert prop(s, "MPN") == mpn and prop(f, "MPN") == mpn, ref
        assert prop(s, "Value") == value == prop(f, "Value"), ref
        for name in ("Description", "Datasheet"):
            assert prop(s, name) == prop(f, name), (ref, name)
        d = prop(s, "Description")
        assert "4 x 7" in d and "formed" in d and "2.0 mm" in d and mpn in d, ref
        assert prop(s, "Datasheet").startswith("https://"), ref
        nets = set(re.findall(r'\(net "([^"]*)"\)', f))
        assert nets == {rail, "GNDPWR"}, (ref, nets)
        assert rating >= 2 * float(rail.strip("+V")), ref
        assert models(f) == [(CP_MODEL, "0 0 0", "1 1 1", "0 0 0")], ref
        assert strip_fields(_MODEL.sub("", ob[ref])) == strip_fields(_MODEL.sub("", f)), ref


def netlist_pins(sch_text, tmp):
    """{(ref, pin): net name} from kicad-cli's netlist of a scratch copy of the schematic."""
    tmp.mkdir(parents=True, exist_ok=True)
    for f in ("sh-101_control_board.kicad_pro", "sym-lib-table", "fp-lib-table"):
        if (PROJ / f).exists():
            shutil.copy(PROJ / f, tmp / f)
    (tmp / SCH).write_text(sch_text)
    out = tmp / "net.xml"
    subprocess.run([str(KICAD_CLI), "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out),
                    str(tmp / SCH)], check=True, capture_output=True)
    pins = {}
    for net in ET.parse(out).getroot().iter("net"):
        for node in net.iter("node"):
            pins[(node.get("ref"), node.get("pin"))] = net.get("name")
    return pins


@pytest.mark.skipif(not KICAD_CLI.exists(), reason="needs kicad-cli")
def test_schematic_netlist_unchanged(old_sch, tmp_path):
    """COMPARE (verify.sh) reads the schematic netlist only: the same pins on the same nets keep it unchanged."""
    before = netlist_pins(old_sch, tmp_path / "old")
    after = netlist_pins((PROJ / SCH).read_text(), tmp_path / "new")
    assert after == r45_control.with_r45(before) and len(after) > 250


def test_gate_keeps_the_task5_s6_map():
    import check_replaced_nets as cr
    assert cr.hole_pins("S6", 6) == {0: "3", 1: "3", 2: "2", 3: "2", 4: "1", 5: "1"}


# ------------------------------------------------------------------------------- 6. BOM
BOM_WANT = {   # group -> (main MPN, distributor), (alt MPN, distributor)
    "SW4/SW5": (("L203031MS02Q", "Mouser"), ("L203011MS02Q", "DigiKey")),
    "S7": (("L203031MS02Q", "Mouser"), ("L203011MS02Q", "DigiKey")),
    "S6": (("L102021MS02Q", "DigiKey"), ("L102021MS02Q", "Mouser")),
    "RV9": (("PTV09A-4025F-B104", "DigiKey"), ("PTV09A-4025F-B104", "Mouser")),
    "LP": (("PLP2-125", "DigiKey"), ("PLP2-125", "Mouser")),
    "SO": (("970100321", "DigiKey"), ("970100321", "Mouser")),
}
C_WANT = {"C63": (("EEA-GA1H2R2", "Mouser"), ("EEA-GA1H2R2", "DigiKey")),
          "C64": (("ESS105M050AB2AA", "Mouser"), ("ESS105M050AB2AA", "DigiKey")),
          "C61": (("ECE-A1HN100U", "Mouser"), ("ECE-A1HN100UB", "Mouser"))}


def test_bom_carries_the_5f_parts():
    cands = json.loads((ROOT / "candidates.json").read_text())
    for g, ((mpn, dist), (amp, adist)) in BOM_WANT.items():
        rows = [c for c in cands if c["group"] == g]
        main = [c for c in rows if c["rank"] == "main"]
        alt = [c for c in rows if c["rank"] == "alt"]
        assert [(c["mpn"], c["distributor"]) for c in main] == [(mpn, dist)], g
        assert [(c["mpn"], c["distributor"]) for c in alt] == [(amp, adist)], g
        for c in main + alt:
            assert c["checked"] == "2026-11-07" and int(c["stock"]) > 0, c["mpn"]
            assert "product page" in c["stock_source"], c["mpn"]
            assert "/ProductDetail/" in c["url"] or "/products/detail/" in c["url"], c["mpn"]
    mech = {c["mpn"]: c for c in cands if c.get("mechanical") and c["group"] != "TILE"}
    assert set(mech) == {"PLP2-125", "970100321"}
    assert mech["PLP2-125"]["qty"] == 2 and mech["970100321"]["qty"] == 8
    for gone in ("L202031MS02Q", "PLP2-350", "970150321"):                   # first 5f scope, replaced by P5
        assert not [c for c in cands if c["mpn"] == gone], gone
    for ref, ((mpn, dist), (amp, adist)) in C_WANT.items():                    # ruling C1
        rows = [c for c in cands if c["group"] == "C" and c["refs"] == [ref]]
        assert [(c["mpn"], c["distributor"], c["rank"]) for c in rows] == [(mpn, dist, "main"), (amp, adist, "alt")]
        for c in rows:
            assert c["checked"] == "2026-11-07" and int(c["stock"]) > 0 and "product page" in c["stock_source"]
            if ref == "C61":
                assert "lying" in c["note"] and c["pins_mm"] == [[0, 0], [2.5, 0]], c["mpn"]
            else:
                assert "formed" in c["note"] and c["pins_mm"] == [[0, 0], [2.0, 0]], c["mpn"]
    md = (ROOT / "bom.md").read_text()
    assert "EEA-GA1H2R2" in md and "ESS105M050AB2AA" in md and "ECA-1HM2R2" not in md
    for c in cands:
        if c["group"] in ("SW4/SW5", "S7") and c["rank"] == "alt":
            assert c.get("compromise"), c["mpn"]                    # actuator 01: below the panel face
    with (ROOT / "bom.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    for g in BOM_WANT:
        want = {(c["mpn"], c["rank"], str(c["stock"])) for c in cands if c["group"] == g}
        assert {(r["mpn"], r["rank"], r["stock"]) for r in rows if r["group"] == g} == want, g
    md = (ROOT / "bom.md").read_text()
    for c in cands:
        if c["group"] in BOM_WANT:
            assert c["mpn"] in md and f"{c['stock']:,}".replace(",", " ") in md, c["mpn"]
    assert "[SS-23H06" not in md and "[L102011MS02Q" not in md            # no longer a BOM row
