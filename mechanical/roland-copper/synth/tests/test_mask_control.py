"""Task 7c: copper mask of the control region (lower direct copy of control 052H398-1 on page 8).

The rules are Task 7's (sc.mask.region_mask); the run around them (sc.mask_region) is general for any region of
page 8: outline, holes, curation and check windows come from data files, the splits from the common data/params.json
unless the region has its own params.json.  Real-scan tests use data/control/* (C-0) and data/control/curation.json.
"""
import inspect
import json
import pathlib

import cv2
import numpy as np
import pytest

from sc import geom, mask
from sc import mask_region as mr

SYNTH = pathlib.Path(__file__).resolve().parents[1]
CTRL = SYNTH / "data" / "control"
PAPER, CU, INK = 250, 165, 45


# ---- general code ----------------------------------------------------------------------------------------------

def test_splits_are_common_unless_the_region_has_its_own_params(tmp_path):
    s = mr.load_splits(tmp_path / "none.json")
    assert s["splits"] == tuple(float(v) for v in geom.MASK_SPLITS) and s["source"] == "common"
    p = tmp_path / "params.json"
    p.write_text(json.dumps({"frame": "scan_px", "mask_split_ink_cu": 108, "mask_split_cu_paper": 212}))
    s = mr.load_splits(p)
    assert s["splits"] == (108.0, 212.0) and s["source"] == str(p)


def test_module_has_no_synth_constants():
    src = inspect.getsource(mr)
    assert "vco" not in src.lower() and "WINDOWS" not in src
    assert '"outline.json"' not in src and "data/outline" not in src


def test_board_holes_takes_one_board_and_class_hole(tmp_path):
    p = tmp_path / "holes.json"
    p.write_text(json.dumps({"frame": "scan_px", "candidates": [
        {"x": 1, "y": 2, "class": "hole", "board": "a"}, {"x": 3, "y": 4, "class": "letter", "board": "a"},
        {"x": 5, "y": 6, "class": "hole", "board": "b"}]}))
    assert mr.board_holes(p, "a") == [(1.0, 2.0)]


def _synthetic_page(tmp_path):
    img = np.full((600, 900), PAPER, np.uint8)
    img[260:500, 400:405] = CU                       # a vertical track (0.6 mm) inside the board
    img[380:383, 380:430] = INK                      # an ink stroke across it, running on onto paper
    img[450:520, 650:780] = CU                       # copper of another board: in the bbox, outside the polygon
    outline = tmp_path / "outline.json"
    outline.write_text(json.dumps({"frame": "scan_px",
                                   "edge": {"polygon": [[300, 200], [800, 200], [800, 400], [600, 400],
                                                         [600, 550], [300, 550]]}}))
    holes = tmp_path / "holes.json"
    holes.write_text(json.dumps({"frame": "scan_px", "candidates": [
        {"x": 402, "y": 270, "class": "hole", "board": "t"}, {"x": 402, "y": 490, "class": "hole", "board": "t"}]}))
    cur = tmp_path / "curation.json"
    cur.write_text(json.dumps({"frame": "scan_px", "bridge_accept": [], "bridge_reject": [], "cuts": [],
                               "check_windows": [{"name": "a", "box": [350, 250, 500, 520], "why": "test"}]}))
    return img, outline, holes, cur


def test_run_on_a_synthetic_region_writes_every_output(tmp_path):
    img, outline, holes, cur = _synthetic_page(tmp_path)
    out = tmp_path / "out"
    res = mr.run(outline, "t", holes, cur, out, params=tmp_path / "none.json", gray=img,
                 cache_dir=tmp_path / "cache", sweep=True, deltas=(-10, 10))
    for f in ("mask.npz", "gaps.json", "restored-under-ink.png", "mask-overview.png", "mask-summary.json",
              "mask-levels.json"):
        assert (out / f).exists(), f
    z = np.load(out / "mask.npz")
    assert str(z["frame"]) == "scan_px"
    ox, oy = (int(v) for v in z["origin"])
    cu, ink, rest = z["copper"], z["ink"], z["restored"]
    assert rest.any() and not (rest & ~(cu & ink)).any()
    assert not cu[450 - oy:520 - oy, 650 - ox:780 - ox].any()            # the other board is not in the mask
    _, lab = cv2.connectedComponents(cu.astype(np.uint8), connectivity=8)
    assert lab[270 - oy, 402 - ox] == lab[490 - oy, 402 - ox] != 0       # the stroke does not cut the track
    lv = json.loads((out / "mask-levels.json").read_text())
    st = lv["stability"]["a"]
    assert st["holes"] == 2 and all(row[2] == 0 for row in st["s1"] + st["s2"])
    assert res["summary"]["splits_source"] == "common"


# ---- control on the real scan -----------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def gray():
    return geom.load_scan()


@pytest.fixture(scope="module")
def creg():
    return mask.outline_region(CTRL / "outline.json", name="control")


@pytest.fixture(scope="module")
def ccur():
    return json.loads((CTRL / "curation.json").read_text())


@pytest.fixture(scope="module")
def choles():
    return mr.board_holes(CTRL / "holes.json", "control")


@pytest.fixture(scope="module")
def cmask(gray, creg, ccur):
    return mask.region_mask(gray, creg, splits=mr.load_splits(CTRL / "params.json")["splits"],
                            curation={k: ccur.get(k, []) for k in ("bridge_accept", "bridge_reject", "cuts")})


def test_control_keeps_the_common_splits():
    # Task 7c decision (report): the synth splits fit control, so no data/control/params.json
    assert not (CTRL / "params.json").exists()
    assert mr.load_splits(CTRL / "params.json")["splits"] == (115.0, 214.0)


def test_curation_is_scan_px_of_this_scan_and_inside_control(ccur, creg):
    assert ccur["frame"] == "scan_px" and ccur["scan_sha256"] == geom.SCAN_SHA256
    poly = np.asarray(creg["polygon"], np.float32)
    for e in ccur["reviewed"]:
        assert cv2.pointPolygonTest(poly, tuple(float(v) for v in e["at"]), False) >= 0, e["id"]
        assert e["decision"] and e["checked"] and e["why"]
    names = {w["name"] for w in ccur["check_windows"]}
    assert {"sliders", "ribbon", "dense"} <= names


def test_control_mask_layers_and_clear_of_synth(cmask):
    r = cmask
    assert not (r["restored"] & ~(r["copper"] & r["ink"])).any()
    assert not (r["dropout"] & ~r["copper"]).any()
    s = json.loads((SYNTH / "data" / "outline.json").read_text())
    pm = np.zeros(r["copper"].shape, np.uint8)
    poly = np.round((np.asarray(s["edge"]["polygon"], float) - r["origin"]) * 8).astype(np.int32)
    cv2.fillPoly(pm, [poly], 1, shift=3)
    assert not (r["copper"] & pm.astype(bool)).any()                    # nothing of synth in the control mask
    n, lab, st, _ = cv2.connectedComponentsWithStats(r["copper"].astype(np.uint8), connectivity=8)
    assert st[1:, 4].min() >= mask.SPECK_PX
    assert 500 <= n - 1 <= 1000 and r["stats"]["jumper_lines"] >= 10


def _window(ccur, name):
    return next(w for w in ccur["check_windows"] if w["name"] == name)


@pytest.mark.parametrize("name", ["sliders", "ribbon"])
@pytest.mark.parametrize("d_ink,d_paper", [(-10, 0), (10, 0), (0, -10), (0, 10), (-5, 0), (5, 0), (0, -5), (0, 5)])
def test_plus_minus_levels_keep_window_connectivity(gray, creg, ccur, choles, name, d_ink, d_paper):
    w = _window(ccur, name)
    s1, s2 = mr.load_splits(CTRL / "params.json")["splits"]
    f = mr.flips(gray, creg, choles, w["box"], (s1, s2), (s1 + d_ink, s2 + d_paper))
    assert f["holes"] >= 30 and f["differing_groups"] == 0, f["changes"]


def test_dense_window_flips_only_at_the_reviewed_light_tracks(gray, creg, ccur, choles):
    """The densest window (VR15/VR16, IC17, ribbons 57-61 and 62-69) is not flat at +-10: the faint tracks along the
    bottom edge flip.  Every flip must lie in the reviewed places (curation 'reviewed', decision 'unstable')."""
    w = _window(ccur, "dense")
    s1, s2 = mr.load_splits(CTRL / "params.json")["splits"]
    boxes = [e["box"] for e in ccur["reviewed"] if e["decision"] == "unstable" and "box" in e]
    assert boxes
    for d1, d2 in [(-10, 0), (10, 0), (0, -10), (0, 10), (-5, 0), (5, 0), (0, -5), (0, 5)]:
        f = mr.flips(gray, creg, choles, w["box"], (s1, s2), (s1 + d1, s2 + d2))
        assert f["differing_groups"] <= 4
        for ch in f["changes"]:
            for x, y in ch["holes"]:
                assert any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes), (d1, d2, ch)


def test_outputs_and_ten_narrowest_gaps_reviewed(ccur):
    out = SYNTH / "work" / "control"
    z = np.load(out / "mask.npz")
    assert str(z["frame"]) == "scan_px" and str(z["scan_sha256"]) == geom.SCAN_SHA256
    for k in ("copper", "restored", "dropout", "rejected", "ink", "dropped", "jumper"):
        assert z[k].dtype == bool and z[k].shape == z["copper"].shape
    gj = json.loads((out / "gaps.json").read_text())
    assert gj["region"] == "control" and gj["n_paper"] > 0 and len(gj["narrowest_paper"]) >= 10
    rev = {e["id"]: e for e in ccur["reviewed"]}
    for g in gj["narrowest_paper"][:10]:
        e = rev[f"gap-{g['rank']:02d}"]
        assert np.hypot(e["at"][0] - g["pa"][0], e["at"][1] - g["pa"][1]) <= 3
        assert "400 ppi" in e["checked"]
