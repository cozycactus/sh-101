"""Task 1 (panel 1U): parts for the Intellijel 1U tile and its cables, with sources."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PARTS = json.loads((ROOT / "panels" / "parts_1u.json").read_text())

REQUIRED = {"B3F-4050", "B32-1310", "WP113IDT", "970070321", "65039-029LF", "61300811121"}


def test_required_parts_present():
    assert REQUIRED <= set(PARTS), REQUIRED - set(PARTS)
    assert any(v["kind"] == "contact" for v in PARTS.values())


def test_every_part_has_source():
    for mpn, part in PARTS.items():
        assert part.get("source"), f"{mpn}: no source"


def test_housing_fits_under_synth_clearance():
    housing = PARTS["65039-029LF"]
    assert housing["kind"] == "housing"
    # Ruling S10: the housing rests on the mask (pin axis 1.27, half-thickness 1.275-1.30); 2.6 keeps the interference
    # at 0.03 mm or less, which the mask and the header tolerance absorb.
    assert housing["thickness"] <= 2.6, housing["thickness"]


def test_cap_geometry():
    cap = PARTS["B32-1310"]
    assert cap["kind"] == "cap"
    assert cap["assembled_top"] == 10.0
    assert cap["w"] == 12.0


def test_purchased_parts_have_stock_date_url():
    for mpn, part in PARTS.items():
        if part["kind"] == "wire" or part.get("stock") == "NOT VERIFIED":
            continue
        assert part.get("stock") is not None, f"{mpn}: no stock"
        assert part.get("date") and part.get("url"), f"{mpn}: no date or url"


def test_cable_length_present():
    wire = [v for v in PARTS.values() if v["kind"] == "wire"]
    assert wire and wire[0]["length_mm"] > 0
