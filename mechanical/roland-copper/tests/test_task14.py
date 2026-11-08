"""Task 14: the Intellijel 1U tile (sh101-sw-1u) with two 1x8 cables to synth Rev-A J7 / J8."""
import json
import math
import os
import pathlib
import subprocess
import sys

import pytest
from pytest import approx

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
TILE = pathlib.Path(os.environ.get("SW1U", REPO / "sh101-sw-1u"))     # SW1U=<dir>: test a candidate copy
sys.path.insert(0, str(ROOT / "tools"))
KICAD_CLI = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")
KPY = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3")
needs_kicad = pytest.mark.skipif(not KICAD_CLI.exists() or not KPY.exists(), reason="KiCad not installed")

DUMP = r"""
import json, sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
out = {}
for f in b.GetFootprints():
    out[f.GetReference()] = {"layer": f.GetLayerName(), "fp": str(f.GetFPID().GetLibItemName()),
        "fields": {x.GetName(): x.GetText() for x in f.GetFields()},
        "pads": [[p.GetNumber(), pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y), p.GetNetname()]
                 for p in f.Pads()]}
pts = [v for d in b.GetDrawings() if d.GetLayer() == pcbnew.Edge_Cuts for v in (d.GetStart(), d.GetEnd())]
out["_edge"] = [pcbnew.ToMM(min(v.x for v in pts)), pcbnew.ToMM(min(v.y for v in pts)),
                pcbnew.ToMM(max(v.x for v in pts)), pcbnew.ToMM(max(v.y for v in pts))]
out["_tracks"] = [[t.GetClass(), t.GetLayerName(), pcbnew.ToMM(t.GetWidth()),
                   pcbnew.ToMM(t.GetStart().x), pcbnew.ToMM(t.GetStart().y),
                   pcbnew.ToMM(t.GetEnd().x), pcbnew.ToMM(t.GetEnd().y)] for t in b.GetTracks()]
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
    data = json.loads((d / "n.json").read_text())
    for name, pins in data["nets"].items():          # also keyed by (ref, pin)
        for p in pins:
            ref, pin = p.split(".", 1)
            data[ref, pin] = name
    return data


def pads_xy(pcb, ref):
    return {n: (x, y) for n, x, y, _ in pcb[ref]["pads"]}


def layer_of(pcb, ref):
    return pcb[ref]["layer"]


def edges(pcb):
    return tuple(pcb["_edge"])


def hole_centres(pcb):
    return sorted((p[1], p[2]) for r in ("H1", "H2", "H3", "H4") for p in pcb[r]["pads"])


def fp_name(pcb, ref):
    return pcb[ref]["fp"]


def field(pcb, ref, name):
    return pcb[ref]["fields"][name]


def dist_seg(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    L2 = vx * vx + vy * vy
    u = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / L2)) if L2 else 0.0
    return math.hypot(px - (ax + u * vx), py - (ay + u * vy))


@needs_kicad
def test_cable_pins_carry_the_synth_contacts(nets):
    pin = {p: n for n, ps in nets["nets"].items() for p in ps}
    for k in range(1, 9):
        assert pin[f"J1.{k}"] == f"/SWB_J7_{48 + k}"
        assert pin[f"J2.{k}"] == f"/SWB_J8_{k}"
    assert "J20" not in nets["parts"] and nets["parts"]["J2"]["fp"].endswith("PinHeader_1x08_P2.54mm_Vertical")


@needs_kicad
def test_headers_straight_on_back_pin1_left(pcb):
    for ref, x1, x8 in [("J2", 132.47, 150.25), ("J1", 193.97, 211.75)]:
        p = pads_xy(pcb, ref)                      # dict: pad -> (x, y)
        assert layer_of(pcb, ref) == "B.Cu"
        assert p["1"] == approx((x1, 103.9), abs=0.01)
        assert p["8"] == approx((x8, 103.9), abs=0.01)


@needs_kicad
def test_j2_goes_to_j8_left_of_j1(nets):
    assert all(nets["J2", str(k)] == f"/SWB_J8_{k}" for k in range(1, 9))
    assert all(nets["J1", str(k)] == f"/SWB_J7_{48 + k}" for k in range(1, 9))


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
def test_board_between_the_case_bars(pcb):
    x0, y0, x1, y1 = edges(pcb)
    assert (x0, y0, x1, y1) == approx((100.0, 100.0, 240.0, 121.6), abs=0.01)
    assert 134.025 - y1 - 12.0 >= 0.4 and 34.45 - (134.025 - y0) >= 0.4


@needs_kicad
def test_four_standoff_holes(pcb):
    want = sorted([(104.5, 111), (161.11, 103), (178.89, 103), (235.5, 111)])
    assert [c for h in hole_centres(pcb) for c in h] == approx([c for h in want for c in h], abs=0.01)


@needs_kicad
def test_buttons_are_black_b3f_4050(pcb):
    assert all(fp_name(pcb, sw).endswith("black_cap") and field(pcb, sw, "MPN") == "B3F-4050"
               for sw in ("SW8", "SW9", "SW10", "SW11", "SW12", "SW13", "SW14"))


@needs_kicad
def test_inner_standoffs_clear_of_copper_and_parts(pcb):
    """H3 / H4: hex standoff 6.35 across corners on the F side, M3 head dia 5.6 on the B side."""
    keep = {"F.Cu": 6.35 / 2, "B.Cu": 5.6 / 2}
    for cx, cy in [(161.11, 103.0), (178.89, 103.0)]:
        for cls, layer, w, ax, ay, bx, by in pcb["_tracks"]:
            for lay, r in keep.items():
                if cls == "PCB_VIA" or layer == lay:
                    assert dist_seg(cx, cy, ax, ay, bx, by) - w / 2 >= r, (cx, cy, layer, ax, ay)
        # pads: LED (dia 1.8) and header (dia 1.7) copper, on both layers
        for ref, f in pcb.items():
            if ref.startswith("_") or ref.startswith("H"):
                continue
            for n, x, y, _ in f["pads"]:
                if n:
                    assert math.hypot(x - cx, y - cy) - 1.45 >= 6.35 / 2, (ref, n)


@needs_kicad
def test_copper_half_a_mm_from_the_edges(pcb):
    x0, y0, x1, y1 = edges(pcb)
    for cls, _, w, ax, ay, bx, by in pcb["_tracks"]:
        for x, y in ((ax, ay), (bx, by)):
            assert min(x - x0, x1 - x, y - y0, y1 - y) - w / 2 >= 0.5, (x, y)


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
