"""Task 5e (ruling R57): KC34 footprint per E-Switch drawing G510460 and the sh101_made 3D models.

Checked here:
  * the KC34 library footprint and the S2/S3 board blocks put the 12 terminals on the drawing's 22.20 circle and the
    3 commons on its 7.70 circle, at the drawing's angles, with 1.50 holes (15 places) and an annular ring of at
    least 0.35 mm; the pad numbers stay the R55 map (terminal -> pad mirrored per pole);
  * the KC34, PTA3043, PTV09A-4 and C&K L203 / L102 library footprints and the board blocks RV9, RV10-RV21, RV24,
    S2, S3, S6, S7, SW4, SW5 carry exactly one model: the lib/3dmodels/sh101_made STEP with offset 0 and rotate 0;
    RV22 / RV23 / RV25 keep Bourns' own PTL30 STEP;
  * outside those blocks the working PCB is byte-identical to the last commit before Task 5e (BASE_REV); inside the
    model-only blocks only the model entry changed; S2 / S3 keep place, rotation, uuid, path and pad nets.
Task 5f changed RV9, S6, S7, SW4 and SW5 again (taller parts, tests/test_task5f.py): the library checks follow
today's library (MODEL_FP), the board checks read the Task 5e board from git (RESULT_REV) unless T5E_PROJ names a
project to check (ruling R39: a task's tests do not read files that later tasks change).
"""
import math
import os
import pathlib
import re
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import make_footprints as mf  # noqa: E402
from splice import blocks_by_ref  # noqa: E402

PROJ = pathlib.Path(os.environ["T5E_PROJ"]) if os.environ.get("T5E_PROJ") else None
PCB = "sh-101_control_board.kicad_pcb"
BASE_REV = "53a32e9"              # last commit before Task 5e (plan amendment); its board is the 5e starting point
RESULT_REV = "d92154f"            # the Task 5e working PCB (R56); Task 5f changed five of its blocks again
LIBFP = REPO / "lib" / "footprints" / "sh-101.pretty"
MADE = "${KIPRJMOD}/../lib/3dmodels/sh101_made/"
KC = "SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap"

# E-Switch G510460 rev C "RECOMMENDED P.C.B. LAYOUT" (front / component-side view per R55, y down on screen):
# 12 terminals on 22.20 dia, 30 deg index, terminal 1 at 15 deg from the vertical below the shaft, numbers clockwise
# on screen; commons on 7.70 dia: B straight above the shaft, A and C 30 deg below the horizontal (left / right);
# holes 1.50 dia, 15 places.
D_OUTER, D_COMMON, DRILL = 22.20, 7.70, 1.50


def drawing_xy(term):
    if isinstance(term, int):
        a = math.radians(15 + 30 * (term - 1))       # clockwise on screen from "straight down"
        return -D_OUTER / 2 * math.sin(a), D_OUTER / 2 * math.cos(a)
    r = D_COMMON / 2
    return {"B": (0.0, -r), "A": (-r * math.cos(math.radians(30)), r * math.sin(math.radians(30))),
            "C": (r * math.cos(math.radians(30)), r * math.sin(math.radians(30)))}[term]


# R55 (Task 9c fix 2): pad numbers mirrored per pole, T1..T4 -> 5,4,3,2 and T9..T12 -> 9,8,7,6; A -> 1, C -> 10;
# pole B unused: T6 / T7 carry the symbol's MH1 / MH2, B, T5, T8 unnumbered.
R55 = {"A": "1", 1: "5", 2: "4", 3: "3", 4: "2", "C": "10", 9: "9", 10: "8", 11: "7", 12: "6", 6: "MH1", 7: "MH2",
       5: "", 8: "", "B": ""}

MODEL_FP_5E = {                  # the Task 5e state (board blocks of RESULT_REV)
    KC: "KC34A30.001NPS.step",
    "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5": "PTA3043-2015DP.step",
    "Potentiometer_Bourns_PTV09A-4_Single_RearMount": "PTV09A-4020F-B104.step",
    "SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T": "L203011MS02Q.step",
    "SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap": "L203011MS02Q.step",
    "SW_Slide_CK_L102011MS02Q_SPDT": "L102011MS02Q.step",
}
MODEL_FP = dict(MODEL_FP_5E)      # today's library: Task 5f taller parts (ruling P5: actuator 03 / 02, 25 mm shaft)
MODEL_FP.update({
    "Potentiometer_Bourns_PTV09A-4_Single_RearMount": "PTV09A-4025F-B104.step",
    "SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T": "L203031MS02Q.step",
    "SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap": "L203031MS02Q.step",
    "SW_Slide_CK_L102011MS02Q_SPDT": "L102021MS02Q.step",
})
MODEL_REFS = ["RV9"] + [f"RV{i}" for i in range(10, 22)] + ["RV24", "S2", "S3", "S6", "S7", "SW4", "SW5"]
PTL_REFS = ["RV22", "RV23", "RV25"]
KC_REFS = ("S2", "S3")

_PAD = re.compile(r'\(pad "([^"]*)" thru_hole \w+\n\t+\(at (-?[\d.]+) (-?[\d.]+)(?: -?[\d.]+)?\)\n\t+'
                  r'\(size ([\d.]+) ([\d.]+)\)\n\t+\(drill ([\d.]+)\)')
_MODEL = re.compile(r'\n(\t+)\(model "([^"]*)"\n\t+\(offset\n\t+\(xyz ([^)]*)\)\n\t+\)\n\t+\(scale\n\t+\(xyz ([^)]*)\)'
                    r'\n\t+\)\n\t+\(rotate\n\t+\(xyz ([^)]*)\)\n\t+\)\n\t+\)')


def pads(text):
    return [(m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4)), float(m.group(5)),
             float(m.group(6))) for m in _PAD.finditer(text)]


def models(text):
    return [(m.group(2), m.group(3), m.group(4), m.group(5)) for m in _MODEL.finditer(text)]


def strip_models(text):
    return _MODEL.sub("", text)


def git_show(rev, path):
    try:
        return subprocess.run(["git", "-C", str(REPO), "show", f"{rev}:{path}"], capture_output=True, text=True,
                              check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def check_kc34_pads(text):
    got = pads(text)
    assert len(got) == 15
    for term, num in R55.items():
        x, y = drawing_xy(term)
        hit = [p for p in got if math.dist((p[1], p[2]), (x, y)) < 1e-3]
        assert len(hit) == 1, (term, (x, y))
        n, _, _, w, h, drill = hit[0]
        assert n == num, (term, n, num)
        assert drill == pytest.approx(DRILL), term
        assert w == h and (w - drill) / 2 >= 0.35 - 1e-9, (term, w, drill)


# ------------------------------------------------------------------------------- KC34 library footprint
def test_kc34_library_pads_follow_drawing_g510460():
    text = (LIBFP / f"{KC}.kicad_mod").read_text()
    assert text == mf.kc34()                                    # the file is the generator's output
    check_kc34_pads(text)
    assert "G510460" in text and "pad map mirrored per R55" in text and "confirmed on a sample" in text


# ------------------------------------------------------------------------------- library models
@pytest.mark.parametrize("fp", sorted(MODEL_FP))
def test_library_footprint_model_is_sh101_made(fp):
    text = (LIBFP / f"{fp}.kicad_mod").read_text()
    path = MADE + MODEL_FP[fp]
    assert models(text) == [(path, "0 0 0", "1 1 1", "0 0 0")], fp
    assert (REPO / "lib" / "3dmodels" / "sh101_made" / MODEL_FP[fp]).exists()


def step_vertices(path):
    """B-rep vertices (VERTEX_POINT -> CARTESIAN_POINT) of a STEP file whose geometry is in the footprint frame."""
    t = path.read_text(errors="ignore")
    pts = {m.group(1): m.group(2) for m in
           re.finditer(r"#(\d+)\s*=\s*CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(([^)]*)\)\s*\)", t)}
    ids = re.findall(r"=\s*VERTEX_POINT\s*\(\s*'[^']*'\s*,\s*#(\d+)\s*\)", t)
    return [tuple(float(v) for v in pts[i].replace("\n", "").split(",")) for i in ids]


def hole_dist(px, py, pad_text_drill, x, y):
    """Distance from (x, y) to the drilled hole of a pad (round, or an oval slot), negative inside."""
    kind, a, b = pad_text_drill
    if kind == "round":
        return math.dist((x, y), (px, py)) - a / 2
    r = min(a, b) / 2
    dx, dy = abs(x - px), abs(y - py)
    dx, dy = (max(dx - (a / 2 - r), 0), dy) if a >= b else (dx, max(dy - (b / 2 - r), 0))
    return math.hypot(dx, dy) - r


@pytest.mark.parametrize("fp", sorted(MODEL_FP))
def test_model_pins_go_through_the_holes(fp):
    """Offset 0 / rotate 0 is right: every model vertex below the board top (z < -0.3, model y = -footprint y) lies
    in a drilled hole (+0.2 mm: the PTV09 bracket legs are snap-in springs against the slot wall), and every hole
    gets one.  Exception: below a 1.6 mm board (z < -1.6) the PTV09 leg barbs spread up to 1 mm past a mechanical
    slot.  A shifted model fails; a mirrored one fails where the pattern is not symmetric (KC34, PTA3043)."""
    text = (LIBFP / f"{fp}.kicad_mod").read_text()
    holes = []
    for m in re.finditer(r'\(pad "([^"]*)" thru_hole \w+\n\t+\(at (-?[\d.]+) (-?[\d.]+)(?: -?[\d.]+)?\)\n\t+'
                         r'\(size [\d.]+ [\d.]+\)\n\t+\(drill (oval )?([\d.]+)(?: ([\d.]+))?\)', text):
        x, y = float(m.group(2)), float(m.group(3))
        drill = ("oval", float(m.group(5)), float(m.group(6))) if m.group(4) else ("round", float(m.group(5)), 0)
        holes.append((x, y, drill, m.group(1) == ""))
    below = [(vx, -vy, vz) for vx, vy, vz in step_vertices(REPO / "lib/3dmodels/sh101_made" / MODEL_FP[fp])
             if vz < -0.3]
    assert below, fp
    for x, y, z in below:
        d = min(hole_dist(hx, hy, dr, x, y) for hx, hy, dr, _ in holes)
        barb = z < -1.6 and any(mech and hole_dist(hx, hy, dr, x, y) <= 1.0 for hx, hy, dr, mech in holes)
        assert d <= 0.2 or barb, (fp, x, y, z, d)
    for hx, hy, dr, _ in holes:
        assert any(hole_dist(hx, hy, dr, x, y) <= 0.2 for x, y, _ in below), (fp, hx, hy)


# ------------------------------------------------------------------------------- board
@pytest.fixture(scope="module")
def board():
    if PROJ is not None:
        return (PROJ / PCB).read_text()
    text = git_show(RESULT_REV, f"sh101-control/{PCB}")
    if text is None:
        pytest.skip(f"needs git and commit {RESULT_REV}")
    return text


@pytest.fixture(scope="module")
def old_board():
    old = git_show(BASE_REV, f"sh101-control/{PCB}")
    if old is None:
        pytest.skip(f"needs git and commit {BASE_REV}")
    return old


def test_board_kc34_pads_follow_drawing(board):
    blk = blocks_by_ref(board, set(KC_REFS))
    for ref in KC_REFS:
        assert blk[ref].startswith(f'\n\t(footprint "sh-101:{KC}"'), ref
        check_kc34_pads(blk[ref])


def test_board_models(board):
    blk = blocks_by_ref(board, set(MODEL_REFS) | set(PTL_REFS))
    for ref in MODEL_REFS:
        fp = re.match(r'\n\t\(footprint "sh-101:([^"]*)"', blk[ref]).group(1)
        assert models(blk[ref]) == [(MADE + MODEL_FP_5E[fp], "0 0 0", "1 1 1", "0 0 0")], ref
    for ref in PTL_REFS:
        assert models(blk[ref]) == [("${KIPRJMOD}/../lib/3dmodels/Potentiometer_THT.3dshapes/PTL30-15O0-105A2.STEP",
                                     "20 -1.25 0", "1 1 1", "-90 0 0")], ref


def test_board_identical_outside_the_5e_blocks(board, old_board):
    refs = set(MODEL_REFS)
    ob, nb = blocks_by_ref(old_board, refs), blocks_by_ref(board, refs)
    old, new = old_board, board
    for ref in MODEL_REFS:
        assert old.count(ob[ref]) == 1 and new.count(nb[ref]) == 1, ref
        old, new = old.replace(ob[ref], f"<{ref}>"), new.replace(nb[ref], f"<{ref}>")
    assert old == new


def test_model_only_blocks_change_only_the_model(board, old_board):
    refs = set(MODEL_REFS) - set(KC_REFS)
    ob, nb = blocks_by_ref(old_board, refs), blocks_by_ref(board, refs)
    for ref in sorted(refs):
        assert strip_models(ob[ref]) == strip_models(nb[ref]), ref


def test_s2_s3_keep_place_identity_and_nets(board, old_board):
    ob, nb = blocks_by_ref(old_board, set(KC_REFS)), blocks_by_ref(board, set(KC_REFS))
    for ref, rot in (("S2", 338.0), ("S3", 338.5)):               # tools/apply_s23.py (R55), KiCad writes -22 / -21.5
        o, n = ob[ref], nb[ref]
        at = re.search(r"\n\t\t\(at [-\d.]+ [-\d.]+ ([-\d.]+)\)", o)
        assert at.group(0) in n and float(at.group(1)) % 360 == rot, ref
        for key in ("uuid", "path", "sheetname", "sheetfile"):
            want = re.search(r"\n\t\t\(" + key + r' "[^"]*"\)', o).group(0)
            assert want in n, (ref, key)

        def nets(b):
            return {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(
                r'\(pad "([^"]+)" thru_hole[^\n]*\n(?:\t\t\t[^\n]*\n)*?\t\t\t\(net "([^"]*)"\)\n\t\t\t'
                r'\(pinfunction "([^"]*)"\)', b)}
        assert nets(n) == nets(o) and len(nets(n)) == 12, ref


# ------------------------------------------------------------------------------- tools/apply_models.py
LIB_MOD = ('(footprint "X"\n\t(layer "F.Cu")\n\t(embedded_fonts no)\n\t(model "${KIPRJMOD}/../lib/3dmodels/sh101_made/x.step"\n'
           '\t\t(offset\n\t\t\t(xyz 0 0 0)\n\t\t)\n\t\t(scale\n\t\t\t(xyz 1 1 1)\n\t\t)\n\t\t(rotate\n\t\t\t(xyz 0 0 0)\n'
           '\t\t)\n\t)\n)\n')
OLD_MODEL = ('\n\t\t(model "old.step"\n\t\t\t(offset\n\t\t\t\t(xyz 1 2 0)\n\t\t\t)\n\t\t\t(scale\n\t\t\t\t(xyz 1 1 1)\n'
             '\t\t\t)\n\t\t\t(rotate\n\t\t\t\t(xyz -90 0 0)\n\t\t\t)\n\t\t)')


def fp_block(ref, model=""):
    return (f'\n\t(footprint "lib:X"\n\t\t(layer "F.Cu")\n\t\t(uuid "u-{ref}")\n\t\t(at 1 2)\n'
            f'\t\t(property "Reference" "{ref}"\n\t\t\t(at 0 0 0)\n\t\t)\n\t\t(embedded_fonts no){model}\n\t)')


def test_apply_models_replaces_inserts_and_is_idempotent(tmp_path):
    import apply_models as am
    (tmp_path / "lib.pretty").mkdir()
    (tmp_path / "lib.pretty" / "X.kicad_mod").write_text(LIB_MOD)
    text = "(kicad_pcb\n\t(version 1)" + fp_block("A", OLD_MODEL) + fp_block("B") + fp_block("C", OLD_MODEL) + "\n)\n"
    out, changed = am.apply(text, ["A", "B"], tmp_path)
    assert changed == ["A", "B"]
    want = ('\n\t\t(model "${KIPRJMOD}/../lib/3dmodels/sh101_made/x.step"\n\t\t\t(offset\n\t\t\t\t(xyz 0 0 0)\n\t\t\t)\n'
            '\t\t\t(scale\n\t\t\t\t(xyz 1 1 1)\n\t\t\t)\n\t\t\t(rotate\n\t\t\t\t(xyz 0 0 0)\n\t\t\t)\n\t\t)')
    assert out == "(kicad_pcb\n\t(version 1)" + fp_block("A", want) + fp_block("B", want) + fp_block("C", OLD_MODEL) + "\n)\n"
    again, changed = am.apply(out, ["A", "B"], tmp_path)
    assert again == out and changed == []
    with pytest.raises(KeyError):
        am.apply(text, ["Z"], tmp_path)
