"""Task 5a candidate PCB against the working PCB before Task 5a: nothing changed but what 5a changes.

The candidate is the committed state after Tasks 5a + 5b (commit CAND_REV, read with git show), not the
mutable candidate/ copy, which later tasks edit (Ruling R39).  Needs the working copy before/task5a/
(not in git); skipped without it.
"""
import pathlib
import re
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from bom_fields import FIELDS  # noqa: E402
from eurorack_cut import cut, outline_rect  # noqa: E402
from splice import block_uuid, blocks_by_ref, remove_blocks  # noqa: E402
from swboard_split import RIBBON, label_name  # noqa: E402

OLD_PCB = ROOT / "before" / "task5a" / "sh-101_control_board.kicad_pcb"
CAND_REV = "d8ebea9"              # Task 5b commit: the board after Tasks 5a + 5b
CAND_PCB = "sh101-control/sh-101_control_board.kicad_pcb"
PROP = re.compile(r'\n\t\t\(property "[^"]*" "(?:[^"\\]|\\.)*"\n(?:\t\t\t[^\n]*\n)*?\t\t\)')
Q5B = ("Q38", "Q40", "Q41")      # replaced by Task 5b (tools/apply_q_wide.py)
UNITS = re.compile(r"\n\t\t\(units\n(?:\t\t\t[^\n]*\n)*?\t\t\)")


def ribbon_renames(old):
    """Old net name of each ribbon pad -> the new label net."""
    out = {}
    for ref, pin in RIBBON:
        blk = blocks_by_ref(old, {ref})[ref]
        m = re.search(r'\n\t\t\(pad "' + pin + r'" (?:[^\n]*\n)(?:\t\t\t[^\n]*\n)*?\t\t\t\(net "([^"]*)"\)', blk)
        out[m.group(1)] = "/" + label_name(ref, pin)
    return out


def candidate_pcb():
    return subprocess.run(["git", "show", f"{CAND_REV}:{CAND_PCB}"], cwd=ROOT, check=True,
                          capture_output=True, text=True).stdout


@pytest.mark.skipif(not OLD_PCB.exists(), reason="needs before/task5a/")
def test_candidate_changes_only_what_task5a_changes():
    old, new = OLD_PCB.read_text(), candidate_pcb()
    y = outline_rect(new)[5]
    old, _ = cut(old, y)                                      # 1. cut: parts, copper below, outline
    for a, b in ribbon_renames(OLD_PCB.read_text()).items():  # 2. ribbon nets renamed
        old = old.replace(f'(net "{a}")', f'(net "{b}")')
    j20 = blocks_by_ref(new, {"J20"})["J20"]                  # 3. J20 added after the last footprint
    assert new.count(j20) == 1 and '(layer "B.Cu")' in j20
    new = remove_blocks(new, {block_uuid(j20)})
    changed = set(FIELDS) | {"S7"}                            # 4. fields (and S7's unit pins)
    ob, nb = blocks_by_ref(old, changed), blocks_by_ref(new, changed)
    for ref in changed:
        assert UNITS.sub("", PROP.sub("", ob[ref])) == UNITS.sub("", PROP.sub("", nb[ref])), ref
        old = old.replace(ob[ref], f"<{ref}>")
        new = new.replace(nb[ref], f"<{ref}>")
    q_old, q_new = blocks_by_ref(old, set(Q5B)), blocks_by_ref(new, set(Q5B))   # 5. Task 5b: wide TO-92
    for ref in Q5B:
        assert 'TO-92_Inline"' in q_old[ref] and "TO-92_Inline_Wide" in q_new[ref], ref
        old = old.replace(q_old[ref], "")   # 5b moves the block to after the last footprint
        new = new.replace(q_new[ref], "")
    assert old == new                                         # every other byte as before
    assert '(pins "3" "7" "2" "4" "6" "8")' in nb["S7"]
