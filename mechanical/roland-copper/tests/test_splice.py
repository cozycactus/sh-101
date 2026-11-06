"""tools/splice.py: remove / insert top-level PCB blocks without touching any other byte."""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
from splice import block_uuid, blocks_by_ref, insert_after_last, remove_blocks  # noqa: E402
from rc.targets import BOM_REFS  # noqa: E402

BEFORE_PCB = ROOT / "before" / "sh-101_control_board.kicad_pcb"
CAND_PCB = ROOT / "candidate" / "sh101-control" / "sh-101_control_board.kicad_pcb"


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


def test_insert_without_existing_kind_raises():
    with pytest.raises(ValueError):
        insert_after_last(T, "zone", [B])


def strip_blocks(text, refs):
    return remove_blocks(text, {block_uuid(b) for b in blocks_by_ref(text, refs).values()})


@pytest.mark.skipif(not (BEFORE_PCB.exists() and CAND_PCB.exists()),
                    reason="needs before/ and candidate/ PCB copies (Task 5 working dirs, not in git)")
def test_other_bytes_untouched():
    """Real PCB: only the footprint blocks of the BOM refs differ; their uuids are kept."""
    old_text, new_text = BEFORE_PCB.read_text(), CAND_PCB.read_text()
    refs = set(BOM_REFS)
    assert strip_blocks(new_text, refs) == strip_blocks(old_text, refs)
    old_b, new_b = blocks_by_ref(old_text, refs), blocks_by_ref(new_text, refs)
    assert set(old_b) == set(new_b) == refs
    for r in refs:
        assert block_uuid(new_b[r]) == block_uuid(old_b[r]), r
        assert new_b[r] != old_b[r], f"{r}: footprint block not replaced"
