"""Task 12b: a track continued through a line of ink drawn over it (sc.stitch), the joints it supersedes, pad_fix of the
5b predictions (sc.graph.load_pads), the cut of a renumbered track (sc.repair).  Synthetic masks; no KiCad."""
import json
import math
import pathlib

import cv2
import numpy as np
import pytest

from sc import fit, graph, repair, stitch

SYNTH = pathlib.Path(__file__).resolve().parents[1]


def canvas(h=80, w=80):
    return np.zeros((h, w), bool), np.zeros((h, w), bool)


def run(cu, ink, **kw):
    paper = ~cu & ~ink
    return stitch.stitches(cu, paper, **kw)


def comps(m):
    return cv2.connectedComponents(m.astype(np.uint8), connectivity=8)[0] - 1


def test_track_cut_by_a_thick_line_is_stitched():
    cu, ink = canvas()
    cu[5:75, 36:42] = True                     # a 6 px (0.73 mm) vertical track
    ink[36:44, 10:70] = True                   # an 8 px ink line across it (thicker than the mask bridge)
    cu &= ~ink
    m, recs, st = run(cu, ink)
    assert len(recs) == 1 and comps(cu | m) == 1
    assert not (m & ~ink).any()                # a stitch never paints paper
    assert recs[0]["gap_mm"] == pytest.approx(9 * stitch.K, abs=0.05)


def test_zigzag_band_is_stitched():
    cu, ink = canvas()
    cu[5:75, 36:42] = True
    for x in range(10, 70):                    # a zigzag band 9 px high
        y = 36 + int(abs((x % 8) - 4))
        ink[y:y + 4, x] = True
    ink[36:45, 34:44] |= cu[36:45, 34:44]      # the band hides the track there
    cu &= ~ink
    m, recs, _ = run(cu, ink)
    assert comps(cu | m) == 1


def test_different_widths_are_not_stitched():
    cu, ink = canvas()
    cu[5:36, 37:41] = True                     # 4 px above
    cu[44:75, 33:46] = True                    # 13 px below: a pad strip, not the same track
    ink[36:44, 10:70] = True
    m, recs, _ = run(cu, ink)
    assert recs == [] and comps(cu | m) == 2


def test_two_parallel_tracks_keep_their_own_continuations():
    cu, ink = canvas()
    for x0 in (20, 34):
        cu[5:75, x0:x0 + 6] = True
    ink[36:44, 5:75] = True
    cu &= ~ink
    m, recs, _ = run(cu, ink)
    assert len(recs) == 2
    _, lab = cv2.connectedComponents((cu | m).astype(np.uint8), connectivity=8)
    assert lab[10, 22] == lab[70, 22] != lab[10, 36] == lab[70, 36]


def test_blob_confined_to_the_track_with_a_long_gap_is_not_stitched():
    cu, ink = canvas()
    cu[5:75, 36:42] = True
    ink[30:48, 36:42] = True                   # 18 px (2.2 mm) of ink only over the track: no line beside
    cu &= ~ink
    m, recs, st = run(cu, ink)
    assert recs == [] and st["rejected"].get("line", 0) >= 1


def test_glyph_as_wide_as_the_track_is_stitched_when_strictly_aligned():
    cu, ink = canvas()
    cu[5:75, 36:42] = True
    ink[34:46, 35:43] = True                   # 12 px (1.46 mm) glyph, 1 px wider than the track each side
    cu &= ~ink
    m, recs, _ = run(cu, ink)
    assert len(recs) == 1 and recs[0].get("glyph") is True


def test_line_along_a_track_side_makes_no_stitch():
    cu, ink = canvas()
    cu[30:36, 5:75] = True                     # a horizontal track
    ink[36:40, 5:75] = True                    # an outline along its lower side
    cu[40:46, 5:75] = True                     # and another track beyond the outline
    m, recs, _ = run(cu, ink)
    assert recs == []


def test_no_joins_vetoes_a_stitch():
    cu, ink = canvas()
    cu[5:75, 36:42] = True
    ink[36:44, 10:70] = True
    cu &= ~ink
    m, recs, st = run(cu, ink, no_joins_px=[np.array([39.0, 40.0])])
    assert recs == [] and st["vetoed"] >= 1 and st["veto_hits"] == [0]


def test_forbid_mask_vetoes_a_stitch():
    cu, ink = canvas()
    cu[5:75, 36:42] = True
    ink[36:44, 10:70] = True
    cu &= ~ink
    m, recs, _ = run(cu, ink, forbid=ink.copy())
    assert recs == []


def test_width_set_and_params_mirror():
    assert stitch.WIDTH_SET_MM == fit.WIDTH_SET_MM
    p = json.loads((SYNTH / "data" / "params.json").read_text())
    for k, v in stitch.PARAMS.items():
        assert p[k] == v, k
    assert stitch.width_step(0.4) == pytest.approx(0.1)
    assert stitch.width_step(0.8) == pytest.approx(0.2)


# ---- pad_fix ------------------------------------------------------------------------------------------------------

def _pads_inputs():
    holes = {"frame": "roland_mm", "holes": [{"id": "c0100_0100", "src_px": [100.0, 100.0], "src": "paper"},
                                             {"id": "c0200_0100", "src_px": [200.0, 100.0], "src": "paper"}]}
    pl = {"frame": "roland_mm", "parts": [{"ref": "R1", "status": "not_found", "pins": [
        {"num": "1", "x": 10.0, "y": 10.0, "kind": "hole", "hole": "c0100_0100", "dev": 2.5, "hole_owner": "x"},
        {"num": "2", "x": 20.0, "y": 10.0, "kind": "hole", "hole": "c0200_0100", "dev": 3.0, "hole_owner": "x"}]}]}
    return holes, pl


def test_pad_fix_moves_keeps_and_drops():
    holes, pl = _pads_inputs()
    m2p = lambda q: np.asarray(q, float).reshape(-1, 2) * 10 + 3      # noqa: E731  (prediction 3 px off)
    fx = [{"id": "a", "pin": "R1.1", "to_hole": "c0100_0100"}, {"id": "b", "pin": "R1.2", "keep": True}]
    h, pins, w, info = graph.load_pads(holes, pl, None, mm_to_px=m2p, pad_fix=fx)
    p = {q["id"]: q for q in pins}
    assert p["R1.1"]["px"] == [100.0, 100.0] and p["R1.1"]["kind"] == "pad_fix" and p["R1.1"]["hole"] == "c0100_0100"
    assert p["R1.2"]["px"] == [203.0, 103.0] and p["R1.2"]["kind"] == "unmatched"
    assert len(info["_pad_fix"]) == 2
    pads = graph.merge_pads(h, pins, w)
    assert next(q for q in pads if q["id"] == "c0100_0100")["pins"] == ["R1.1"]
    _, pins2, _, _ = graph.load_pads(holes, pl, None, mm_to_px=m2p, pad_fix=[{"id": "c", "pin": "R1.2", "drop": True}])
    assert [q["id"] for q in pins2] == ["R1.1"]


def test_pad_fix_of_an_unknown_pin_or_hole_raises():
    holes, pl = _pads_inputs()
    m2p = lambda q: np.asarray(q, float).reshape(-1, 2) * 10   # noqa: E731
    with pytest.raises(ValueError):
        graph.load_pads(holes, pl, None, mm_to_px=m2p, pad_fix=[{"id": "x", "pin": "R9.1", "keep": True}])
    with pytest.raises(ValueError):
        graph.load_pads(holes, pl, None, mm_to_px=m2p, pad_fix=[{"id": "y", "pin": "R1.1", "to_hole": "c9"}])


def test_curation_pad_fix_entries_have_reasons():
    cur = json.loads((SYNTH / "data" / "curation.json").read_text())
    for f in cur.get("pad_fix", []):
        assert f.get("why") and f.get("pin") and (f.get("keep") or f.get("drop") or "to_hole" in f or "to_px" in f)


# ---- a cut of a renumbered track ------------------------------------------------------------------------------------

def seg(eid, a, b, w=0.4, chain=None):
    a, b = list(map(float, a)), list(map(float, b))
    return {"id": eid, "type": "seg", "start": a, "mid": [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], "end": b,
            "width_mm": w, "comp": 1, "chain": chain}


def test_cut_with_renumbered_elements_cuts_only_the_nearest_chain():
    items = {"elements": [seg("t5.000", (0, 0), (2, 0)), seg("t5.001", (2, 0), (4, 0)),
                          seg("t9.000", (0, 0.45), (4, 0.45))], "tapers": [], "zones": [], "pads": []}
    cut = {"id": "r", "kind": "cut", "at": [2.0, 0.0], "r_mm": 0.12, "elements": ["t1227.001"]}
    out, rows = repair.apply(items, [cut])
    assert rows[0]["elements_resolved"] == ["t5.000", "t5.001"]
    assert any(e["id"] == "t9.000" and e["start"] == [0.0, 0.45] and e["end"] == [4.0, 0.45] for e in out["elements"])
    ends = [e for e in out["elements"] if e["id"].startswith("t5")]
    assert all(math.hypot(e[k][0] - 2.0, e[k][1]) >= 0.12 - 1e-6 for e in ends for k in ("start", "end"))


# ---- round 1: wide copper / pours through a thin ink line -------------------------------------------------------------

def test_pour_cut_by_a_lead_line_is_stitched():
    cu, ink = canvas(90, 120)
    cu[20:60, 5:115] = True                    # a pour band 40 px (4.9 mm) high
    ink[5:85, 56:63] = True                    # a 7 px lead line across it, beyond it on paper
    cu &= ~ink
    m, recs, st = stitch.wide_stitches(cu, ~cu & ~ink)
    assert len(recs) == 1 and comps(cu | m) == 1 and not (m & ~ink).any()


def test_two_tracks_along_both_sides_of_a_line_are_not_stitched():
    cu, ink = canvas(60, 160)
    cu[20:28, 5:155] = True                    # 1 mm tracks above and below a 6 px line, along it
    ink[28:34, 5:155] = True
    cu[34:42, 5:155] = True
    m, recs, st = stitch.wide_stitches(cu, ~cu & ~ink)
    assert recs == []


def test_wide_stitch_never_joins_two_pieces_with_drill_holes():
    cu, ink = canvas(90, 120)
    cu[20:60, 5:115] = True
    ink[5:85, 56:63] = True
    cu &= ~ink
    holes = np.zeros_like(cu)
    holes[39:42, 20:23] = True                 # a drill hole on each side, far from the line
    holes[39:42, 95:98] = True
    cu &= ~holes
    m, recs, st = stitch.wide_stitches(cu, ~cu & ~ink & ~holes, holes=holes)
    assert recs == [] and st["wide_rejected"].get("pads_both") == 1
    holes[39:42, 95:98] = False                # one side without a hole: no net can be shorted
    m, recs, st = stitch.wide_stitches(cu, ~cu & ~ink & ~holes, holes=holes)
    assert len(recs) == 1


def test_wide_stitch_is_vetoed_by_no_joins():
    cu, ink = canvas(90, 120)
    cu[20:60, 5:115] = True
    ink[5:85, 56:63] = True
    cu &= ~ink
    m, recs, st = stitch.wide_stitches(cu, ~cu & ~ink, no_joins_px=[np.array([59.0, 40.0])])
    assert recs == [] and st["wide_veto_hits"] == [0]
