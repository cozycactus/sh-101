"""Task 9c: arcs and ends (sc.fit, Roland mm) -- G1 after KiCad, curvature limit R >= 1.5 w, biarcs 0.08 mm, flat
arcs -> segments, ends at pads ("centre ahead <= 40 deg" + one tangent arc or a straight run into the pad), width steps
(one taper of the same chain), buses as parallel offsets of one fit.

All curves are built in Roland mm at board coordinates (x ~ 300 mm, y ~ 290 mm) -- the numbers KiCad stores.
"""
import json
import math
import pathlib
import shutil
import subprocess

import numpy as np
import pytest

from sc import fit

SYNTH = pathlib.Path(__file__).resolve().parents[1]
KICAD_PY = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/"
                        "python3")
X0, Y0 = 300.0, 290.0
STEP = 0.1                                   # 9b writes the axis every 0.1 mm


def deg(u, v):
    u, v = np.asarray(u, float), np.asarray(v, float)
    return math.degrees(math.acos(np.clip(u @ v / (np.hypot(*u) * np.hypot(*v)), -1, 1)))


def joins(pieces):
    return [deg(fit.piece_tangent(p, "end"), fit.piece_tangent(q, "start")) for p, q in zip(pieces[:-1], pieces[1:])]


def dense(pieces, k=48):
    return np.concatenate([fit.piece_points(p, k) for p in pieces])


def resample(p, step=STEP):
    c = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    t = np.linspace(0, c[-1], int(round(c[-1] / step)) + 1)
    return np.c_[np.interp(t, c, p[:, 0]), np.interp(t, c, p[:, 1])]


def wavy(n_mm=30.0, amp=1.2, per=12.0, noise=0.0, seed=0):
    x = np.linspace(0, n_mm, 3001)
    p = np.c_[X0 + x, Y0 + amp * np.sin(2 * np.pi * x / per)]
    p = resample(p)
    if noise:
        rng = np.random.default_rng(seed)
        p = p + rng.normal(0, noise, p.shape)
    return p


def corner(L=8.0):
    """A 90 degree polyline corner (as a hand-taped track might be): +x then +y."""
    a = np.c_[X0 + np.linspace(0, L, 801), np.full(801, Y0)]
    b = np.c_[np.full(800, X0 + L), Y0 + np.linspace(0, L, 801)[1:]]
    return resample(np.r_[a, b])


def tip(xy):
    return {"kind": "tip", "xy": None}


def all_pieces_ok(pcs):
    assert pcs
    for p, q in zip(pcs[:-1], pcs[1:]):
        assert np.hypot(*(np.array(p["end"]) - q["start"])) < 1e-9          # continuous, same floats
    assert all(p["frame"] == "roland_mm" for p in pcs)
    assert {p["type"] for p in pcs} <= {"arc", "seg"}


# ------------------------------------------------------------------ G1 after writing into KiCad (integer nm)
def kicad_ready():
    if not KICAD_PY.exists():
        return "KiCad Python not installed"
    r = subprocess.run("pgrep -fl -i 'kicad|eeschema|pcbnew' | grep -v pgrep", shell=True, capture_output=True,
                       text=True)
    if r.stdout.strip():
        return "KiCad GUI is open: " + r.stdout.strip()
    return None


def nm_tangent(it, where):
    s, m, e = (np.array(it[k], float) for k in ("start", "mid", "end"))
    if it["type"] == "seg":
        d = e - s
        return d / np.hypot(*d)
    p = {"type": "arc", "start": (s / 1e6).tolist(), "mid": (m / 1e6).tolist(), "end": (e / 1e6).tolist()}
    return fit.piece_tangent(p, where)


def test_g1_after_kicad_roundtrip(tmp_path):
    why = kicad_ready()
    if why:
        pytest.skip(why)
    pad0 = {"kind": "pad", "xy": (X0 - 0.4, Y0 + 0.1), "r": 0.8}
    pad1 = {"kind": "pad", "xy": (X0 + 30.3, Y0 + 0.2), "r": 0.8}
    chains = [
        ("wavy", wavy(noise=0.004), 0.6, [pad0, pad1]),
        ("corner", corner(), 1.0, [{"kind": "tip"}, {"kind": "tip"}]),
        ("spiral", resample(np.c_[X0 + 40 + (2 + 0.3 * np.linspace(0, 9, 4000)) * np.cos(np.linspace(0, 9, 4000)),
                                  Y0 + (2 + 0.3 * np.linspace(0, 9, 4000)) * np.sin(np.linspace(0, 9, 4000))]), 0.4,
         [{"kind": "tip"}, {"kind": "tip"}]),
    ]
    tracks = []
    for name, ax, w, ends in chains:
        r = fit.fit_track(ax, w, ends)
        all_pieces_ok(r["pieces"])
        assert max(joins(r["pieces"]), default=0) <= 0.1
        tracks.append({"id": name, "width_mm": w, "pieces": r["pieces"]})
    work = SYNTH / "work" / "test-arcs"
    work.mkdir(parents=True, exist_ok=True)
    items = fit.kicad_roundtrip(tracks, work / "g1.kicad_pcb", work / "g1-readback.json")
    by = {}
    for it in items["items"]:
        by.setdefault(it["id"].rsplit(".", 1)[0], []).append(it)
    assert not items["missing"]
    n_arcs = 0
    for t in tracks:
        its = by[t["id"]]
        assert len(its) == len(t["pieces"])
        for a, b in zip(its[:-1], its[1:]):
            assert a["end"] == b["start"]                                   # same integer nm on the join
            assert deg(nm_tangent(a, "end"), nm_tangent(b, "start")) <= 0.1
        n_arcs += sum(it["type"] == "arc" for it in its)
    assert n_arcs > 10                                                     # the curves really are arcs in KiCad


# ------------------------------------------------------------------ curvature limit, R >= 1.5 w
def test_curvature_limited_before_arcs():
    ax = corner()
    w = 1.0
    lc = fit.limit_curvature(ax, 1 / (1.5 * w))
    assert lc["ok"]
    assert np.max(np.abs(lc["kappa"])) <= 1 / (1.5 * w) + 1e-6
    # a straight part far from the corner is not moved
    far = lc["Q"][:20]
    assert np.max(np.abs(far[:, 1] - Y0)) < 0.01


@pytest.mark.parametrize("w", [0.4, 1.0, 2.0])
def test_no_arc_below_1p5_w(w):
    for ax in (corner(), wavy(amp=1.5, per=6.0, noise=0.003)):
        r = fit.fit_track(ax, w, [{"kind": "tip"}, {"kind": "tip"}])
        all_pieces_ok(r["pieces"])
        rad = [p["r"] for p in r["pieces"] if p["type"] == "arc"]
        assert rad and min(rad) >= 1.5 * w - 1e-6
        assert max(joins(r["pieces"]), default=0) <= 0.1


def test_corner_deviation_is_only_the_rounding():
    """The curve may leave the axis only where the radius limit forces it (a 90 deg corner, R >= 1.5 w)."""
    w = 1.0
    ax = corner()
    r = fit.fit_track(ax, w, [{"kind": "tip"}, {"kind": "tip"}])
    got = dense(r["pieces"])
    d = fit._poly_dist(ax, got)
    far = np.hypot(ax[:, 0] - (X0 + 8.0), ax[:, 1] - Y0) > 4.0          # outside the corner zone
    assert d[far].max() <= 0.08
    assert d.max() <= 1.5 * w * (math.sqrt(2) - 1) + 0.3                 # a rounded corner, not a detour


# ------------------------------------------------------------------ biarcs 0.08 mm, flat -> segment
def test_biarc_tolerance_on_noisy_sinusoid():
    ax = wavy(noise=0.004)
    r = fit.fit_track(ax, 0.6, [{"kind": "tip"}, {"kind": "tip"}])
    all_pieces_ok(r["pieces"])
    got = dense(r["pieces"])
    xt = np.linspace(0, 30, 6001)
    true = np.c_[X0 + xt, Y0 + 1.2 * np.sin(2 * np.pi * xt / 12.0)]
    d1 = max(np.min(np.hypot(*(true - q).T)) for q in got[::3])
    d2 = max(np.min(np.hypot(*(got - q).T)) for q in true[::10])
    assert max(d1, d2) <= 0.08 + 0.02, (d1, d2)
    assert max(joins(r["pieces"]), default=0) <= 0.1


def test_straight_axis_gives_segments():
    x = np.arange(0, 20.0 + 1e-9, STEP)
    ax = np.c_[X0 + x, Y0 + 0.0005 * np.sin(x * 3)]
    r = fit.fit_track(ax, 0.5, [{"kind": "tip"}, {"kind": "tip"}])
    assert all(p["type"] == "seg" for p in r["pieces"])
    assert max(joins(r["pieces"]), default=0) <= 0.1


def test_flattened_arc_keeps_g1():
    """Arcs with sagitta < 0.003 mm become segments only if the ends turn <= 0.05 deg: the joins stay G1."""
    r = fit.fit_track(wavy(amp=0.05, per=40.0), 0.5, [{"kind": "tip"}, {"kind": "tip"}])
    pcs = r["pieces"]
    assert max(joins(pcs), default=0) <= 0.1
    for p in pcs:
        if p["type"] == "arc":
            a, m, b = (np.array(p[k]) for k in ("start", "mid", "end"))
            u, v = b - a, m - a
            sag = abs(u[0] * v[1] - u[1] * v[0]) / np.hypot(*u)
            half = math.degrees(math.asin(min(1.0, np.hypot(*(b - a)) / (2 * p["r"]))))
            assert sag >= fit.ARC_PARAMS["arc_flat_mm"] or half > fit.ARC_PARAMS["arc_flat_deg"]


# ------------------------------------------------------------------ ends at pads
def test_end_at_pad_centre_ahead_and_no_turn_back():
    # a straight track along +x whose axis overshoots the pad centre and wobbles off to the side
    x = np.arange(0.0, 5.2, STEP)
    ax = np.c_[X0 + x, Y0 + 0.05 * np.sin(x)]
    pad = {"kind": "pad", "xy": (X0 + 4.55, Y0 + 0.30), "r": 0.8}
    r = fit.fit_track(ax, 0.5, [{"kind": "tip"}, pad])
    pcs = r["pieces"]
    all_pieces_ok(pcs)
    e = r["ends"][1]
    assert e["connector"] in ("arc", "straight", "none")
    assert e["cut_deg"] <= 40.0 + 1e-6                                   # centre ahead of the cut point
    assert np.hypot(*(np.array(pcs[-1]["end"]) - pad["xy"])) <= 0.6 * pad["r"] + 1e-9
    assert max(joins(pcs), default=0) <= 0.1                             # G1 through the connector
    for p in pcs:                                                        # never turns back
        assert deg(fit.piece_tangent(p, "start"), (1.0, 0.0)) < 90.0
        assert deg(fit.piece_tangent(p, "end"), (1.0, 0.0)) < 90.0
    rad = [p["r"] for p in pcs if p["type"] == "arc"]
    assert not rad or min(rad) >= 1.5 * 0.5 - 1e-6


def test_end_at_pad_behind_the_axis_end():
    x = np.arange(0.0, 6.0, STEP)
    ax = np.c_[X0 + x, np.full_like(x, Y0)]
    pad = {"kind": "pad", "xy": (X0 + 5.3, Y0 - 0.2), "r": 0.8}
    r = fit.fit_track(ax, 0.5, [{"kind": "tip"}, pad])
    pcs = r["pieces"]
    assert r["ends"][1]["cut_deg"] <= 40.0 + 1e-6
    assert max(joins(pcs), default=0) <= 0.1
    for p in pcs:
        assert deg(fit.piece_tangent(p, "end"), (1.0, 0.0)) < 90.0
    assert np.hypot(*(np.array(pcs[-1]["end"]) - pad["xy"])) <= 0.6 * pad["r"] + 1e-9


def test_tangent_arc_connector_into_pad():
    # the axis ends beside the pad and the centre is 25 deg off the tangent: one tangent arc, R >= 1.5 w
    x = np.arange(0.0, 6.0, STEP)
    ax = np.c_[X0 + x, np.full_like(x, Y0)]
    pad = {"kind": "pad", "xy": (X0 + 6.0 + 4.0 * math.cos(math.radians(25)), Y0 + 4.0 * math.sin(math.radians(25))),
           "r": 0.3}
    r = fit.fit_track(ax, 0.4, [{"kind": "tip"}, pad])
    pcs = r["pieces"]
    assert r["ends"][1]["connector"] == "arc"
    assert pcs[-1]["type"] == "arc" and pcs[-1]["r"] >= 0.6 - 1e-9
    assert np.hypot(*(np.array(pcs[-1]["end"]) - pad["xy"])) < 1e-6
    assert max(joins(pcs), default=0) <= 0.1


def test_branch_at_pad_keeps_connectivity():
    """A short branch from a junction to a pad and a short pad-to-pad link: both ends stay on their copper."""
    pa = {"kind": "pad", "xy": (X0, Y0), "r": 0.75}
    pb = {"kind": "pad", "xy": (X0 + 2.54, Y0 + 0.05), "r": 0.75}
    ax = resample(np.c_[np.linspace(X0, X0 + 2.54, 50), np.linspace(Y0, Y0 + 0.05, 50)])
    r = fit.fit_track(ax, 0.6, [pa, pb])
    pcs = r["pieces"]
    assert pcs
    assert np.hypot(*(np.array(pcs[0]["start"]) - pa["xy"])) <= 0.6 * pa["r"] + 1e-9
    assert np.hypot(*(np.array(pcs[-1]["end"]) - pb["xy"])) <= 0.6 * pb["r"] + 1e-9
    # a branch leaving a through track at a junction and ending in a pad 3 mm away at an angle
    jn = {"kind": "junction", "xy": (X0, Y0 + 5.0), "r": 0.4}
    pd = {"kind": "pad", "xy": (X0 + 2.0, Y0 + 7.4), "r": 0.8}
    t = np.linspace(0, 1, 80)
    ax2 = resample(np.c_[X0 + 2.0 * t, Y0 + 5.0 + 2.4 * t ** 1.3])
    r2 = fit.fit_track(ax2, 0.5, [jn, pd])
    p2 = r2["pieces"]
    assert np.hypot(*(np.array(p2[0]["start"]) - jn["xy"])) <= 0.6 * jn["r"] + 1e-9
    assert np.hypot(*(np.array(p2[-1]["end"]) - pd["xy"])) <= 0.6 * pd["r"] + 1e-9
    assert max(joins(p2), default=0) <= 0.1 or any(e["connector"] == "kink" for e in r2["ends"])


def test_pour_end_runs_straight_into_the_pour():
    ax = wavy(n_mm=10.0, amp=0.5, per=20.0)
    r = fit.fit_track(ax, 0.5, [{"kind": "tip"}, {"kind": "pour"}])
    last = r["pieces"][-1]
    assert last["type"] == "seg" and last["role"] == "pour_ext"
    assert np.hypot(*(np.array(last["end"]) - last["start"])) == pytest.approx(fit.ARC_PARAMS["arc_pour_ext_mm"])
    assert max(joins(r["pieces"]), default=0) <= 0.1


# ------------------------------------------------------------------ widths, steps
def test_width_step_one_taper_same_chain():
    x = np.arange(0, 12.0 + 1e-9, STEP)
    ax = np.c_[X0 + x, Y0 + 0.4 * np.sin(x / 3)]
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(ax, axis=0).T))]
    width = {"s": s, "segments": [{"s0": 0.0, "s1": 6.0, "width_mm": 1.0}, {"s0": 6.0, "s1": s[-1], "width_mm": 0.5}],
             "steps": [{"s": 6.0, "from_mm": 1.0, "to_mm": 0.5, "taper_mm": 1.5}]}
    r = fit.fit_track(ax, width, [{"kind": "tip"}, {"kind": "tip"}])
    pcs = r["pieces"]
    ws = [p["width_mm"] for p in pcs]
    assert set(ws) == {1.0, 0.5}
    k = ws.index(0.5)
    assert all(v == 1.0 for v in ws[:k]) and all(v == 0.5 for v in ws[k:])   # one change, at a piece end
    j = np.array(pcs[k]["start"])
    along = np.r_[0, np.cumsum(np.hypot(*np.diff(ax, axis=0).T))]
    i = int(np.argmin(np.hypot(*(ax - j).T)))
    assert abs(along[i] - 6.0) <= 0.1
    assert max(joins(pcs), default=0) <= 0.1
    assert len(r["tapers"]) == 1
    tp = r["tapers"][0]
    assert tp["from_mm"] == 1.0 and tp["to_mm"] == 0.5 and 1.0 <= tp["taper_mm"] <= 2.0
    assert len(tp["outline"]) >= 4
    for p in pcs:
        if p["type"] == "arc":
            assert p["r"] >= 1.5 * p["width_mm"] - 1e-6


def test_widths_only_from_the_set():
    r = fit.fit_track(wavy(), 0.73, [{"kind": "tip"}, {"kind": "tip"}])
    assert {p["width_mm"] for p in r["pieces"]} <= set(fit.WIDTH_SET_MM)


# ------------------------------------------------------------------ buses: one fit, parallel offsets
def test_bus_members_are_offsets_of_one_fit():
    base = wavy(n_mm=30.0, amp=2.0, per=25.0)
    T = np.gradient(base, axis=0)
    T /= np.hypot(*T.T)[:, None]
    N = np.c_[-T[:, 1], T[:, 0]]
    chains, offs = [], [0.0, 1.5, -1.5]
    for k, o in enumerate(offs):
        ax = resample(base + o * N)
        chains.append({"id": k, "axis": ax, "width": 0.6, "ends": [{"kind": "tip"}, {"kind": "tip"}]})
    buses = [{"id": 0, "ref": 0, "members": [0, 1, 2], "offsets_mm": offs}]
    res = fit.fit_tracks(chains, buses)
    by = {t["chain"]: t for t in res["tracks"]}
    for k in range(3):
        pcs = by[k]["pieces"]
        all_pieces_ok(pcs)
        assert max(joins(pcs), default=0) <= 0.1
        assert by[k]["bus"] == 0
        for p in pcs:
            if p["type"] == "arc":
                assert p["r"] >= 1.5 * 0.6 - 1e-6
    # inside the core, the arcs of a member are concentric with the reference arcs (radius +- offset)
    ref_c = [(fit._circle(p), p["r"]) for p in by[0]["pieces"] if p["type"] == "arc" and p.get("role") == "body"]
    n_conc = 0
    for k in (1, 2):
        for p in by[k]["pieces"]:
            if p["type"] != "arc" or p.get("role") != "bus":
                continue
            c = fit._circle(p)
            best = min(ref_c, key=lambda q: np.hypot(*(q[0] - c)))
            assert np.hypot(*(best[0] - c)) < 1e-6
            assert abs(abs(best[1] - p["r"]) - 1.5) < 1e-6
            n_conc += 1
    assert n_conc >= 4


# ------------------------------------------------------------------ smoothness measures
def test_curvature_jumps_and_parasitic_arcs():
    def arc_piece(c, R, a0, a1):
        f = lambda a: [c[0] + R * math.cos(a), c[1] + R * math.sin(a)]          # noqa: E731
        return {"type": "arc", "start": f(a0), "mid": f((a0 + a1) / 2), "end": f(a1), "r": R, "frame": "roland_mm"}
    c = (X0, Y0)
    p1 = arc_piece(c, 5.0, 0.0, 0.6)
    # a short arc of another radius, tangent to p1 at its end
    a = 0.6
    P = np.array(p1["end"])
    u = np.array([math.cos(a), math.sin(a)])                     # radial direction at the join
    c2 = P - 4.0 * u
    p2 = arc_piece(c2, 4.0, a, a + 0.02)
    P2 = np.array(p2["end"])
    u2 = np.array([math.cos(a + 0.02), math.sin(a + 0.02)])
    c3 = P2 - 5.0 * u2
    p3 = arc_piece(c3, 5.0, a + 0.02, a + 0.6)
    pcs = [p1, p2, p3]
    assert max(joins(pcs)) < 1e-6
    dk = fit.curvature_jumps(pcs)
    assert np.allclose(dk, [abs(1 / 5 - 1 / 4), abs(1 / 4 - 1 / 5)], atol=1e-6)
    assert fit.parasitic_arcs(pcs, len_mm=0.2, turn_deg=2.0, ratio=2.0) == [1]
    assert fit.parasitic_arcs(pcs, len_mm=0.05, turn_deg=2.0, ratio=2.0) == []


def test_params_json_mirrors_arc_params():
    P = json.loads((SYNTH / "data" / "params.json").read_text())
    for k, v in fit.ARC_PARAMS.items():
        assert k in P, k
        assert P[k] == (list(v) if isinstance(v, tuple) else v), k


def test_ids_are_stable():
    chains = [{"id": 7, "axis": wavy(n_mm=10.0), "width": 0.5, "ends": [{"kind": "tip"}, {"kind": "tip"}]}]
    a = fit.fit_tracks(chains)["tracks"][0]["pieces"]
    b = fit.fit_tracks(chains)["tracks"][0]["pieces"]
    assert [p["id"] for p in a] == [p["id"] for p in b]
    assert len({p["id"] for p in a}) == len(a)
    assert all(p["id"].startswith("t0007.") for p in a)
