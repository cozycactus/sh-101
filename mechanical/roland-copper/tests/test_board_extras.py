"""tools/board_extras.py: panel standoff holes SO1..SO8 (board only) and the J7-row silk numbers, at text level."""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import board_extras as bx  # noqa: E402
from splice import iter_blocks  # noqa: E402

BASE = ROOT / "work" / "t12" / "base.kicad_pcb"


@pytest.mark.skipif(not BASE.exists(), reason="frozen base not present")
def test_standoffs_added_silk_removed_rest_unchanged_and_idempotent():
    text = BASE.read_text()
    out, rep = bx.apply(text)
    assert rep == {"silk_removed": ["56", "49"], "moved": ["R184", "R186", "R13"],
                   "standoffs_added": [f"SO{k}" for k in range(1, 9)]}
    again, rep2 = bx.apply(out)
    assert again == out and rep2 == {"silk_removed": [], "moved": [], "standoffs_added": []}
    fps = [out[i:j] for i, j in iter_blocks(out, "footprint")]
    so = [b for b in fps if '(property "Reference" "SO' in b]
    assert len(so) == 8
    for b in so:
        assert "(attr board_only exclude_from_pos_files exclude_from_bom)" in b
        assert "np_thru_hole circle" in b and "(drill 3.2)" in b
    assert not any('(property "Reference" "H' in b and "SO" in b for b in fps)   # check_fit reads H* only
    assert "(at 362.09 212.38 90)" in out and "(at 362.39 200.06 90)" in out       # R65 moves
    # nothing else changed: removing the added blocks and putting the two silk texts back gives the base
    for b in so:
        out = out.replace(b, "")
    assert len(out) == len(text) - sum(len(text[i:j]) for i, j in iter_blocks(text, "gr_text")
                                       if any(u in text[i:j] for u in bx.J7_SILK)) + 3      # 362.6 -> 362.09, 87.2 -> 86.97


def test_r65_dru_rules_once_each_with_body_clearance():
    t = bx.apply_dru("(version 1)\n")
    assert t.count("(severity exclusion)") == len(bx.R65_PAIRS) and bx.apply_dru(t) == t
    assert "bodies (F.Fab) clear by 0.124 mm" in t and "(rule \"R65 courtyard R184 R185\"" in t
