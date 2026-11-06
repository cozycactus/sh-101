"""tools/eurorack_cut.py: cut the control board to the Eurorack 3U row (Task 5a)."""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from eurorack_cut import CUT_REFS, cut, outline_height, outline_rect, strip_below  # noqa: E402

OLD_PCB = ROOT / "before" / "task5a" / "sh-101_control_board.kicad_pcb"     # working PCB before Task 5a
CAND_PCB = ROOT / "candidate" / "sh101-control" / "sh-101_control_board.kicad_pcb"
Y = 50.0
REFS = ("SW8", "H8")          # the synthetic board carries only these two of CUT_REFS


def fp(ref, x, y, uuid):
    return (f'\n\t(footprint "lib:X"\n\t\t(layer "F.Cu")\n\t\t(uuid "{uuid}")\n\t\t(at {x} {y})\n'
            f'\t\t(property "Reference" "{ref}"\n\t\t\t(at 0 0 0)\n\t\t)\n'
            f'\t\t(pad "1" thru_hole circle\n\t\t\t(at 0 0)\n\t\t\t(net "N{ref}")\n\t\t\t(uuid "p{uuid}")\n\t\t)\n\t)')


def seg(x1, y1, x2, y2, uuid):
    return (f'\n\t(segment\n\t\t(start {x1} {y1})\n\t\t(end {x2} {y2})\n\t\t(width 0.5)\n\t\t(layer "B.Cu")\n'
            f'\t\t(net "A")\n\t\t(uuid "{uuid}")\n\t)')


def via(x, y, uuid):
    return f'\n\t(via\n\t\t(at {x} {y})\n\t\t(size 2)\n\t\t(drill 1)\n\t\t(net "A")\n\t\t(uuid "{uuid}")\n\t)'


OLD = ('(kicad_pcb\n\t(version 20260206)\n\t(paper "A2")'
       + fp("R1", 10, 10, "u-r1") + fp("SW8", 20, 70, "u-sw8") + fp("H8", 50, 75, "u-h8") + fp("D37", 30, 45, "u-d37")
       + '\n\t(gr_rect\n\t\t(start 0 0)\n\t\t(end 100 80)\n\t\t(stroke\n\t\t\t(width 0.05)\n\t\t)\n'
         '\t\t(fill no)\n\t\t(layer "Edge.Cuts")\n\t\t(uuid "u-edge")\n\t)'
       + seg(1, 1, 2, 2, "s-above") + seg(5, 40, 5, 60, "s-cross") + seg(6, 55, 7, 65, "s-below")
       + via(5, 45, "v-above") + via(5, 55, "v-below")
       + '\n\t(embedded_fonts no)\n)\n')


def test_cut_removes_only_below():
    """Copper and footprints above y stay byte-identical; only the listed parts, the tracks / vias
    with an end below y and the outline's bottom edge change."""
    new, removed = cut(OLD, Y, REFS)
    assert strip_below(new, Y, REFS) == strip_below(OLD, Y, REFS)
    assert new != OLD
    kinds = sorted(r.split()[0] + " " + r.split()[1] for r in removed)
    assert kinds == ["footprint H8", "footprint SW8", "outline bottom", "segment s-below", "segment s-cross",
                     "via v-below"]
    for keep in ("u-r1", "u-d37", "s-above", "v-above"):
        assert keep in new
    for gone in ("u-sw8", "u-h8", "s-cross", "s-below", "v-below"):
        assert gone not in new


def test_outline_height():
    new, _ = cut(OLD, Y, REFS)
    assert outline_height(OLD) == 80.0
    assert outline_height(new) == Y
    assert outline_rect(new)[2:] == (0.0, 0.0, 100.0, Y)     # only the bottom edge moved


def test_cut_refuses_a_part_left_below():
    with pytest.raises(ValueError, match="R9"):
        cut(OLD.replace(fp("R1", 10, 10, "u-r1"), fp("R9", 10, 60, "u-r9")), Y, REFS)


def test_cut_requires_every_listed_part():
    with pytest.raises(ValueError, match="not found"):
        cut(OLD, Y)                      # SW9 ... D46 are not on the synthetic board


def test_cut_refs():
    assert set(CUT_REFS) == {f"SW{i}" for i in range(8, 15)} | {f"D{i}" for i in range(40, 47)} | {"H8"}


@pytest.mark.skipif(not OLD_PCB.exists(), reason="needs before/task5a/ (working copy, not in git)")
def test_real_pcb_cut_keeps_everything_above():
    old = OLD_PCB.read_text()
    y = 234.58
    new, removed = cut(old, y)
    assert strip_below(new, y) == strip_below(old, y)
    assert {r.split()[1] for r in removed if r.startswith("footprint")} == set(CUT_REFS)
    assert outline_height(new) <= 108.0


@pytest.mark.skipif(not CAND_PCB.exists(), reason="needs candidate/ (working copy, not in git)")
def test_candidate_outline_height():
    text = CAND_PCB.read_text()
    assert outline_height(text) <= 108.0
    x0, y0, x1, _ = outline_rect(text)[2:]
    assert (x0, y0, x1) == (39.4, 132.4, 562.4)          # the other edges stay as they are
