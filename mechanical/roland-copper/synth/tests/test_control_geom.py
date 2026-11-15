"""Task C-0: control board geometry on page 8 and its position against the synth board.

Synthetic cases check the tools (region hull, similarity / mirror fit, matching, ribbon ticks and drill dots, pair
numbers); the last tests check the files written by `python -m sc.control` (skipped when they are absent).
"""
import inspect
import json
import math
import pathlib

import cv2
import numpy as np
import pytest

from sc import control, holes

SYNTH = pathlib.Path(__file__).resolve().parents[1]
DATA = SYNTH / "data" / "control"
PAPER, CU, INK = 250, 165, 30


# ---------------------------------------------------------------- sc.holes keeps its Task 3a interface

def test_holes_region_parameters_keep_synth_defaults():
    sig = inspect.signature(holes.board_outline)
    assert sig.parameters["box"].default == holes.OUTLINE_READ_BOX
    assert sig.parameters["seed"].default == holes.SYNTH_SEED
    sig = inspect.signature(holes.synth_copper_hull)
    assert sig.parameters["box"].default == holes.OUTLINE_READ_BOX
    assert sig.parameters["seed"].default == holes.SYNTH_SEED


def test_copper_hull_of_a_region_without_seed_takes_the_largest_piece():
    img = np.full((400, 600), PAPER, np.uint8)
    cv2.rectangle(img, (50, 60), (450, 160), CU, -1)          # the board: big piece
    cv2.rectangle(img, (500, 300), (560, 340), CU, -1)        # another board's copper: small piece
    m, origin = holes.synth_copper_hull(img, box=(0, 0, 600, 400), seed=None)
    ys, xs = np.nonzero(m)
    assert origin == (0, 0)
    assert xs.min() >= 45 and xs.max() <= 455 and ys.max() <= 165       # small piece dropped
    m2, _ = holes.synth_copper_hull(img, box=(0, 0, 600, 400), seed=(530, 320))
    ys2, xs2 = np.nonzero(m2)
    assert xs2.min() >= 495 and ys2.min() >= 295                         # the seed still picks its own piece


# ---------------------------------------------------------------- similarity / mirror fit and matching

def _transform(p, s, deg, t, mirror_y=False):
    q = np.asarray(p, float) * ([1, -1] if mirror_y else [1, 1])
    a = math.radians(deg)
    R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    return s * q @ R.T + t


def test_similarity_fit_recovers_scale_rotation_shift_and_mirror():
    rng = np.random.default_rng(1)
    src = rng.uniform(0, 4000, (60, 2))
    for mirror in (False, True):
        dst = _transform(src, 2.0833, 0.29, [120.0, -40.0], mirror_y=mirror)
        f = control.Sim.fit(src, dst, mirror_y=mirror)
        assert f.mirror_y is mirror
        assert abs(f.scale - 2.0833) < 1e-9 and abs(f.rot_deg - 0.29) < 1e-7
        assert np.abs(f.apply(src) - dst).max() < 1e-6
        assert np.abs(f.inverse().apply(dst) - src).max() < 1e-6


def test_match_finds_the_transform_with_outliers_and_missing_points():
    rng = np.random.default_rng(2)
    pts = rng.uniform(0, 3000, (200, 2))
    dst = _transform(pts, 1.0002, 0.25, [3.0, 2660.0], mirror_y=True) + rng.normal(0, 0.3, (200, 2))
    src = np.r_[pts[:170], rng.uniform(0, 3000, (40, 2))]          # 30 missing, 40 spurious
    init = control.Sim.fit(pts[:3], dst[:3], mirror_y=True)        # a rough start from three points
    f, i_src, i_dst, d = control.match(src, dst, init, tols=(6.0, 3.0, 2.0))
    assert f.mirror_y
    assert abs(f.scale - 1.0002) < 2e-4 and abs(f.rot_deg - 0.25) < 0.02
    assert 160 <= len(i_src) <= 172 and all(i < 170 for i in i_src[:160])
    assert np.median(d) < 0.6


# ---------------------------------------------------------------- ribbon ticks and drill dots

def _ribbon_image(n=8, pitch=20.58, x0=40.3, yc=70.0, ys=150.0, dot_dy=-4.0):
    """4x supersampled drawing of one cable group: control pads (copper, white drill dot just above the tick top),
    the cable rectangle (control line yc, synth line ys, frame verticals at the first and last tick), ticks up
    from yc and down from ys, a stray digit inside the frame band; downsampled to 1x."""
    S = 4
    W, H = int(x0 + pitch * (n - 1) + 60), 200
    big = np.full((H * S, W * S), PAPER, np.uint8)
    xs = [x0 + k * pitch for k in range(n)]
    P = lambda v: int(round((v + 0.5) * S - 0.5))             # big-pixel index whose centre is v in 1x px
    for x in xs:
        cv2.rectangle(big, (P(x - 6), P(yc - 30)), (P(x + 6), P(yc - 9)), CU, -1)          # control pad + track
        cv2.circle(big, (P(x), P(yc - 13 + dot_dy)), int(1.6 * S), PAPER, -1)               # its drill dot
        cv2.rectangle(big, (P(x - 6), P(ys + 6)), (P(x + 6), P(ys + 30)), CU, -1)           # synth pad (no dot)
        cv2.rectangle(big, (P(x - 1.2), P(yc - 13)), (P(x + 1.2), P(yc)), INK, -1)          # control tick
        cv2.rectangle(big, (P(x - 1.2), P(ys)), (P(x + 1.2), P(ys + 13)), INK, -1)          # synth tick
    cv2.rectangle(big, (P(xs[0] - 1.2), P(yc - 13)), (P(xs[0] + 1.2), P(ys + 13)), INK, -1)    # frame left
    cv2.rectangle(big, (P(xs[-1] - 1.2), P(yc - 13)), (P(xs[-1] + 1.2), P(ys + 13)), INK, -1)  # frame right
    cv2.rectangle(big, (P(xs[0]), P(yc - 1)), (P(xs[-1]), P(yc + 1)), INK, -1)                 # control line
    cv2.rectangle(big, (P(xs[0]), P(ys - 1)), (P(xs[-1]), P(ys + 1)), INK, -1)                 # synth line
    cv2.rectangle(big, (P(xs[-2] + 7), P(yc - 11)), (P(xs[-2] + 9), P(yc - 4)), INK, -1)       # stray glyph stroke
    img = cv2.resize(big, (W, H), interpolation=cv2.INTER_AREA)
    return img, xs


def test_ribbon_group_ticks_lines_and_dots():
    img, xs = _ribbon_image()
    g = control.measure_group(img, (10, img.shape[1] - 5), (55, 85), (135, 165), n=8)
    assert abs(g["ctrl_line_y"] - 70.0) < 0.6 and abs(g["synth_line_y"] - 150.0) < 0.6
    assert len(g["ctrl_ticks"]) == 8 and len(g["synth_ticks"]) == 8
    for k, x in enumerate(xs):
        assert abs(g["ctrl_ticks"][k]["x"] - x) < 0.35
        assert abs(g["synth_ticks"][k]["x"] - x) < 0.35
        assert abs(g["ctrl_ticks"][k]["end_y"] - 57.0) <= 1.0         # tick top (whole px)
        assert abs(g["synth_ticks"][k]["end_y"] - 163.0) <= 1.0       # tick end (whole px)
        d = g["ctrl_dots"][k]
        assert d is not None and abs(d["x"] - x) < 0.5 and abs(d["y"] - 53.0) < 0.8
        assert g["synth_dots"][k] is None                               # no dot drawn on the synth pads
    assert g["extra_runs"] >= 1                                         # the stray stroke is seen and left out


def test_pair_numbers_offsets_pitch_and_base():
    # control 2.50 mm pitch, synth the same but shifted 0.1 mm right in group B; mm = px * 0.1 (toy warp)
    ctrl, synth = {}, {}
    for no in list(range(1, 5)) + list(range(10, 13)):
        x = no * 25.0
        ctrl[no] = (x, 0.0)
        synth[no] = (x + (1.0 if no >= 10 else 0.0), 100.0)
    groups = [(1, 4), (10, 12)]
    st = control.pair_stats(ctrl, synth, groups, lambda p: np.asarray(p, float) * 0.1)
    a, b = st["groups"]
    assert a["n"] == 4 and abs(a["dx_mm"]["mean"]) < 1e-12 and abs(a["dy_mm"]["mean"] - 10.0) < 1e-12
    assert abs(b["dx_mm"]["mean"] + 0.1) < 1e-12                 # control - synth
    assert abs(a["pitch_mm"]["ctrl"] - 2.5) < 1e-12 and abs(a["pitch_mm"]["synth"] - 2.5) < 1e-12
    assert abs(st["base_1_last_mm"]["ctrl"] - 27.5) < 1e-12 and abs(st["base_1_last_mm"]["synth"] - 27.6) < 1e-12


# ---------------------------------------------------------------- files written by `python -m sc.control`

def _load(name):
    p = DATA / name
    if not p.exists():
        pytest.skip(f"{p} not written yet (python -m sc.control)")
    return json.loads(p.read_text())


def test_written_control_holes_all_classified_in_scan_px():
    hj = _load("holes.json")
    assert hj["frame"] == "scan_px" and hj["copy"] == "bottom"
    assert hj["candidates"] and all(c["class"] in holes.CLASSES for c in hj["candidates"])
    assert sum(hj["counts"].values()) == len(hj["candidates"])


def test_written_pair_has_51_numbered_contacts_in_six_groups():
    pj = _load("pair_mm.json")
    assert pj["frame"] == "roland_mm"
    assert [(g["first"], g["last"]) for g in pj["groups"]] == list(control.RIBBON)
    nos = [p["roland_no"] for p in pj["contacts"]]
    assert len(nos) == 51 == len(set(nos))
    w = SYNTH / "data" / "roland_warp.json"
    assert pj["warp"]["sha256"] == control._sha(w)


def test_written_mm_files_and_reference_link():
    for name in ("holes_mm.json", "outline_mm.json"):
        assert _load(name)["frame"] == "roland_mm"
    for name in ("holes.json", "outline.json", "scale.json"):
        assert _load(name)["frame"] == "scan_px"
    lk = _load("ref1_link.json")
    assert lk["page8_to_ref1"]["n"] >= 150 and lk["page8_to_ref1"]["residual_mm"]["p95"] < 0.15
