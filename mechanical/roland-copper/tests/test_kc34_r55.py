"""Task 9c fix round 2 (ruling R55): KC34 pad map mirrored within each pole so the S2/S3 knobs step as on the
SH-101 (S3 16' and S2 TRIANGLE at position 1 = fully CCW, catalog p.233/p.234 read as the front view), and
S2/S3 placed with every function pin nearest its original hole."""
import json
import math
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import make_footprints as mf  # noqa: E402

FP = REPO / "lib" / "footprints" / "sh-101.pretty" / "SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap.kicad_mod"
BOARD = ROOT / "work" / "board.json"
S23 = {"1": 13, "10": 14, "2": 11, "3": 10, "4": 9, "5": 8, "6": 7, "7": 6, "8": 5, "9": 4}   # pin -> original hole


def test_pad_map_is_mirrored_within_each_pole():
    assert mf.KC34_MAP == {"A": "1", 1: "5", 2: "4", 3: "3", 4: "2", "C": "10", 9: "9", 10: "8", 11: "7", 12: "6",
                           6: "MH1", 7: "MH2"}


def test_library_footprint_carries_the_map():
    text = FP.read_text()
    assert text == mf.kc34()
    pads = {m.group(1): (float(m.group(2)), float(m.group(3)))
            for m in re.finditer(r'\(pad "([^"]+)" thru_hole \w+\n\t\t\(at ([-\d.]+) ([-\d.]+)', text)}
    for k, num in ((1, "5"), (4, "2"), (9, "9"), (12, "6")):            # position 1 of pole A / C = terminal 1 / 9
        assert math.dist(pads[num], mf.kc_terminal(k)) < 1e-3
    assert "pad map mirrored per R55" in text and "confirmed on a sample" in text


@pytest.mark.skipif(not BOARD.exists(), reason="needs work/board.json")
def test_position_1_is_16ft_and_triangle_and_pins_sit_near_their_holes():
    cur = json.loads((ROOT / "holes-curated.json").read_text())
    pads = {(p["ref"], p["num"]): p for p in json.loads(BOARD.read_text())["pads"]}
    # position 1 (fully CCW) = terminal 1 = pad 5: S3 pole A 16' (tied with 8' -> J11.3), S2 TRIANGLE (R169 bus)
    assert pads[("S3", "5")]["net"] == pads[("S3", "4")]["net"] == "Net-(J11-Pin_3)"
    assert pads[("S2", "5")]["net"] == "Net-(S2-NC_1)" and pads[("S2", "4")]["net"].startswith("unconnected-")
    for ref in ("S2", "S3"):
        holes = cur["parts"][ref]
        d = [math.dist((pads[(ref, pin)]["x"], pads[(ref, pin)]["y"]), holes[h]) for pin, h in S23.items()]
        # Task 5e: the G510460 rings (outer 22.20, commons 7.70; were 22.0 / 8.0) lie 0.1 / 0.15 mm further from the
        # original ring (19.2 / 13), so the floor rose: S2 max 2.97, S3 max 3.01 (pin 1, common A) at the same rotations
        assert max(d) < 3.05, (ref, d)
