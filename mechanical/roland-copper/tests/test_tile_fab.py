"""1U tile order package: sh101-sw-1u/fab/ against the committed board (final review I1)."""
import json
import pathlib
import re
import shutil
import subprocess
import zipfile

import pytest
from pytest import approx

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
TILE = REPO / "sh101-sw-1u"
FAB = TILE / "fab"
STEM = "sh101-sw-1u"
ZIP = FAB / f"{STEM}-jlcpcb.zip"
KICAD_CLI = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")

LAYERS = ["F_Cu.gtl", "B_Cu.gbl", "F_Mask.gts", "B_Mask.gbs", "F_Silkscreen.gto", "B_Silkscreen.gbo", "Edge_Cuts.gm1"]
DRILLS = ["PTH.drl", "NPTH.drl"]
MOUNTING = {(104.5, 111.0), (235.5, 111.0), (161.11, 103.0), (178.89, 103.0)}


def _member(name):
    with zipfile.ZipFile(ZIP) as z:
        return z.read(f"{STEM}-{name}").decode()


def _holes(text):
    """Excellon (mm, decimal, absolute): {diameter: [(x, y), ...]}, y as in the KiCad file (down)."""
    tools = {m[1]: float(m[2]) for m in re.finditer(r"^(T\d+)C([\d.]+)", text, re.M)}
    out, tool = {}, None
    for line in text.split("%", 1)[1].splitlines():
        if re.fullmatch(r"T\d+", line):
            tool = line
        elif m := re.fullmatch(r"X(-?[\d.]+)Y(-?[\d.]+)", line):
            out.setdefault(tools[tool], []).append((float(m[1]), -float(m[2])))
    return out


def test_zip_holds_every_layer_and_both_drills():
    with zipfile.ZipFile(ZIP) as z:
        names = set(z.namelist())
    assert names == {f"{STEM}-{n}" for n in LAYERS + DRILLS}, names


def test_zip_matches_loose_files():
    with zipfile.ZipFile(ZIP) as z:
        for name in z.namelist():
            assert z.read(name) == (FAB / name).read_bytes(), name


@pytest.mark.parametrize("layer", [n for n in LAYERS if n != "Edge_Cuts.gm1"])
def test_layer_has_content(layer):
    text = _member(layer)
    assert re.search(r"D0[123]\*", text), layer


def test_outline_is_140_by_21_6():
    text = _member("Edge_Cuts.gm1")
    assert "%FSLAX46Y46*%" in text and "%MOMM*%" in text
    pts = [(int(m[1]) / 1e6, -int(m[2]) / 1e6) for m in re.finditer(r"X(-?\d+)Y(-?\d+)D0[12]\*", text)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    assert max(xs) - min(xs) == approx(140.0, abs=1e-3)
    assert max(ys) - min(ys) == approx(21.6, abs=1e-3)
    assert (min(xs), min(ys)) == approx((100.0, 100.0), abs=1e-3)


def test_four_mounting_holes_are_3_2_non_plated():
    npth = _holes(_member("NPTH.drl"))
    assert len(npth[3.2]) == 4
    assert {(round(x, 2), round(y, 2)) for x, y in npth[3.2]} == MOUNTING
    assert 3.2 not in _holes(_member("PTH.drl"))


def test_plated_holes_for_all_parts():
    pth = _holes(_member("PTH.drl"))
    assert len(pth[1.0]) == 16, "J1 and J2"
    assert len(pth[0.9]) == 14, "D40-D46"
    assert len(pth[1.2]) == 28, "SW8-SW14"


@pytest.mark.skipif(not KICAD_CLI.exists(), reason="KiCad not installed")
def test_drc_gate(tmp_path):
    """DRC with schematic parity stays 0 errors / 0 unconnected / 0 parity, on a copy (kicad-cli rewrites the project)."""
    work = tmp_path / STEM
    work.mkdir()
    for p in TILE.iterdir():
        if p.is_file() and (p.suffix.startswith(".kicad_") or p.name in ("fp-lib-table", "sym-lib-table")):
            shutil.copy2(p, work / p.name)
    (tmp_path / "lib").symlink_to(REPO / "lib")
    out = tmp_path / "drc.json"
    r = subprocess.run([str(KICAD_CLI), "pcb", "drc", "--schematic-parity", "--severity-all", "--format", "json",
                        "-o", str(out), str(work / f"{STEM}.kicad_pcb")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads(out.read_text())
    errors = [v for v in d["violations"] if v["severity"] == "error"]
    assert (len(errors), len(d["unconnected_items"]), len(d["schematic_parity"])) == (0, 0, 0), errors
