"""Validator for the Task 4 parts list: candidates.json (research data) and bom.csv (generated)."""
import csv
import json
import math
import pathlib
import re
import sys

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.deviation import best_fit  # noqa: E402
from rc.targets import load_curated  # noqa: E402

CANDS = ROOT / "candidates.json"
BOM = ROOT / "bom.csv"
AUTO_TARGETS = ROOT / "work" / "targets.json"

R_REFS = (["R13", "R14"] + [f"R{i}" for i in range(167, 194)] + [f"R{i}" for i in range(195, 199)])
GROUP_REFS = {
    "RV10-25": [f"RV{i}" for i in range(10, 26)],
    "RV9": ["RV9"],
    "S2/S3": ["S2", "S3"],
    "SW4/SW5": ["SW4", "SW5"],
    "S6": ["S6"],
    "S7": ["S7"],
    "Q": ["Q38", "Q39", "Q40", "Q41", "Q42"],
    "U17": ["U17"],
    "U18": ["U18"],
    "D35/38/39": ["D35", "D38", "D39"],
    "LED": ["D36", "D37"] + [f"D{i}" for i in range(40, 47)],
    "R": R_REFS,
    "C": ["C60", "C61", "C63", "C64", "C162"],
    "LP": ["LP1", "LP2"],                              # Task 5f: light pipes over D36, D37 (front panel, mechanical)
    "SO": [f"SO{i}" for i in range(1, 9)],             # Task 5f: panel standoffs (panels/standoffs.json SO1-SO8)
    "TILE": ([f"SW{i}" for i in range(8, 15)] + [f"CAP-SW{i}" for i in range(8, 15)]
             + [f"H{i}" for i in range(1, 5)] + ["J1", "J2", "J7", "J8"]
             + [f"HOUSING-J{i}" for i in (1, 2, 7, 8)] + ["CABLE-A", "CABLE-B"]
             + [f"SCREW-H{i}" for i in range(1, 5)] + [f"SCREW-BARS-{i}" for i in range(1, 5)]),
}                               # Task 7: 1U tile parts and its two cables
GROUPS = list(GROUP_REFS)
BUYABLE = {"Mouser", "DigiKey", "LCSC"}
NOT_BUYABLE_LIFECYCLE = {"EOL", "NRND", "Obsolete", "Not Recommended for New Designs", "Last Time Buy",
                         "Discontinued", "unverified"}
CSV_COLS = ["group", "refs", "rank", "mpn", "maker", "distributor", "url", "stock", "checked", "lifecycle",
            "max_dev_mm", "step_url"]
SLIDE_POT_FIELDS = ("travel_mm", "lever_height_mm", "has_mount_pins")


@pytest.fixture(scope="module")
def cands():
    assert CANDS.exists(), "candidates.json missing"
    return json.loads(CANDS.read_text())


@pytest.fixture(scope="module")
def rows():
    assert BOM.exists(), "bom.csv missing"
    with BOM.open(newline="") as f:
        return list(csv.DictReader(f))


def targets():
    t = {k: v for k, v in load_curated()["parts"].items()}
    if AUTO_TARGETS.exists():
        for k, v in json.loads(AUTO_TARGETS.read_text()).items():
            t.setdefault(k, v)
    return t


def candidate_of(row, cands):
    hit = [c for c in cands if c["group"] == row["group"] and c["mpn"] == row["mpn"]
           and c["rank"] == row["rank"] and " ".join(c["refs"]) == row["refs"]]
    assert len(hit) == 1, f"bom.csv row without a unique candidate: {row['group']} {row['mpn']}"
    return hit[0]


def worst_dev(row, cands, tg):
    """Worst best_fit max_dev over the row's refs that have an original layout; None if none has."""
    c = candidate_of(row, cands)
    devs = []
    for ref in row["refs"].split():
        if ref not in tg:
            continue
        pins = c.get("pins_mm_by_ref", {}).get(ref, c["pins_mm"])
        devs.append(best_fit(np.array(pins, float), np.array(tg[ref], float)).max_dev)
    return max(devs) if devs else None


def test_every_group_has_main_and_alt(cands):
    for g in GROUPS:
        assert {"main", "alt"} <= {c["rank"] for c in cands if c["group"] == g}, g


def test_every_ref_covered_by_main_and_alt(cands):
    for g, refs in GROUP_REFS.items():
        for rank in ("main", "alt"):
            if g == "TILE" and rank == "alt":
                continue        # Task 7: not every tile part has a stock-verified second distributor
            got = {r for c in cands if c["group"] == g and c["rank"] == rank for r in c["refs"]}
            assert set(refs) <= got, (g, rank, sorted(set(refs) - got))
    for c in cands:
        assert set(c["refs"]) <= set(GROUP_REFS[c["group"]]), (c["group"], c["mpn"])


def test_rows_are_buyable(cands):
    for c in cands:
        assert c["distributor"] in BUYABLE and int(c["stock"]) > 0, c["mpn"]
        assert c["lifecycle"] not in NOT_BUYABLE_LIFECYCLE and c["url"].startswith("https://"), c["mpn"]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", c["checked"]), c["mpn"]


def test_candidate_fields(cands):
    for c in cands:
        assert c["step_url"] == "none" or c["step_url"].startswith("https://"), c["mpn"]
        assert c["datasheet"].startswith("https://") and c["pins_source"], c["mpn"]
        if c.get("mechanical"):                         # Task 5f: panel parts, no board pins
            assert c["pins_mm"] == [], c["mpn"]
            if c["group"] in ("LP", "SO"):
                assert c["qty"] == len(c["refs"]), c["mpn"]
            else:                                       # Task 7: TILE accessories (qty includes spares)
                assert c["group"] == "TILE" and isinstance(c["qty"], int) and c["qty"] > 0, c["mpn"]
            continue
        assert len(c["pins_mm"]) >= 2 and all(len(p) == 2 for p in c["pins_mm"]), c["mpn"]
        for ref, pins in c.get("pins_mm_by_ref", {}).items():
            assert ref in c["refs"] and len(pins) == len(c["pins_mm"]), (c["mpn"], ref)
        if c["group"] == "RV10-25":
            assert all(k in c for k in SLIDE_POT_FIELDS), c["mpn"]
            assert c["travel_mm"] == 30, c["mpn"]           # spec Amendment 2 (Task 5d): 30 mm like the original


def test_compromises_listed_for_user(cands):
    """A candidate that breaks a requirement must say so and be named in the user's decision list."""
    md = (ROOT / "bom.md").read_text()
    assert "## Решения для пользователя" in md
    decisions = md.split("## Решения для пользователя", 1)[1]
    for c in cands:
        if c.get("compromise"):
            assert c["mpn"] in decisions, c["mpn"]


def test_bom_csv_matches_candidates(cands, rows):
    with BOM.open(newline="") as f:
        assert next(csv.reader(f)) == CSV_COLS
    assert len(rows) == len(cands)
    for row in rows:
        c = candidate_of(row, cands)
        for k in ("maker", "distributor", "url", "checked", "lifecycle", "step_url"):
            assert row[k] == str(c[k]), (row["mpn"], k)
        assert int(row["stock"]) == int(c["stock"]), row["mpn"]


def test_dev_matches_pins(cands, rows):
    tg = targets()
    for row in rows:
        refs = row["refs"].split()
        if not AUTO_TARGETS.exists() and not all(r in load_curated()["parts"] for r in refs):
            continue           # automatic targets (work/) not built on this checkout
        want = worst_dev(row, cands, tg)
        if want is None:
            assert row["max_dev_mm"] == "", row["mpn"]
        else:
            assert float(row["max_dev_mm"]) == pytest.approx(want, abs=0.01), row["mpn"]
            assert not math.isnan(want)
