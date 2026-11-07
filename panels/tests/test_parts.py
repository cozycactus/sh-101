"""Task 1: every control on the control board has datasheet dimensions in panels/parts.json."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
PARTS = ROOT / "panels" / "parts.json"

CONTROL_REFS = re.compile(r"^(RV(9|1\d|2[0-5])|S[2367]|SW[45])$")
LED_MPN = "WP113IDT"  # BOM: mechanical/roland-copper/bom.md, section D36, D37, D40-D46

FIELDS = {
    "slider": ["lever_t", "lever_w", "lever_top", "travel"],
    "rotary": ["bushing_d", "bushing_len", "thread", "shaft_top", "shaft_d", "shaft_flat", "antirot"],
    "pot_rotary": ["bushing_d", "bushing_len", "thread", "shaft_top", "shaft_d", "shaft_flat", "antirot"],
    "slide_switch": ["act_w", "act_t", "act_top", "travel"],
    "led": ["d", "top"],
}


def board_mpns():
    text = PCB.read_text()
    starts = [m.start() for m in re.finditer(r"\n\t\(footprint \"", text)] + [len(text)]
    found = {}
    for a, b in zip(starts, starts[1:]):
        blk = text[a:b]
        ref = re.search(r'\(property "Reference" "([^"]*)"', blk).group(1)
        fp = re.match(r'\n\t\(footprint "([^"]*)"', blk).group(1)
        mpn = re.search(r'\(property "MPN" "([^"]*)"', blk)
        if CONTROL_REFS.match(ref) and mpn:
            found[ref] = mpn.group(1)
        elif ref.startswith("D") and "LED" in fp:
            found[ref] = LED_MPN
    return found


def test_board_has_expected_controls():
    refs = board_mpns()
    for r in ["RV9", "RV10", "RV25", "S2", "S3", "S6", "S7", "SW4", "SW5", "D36", "D37"]:
        assert r in refs, r


def test_every_control_has_dimensions():
    parts = json.loads(PARTS.read_text())
    for ref, mpn in board_mpns().items():
        assert mpn in parts, f"{ref}: no entry for {mpn}"
        e = parts[mpn]
        assert e.get("kind") in FIELDS, f"{mpn}: bad kind"
        assert e.get("source"), f"{mpn}: no source"
        assert e.get("checked") == "2026-11-07", f"{mpn}: no check date"
        for f in FIELDS[e["kind"]]:
            assert f in e, f"{mpn}: missing {f}"
            if f != "antirot":
                assert e[f] not in (None, ""), f"{mpn}: empty {f}"
        if e["kind"] in ("rotary", "pot_rotary"):
            ar = e["antirot"]
            assert ar is None or {"r", "w"} <= set(ar)
