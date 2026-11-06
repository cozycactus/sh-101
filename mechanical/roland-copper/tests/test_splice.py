"""tools/splice.py: remove / insert top-level PCB blocks without touching any other byte."""
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
from splice import block_uuid, blocks_by_ref, drop_unit_pins, insert_after_last, remove_blocks  # noqa: E402
from rc.targets import BOM_REFS  # noqa: E402

BEFORE_PCB = ROOT / "before" / "sh-101_control_board.kicad_pcb"            # before Task 5
# Task 5's result = the working PCB before Task 5a (before/task5a/); candidate/ moved on in Task 5a
CAND_PCB = ROOT / "before" / "task5a" / "sh-101_control_board.kicad_pcb"


def fp(ref, uuid, body="\t\t(at 1 2 0)"):
    return (f'\n\t(footprint "lib:{ref}"\n\t\t(layer "F.Cu")\n\t\t(uuid "{uuid}")\n{body}\n'
            f'\t\t(property "Reference" "{ref}"\n\t\t\t(at 0 0 0)\n\t\t)\n'
            f'\t\t(pad "1" thru_hole circle\n\t\t\t(at 0 0)\n\t\t\t(uuid "pad-{uuid}")\n\t\t)\n\t)')


U = "uuid-b"
A, Bk, C = fp("R1", "uuid-a"), fp("R2", U), fp("R3", "uuid-c")
T = ('(kicad_pcb\n\t(version 20260206)\n\t(setup\n\t\t(x 1)\n\t)' + A + Bk + C
     + '\n\t(segment\n\t\t(start 0 0)\n\t\t(uuid "seg")\n\t)\n)\n')
B = fp("R2", U, body="\t\t(at 9 9 90)")


def old_block(text, uuid):
    blk = [b for b in blocks_by_ref(text, {"R1", "R2", "R3"}).values() if block_uuid(b) == uuid]
    assert len(blk) == 1
    return blk[0]


def test_remove_then_insert_roundtrip():
    t2 = insert_after_last(remove_blocks(T, {U}), "footprint", [B])
    assert t2.replace(B, "") == T.replace(old_block(T, U), "")


def test_insert_lands_after_last_footprint():
    t2 = insert_after_last(remove_blocks(T, {U}), "footprint", [B])
    assert t2.index(C) + len(C) == t2.index(B)
    assert t2.index(B) < t2.index("\n\t(segment")


def test_blocks_by_ref_and_uuid():
    got = blocks_by_ref(T, {"R1", "R3", "R9"})
    assert set(got) == {"R1", "R3"}
    assert got["R1"] == A and block_uuid(got["R3"]) == "uuid-c"


def test_remove_unknown_uuid_raises():
    with pytest.raises(KeyError):
        remove_blocks(T, {"nope"})


def test_remove_keeps_one_line_item_before_block():
    """A one-line top-level item (paper, generator, uuid ...) ends on its own line; it must not run on
    to the next block's closing line and be removed with it (or make that block's uuid match twice)."""
    t = '(kicad_pcb\n\t(version 20260206)\n\t(paper "A2")' + A + Bk + '\n\t(embedded_fonts no)\n)\n'
    out = remove_blocks(t, {"uuid-a"})
    assert out == t.replace(A, "")
    assert '\n\t(paper "A2")' in out and Bk in out
    out2 = remove_blocks(t, {U})
    assert out2 == t.replace(Bk, "") and out2.endswith('\n\t(embedded_fonts no)\n)\n')


def test_iter_blocks_one_line_item():
    from splice import iter_blocks
    t = '(kicad_pcb\n\t(paper "A2")\n\t(paper_x\n\t\t(a 1)\n\t)' + A + '\n)\n'
    assert [t[i:j] for i, j in iter_blocks(t, "paper")] == ['\n\t(paper "A2")']


def test_drop_unit_pins():
    """Review fix (a): the S7 footprint's units list must not name the symbol pins 1 and 5 any more."""
    units = '\n\t\t(units\n\t\t\t(unit\n\t\t\t\t(name "A")\n\t\t\t\t(pins "3" "7" "2" "1" "4" "6" "5" "8")\n\t\t\t)\n\t\t)'
    assert drop_unit_pins(units, ("1", "5")) == units.replace(' "1"', "").replace(' "5"', "")
    assert drop_unit_pins(units, ("3",)) == units.replace('"3" ', "")
    assert drop_unit_pins(units, ("MP",)) == units
    rv = '(pins "1" "3" "2" "MP")'
    assert drop_unit_pins(rv, ("MP",)) == '(pins "1" "3" "2")'


def test_insert_without_existing_kind_raises():
    with pytest.raises(ValueError):
        insert_after_last(T, "zone", [B])


def strip_blocks(text, refs):
    return remove_blocks(text, {block_uuid(b) for b in blocks_by_ref(text, refs).values()})


AT_LINE = re.compile(r"^\t\t\(at [-\d.]+ [-\d.]+(?P<rot> [-\d.]+)?\)$")


def moved_only(old, new):
    """Refs of the footprints that differ only in their own (at x y [rot]) line, rotation equal.
    Fails on any other differing line."""
    a, b = old.split("\n"), new.split("\n")
    assert len(a) == len(b)
    moved, head = [], None
    for la, lb in zip(a, b):
        if la.startswith("\t(") and not la.startswith("\t\t"):
            head = la
        if la == lb:
            continue
        ma, mb = AT_LINE.match(la), AT_LINE.match(lb)
        assert head and head.startswith("\t(footprint ") and ma and mb, (head, la, lb)
        assert ma.group("rot") == mb.group("rot"), (la, lb)
        moved.append(head)
    return moved


@pytest.mark.skipif(not (BEFORE_PCB.exists() and CAND_PCB.exists()),
                    reason="needs the before/ and before/task5a/ PCB copies (working dirs, not in git)")
def test_other_bytes_untouched():
    """Real PCB: the footprint blocks of the BOM refs are replaced (uuids kept); other footprints
    may only have moved (ruling R17: at most a few colliding non-panel parts); no other byte differs."""
    old_text, new_text = BEFORE_PCB.read_text(), CAND_PCB.read_text()
    refs = set(BOM_REFS)
    moved = moved_only(strip_blocks(old_text, refs), strip_blocks(new_text, refs))
    assert len(moved) <= 5, moved
    old_b, new_b = blocks_by_ref(old_text, refs), blocks_by_ref(new_text, refs)
    assert set(old_b) == set(new_b) == refs
    for r in refs:
        assert block_uuid(new_b[r]) == block_uuid(old_b[r]), r
        assert new_b[r] != old_b[r], f"{r}: footprint block not replaced"


def test_moved_only_accepts_footprint_moves_only():
    a = T
    b = T.replace(A, A.replace("\t\t(at 1 2 0)", "\t\t(at 1.5 2 0)"))
    assert len(moved_only(a, b)) == 1
    with pytest.raises(AssertionError):     # rotation changed
        moved_only(a, T.replace(A, A.replace("\t\t(at 1 2 0)", "\t\t(at 1 2 90)")))
    with pytest.raises(AssertionError):     # a non-footprint block changed
        moved_only(a, T.replace('(start 0 0)', '(start 0 1)'))
