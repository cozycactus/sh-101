"""Task 1: local pours keep white channels (rings stay rings, slots stay slots)."""
import numpy as np
from shapely.geometry import Point, Polygon

from sc import pours
from sc.geom import MM_PX


def px(mm):
    return int(round(mm / MM_PX))


def grid(w_mm, h_mm):
    h, w = px(h_mm), px(w_mm)
    yy, xx = np.mgrid[0:h, 0:w]
    return yy, xx


def test_ring_keeps_its_channel():
    yy, xx = grid(16, 16)
    c = px(8)
    r = np.hypot(xx - c, yy - c) * MM_PX
    filled = (r <= 6.0) & (r >= 1.2)                     # 4.8 mm wide copper ring, white channel inside
    pour = pours.local_pours(filled, disc_mm=2.0)
    assert not pour[(r < 1.2)].any()                     # the channel stays white
    assert pour.sum() >= 0.9 * filled.sum()
    zones = pours.pour_zones(pour, origin_px=(0, 0))
    assert len(zones) == 1
    z = zones[0]
    assert z["frame"] == "roland_mm" and len(z["holes"]) == 1
    poly = Polygon(z["outline"], z["holes"])
    centre = Point(c * MM_PX, c * MM_PX)
    assert not poly.contains(centre)                     # the cut-out reaches KiCad as a hole
    assert Polygon(z["holes"][0]).contains(centre)


def test_slot_in_wide_pour_is_kept():
    yy, xx = grid(14, 10)
    filled = np.zeros(yy.shape, bool)
    filled[px(1):px(9), px(1):px(13)] = True
    slot = (yy >= px(4.8)) & (yy < px(4.8) + 4) & (xx >= px(4)) & (xx < px(10))   # 4 px = 0.49 mm channel
    filled &= ~slot
    pour = pours.local_pours(filled, disc_mm=2.0)
    assert not pour[slot].any()
    zones = pours.pour_zones(pour, origin_px=(0, 0))
    assert len(zones) == 1 and len(zones[0]["holes"]) == 1


def test_narrow_track_joined_to_pour_stays_a_track():
    yy, xx = grid(16, 10)
    filled = np.zeros(yy.shape, bool)
    filled[px(2):px(8), px(1):px(7)] = True              # 6 x 6 mm pour
    filled[px(4.7):px(5.3), px(7):px(15)] = True         # 0.6 mm track leaving it
    pour = pours.local_pours(filled, disc_mm=2.0)
    assert not pour[:, px(8):].any()
    assert pour[px(3):px(7), px(2):px(6)].all()


# ==================================================================================================== Task 10
# Local pours with every cut-out, measured zone clearance, fillets of track joins (zones of the same copper by the
# scan), curved teardrops fitted to the scan, the window board through KiCad (plan "Что проверить": 4 and 7) and
# the metrics on the filled board.
import json  # noqa: E402
import pathlib  # noqa: E402
import shutil  # noqa: E402

import cv2  # noqa: E402
import pytest  # noqa: E402
from shapely.geometry import LineString  # noqa: E402

from sc import board, report, teardrops  # noqa: E402

SYNTH = pathlib.Path(__file__).resolve().parents[1]
KICAD_PY = pathlib.Path(board.KICAD_PY)
KICAD_CLI = pathlib.Path(board.KICAD_CLI)
X0, Y0 = 300.0, 290.0                                 # board-like Roland mm


def to_mm(q):
    return np.asarray(q, float) * MM_PX + (X0, Y0)


def to_px(q):
    return (np.asarray(q, float) - (X0, Y0)) / MM_PX


def kicad_ok():
    if not (KICAD_PY.exists() and KICAD_CLI.exists()):
        return False
    import subprocess
    r = subprocess.run("pgrep -fl -i 'kicad|eeschema|pcbnew' | grep -v pgrep", shell=True, capture_output=True,
                       text=True)
    return not r.stdout.strip()


needs_kicad = pytest.mark.skipif(not kicad_ok(), reason="KiCad 10 not installed or its GUI is running")


def ring_mask():
    yy, xx = grid(16, 16)
    c = px(8)
    r = np.hypot(xx - c, yy - c) * MM_PX
    return (r <= 6.0) & (r >= 1.2), c


def test_zones_mm_keep_every_hole_through_the_mapping():
    filled, c = ring_mask()
    pour = pours.local_pours(filled, disc_mm=2.0)
    zs = pours.zones_mm(pour, to_mm, comp_lab=np.where(pour, 7, 0))
    assert len(zs) == 1
    z = zs[0]
    assert z["comp"] == 7 and z["frame"] == "roland_mm" and len(z["holes"]) == 1
    poly = Polygon(z["outline"], z["holes"])
    centre = Point(*to_mm([c, c]))
    assert not poly.contains(centre) and Polygon(z["holes"][0]).contains(centre)
    # the outline follows the pixel region: area within 3 % of the pixel area (grown by half a pixel)
    assert poly.area == pytest.approx(pour.sum() * MM_PX ** 2, rel=0.03)


def test_zones_mm_split_by_copper_component():
    m = np.zeros((60, 120), bool)
    m[10:50, 10:50] = True
    m[10:50, 70:110] = True
    lab = np.zeros(m.shape, np.int32)
    lab[:, :60], lab[:, 60:] = 3, 9
    lab[~m] = 0
    zs = pours.zones_mm(m, to_mm, comp_lab=lab)
    assert sorted(z["comp"] for z in zs) == [3, 9]


def test_zone_clearance_is_the_measured_gap():
    m = np.zeros((80, 160), bool)
    m[10:70, 10:70] = True                             # the pour
    other = np.zeros_like(m)
    other[10:70, 74:120] = True                        # foreign copper 4 px (0.49 mm) away
    gap, clr = pours.zone_clearance(m, other, MM_PX)
    assert gap == pytest.approx(4 * MM_PX, abs=0.5 * MM_PX)
    assert clr == pytest.approx(max(pours.PARAMS["pour_clear_rule_mm"], gap - pours.PARAMS["pour_clear_slack_mm"]),
                                abs=0.011)
    other2 = np.zeros_like(m)
    other2[10:70, 71:120] = True                       # 1 px (0.12 mm): below the rule -> the rule
    gap2, clr2 = pours.zone_clearance(m, other2, MM_PX)
    assert gap2 < 0.2 and clr2 == pours.PARAMS["pour_clear_rule_mm"]
    gap3, clr3 = pours.zone_clearance(m, np.zeros_like(m), MM_PX)
    assert gap3 is None and clr3 == pours.PARAMS["pour_clear_rule_mm"]


def tee(fillet=True):
    """A T junction: a 1.0 mm track along x, a 0.6 mm track down from it, Roland's fillets (triangles 1 mm legs) in
    both corners.  Returns (scan copper, new copper without fillets)."""
    yy, xx = grid(20, 14)
    xm, ym = yy * 0 + xx * MM_PX, yy * MM_PX
    horiz = (np.abs(ym - 4.0) <= 0.5) & (xm >= 1) & (xm <= 19)
    vert = (np.abs(xm - 10.0) <= 0.3) & (ym >= 4) & (ym <= 13)
    tri = np.zeros_like(horiz)
    if fillet:
        dx, dy = np.abs(xm - 10.0) - 0.3, ym - 4.5
        tri = (dx >= 0) & (dy >= 0) & (dx + dy <= 1.0)
    return horiz | vert | tri, horiz | vert, tri


def test_fillets_fill_the_join_corners_by_the_scan():
    R, N0, tri = tee()
    comp = np.where(R, 5, 0).astype(np.int32)
    n0c = np.where(N0, 5, 0).astype(np.int32)
    lab, pieces = pours.fillet_mask(R, comp, n0c)
    f = lab > 0
    assert not (f & ~R).any()                          # never outside the scan copper
    assert (f & tri).sum() >= 0.7 * tri.sum()          # most of both corner fillets
    assert len(pieces) == 2 and all(p["comp"] == 5 for p in pieces)


def test_no_fillet_from_edge_slivers_or_loose_copper():
    yy, xx = grid(20, 8)
    ym, xm = yy * MM_PX, xx * MM_PX
    R = (np.abs(ym - 4.0) <= 0.62) & (xm >= 1) & (xm <= 19)       # scan track 1.24 mm wide
    N0 = (np.abs(ym - 4.0) <= 0.5) & (xm >= 1) & (xm <= 19)       # board track 1.0 mm: 1 px slivers along it
    blob = (np.hypot(xm - 10, ym - 7.0) <= 0.5)                    # loose copper, not touching the track
    R2 = R | blob
    comp = np.where(R2, 2, 0).astype(np.int32)
    lab, pieces = pours.fillet_mask(R2, comp, np.where(N0, 2, 0).astype(np.int32))
    assert (lab > 0).sum() == 0 and pieces == []


def test_fillet_zone_overlaps_its_own_copper_only():
    R, N0, tri = tee()
    comp = np.where(R, 5, 0).astype(np.int32)
    n0c = np.where(N0, 5, 0).astype(np.int32)
    yy, xx = grid(20, 14)
    foreign = (np.abs(yy * MM_PX - 9.0) <= 0.3) & (np.abs(xx * MM_PX - 13.0) <= 1.0)   # foreign pad-ish copper
    n0c[foreign] = 8
    lab, _ = pours.fillet_mask(R, comp, n0c)
    zl = pours.fillet_zone_mask(lab, n0c)
    z = zl > 0
    assert (z & N0).any()                              # overlaps its own track: KiCad connects the zone
    assert not (z & foreign).any()
    assert set(np.unique(zl[z])) == {5}


def test_teardrop_follows_the_scan():
    c = np.array([X0 + 5.0, Y0 + 5.0])
    pts = np.linspace(c, c + (6.0, 0), 121)
    yy, xx = grid(14, 10)
    xm, ym = xx * MM_PX + X0, yy * MM_PX + Y0
    pad = np.hypot(xm - c[0], ym - c[1]) <= 0.8
    trk = (np.abs(ym - c[1]) <= 0.25) & (xm >= c[0]) & (xm <= c[0] + 6)
    big = teardrops.teardrop(c, pts, 0.8, 0.5)
    flare = np.zeros_like(pad)
    cv2.fillPoly(flare.view(np.uint8), [np.round(to_px(big)).astype(np.int32)], 1)
    n0 = (pad | trk)
    poly, var = teardrops.fit_teardrop(c, pts, 0.8, 0.5, pad | trk | flare, n0, to_px)
    assert poly is not None and var == 0                # Roland drew the flare: the full teardrop
    poly2, var2 = teardrops.fit_teardrop(c, pts, 0.8, 0.5, pad | trk, n0, to_px)
    assert poly2 is None or var2 > 0                    # plain join on the scan: smaller or none
    if poly2 is not None:
        assert Polygon(poly2).area < Polygon(big).area


def test_teardrop_keeps_the_pilot_shape_by_default():
    c = np.array([X0, Y0])
    pts = np.linspace(c, c + (5.0, 0), 101)
    a = teardrops.teardrop(c, pts, 0.8, 0.5)
    b = teardrops.teardrop(c, pts, 0.8, 0.5, length=teardrops.TD_LEN, pad_w=teardrops.TD_PAD_W)
    assert np.allclose(a, b)


def test_coverage_formulas_and_one_pixel_tolerance():
    O = np.zeros((50, 50), bool)
    O[10:40, 10:40] = True                             # 900
    N = np.zeros_like(O)
    N[10:40, 11:41] = True                             # shifted by 1 px: 870 common, 30 extra
    m = report.coverage(O, N)
    assert m["orig_covered"] == pytest.approx(870 / 900, abs=1e-4)
    assert m["extra"] == pytest.approx(30 / 900, abs=1e-4)
    t = report.coverage(O, N, tol_px=1)
    assert t["orig_covered"] == 1.0 and t["extra"] == 0.0
    N2 = N.copy()
    N2[0:3, 0:3] = True                                # 9 px far from the scan copper stay extra
    t2 = report.coverage(O, N2, tol_px=1)
    assert t2["extra"] == pytest.approx(9 / 909, abs=1e-4)


def test_params_json_mirrors_pour_and_teardrop_params():
    p = json.loads((SYNTH / "data" / "params.json").read_text())
    for k, v in {**pours.PARAMS, **teardrops.PARAMS}.items():
        assert k in p, k
        assert p[k] == (list(map(list, v)) if k == "td_variants" else v), k


def test_window_pad_sizes():
    rib = {"id": "p", "xy": [0, 0], "r_pad_mm": 0.6, "pins": [], "comp": 1,
           "wire_info": {"wpad-70": {"roland_no": 70, "group": "control_62_69"}}, "wires": ["wpad-70"]}
    d, drill, why = board.pad_size(rib, {})
    assert (d, drill) == (2.2, 1.5) and "R15" in why
    pin = {"id": "q", "xy": [0, 0], "r_pad_mm": 0.83, "pins": ["R1.1"], "comp": 1, "wires": []}
    d2, drill2, _ = board.pad_size(pin, {"R1.1": {"drill": 0.8, "size": [1.6, 1.6]}})
    assert drill2 == 0.8 and d2 == pytest.approx(1.65, abs=0.051) and d2 >= drill2 + 0.3
    tiny = {"id": "t", "xy": [0, 0], "r_pad_mm": 0.5, "pins": ["R2.1"], "comp": 1, "wires": []}
    d3, drill3, _ = board.pad_size(tiny, {"R2.1": {"drill": 1.0, "size": [1.8, 1.8]}})
    assert d3 >= drill3 + 2 * 0.15 - 1e-9                # annular ring >= 0.15 mm


# ---------------------------------------------------------------- through KiCad (plan "Что проверить" 4 and 7)
def _window(pts, m=3.0):
    pts = np.asarray(pts, float)
    return [float(pts[:, 0].min() - m), float(pts[:, 1].min() - m), float(pts[:, 0].max() + m),
            float(pts[:, 1].max() + m)]


@needs_kicad
def test_kicad_fill_keeps_the_ring_channel(tmp_path):
    """Point 4: a copper ring with a white channel stays a ring after KiCad fills the zone."""
    filled, c = ring_mask()
    pour = pours.local_pours(filled, disc_mm=2.0)
    zs = pours.zones_mm(pour, to_mm, comp_lab=np.where(pour, 1, 0))
    for z in zs:
        z.update(kind="pour", clearance_mm=0.2)
    cdoc = {"frame": "roland_mm", "pads": [], "zones": zs}
    tdoc = {"frame": "roland_mm", "elements": [], "tapers": []}
    out = tmp_path / "ring.kicad_pcb"
    board.kicad_build(tdoc, cdoc, _window(zs[0]["outline"]), out)
    drc = board.kicad_refill(out, tmp_path / "drc.json")
    assert drc["ok"]
    got = board.kicad_copper(out, tmp_path / "copper.json")
    fz = [z for z in got["zones"] if z["filled"]]
    assert len(fz) == 1
    polys = [Polygon(p["outline"], p["holes"]) for p in fz[0]["filled"]]
    assert sum(len(p.interiors) for p in polys) == 1        # the channel is a hole of the filled copper
    centre = Point(*to_mm([c, c]))
    assert not any(p.contains(centre) for p in polys)
    ring = Polygon(zs[0]["outline"], zs[0]["holes"])
    assert sum(p.area for p in polys) == pytest.approx(ring.area, rel=0.03)


def _td_board(tmp_path, name):
    c = np.array([X0 + 5.0, Y0 + 5.0])
    seg = {"id": "t0001.000", "type": "seg", "start": c.tolist(), "mid": (c + (2.5, 0)).tolist(),
           "end": (c + (5.0, 0)).tolist(), "width_mm": 0.5, "chain": 1, "comp": 1, "role": "body"}
    td = teardrops.teardrop(c, np.linspace(c, c + (5.0, 0), 101), 0.8, 0.5)
    cdoc = {"frame": "roland_mm",
            "pads": [{"id": "pd1", "xy": c.tolist(), "d": 1.6, "drill": 0.8, "comp": 1}],
            "zones": [{"id": "td1", "kind": "teardrop", "comp": 1, "outline": td.tolist(), "holes": []}]}
    tdoc = {"frame": "roland_mm", "elements": [seg], "tapers": []}
    out = tmp_path / f"{name}.kicad_pcb"
    b = board.kicad_build(tdoc, cdoc, _window([c, c + (5, 0)]), out, fill=False)
    board.copy_rules(out)
    return out, b, td


def _same_ring(a, b, tol=1e-3):
    pa, pb = Polygon(a), Polygon(b)
    return abs(pa.area - pb.area) <= 0.01 * pb.area and pa.symmetric_difference(pb).area <= 0.01 * pb.area + tol


@needs_kicad
def test_kicad_reads_and_fills_teardrop_zones(tmp_path):
    """Point 7: our curved teardrop zone marked (attr (teardrop (type padvia))) is filled (pcbnew zone filler,
    tools/fill_board.py), read back by kicad-cli (DRC runs) and by pcbnew as a teardrop area -- with OUR outline."""
    out, b, td = _td_board(tmp_path, "td")
    assert b["teardrops_marked"] == 1
    assert out.read_text().count("(type padvia)") == 1
    f = board.kicad_fill(out)                                  # the window path: pcbnew filler, project rules
    assert f["teardrops_after"] == 1
    drc = board.kicad_drc(out, tmp_path / "drc.json")
    assert drc["ok"]
    got = board.kicad_copper(out, tmp_path / "copper.json")
    tz = [z for z in got["zones"] if z["teardrop"]]
    assert len(tz) == 1 and tz[0]["filled_area_mm2"] > 0.2
    assert _same_ring(tz[0]["outline"], td)                    # our shape, not one KiCad made
    assert got["pads"][0]["teardrops_enabled"] and got["pads"][0]["teardrop_curved"]


@needs_kicad
def test_kicad_cli_refill_replaces_own_teardrops(tmp_path):
    """KiCad 10.0.7 fact the window run relies on: `kicad-cli pcb drc --refill-zones` deletes every teardrop-marked
    zone and makes its own from the pad settings.  If a later KiCad keeps them, revisit sc.board.run_window."""
    out, _, td = _td_board(tmp_path, "tdr")
    rf = board.kicad_refill(out, tmp_path / "drc.json")
    assert rf["ok"]
    got = board.kicad_copper(out, tmp_path / "copper.json")
    tz = [z for z in got["zones"] if z["teardrop"]]
    assert len(tz) == 1 and tz[0]["filled_area_mm2"] > 0          # KiCad's teardrop (pad enabled, curved)
    assert not _same_ring(tz[0]["outline"], td)


@needs_kicad
def test_kicad_window_arcs_keep_g1_in_integer_nm(tmp_path):
    """Arcs written from tracks.json-like elements: shared ends in integer nm, tangent kink <= 0.1 deg."""
    from sc import fit
    c0 = np.array([X0, Y0 + 2.0])                          # quarter circle R 2 mm, then a straight run along +y
    q = [c0 + 2.0 * np.array([np.sin(t), -np.cos(t)]) for t in (0.0, np.pi / 4, np.pi / 2)]
    p1 = {"type": "arc", "start": q[0].tolist(), "mid": q[1].tolist(), "end": q[2].tolist()}
    p2 = {"type": "seg", "start": q[2].tolist(), "mid": (q[2] + (0, 1.0)).tolist(), "end": (q[2] + (0, 2.0)).tolist()}
    els = [dict(p, id="t0002.%03d" % k, width_mm=0.5, chain=2, comp=1, role="body") for k, p in enumerate((p1, p2))]
    tdoc = {"frame": "roland_mm", "elements": els, "tapers": []}
    out = tmp_path / "g1.kicad_pcb"
    board.kicad_build(tdoc, {"frame": "roland_mm", "pads": [], "zones": []}, _window(q), out)
    got = board.kicad_copper(out, tmp_path / "copper.json")
    its = sorted(got["tracks"], key=lambda it: it["id"])
    assert [it["id"] for it in its] == ["t0002.000", "t0002.001"]
    assert its[0]["end_nm"] == its[1]["start_nm"]
    pcs = [fit.nm_piece({"type": it["type"], "start": it["start_nm"], "mid": it["mid_nm"], "end": it["end_nm"]})
           for it in its]
    t0, t1 = fit.piece_tangent(pcs[0], "end"), fit.piece_tangent(pcs[1], "start")
    assert np.degrees(np.arccos(np.clip(t0 @ t1, -1, 1))) <= 0.1
