"""Task 14: the Intellijel 1U tile (sh101-sw-1u) with two 1x8 cables to synth Rev-A J7 / J8."""
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
TILE = REPO / "sh101-sw-1u"
sys.path.insert(0, str(ROOT / "tools"))
KICAD_CLI = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")
KPY = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3")
needs_kicad = pytest.mark.skipif(not KICAD_CLI.exists() or not KPY.exists(), reason="KiCad not installed")

DUMP = r"""
import json, sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
out = {}
for f in b.GetFootprints():
    out[f.GetReference()] = {"layer": f.GetLayerName(),
        "pads": [[p.GetNumber(), pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y), p.GetNetname()]
                 for p in f.Pads()]}
e = b.GetBoardEdgesBoundingBox()
out["_edge"] = [pcbnew.ToMM(e.GetLeft()), pcbnew.ToMM(e.GetTop()), pcbnew.ToMM(e.GetRight()), pcbnew.ToMM(e.GetBottom())]
print("JSON" + json.dumps(out))
"""


@pytest.fixture(scope="module")
def pcb():
    r = subprocess.run([str(KPY), "-c", DUMP, str(TILE / "sh101-sw-1u.kicad_pcb")], capture_output=True, text=True,
                       check=True)
    return json.loads(r.stdout.split("JSON", 1)[1])


@pytest.fixture(scope="module")
def nets(tmp_path_factory):
    from verify_summary import netlist
    d = tmp_path_factory.mktemp("t14")
    subprocess.run([str(KICAD_CLI), "sch", "export", "netlist", "--format", "kicadxml", "-o", str(d / "n.xml"),
                    str(TILE / "sh101-sw-1u.kicad_sch")], check=True, capture_output=True)
    netlist(d / "n.xml", d / "n.json")
    return json.loads((d / "n.json").read_text())


@needs_kicad
def test_cable_pins_carry_the_synth_contacts(nets):
    pin = {p: n for n, ps in nets["nets"].items() for p in ps}
    for k in range(1, 9):
        assert pin[f"J1.{k}"] == f"/SWB_J7_{48 + k}"
        assert pin[f"J2.{k}"] == f"/SWB_J8_{k}"
    assert "J20" not in nets["parts"] and nets["parts"]["J2"]["fp"].endswith("PinHeader_1x08_P2.54mm_Horizontal_Mirror")


@needs_kicad
def test_headers_on_the_back_pin1_left_and_parallel_to_synth(pcb):
    x1 = {}
    for ref in ("J1", "J2"):
        f = pcb[ref]
        assert f["layer"] == "B.Cu"
        p = {n: (x, y) for n, x, y, _ in f["pads"]}
        assert all(abs(p[str(k)][1] - p["1"][1]) < 1e-6 for k in range(1, 9))
        assert all(p[str(k + 1)][0] - p[str(k)][0] == pytest.approx(2.54) for k in range(1, 8))   # pin 1 left
        x1[ref] = p["1"][0]
    assert x1["J1"] - x1["J2"] == pytest.approx(61.5)          # synth J7.49 - J8.1 in the front view


@needs_kicad
def test_buttons_in_panel_order_with_their_leds(pcb):
    order = ["SW14", "SW13", "SW12", "SW11", "SW10", "SW9", "SW8"]
    xs = [min(x for _, x, _, _ in pcb[r]["pads"]) for r in order]
    assert all(b - a == pytest.approx(17.78) for a, b in zip(xs, xs[1:]))
    for r in order:
        d = f"D{int(r[2:]) + 32}"
        led = sum(x for _, x, _, _ in pcb[d]["pads"]) / 2
        sw = sum(x for n, x, _, _ in pcb[r]["pads"] if n) / 4
        assert led == pytest.approx(sw)


@needs_kicad
def test_board_fits_the_intellijel_1u_rails(pcb):
    x0, y0, x1, y1 = pcb["_edge"]
    assert y1 - y0 <= 22.5 and x1 - x0 <= 141.9


def test_union_renames_both_cable_ends():
    from verify_summary import union_netlists
    ctl = {"parts": {"J1": {}, "J2": {}}, "nets": {"A": ["J1.1"], "B": ["J2.1"]}}
    tile = {"parts": {"J1": {}, "J2": {}, "D40": {}}, "nets": {"/SWB_J7_49": ["D40.2", "J1.1"], "/SWB_J8_1": ["J2.1"]}}
    m = union_netlists(ctl, tile)
    assert {"J1_tile", "J2_tile"} <= set(m["parts"])
    assert m["nets"]["sw1u:/SWB_J8_1"] == ["J2_tile.1"]


def test_compare_reads_j8_contacts_at_tile_j2():
    src = (REPO / "mechanical" / "service-manual-check" / "cmp" / "compare.py").read_text()
    assert 'f"J2_tile.{k - 25}" for k in range(26, 34)' in src
    assert 'f"J1_tile.{k - 48}" for k in range(49, 57)' in src
