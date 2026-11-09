"""Regeneration keeps the hand-written BOM sections and emits the 1U tile rows.

The generator writes the mechanical part of bom.md from candidates.json and then appends
bom_static.md verbatim.  These tests run the real generator on a small copy of the repo
(candidates, targets, rc package) so the checked-in files are not touched.

Task 7, steps 2-4: cap / fastener sections and the control-board sockets survive a
regenerate; the tile rows are generated (no Adafruit 266, no loose F/F jumpers).
"""
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATIC = ROOT / "bom_static.md"
TILE_MARKERS = [
    "B3F-4050",            # buttons, 7
    "B32-1310",            # caps, 7
    "970070321",           # standoffs M3 x 7, 4
    "61300811121",         # straight 1x8 header on the tile, 2
    "61300811021",         # right-angle 1x8 header on synth J7/J8, 2
    "65039-029LF",         # Mini-PV housings, 4
    "47457-000LF",         # Mini-PV gold contacts, 32 + 4 spare (Ruling S9)
    "47217-000LF",         # tin alternate, fallback only
    "3801/08",             # 3M 26 AWG 8-way ribbon, 1.2 m needed
    "3049 VI005",          # Alpha Wire alternate
    "RM3X4MM 2701",        # board-side screws M3 x 4, 4
    "RM3X6MM 2701",        # H/SO board-side screws
    "ISO 7380 M3 × 6",     # black panel-to-bars screws, 4 (1U), hand row
    "ISO 7380 M3 × 5",     # black panel-face screws, 4 (not the 3U M3 x 6)
]
HAND_MARKERS = [
    "## Колпачки движков RV10–RV25",
    "SH101-CAP-PTA",
    "## Винты лицевой стороны панели SO1–SO8",
    "M3 × 6 button head",
    "## Гнёзда control board к synth Rev-A",
    "PPTC121LFBN-RC",
    "## Стойки synth–control M3 × 12 мм",
    "970120321",
]


def _copy_repo(tmp_path):
    """The files make_bom.py reads, plus bom_static.md, in a throw-away tree."""
    for name in ("candidates.json", "holes-curated.json", "bom_static.md", "bom_extra.md"):
        shutil.copy2(ROOT / name, tmp_path / name)
    shutil.copytree(ROOT / "rc", tmp_path / "rc")
    (tmp_path / "work").mkdir()
    shutil.copy2(ROOT / "work" / "targets.json", tmp_path / "work" / "targets.json")
    (tmp_path / "tools").mkdir()
    shutil.copy2(ROOT / "tools" / "make_bom.py", tmp_path / "tools" / "make_bom.py")
    return tmp_path


def _regen(tmp_path):
    subprocess.run([sys.executable, "tools/make_bom.py"], cwd=tmp_path, check=True,
                   capture_output=True, text=True)
    return (tmp_path / "bom.md").read_text()


def test_regen_keeps_hand_sections(tmp_path):
    tree = _copy_repo(tmp_path)
    first = _regen(tree)
    second = _regen(tree)
    assert first == second, "bom.md must regenerate identically"

    assert STATIC.exists(), "bom_static.md missing"
    static = STATIC.read_text()
    for marker in HAND_MARKERS:
        assert marker in first, marker

    for marker in TILE_MARKERS:
        assert marker in first, marker

    assert "Adafruit 266" not in first
    assert "jumper wire F/F" not in first
    assert "J1, J2 (плитка); J7, J8" not in first, "tile must not use the right-angle header"
    assert "кабели J1–J7, J2–J8" not in first

    # the static file is appended after the generated part, byte for byte
    assert first.endswith(static), "bom_static.md is not appended verbatim"


def test_tile_quantities_in_candidates():
    import json
    cands = json.loads((ROOT / "candidates.json").read_text())
    tile = [c for c in cands if c["group"] == "TILE"]
    by_mpn = {(c["mpn"], c["rank"]): c for c in tile}
    assert by_mpn[("B3F-4050", "main")]["qty"] == 7
    assert by_mpn[("B32-1310", "main")]["qty"] == 7
    assert by_mpn[("970070321", "main")]["qty"] == 4
    assert by_mpn[("61300811121", "main")]["qty"] == 2
    assert by_mpn[("61300811021", "main")]["qty"] == 2
    assert by_mpn[("65039-029LF", "main")]["qty"] == 4
    assert by_mpn[("47457-000LF", "main")]["qty"] >= 32
    assert ("47217-000LF", "alt") in by_mpn
    assert by_mpn[("RM3X4MM-2701", "main")]["qty"] == 4
    assert ("RM3X6MM 2701", "main") not in by_mpn      # 1U panel-to-bars screws are black ISO 7380 now (bom_static)
    wire = by_mpn[("3801/08", "main")]
    assert "1.2 m" in wire["value"]
    # the synth headers stay, but on J7/J8 only
    assert by_mpn[("61300811021", "main")]["refs"] == ["J7", "J8"]


def test_extra_sections_replace_and_retain_position():
    import importlib.util
    spec=importlib.util.spec_from_file_location('bom_merge',ROOT/'tools/make_bom.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    live='preamble\n## A\nlive A\n## C\nlive C\n'
    extra='<!-- after: ## A -->\n## B\nverbatim B\n<!-- after: ## B -->\n## C\nverbatim C\n'
    assert m.merge_extra(live,extra)=='preamble\n## A\nlive A\n## B\nverbatim B\n## C\nverbatim C\n'
