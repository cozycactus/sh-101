"""Task 5g (user decision 2026-11-07, panel face 12 mm): S2 / S3 E-Switch KC34 -> Grayhill 56DP30-01-2-AJN.

Grayhill Series 56 datasheet rev 2024/10 (grayhill.com/wp-content/uploads/media/56-datasheet.pdf):
  * p.2 "Rear View" (30 deg): 12 terminals on a .366 (9.30) circle of centres, 30 deg apart, POS. 1 15 deg below
    the horizontal on the LEFT; 2-pole commons on a .190 (4.83) circle, straight above and below the shaft;
  * p.2 "Circuit as Viewed from Shaft End", TWO POLES: terminal 1 15 deg below the horizontal on the RIGHT, numbers
    clockwise; C1 (pole 1: terminals 1-6) below the shaft, C2 (pole 2: terminals 7-12) above; the rotor of pole 1
    touches 1, of pole 2 touches 7 in position 1;
  * p.1 PC-mount front view (bushing flats and shaft visible = shaft end): POS. 1 at Angle A = 105 deg clockwise from
    the bushing-flat line, i.e. on the right 15 deg below the horizontal - the same side as the circuit diagram and
    the mirror of the rear view.  So the circuit diagram is the front view, and a top-side part seen from above
    (KiCad's footprint view) is seen from the shaft end.
  * positions advance clockwise from the front (1 -> 2 -> ...), the adjustable stops limit the travel to positions
    1-4: position 1 = fully counter-clockwise (rulings R53 / R55: S3 16', S2 TRIANGLE there).
Pad numbers = pins of symbol sh-101:SR1712F-0204-20F0A-N9-N-027 (pinmap footprint, as the KC34 one): C1 -> 1,
T1..T4 -> 5,4,3,2 (positions 1..4 of pole 1), C2 -> 10, T7..T10 -> 9,8,7,6; unused T6 / T12 carry the symbol's
unconnected MH1 / MH2 (KiCad parity needs a pad for every symbol pin), T5 / T11 are unplated holes (no copper, so a
track can reach the commons inside the ring).

Checked here (step 2 of the Task 5g brief):
  * library footprint at the datasheet positions with that pad map, 3D model in the footprint frame (offset 0);
  * position 1 through the pad nets on the board (S3 16' = Net-(J11-Pin_3), S2 TRIANGLE = Net-(S2-NC_1)) with the
    positions running clockwise seen from the top;
  * shaft centre unchanged, rotation = best function fit, the board is byte-identical outside the S2 / S3 blocks,
    identity, fields and pad nets kept;
  * schematic: only Footprint / MPN / Description / Datasheet of S2 / S3 change and the netlist (COMPARE) stays;
  * the replaced-part gate map agrees with the footprint; the BOM carries the Grayhill part.
The board / schematic tests read the working project (T5G_PROJ names another one, e.g. the candidate).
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
import apply_5h  # noqa: E402
import make_footprints as mf  # noqa: E402
from splice import blocks_by_ref  # noqa: E402
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import r45_control  # noqa: E402

# Changed after Task 5g (R39: these tests take later tasks' changes out of the comparison).  Task 5h: J7, J8, J20 and
# their schematic labels / note deleted (whole blocks: the base is compared with them taken out by tools/apply_5h);
# the sliders RV10-RV25 moved to RV24's level, R185 moved along its axis, RV10 / RV18 Footprint field (Lug2.2).
LATER_BLOCKS_5H = tuple(f"RV{i}" for i in range(10, 26)) + ("R185",)
LATER_SYMBOLS_5H = ("RV10", "RV18")

PROJ = pathlib.Path(os.environ.get("T5G_PROJ", REPO / "sh101-control"))
BASE_REV = "5fe7903"             # Task 5f (C2) working PCB / schematic: the last board before Task 5g
PCB, SCH = "sh-101_control_board.kicad_pcb", "sh-101_control_board.kicad_sch"
LIBFP = REPO / "lib" / "footprints" / "sh-101.pretty"
NAME = "SW_Rotary_Grayhill_56DP30_DP6T_SR1712F-pinmap"
OLD_NAME = "SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap"
MADE = "${KIPRJMOD}/../lib/3dmodels/sh101_made/"
STEP = REPO / "lib" / "3dmodels" / "sh101_made" / "56DP30-01-2-AJN.step"
MPN = "56DP30-01-2-AJN"
DS = "https://grayhill.com/wp-content/uploads/media/56-datasheet.pdf"
KICAD_CLI = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")
REFS = ("S2", "S3")

IN = 25.4
D_RING, D_COMMON = 0.366 * IN, 0.190 * IN      # 9.30 / 4.83 circles of centres (p.2)
DRILL = 1.0                                     # < the .046 (1.17 -0.10) terminal shoulder: the part seats on it
MAP = {"C1": "1", 1: "5", 2: "4", 3: "3", 4: "2", "C2": "10", 7: "9", 8: "8", 9: "7", 10: "6", 6: "MH1", 12: "MH2",
       5: None, 11: None}                       # None: unplated hole
POS = {1: (1, 7), 2: (2, 8), 3: (3, 9), 4: (4, 10)}     # position -> (pole-1 terminal, pole-2 terminal)
S23 = {"1": 13, "10": 14, "2": 11, "3": 10, "4": 9, "5": 8, "6": 7, "7": 6, "8": 5, "9": 4}  # pin -> original hole


def drawing_xy(term):
    """Datasheet position, front (shaft end) = top view, KiCad frame (y down on screen)."""
    if isinstance(term, int):
        a = math.radians(15 + 30 * (term - 1))            # T1 15 deg below +x, numbers clockwise on screen
        return D_RING / 2 * math.cos(a), D_RING / 2 * math.sin(a)
    return {"C1": (0.0, D_COMMON / 2), "C2": (0.0, -D_COMMON / 2)}[term]


_PAD = re.compile(r'\(pad "([^"]*)" (np_thru_hole|thru_hole) (\w+)\n\t+\(at (-?[\d.]+) (-?[\d.]+)(?: -?[\d.]+)?\)\n\t+'
                  r'\(size ([\d.]+) ([\d.]+)\)\n\t+\(drill ([\d.]+)\)((?:\n\t+[^\n]*)*?)\n\t+\)')
_MODEL = re.compile(r'\n(\t+)\(model "([^"]*)"\n\t+\(offset\n\t+\(xyz ([^)]*)\)\n\t+\)\n\t+\(scale\n\t+\(xyz ([^)]*)\)'
                    r'\n\t+\)\n\t+\(rotate\n\t+\(xyz ([^)]*)\)\n\t+\)\n\t+\)')


def pads(text):
    """[{num, kind, shape, x, y, w, h, drill, net}] in the footprint's own frame."""
    out = []
    for m in _PAD.finditer(text):
        net = re.search(r'\(net "([^"]*)"\)', m.group(9))
        out.append(dict(num=m.group(1), kind=m.group(2), shape=m.group(3), x=float(m.group(4)), y=float(m.group(5)),
                        w=float(m.group(6)), h=float(m.group(7)), drill=float(m.group(8)),
                        net=net.group(1) if net else None))
    return out


def pad_at(text, term):
    x, y = drawing_xy(term)
    hit = [p for p in pads(text) if math.dist((p["x"], p["y"]), (x, y)) < 1e-3]
    assert len(hit) == 1, (term, hit)
    return hit[0]


def models(text):
    return [(m.group(2), m.group(3), m.group(4), m.group(5)) for m in _MODEL.finditer(text)]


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


def fp_at(block):
    m = re.search(r"\n\t\t\(at (-?[\d.]+) (-?[\d.]+)(?: (-?[\d.]+))?\)", block)
    return float(m.group(1)), float(m.group(2)), float(m.group(3) or 0)


def to_board(block, xy):
    """Footprint-frame point -> board mm (KiCad orientation: counter-clockwise on screen, y down)."""
    x0, y0, rot = fp_at(block)
    a = math.radians(rot)
    x, y = xy
    return x0 + x * math.cos(a) + y * math.sin(a), y0 - x * math.sin(a) + y * math.cos(a)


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
    return apply_5h.remove_pcb(old)[0]                                 # Task 5h deletions taken out


@pytest.fixture(scope="module")
def old_sch():
    old = git_show(BASE_REV, f"sh101-control/{SCH}")
    if old is None:
        pytest.skip(f"needs git and commit {BASE_REV}")
    return apply_5h.remove_sch(old)[0]                                 # Task 5h deletions taken out


# ------------------------------------------------------------------------------- 1. library footprint
def lib_text():
    return (LIBFP / f"{NAME}.kicad_mod").read_text()


def test_library_footprint_follows_the_datasheet():
    text = lib_text()
    assert text == mf.FOOTPRINTS[NAME]()                              # the file is the generator's output
    got = pads(text)
    assert len(got) == 14
    for term, num in MAP.items():
        p = pad_at(text, term)
        assert p["drill"] == pytest.approx(DRILL), term
        if num is None:                                               # T5 / T11: unplated, no number, no copper
            assert (p["kind"], p["num"], p["w"]) == ("np_thru_hole", "", pytest.approx(DRILL)), term
        else:
            assert (p["kind"], p["num"]) == ("thru_hole", num), term
            assert (p["w"] - DRILL) / 2 >= 0.3 - 1e-9, term
    plated = [p for p in got if p["kind"] == "thru_hole"]
    for i, a in enumerate(plated):                                    # board clearance 0.4 between pads
        for b in plated[i + 1:]:
            ra = math.hypot(a["w"], a["h"]) / 2 if a["shape"] == "rect" else a["w"] / 2
            rb = math.hypot(b["w"], b["h"]) / 2 if b["shape"] == "rect" else b["w"] / 2
            gap = math.dist((a["x"], a["y"]), (b["x"], b["y"])) - ra - rb
            assert gap >= 0.4 - 0.1 * (a["shape"] == "rect" or b["shape"] == "rect"), (a["num"], b["num"], gap)
    descr = re.search(r'\(descr "([^"]*)"\)', text).group(1)
    for word in ("Grayhill", MPN, "56-datasheet", "Rear View", "Shaft End", "fully CCW", "unplated"):
        assert word in descr, word


def test_positions_run_clockwise_seen_from_the_top():
    """Front (shaft end) = top view: position k+1 is 30 deg clockwise on screen (y down) of position k, on both
    poles; the rotor of pole 1 starts at T1 (15 deg below +x), pole 2 opposite."""
    text = lib_text()
    by_num = {p["num"]: p for p in pads(text) if p["num"]}
    for pole in (0, 1):
        angs = [math.degrees(math.atan2(by_num[MAP[POS[k][pole]]]["y"], by_num[MAP[POS[k][pole]]]["x"]))
                for k in (1, 2, 3, 4)]
        for a, b in zip(angs, angs[1:]):
            assert (b - a) % 360 == pytest.approx(30.0, abs=1e-3), (pole, angs)
    assert math.degrees(math.atan2(by_num["5"]["y"], by_num["5"]["x"])) == pytest.approx(15.0, abs=1e-3)
    assert by_num["1"]["y"] > 0 > by_num["10"]["y"]                     # C1 below, C2 above the shaft


def test_library_model_in_the_footprint_frame():
    text = lib_text()
    assert models(text) == [(MADE + STEP.name, "0 0 0", "1 1 1", "0 0 0")]
    assert STEP.exists()


# ------------------------------------------------------------------------------- 2. 3D model
def test_model_pins_go_through_the_holes_and_heights_match_the_drawing():
    text = lib_text()
    holes = [(p["x"], p["y"], p["drill"]) for p in pads(text)]
    v = step_vertices(STEP)
    below = [(x, -y, z) for x, y, z in v if z < -0.3]                  # model y = -footprint y
    assert below
    for x, y, z in below:
        assert min(math.dist((x, y), (hx, hy)) - d / 2 for hx, hy, d in holes) <= 0.2, (x, y, z)
    for hx, hy, d in holes:                                           # 12 terminals + 2 commons, nothing else
        assert any(math.dist((x, y), (hx, hy)) <= d / 2 + 0.2 for x, y, _ in below), (hx, hy)
    assert not [p for p in below if math.hypot(p[0], p[1]) < 1.5]       # the 1-pole centre common is gone
    tips = [z for *_, z in below]
    assert -(0.110 + 0.015) * IN <= min(tips) <= -(0.110 - 0.015) * IN   # terminals .110 +- .015 below the seat
    top = max(z for *_, z in v)
    assert top == pytest.approx((0.377 + 0.250 + 0.375) * IN, abs=(0.020 + 0.015 + 0.015) * IN)   # shaft tip 25.45
    face = max(z for x, y, z in v if math.hypot(x, y) > 6.0)           # housing front = mounting face
    assert face == pytest.approx(0.377 * IN, abs=0.020 * IN)          # 9.58 +- 0.51 above the seat
    shaft = [(x, y) for x, y, z in v if z > top - 6.0]   # the flatted end (Grayhill's retaining ring sits at the bushing)
    assert shaft and max(math.hypot(x, y) for x, y in shaft) <= 0.125 * IN / 2 + 0.01   # 3.18 shaft on the origin
    body = max(math.hypot(x, y) for x, y, z in v if 0.5 < z < face - 0.5)
    assert body == pytest.approx(0.500 * IN / 2, abs=0.015 * IN / 2)   # body 12.70 +- 0.38


# ------------------------------------------------------------------------------- 3. board
NETS = {   # (ref, terminal) -> schematic net (unchanged schematic: S3 16'/8'/4'/2', S2 TRIANGLE..NOISE)
    ("S3", 1): "Net-(J11-Pin_3)", ("S3", 2): "Net-(J11-Pin_3)", ("S3", 3): "unconnected-(S3-NO_1-Pad3)",
    ("S3", 4): "unconnected-(S3-NC_1-Pad2)", ("S3", 7): "Net-(J11-Pin_4)", ("S3", "C1"): "Net-(J11-Pin_5)",
    ("S3", "C2"): "Net-(J11-Pin_5)",
    ("S2", 1): "Net-(S2-NC_1)", ("S2", 2): "unconnected-(S2-NO_2-Pad4)", ("S2", 7): "Net-(S2-NO_6)",
    ("S2", "C1"): "Net-(J1-Pin_11)", ("S2", "C2"): "Net-(S2-COMMON_2)",
}


def test_position_1_through_the_pad_nets(board):
    blk = blocks_by_ref(board, set(REFS))
    for ref in REFS:
        b = blk[ref]
        # locked since 4466c2c (9 Nov 2026, all footprints); not flipped
        assert b.startswith(f'\n\t(footprint "sh-101:{NAME}"\n\t\t(locked yes)\n\t\t(layer "F.Cu")'), ref
        for (r, term), net in NETS.items():
            if r == ref:
                p = pad_at(b, term)
                assert (p["num"], p["net"]) == (MAP[term], net), (ref, term, p)
        for term in (5, 11):
            p = pad_at(b, term)
            assert p["kind"] == "np_thru_hole" and p["net"] is None, (ref, term)
        # position 1 (T1 / T7) is the start of the clockwise run of the four positions: fully counter-clockwise
        for pole in (0, 1):
            angs = [math.degrees(math.atan2(*reversed(drawing_xy(POS[k][pole])))) for k in (1, 2, 3, 4)]
            assert all((b2 - a2) % 360 == pytest.approx(30.0) for a2, b2 in zip(angs, angs[1:]))


def best_rotation(centre, holes):
    """Independent re-run of the placement rule: largest pin -> function-hole distance, ties by the sum."""
    loc = {MAP[t]: drawing_xy(t) for t in MAP if MAP[t] and MAP[t] in S23}
    best = None
    for k in range(720):
        rot = k * 0.5
        a = math.radians(rot)
        d = []
        for pin, h in S23.items():
            x, y = loc[pin]
            d.append(math.dist((centre[0] + x * math.cos(a) + y * math.sin(a),
                                centre[1] - x * math.sin(a) + y * math.cos(a)), holes[h]))
        key = (round(max(d), 6), sum(d))
        if best is None or key < best[0]:
            best = (key, rot)
    return best[1], best[0][0]


def test_place_rotation_and_pin_distances(board, old_board):
    cur = json.loads((ROOT / "holes-curated.json").read_text())
    nb, ob = blocks_by_ref(board, set(REFS)), blocks_by_ref(old_board, set(REFS))
    for ref in REFS:
        x, y, rot = fp_at(nb[ref])
        ox, oy, _ = fp_at(ob[ref])
        assert (x, y) == (ox, oy), ref                                 # shaft centre on the original ring centre
        want, mx = best_rotation((x, y), cur["parts"][ref])
        assert rot % 360 == pytest.approx(want), ref
        holes = cur["parts"][ref]
        d = {pin: math.dist(to_board(nb[ref], (p["x"], p["y"])), holes[S23[pin]])
             for p in pads(nb[ref]) for pin in [p["num"]] if pin in S23}
        assert len(d) == 10 and max(d.values()) == pytest.approx(mx, abs=1e-3), ref
        assert max(d.values()) < 6.7, (ref, d)                       # panel survey estimate ~6.5 mm


def test_board_identical_outside_s2_s3(old_board):
    board = git_show("6b9c8f2", f"sh101-control/{PCB}")       # Task 13 replaced the working copper (same as R71)
    ob, nb = blocks_by_ref(old_board, set(REFS)), blocks_by_ref(board, set(REFS))
    old, new = old_board, board
    for ref in REFS:
        assert ob[ref].startswith(f'\n\t(footprint "sh-101:{OLD_NAME}"'), ref
        assert old.count(ob[ref]) == 1 and new.count(nb[ref]) == 1, ref
        old, new = old.replace(ob[ref], f"<{ref}>"), new.replace(nb[ref], f"<{ref}>")
    ol, nl = blocks_by_ref(old, set(LATER_BLOCKS_5H)), blocks_by_ref(new, set(LATER_BLOCKS_5H))
    for ref in LATER_BLOCKS_5H:
        old, new = old.replace(ol[ref], f"<{ref}>"), new.replace(nl[ref], f"<{ref}>")
    assert old == new


def test_s2_s3_keep_identity_fields_and_pad_nets(board, old_board):
    ob, nb = blocks_by_ref(old_board, set(REFS)), blocks_by_ref(board, set(REFS))
    syms = sym_blocks((PROJ / SCH).read_text())
    for ref in REFS:
        o, n = ob[ref], nb[ref]
        for key in ("uuid", "path", "sheetname", "sheetfile"):
            assert re.search(r"\n\t\t\(" + key + r' "[^"]*"\)', o).group(0) in n, (ref, key)
        assert prop(n, "Reference") == ref and prop(n, "Value") == prop(o, "Value") == "2P4T"
        assert prop(n, "MPN") == MPN and prop(n, "Datasheet") == DS
        for name in ("Value", "Description", "Datasheet", "MPN"):
            assert prop(n, name) == prop(syms[ref], name), (ref, name)

        def nets(b):
            return {p["num"]: p["net"] for p in pads(b) if p["num"]}
        assert nets(n) == nets(o) and len(nets(n)) == 12, ref
        func = lambda b: dict(re.findall(r'\(pad "([^"]+)" thru_hole[^\n]*\n(?:\t\t\t[^\n]*\n)*?'  # noqa: E731
                                         r'\t\t\t\(pinfunction "([^"]*)"\)', b))
        assert func(n) == func(o), ref
        assert models(n) == [(MADE + STEP.name, "0 0 0", "1 1 1", "0 0 0")], ref


# ------------------------------------------------------------------------------- 4. schematic, COMPARE
FIELDS = ("Footprint", "MPN", "Description", "Datasheet")


def blank(block):
    for name in FIELDS:
        block = re.sub(r'(\n\t\t\(property "' + name + r'" )"(?:[^"\\]|\\.)*"', r'\1""', block)
    return block


def test_schematic_changes_only_the_s2_s3_fields(old_sch):
    o_text, n_text = old_sch, r45_control.undo_sch((PROJ / SCH).read_text())
    old, new = sym_blocks(o_text), sym_blocks(n_text)
    for ref in REFS:
        assert blank(old[ref]) == blank(new[ref]), ref
        assert prop(new[ref], "Footprint") == f"sh-101:{NAME}" and prop(new[ref], "MPN") == MPN, ref
        assert prop(new[ref], "Datasheet") == DS and "Grayhill" in prop(new[ref], "Description"), ref
        assert "1-4" in prop(new[ref], "Description"), ref                     # stops set to positions 1-4
        o_text, n_text = o_text.replace(old[ref], f"<{ref}>"), n_text.replace(new[ref], f"<{ref}>")
    for ref in LATER_SYMBOLS_5H:
        o_text, n_text = o_text.replace(old[ref], f"<{ref}>"), n_text.replace(new[ref], f"<{ref}>")
    assert o_text == n_text


def netlist_pins(sch_text, tmp):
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
    """COMPARE (verify.sh) reads the schematic netlist: the same pins on the same nets keep it unchanged."""
    before = netlist_pins(old_sch, tmp_path / "old")
    after = netlist_pins((PROJ / SCH).read_text(), tmp_path / "new")
    assert after == r45_control.with_r45(before) and len(after) > 250


# ------------------------------------------------------------------------------- 5. gate map
def test_gate_map_agrees_with_the_grayhill_footprint():
    """The gate maps each original S2 / S3 hole to a symbol pin (R53).  Pad numbers are symbol pins, so the map stays;
    it must send the original position-k holes of each pole (pole A 8,9,10,11 / pole C 4,5,6,7, positions 1->4
    clockwise on the drawing) to the pins the Grayhill footprint puts on position k, and the commons 13 / 14 to C1 /
    C2."""
    import check_replaced_nets as cr
    for ref in REFS:
        hp = cr.hole_pins(ref, 15)
        for k, (t1, t2) in POS.items():
            assert hp[7 + k] == MAP[t1], (ref, k)                    # pole A: holes 8..11
            assert hp[3 + k] == MAP[t2], (ref, k)                    # pole C: holes 4..7
        assert hp[13] == MAP["C1"] and hp[14] == MAP["C2"], ref
        assert [h for h, p in hp.items() if p is None] == [0, 1, 2, 3, 12], ref
    assert "_KC" not in vars(cr) and cr.SWITCH_FUNC["S2"] is cr.SWITCH_FUNC["S3"]


# ------------------------------------------------------------------------------- 6. BOM
def test_bom_carries_the_grayhill_part():
    cands = json.loads((ROOT / "candidates.json").read_text())
    rows = [c for c in cands if c["group"] == "S2/S3"]
    assert [(c["rank"], c["mpn"], c["distributor"]) for c in rows] == [("main", MPN, "DigiKey"),
                                                                       ("alt", MPN, "Mouser")]
    main, alt = rows
    assert main["stock"] == 217 and alt["stock"] == 40
    for c in rows:
        assert c["checked"] == "2026-11-07" and "product page" in c["stock_source"], c["rank"]
        assert "/products/detail/" in c["url"] or "/ProductDetail/" in c["url"], c["rank"]
        assert c["datasheet"] == DS and c["refs"] == ["S2", "S3"]
        assert len(c["pins_mm"]) == 14 and "stop" in c["note"] and "1-4" in c["note"], c["rank"]
        assert c["step_url"].startswith("https://grayhill.com/"), c["rank"]
    assert not [c for c in cands if "KC34" in c["mpn"] or c["mpn"] in ("KC-34-A-9.5-01-N-P-S", "A30405RNCQ")]
    with (ROOT / "bom.csv").open(newline="") as f:
        got = [(r["mpn"], r["rank"], r["stock"]) for r in csv.DictReader(f) if r["group"] == "S2/S3"]
    assert got == [(MPN, "main", "217"), (MPN, "alt", "40")]
    md = (ROOT / "bom.md").read_text()
    assert f"[{MPN}](" in md and "[KC34A30.001NPS" not in md and "A30405RNCQ" not in md     # KC34 is no BOM row
    assert "упор" in md                                               # assembly note: stop pins at positions 1-4
