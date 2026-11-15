"""Task C-0: the control board (Roland 052H398-1) on page 8 and its position against the synth board.

Page 8 draws the control board twice: on top "View from foil side" (mirrored), below it a direct copy standing on the
synth board, the two joined by the cable rectangles of the six ribbon groups.  This module

  copies     finds the holes of both copies (sc.holes, region parameter) and fits the top copy onto the bottom one
             (similarity with or without a mirror) -- how the two drawings are related;
  geometry   classifies every hole candidate of the chosen copy, rows / DIPs, scale on rows and the ribbon strips,
             copper envelope and estimated edge, mounting rings (as Task 3a for the synth board);
  ribbon     measures the six cable groups on both boards: cable lines, ticks, the drill dots of the control strip
             pads (and of the synth pads where one is visible), numbers by order;
  warp       checks Task 4's Warp (similarity) on the control area: row pitches and angles, long bases;
  pair       control against synth per group: dx, dy, pitch (2.50 vs 2.54), base 1 -> 92, in roland_mm;
  ref1       links mechanical/routing/kicad_pcb-reference-1.png (the old control pipeline's drawing, rc.geom frame)
             to page 8: similarity / affine on matched holes, the same-raster test, matches with holes-curated.json,
             and the map board mm (sh101-control, work/registration.json) -> roland_mm for Task C-2.

Frames: scan_px (page 8 px), ref1_px (kicad_pcb-reference-1.png px), rc_mm (rc.geom.px_to_mm of ref1 px),
board_mm (sh101-control KiCad mm, via work/registration.json), roland_mm (Task 4 Warp of scan px).
`python -m sc.control` writes data/control/*.json and work/control-*.png.
"""
import collections
import hashlib
import json
import math
import pathlib

import cv2
import numpy as np
from scipy.spatial import cKDTree

from . import geom, holes, register

SYNTH = pathlib.Path(__file__).resolve().parents[1]
RC_ROOT = SYNTH.parent
REPO = geom.REPO

REGIONS = {"bottom": (430, 1520, 4560, 2450),     # direct copy standing on the synth board, with its S1 / D37 tab
                                                  # down the synth board's top-left notch (read box, scan px; the
                                                  # synth board's copper is painted out first)
           "top": (430, 500, 4560, 1150)}         # "View from foil side"
OUTLINE_BOX = (380, 1490, 4600, 2460)             # control copper envelope read box (synth copper painted out)
SYNTH_MASK_GROW_PX = 3                            # synth copper envelope (Task 3a) grown by this before painting it out
RIBBON = ((1, 12), (42, 48), (57, 61), (62, 69), (74, 82), (83, 92))
CTRL_LINE_WIN = (2070, 2100)                      # y window of the control-side cable line (scan px)
SYNTH_LINE_WIN = (2160, 2195)
INK_T = 120                                       # ink: median-3 grey below this
BAND = (3, 11)                                    # tick band: rows this far from the cable line
TICK_FILL = 0.6
TICK_NEAR_PX = 5.0
FRAME_FILL = 0.8
DOT_MIN = 200                                     # drill dot peak grey
DOT_RING_MAX = 215                                # a dot is ringed by copper / ink, not paper
SYNTH_DOT_OFF_PX = (-3.6, -6.9)                   # Task 4: synth drill dot against the tick end (6 seen), px
SYNTH_DOT_MIN = 235                               # synth pads: a faint light grain of the print reaches 200-230
CTRL_DOT_WIN_PX = (-3.0, -7.0)                    # control drill dot search centre against the tick top, px
MATCH_MM = 0.25                                   # ref1 link / curated table: same hole within this (mm)
MOUNT_D_MM = 3.2


def _sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def _rel(p):
    return str(pathlib.Path(p).resolve().relative_to(REPO))


def _summ(e):
    e = np.asarray(e, float)
    e = e[np.isfinite(e)]
    if not len(e):
        return {"n": 0}
    return {"n": int(len(e)), "median": float(np.median(e)), "p95": float(np.percentile(e, 95)),
            "max": float(e.max()), "mean": float(e.mean())}


# ---------------------------------------------------------------- similarity (with an optional mirror)

class Sim:
    """dst = m * z(src) + t in complex numbers, z(p) = x + i y (or x - i y with mirror_y: the y axis flipped)."""

    def __init__(self, m, t, mirror_y=False):
        self.m, self.t, self.mirror_y = complex(m), complex(t), bool(mirror_y)

    @staticmethod
    def _z(p, mirror_y):
        p = np.atleast_2d(np.asarray(p, float))
        return p[:, 0] + (-1j if mirror_y else 1j) * p[:, 1]

    @classmethod
    def fit(cls, src, dst, mirror_y=False, w=None):
        za, zb = cls._z(src, mirror_y), cls._z(dst, False)
        A = np.c_[za, np.ones_like(za)]
        if w is not None:
            sw = np.sqrt(np.asarray(w, float))
            (m, t), *_ = np.linalg.lstsq(A * sw[:, None], zb * sw, rcond=None)
        else:
            (m, t), *_ = np.linalg.lstsq(A, zb, rcond=None)
        return cls(m, t, mirror_y)

    def apply(self, p):
        z = self.m * self._z(p, self.mirror_y) + self.t
        out = np.c_[z.real, z.imag]
        return out[0] if np.ndim(p) == 1 else out

    def inverse(self):
        # src = (dst - t) / m, then un-mirror: z_src = conj(.) when mirrored
        mi, ti = 1 / self.m, -self.t / self.m
        if self.mirror_y:
            return Sim(np.conj(mi), np.conj(ti), True)
        return Sim(mi, ti, False)

    def matrix(self):
        """2 x 3 affine of apply()."""
        a, b = self.m.real, self.m.imag
        s = -1.0 if self.mirror_y else 1.0
        return np.array([[a, -b * s, self.t.real], [b, a * s, self.t.imag]])

    @property
    def scale(self):
        return abs(self.m)

    @property
    def rot_deg(self):
        return math.degrees(math.atan2(self.m.imag, self.m.real))

    def to_dict(self):
        return {"model": "similarity" + (" + mirror y" if self.mirror_y else ""), "scale": self.scale,
                "rot_deg": self.rot_deg, "t": [self.t.real, self.t.imag], "mirror_y": self.mirror_y,
                "matrix_2x3": self.matrix().tolist()}


def affine_fit(src, dst):
    A = np.c_[np.asarray(src, float), np.ones(len(src))]
    M, *_ = np.linalg.lstsq(A, np.asarray(dst, float), rcond=None)
    return M.T                                                   # 2 x 3


def affine_apply(M, p):
    p = np.atleast_2d(np.asarray(p, float))
    return p @ M[:, :2].T + M[:, 2]


def affine_inv(M):
    A = np.r_[M, [[0, 0, 1]]]
    return np.linalg.inv(A)[:2]


def affine_compose(M2, M1):
    """p -> M2(M1(p))."""
    return (np.r_[M2, [[0, 0, 1]]] @ np.r_[M1, [[0, 0, 1]]])[:2]


def match(src, dst, init, tols=(6.0, 3.0, 2.0), iters=4):
    """Nearest-neighbour matching of src onto dst starting from init (Sim), refitting the similarity with each
    tolerance (dst units) in turn; one-to-one (each dst point keeps its nearest src).  Returns (Sim, i_src, i_dst, d)."""
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    tree = cKDTree(dst)
    f = init
    for tol in tols:
        for _ in range(iters):
            d, j = tree.query(f.apply(src))
            k = np.nonzero(d < tol)[0]
            best = {}
            for i in k:
                if j[i] not in best or d[i] < d[best[j[i]]]:
                    best[j[i]] = i
            i_src = np.array(sorted(best.values()), int)
            if len(i_src) < 3:
                raise ValueError("match: fewer than 3 pairs")
            f = Sim.fit(src[i_src], dst[j[i_src]], mirror_y=f.mirror_y)
    d, j = tree.query(f.apply(src))
    best = {}
    for i in np.nonzero(d < tols[-1])[0]:
        if j[i] not in best or d[i] < d[best[j[i]]]:
            best[j[i]] = i
    i_src = np.array(sorted(best.values()), int)
    return f, i_src, j[i_src], d[i_src]


# ---------------------------------------------------------------- ribbon groups

def _ink(gray):
    return cv2.medianBlur(gray, geom.MEDIAN) < INK_T


def _line_y(ink, x0, x1, y0, y1):
    """y of the horizontal cable line: centroid of the rows near the fullest row that are at least half as full
    (the ticks fill only a few columns and stay out)."""
    prof = ink[y0:y1, x0:x1].sum(1).astype(float)
    i = int(prof.argmax())
    lo, hi = max(i - 2, 0), min(i + 3, len(prof))
    w = prof[lo:hi] * (prof[lo:hi] >= 0.5 * prof[i])
    return y0 + float((np.arange(lo, hi) * w).sum() / w.sum())


def _runs(on, w):
    out, i = [], 0
    while i < len(on):
        if on[i]:
            j = i
            while j < len(on) and on[j]:
                j += 1
            ww = w[i:j].astype(float)
            out.append(((np.arange(i, j) * ww).sum() / ww.sum(), j - i))
            i = j
        else:
            i += 1
    return out


def _tick_end(ink, x, y_line, direction, max_len=30):
    xi = int(round(x))
    y = int(round(y_line)) + direction * 2
    last = y
    for s in range(max_len):
        yy = y + direction * s
        if not ink[yy, xi - 1:xi + 2].any():
            break
        last = yy
    return float(last)


def find_dot(gray, x, y0, y1, dx=5, peak_min=DOT_MIN, grow=8, area_max=30, ring_max=DOT_RING_MAX, contrast_min=0):
    """Bright drill dot in the search window x +- dx, y0..y1.  Every bright spot (blurred grey >= peak_min) whose
    peak lies in the window is grown (+-grow px round its peak) to the half level between the peak and the local
    median; it is a dot if small (<= area_max px), closed (not touching the grown window's border) and ringed by
    copper or ink (median grey of a 2 px ring round it below ring_max) -- paper between pads is not a dot.  The
    accepted spot nearest the window centre wins; grey-weighted centroid.  None if there is none."""
    H, W = gray.shape
    blur = cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 0.6)
    xa, xb = max(int(round(x)) - dx, 0), min(int(round(x)) + dx + 1, W)
    ya, yb = max(int(math.floor(y0)), 0), min(int(math.ceil(y1)) + 1, H)
    sw = blur[ya:yb, xa:xb]
    if sw.size == 0 or float(sw.max()) < peak_min:
        return None
    n, lab = cv2.connectedComponents((sw >= peak_min).astype(np.uint8), connectivity=8)
    cx, cy = (xa + xb - 1) / 2, (ya + yb - 1) / 2
    best = None
    for k in range(1, n):
        mk = lab == k
        iy, ix = np.unravel_index(int(np.where(mk, sw, -1).argmax()), sw.shape)
        py, px = ya + iy, xa + ix
        Xa, Xb, Ya, Yb = max(px - grow, 0), min(px + grow + 1, W), max(py - grow, 0), min(py + grow + 1, H)
        win = blur[Ya:Yb, Xa:Xb]
        pk = float(win[py - Ya, px - Xa])
        thr = (pk + float(np.median(win))) / 2
        _, lb = cv2.connectedComponents((win >= thr).astype(np.uint8), connectivity=8)
        m = lb == lb[py - Ya, px - Xa]
        if m.sum() > area_max or m[0].any() or m[-1].any() or m[:, 0].any() or m[:, -1].any():
            continue
        ring = cv2.dilate(m.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) & ~m
        ring_med = float(np.median(gray[Ya:Yb, Xa:Xb][ring]))
        if ring_med >= ring_max or pk - ring_med < contrast_min:
            continue
        wgt = (win - thr) * m
        ys, xs = np.mgrid[Ya:Yb, Xa:Xb]
        d = {"x": float((xs * wgt).sum() / wgt.sum()), "y": float((ys * wgt).sum() / wgt.sum()),
             "peak": pk, "area_px": int(m.sum()), "contrast": pk - ring_med}
        r = math.hypot(d["x"] - cx, d["y"] - cy)
        if best is None or r < best[0]:
            best = (r, d)
    return best[1] if best else None


def measure_group(gray, xspan, ctrl_win, synth_win, n):
    """One cable group: control line y (ctrl_win), synth line y (synth_win), the frame verticals (first and last
    tick, they run from board to board), n ticks on each side placed by the frame (nearest run of ink columns in
    the band within TICK_NEAR_PX of the even split), tick ends, the drill dot above each control tick and the dot
    (if any) at Task 4's offset from each synth tick end.  All scan px."""
    ink = _ink(gray)
    x0, x1 = xspan
    yc = _line_y(ink, x0, x1, *ctrl_win)
    ys = _line_y(ink, x0, x1, *synth_win)
    mid = ink[int(round(yc)) + 3:int(round(ys)) - 2, x0:x1]
    frame = [r for r in _runs(mid.mean(0) >= FRAME_FILL, mid.sum(0)) if r[1] <= 6]
    if len(frame) < 2:
        raise ValueError(f"group at x {xspan}: frame verticals not found")
    xl, xr = x0 + frame[0][0], x0 + frame[-1][0]
    out = {"ctrl_line_y": yc, "synth_line_y": ys, "frame_x": [xl, xr], "extra_runs": 0}
    want = [xl + k * (xr - xl) / (n - 1) for k in range(n)]
    for side, y_line, sgn in (("ctrl", yc, -1), ("synth", ys, +1)):
        a, b = BAND
        r0, r1 = (int(round(y_line)) - b, int(round(y_line)) - a) if sgn < 0 else \
                 (int(round(y_line)) + a + 1, int(round(y_line)) + b + 1)
        band = ink[r0:r1, x0:x1]
        runs = [(x0 + c, w) for c, w in _runs(band.sum(0) >= TICK_FILL * band.shape[0], band.sum(0))]
        used, ticks = set(), []
        for x in want:
            k = min(range(len(runs)), key=lambda q: abs(runs[q][0] - x)) if runs else None
            if k is None or abs(runs[k][0] - x) > TICK_NEAR_PX or k in used:
                ticks.append(None)
                continue
            used.add(k)
            tx = float(runs[k][0])
            ticks.append({"x": tx, "width_px": int(runs[k][1]), "end_y": _tick_end(ink, tx, y_line, sgn)})
        out["extra_runs"] += sum(1 for k, r in enumerate(runs) if k not in used and xl - 3 <= r[0] <= xr + 3)
        out[f"{side}_ticks"] = ticks
    dots_c, dots_s = [], []
    for tc, ts in zip(out["ctrl_ticks"], out["synth_ticks"]):
        if tc:
            ox, oy = CTRL_DOT_WIN_PX
            dots_c.append(find_dot(gray, tc["x"] + ox, tc["end_y"] + oy - 5, tc["end_y"] + oy + 5, dx=5))
        else:
            dots_c.append(None)
        if ts:
            ox, oy = SYNTH_DOT_OFF_PX
            d = find_dot(gray, ts["x"] + ox, ts["end_y"] + oy - 3, ts["end_y"] + oy + 3, dx=3,
                         peak_min=SYNTH_DOT_MIN)
            dots_s.append(d)
        else:
            dots_s.append(None)
    out["ctrl_dots"], out["synth_dots"] = dots_c, dots_s
    return out


def pair_stats(ctrl, synth, groups, to_mm):
    """ctrl / synth: {roland_no: (x, y) px}; to_mm maps px -> mm.  Per group: dx = control - synth (mm, along the
    board), dy = synth - control, least-squares pitch per number on each board; base first -> last number."""
    out = []
    for a, b in groups:
        nos = [k for k in range(a, b + 1) if k in ctrl and k in synth]
        if not nos:
            out.append({"first": a, "last": b, "n": 0, "numbers": []})
            continue
        C = to_mm(np.array([ctrl[k] for k in nos], float))
        S = to_mm(np.array([synth[k] for k in nos], float))
        D = C - S
        g = {"first": a, "last": b, "n": len(nos), "numbers": nos,
             "dx_mm": {"mean": float(D[:, 0].mean()), "sd": float(D[:, 0].std()), "min": float(D[:, 0].min()),
                       "max": float(D[:, 0].max())},
             "dy_mm": {"mean": float(-D[:, 1].mean()), "sd": float(D[:, 1].std()), "min": float(-D[:, 1].max()),
                       "max": float(-D[:, 1].min())},
             "pitch_mm": {}}
        kk = np.array(nos, float)
        for side, P in (("ctrl", C), ("synth", S)):
            if len(nos) >= 2:
                slope, icpt = np.polyfit(kk, P[:, 0], 1)
                res = P[:, 0] - (slope * kk + icpt)
                g["pitch_mm"][side] = float(slope)
                g["pitch_mm"][side + "_rms"] = float(np.sqrt((res ** 2).mean()))
        out.append(g)
    first, last = groups[0][0], groups[-1][1]
    base = {}
    for side, d in (("ctrl", ctrl), ("synth", synth)):
        if first in d and last in d:
            P = to_mm(np.array([d[first], d[last]], float))
            base[side] = float(np.hypot(*(P[1] - P[0])))
    return {"groups": out, "base_1_last_mm": base}


# ---------------------------------------------------------------- the run

def _hole_pts(res):
    return np.array([[c["x"], c["y"]] for c in res["candidates"] if c["class"] == "hole"], float)


def without_synth(gray, synth_outline=SYNTH / "data" / "outline.json", grow=SYNTH_MASK_GROW_PX):
    """Copy of the scan with the synth board's copper envelope (Task 3a, scan px) grown by `grow` px painted paper:
    the control board's S1 / D37 tab reaches down into the synth board's top-left notch, so a read box cannot
    separate the two boards."""
    poly = np.asarray(json.loads(pathlib.Path(synth_outline).read_text())["copper_hull"]["polygon"], np.float32)
    m = np.zeros(gray.shape, np.uint8)
    cv2.fillPoly(m, [np.round(poly).astype(np.int32)], 1)
    m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1)))
    out = gray.copy()
    out[m > 0] = 255
    return out


def _copies(gray, log, mm):
    """Holes of both copies (gray: synth painted out); the top copy fitted onto the bottom one.  Start: the longest
    row of each copy (the 1-12 ribbon strip) end to end, both directions, with and without the mirror; the start
    matching most holes wins."""
    res = {k: holes.analyse_board(gray, box) for k, box in REGIONS.items()}
    B, T = _hole_pts(res["bottom"]), _hole_pts(res["top"])
    cand = []
    for mirror in (False, True):
        rt = max(res["top"]["rows"], key=lambda r: r["n"])
        rb = max(res["bottom"]["rows"], key=lambda r: r["n"])
        a = np.array([holes.row_point(rt, 0), holes.row_point(rt, rt["kmax"])])
        b = np.array([holes.row_point(rb, 0), holes.row_point(rb, rb["kmax"])])
        for bb in (b, b[::-1]):
            try:
                f0 = Sim.fit(a, bb, mirror_y=mirror)
                f, i_s, i_d, d = match(T, B, f0, tols=(8.0, 4.0, 3.0))
            except ValueError:
                continue
            cand.append((len(i_s), f, i_s, i_d, d))
    n, f, i_s, i_d, d = max(cand, key=lambda c: c[0])
    M = affine_fit(T[i_s], B[i_d])
    da = np.hypot(*(affine_apply(M, T[i_s]) - B[i_d]).T)
    sv = np.linalg.svd(M[:, :2], compute_uv=False)
    rel = {"what": "верхняя копия (вид со стороны фольги) -> нижняя прямая копия, по совпавшим отверстиям",
           "n_top_holes": int(len(T)), "n_bottom_holes": int(len(B)), "n_pairs": int(n),
           "similarity": {**f.to_dict(), "residual_mm": _summ(d * mm)},
           "affine": {"matrix_2x3": M.tolist(), "singular_values": sv.tolist(), "residual_mm": _summ(da * mm)},
           "candidates_tried": [{"n": c[0], "mirror_y": c[1].mirror_y, "scale": c[1].scale, "rot_deg": c[1].rot_deg}
                                for c in cand]}
    log(f"copies: top {len(T)} holes, bottom {len(B)}; top->bottom {f.to_dict()['model']} n {n} "
        f"scale {f.scale:.5f} rot {f.rot_deg:.3f} deg, median {np.median(d) * mm:.3f} mm")
    return res, rel


def _ribbon(gray, wire_pads):
    by_no = {p["roland_no"]: p for p in wire_pads["pads"]}
    groups = []
    for a, b in RIBBON:
        xs = [by_no[k]["src_xy"][0] for k in range(a, b + 1)]
        g = measure_group(gray, (int(min(xs)) - 30, int(max(xs)) + 30), CTRL_LINE_WIN, SYNTH_LINE_WIN, b - a + 1)
        g.update(first=a, last=b)
        groups.append(g)
    return groups


def _contacts(groups, wire_pads):
    """One row per ribbon number.  Synth pads without a visible drill dot: tick end + the mean dot offset measured
    on the synth dots that are visible (Task 4's offset if fewer than 5 are seen)."""
    by_no = {p["roland_no"]: p for p in wire_pads["pads"]}
    off = [(d["x"] - t["x"], d["y"] - t["end_y"]) for g in groups for t, d in zip(g["synth_ticks"], g["synth_dots"])
           if t and d]
    s_off = tuple(np.mean(off, 0).tolist()) if len(off) >= 5 else SYNTH_DOT_OFF_PX
    rows = []
    for g in groups:
        for k, no in enumerate(range(g["first"], g["last"] + 1)):
            tc, ts, dc, ds = g["ctrl_ticks"][k], g["synth_ticks"][k], g["ctrl_dots"][k], g["synth_dots"][k]
            p3b = by_no[no]["src_xy"]
            row = {"roland_no": no, "id": f"cP{no}", "group": f"control_{g['first']}_{g['last']}",
                   "ctrl_tick": [tc["x"], tc["end_y"]] if tc else None,
                   "ctrl_dot": [dc["x"], dc["y"]] if dc else None,
                   "ctrl_pad_px": [dc["x"], dc["y"]] if dc else ([tc["x"], tc["end_y"] - 4] if tc else None),
                   "ctrl_pad_status": "scan (drill dot)" if dc else "estimate (tick top)",
                   "synth_tick": [ts["x"], ts["end_y"]] if ts else None,
                   "synth_dot": [ds["x"], ds["y"]] if ds else None,
                   "synth_tick_3b": p3b,
                   "synth_tick_vs_3b_px": (float(np.hypot(ts["x"] - p3b[0], ts["end_y"] - p3b[1])) if ts else None)}
            if ds:
                row["synth_pad_px"], row["synth_pad_status"] = [ds["x"], ds["y"]], "scan (drill dot)"
            elif ts:
                row["synth_pad_px"] = [ts["x"] + s_off[0], ts["end_y"] + s_off[1]]
                row["synth_pad_status"] = "estimate (tick end + mean offset of the visible synth dots)"
                row["synth_pad_offset_px"] = list(s_off)
            else:
                row["synth_pad_px"], row["synth_pad_status"] = None, "missing"
            rows.append(row)
    return rows


def _row_table(rows, warp, dips):
    in_dip = {q: i for i, d in enumerate(dips) for q in d["rows"] if q is not None}
    out = []
    for i, r in enumerate(rows):
        p0, p1 = holes.row_point(r, 0), holes.row_point(r, r["kmax"])
        m0, m1 = warp.apply(np.array(p0)), warp.apply(np.array(p1))
        L = float(np.hypot(*(m1 - m0)))
        pitch = L / r["kmax"] if r["kmax"] else float("nan")
        ang = math.degrees(math.atan2(*(m1 - m0)[::-1])) if r["axis"] == "x" else \
            math.degrees(math.atan2(-(m1 - m0)[0], (m1 - m0)[1]))
        hyp = min((2.54, 2.50), key=lambda h: abs(pitch - h))
        out.append({"row": i, "axis": r["axis"], "n": r["n"], "positions": r["kmax"] + 1, "p_px": r["p"],
                    "rms_px": r["rms"], "first_px": r["pts"][0], "last_px": r["pts"][-1], "dip": in_dip.get(i),
                    "pitch_mm_warp": pitch, "pitch_hypothesis_mm": hyp,
                    "residual_mm_per_pitch": pitch - hyp, "residual_mm_over_row": (pitch - hyp) * r["kmax"],
                    "angle_deg_warp": ang})
    return out


def _rg():
    import sys
    if str(RC_ROOT) not in sys.path:
        sys.path.insert(0, str(RC_ROOT))
    from rc import geom as rg
    return rg


def _curated_set():
    rg = _rg()
    cur = json.loads((RC_ROOT / "holes-curated.json").read_text())
    auto = json.loads((RC_ROOT / "work" / "holes.json").read_text())
    pts, kind = [], []
    removed = [(r["x"], r["y"]) for r in cur.get("remove", [])]
    for h in auto:
        if any(math.hypot(h["x"] - x, h["y"] - y) <= 0.5 for x, y in removed):
            continue
        pts.append((h["x"], h["y"]))
        kind.append("auto")
    for a in cur.get("add", []):
        pts.append((a["x"], a["y"]))
        kind.append("add")
    for key in ("parts", "lugs"):
        for ref, ps in cur[key].items():
            for p in ps:
                pts.append(tuple(p))
                kind.append(key)
    for no, p in cur["contacts"].items():
        pts.append(tuple(p))
        kind.append("contacts")
    for j in cur.get("jumpers", []):
        for e in ("a", "b"):
            pts.append(tuple(j[e]))
            kind.append("jumpers")
    for ref, ss in cur.get("slots", {}).items():
        for s in ss:
            pts.append((s["x"], s["y"]))
            kind.append("slots")
    P = np.array(pts, float)
    # one entry per place: the curated tables repeat many automatic holes (parts / lugs / contacts)
    keep, prio = [], {"parts": 0, "lugs": 0, "contacts": 0, "jumpers": 0, "slots": 0, "add": 1, "auto": 2}
    order = sorted(range(len(P)), key=lambda i: prio[kind[i]])
    tree_pts = []
    for i in order:
        if tree_pts and np.hypot(*(np.array(tree_pts) - P[i]).T).min() < 0.3:
            continue
        tree_pts.append(P[i])
        keep.append(i)
    keep.sort()
    return P[keep], [kind[i] for i in keep], cur, rg


def _registration_affine():
    reg = json.loads((RC_ROOT / "work" / "registration.json").read_text())
    src = np.array([p["src_px"] for p in reg["pairs"]], float)
    dst = np.array([p["dst_mm"] for p in reg["pairs"]], float)
    M = affine_fit(src, dst)
    e = np.hypot(*(affine_apply(M, src) - dst).T)
    return M, reg, _summ(e)


def _same_raster(gray, ref, M_p2r, box=(1200, 1600, 2200, 2050)):
    """Is ref1 a resampled copy of page 8?  NCC of ref1 warped onto the page-8 grid, plain and high-passed, and the
    rms detail of ref1 beyond the page-8 band against a cubic up-sampling of page 8 itself."""
    x0, y0, x1, y1 = box
    sub = gray[y0:y1, x0:x1].astype(np.float32)
    A = M_p2r.copy()
    A[:, 2] = A[:, 2] + A[:, 0] * x0 + A[:, 1] * y0
    Rw = cv2.warpAffine(ref.astype(np.float32), A, (x1 - x0, y1 - y0), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_AREA)

    def ncc(a, b):
        a, b = a - a.mean(), b - b.mean()
        return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()))

    def hp(im):
        return im - cv2.GaussianBlur(im, (0, 0), 2)
    s = float(np.sqrt(abs(np.linalg.det(M_p2r[:, :2]))))
    r0 = affine_apply(M_p2r, [x0, y0])[0].astype(int)
    r1 = affine_apply(M_p2r, [x1, y1])[0].astype(int)
    Rc = ref[r0[1]:r1[1], r0[0]:r1[0]].astype(np.float32)

    def beyond(im):
        sm = cv2.resize(im, None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA)
        bk = cv2.resize(sm, (im.shape[1], im.shape[0]), interpolation=cv2.INTER_CUBIC)
        return float(np.sqrt(((im - bk) ** 2).mean()))
    up = cv2.resize(sub, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)[:Rc.shape[0], :Rc.shape[1]]
    return {"box_scan_px": list(box), "ncc": ncc(sub, Rw), "ncc_highpass_sigma2": ncc(hp(sub), hp(Rw)),
            "ncc_shift_1px": ncc(sub[:, 1:], Rw[:, :-1]), "ncc_highpass_shift_1px": ncc(hp(sub)[:, 1:], hp(Rw)[:, :-1]),
            "ref1_detail_beyond_page8_rms": beyond(Rc), "page8_cubic_upsample_detail_rms": beyond(up),
            "ref1_grey_sd": float(Rc.std()), "scale": s}


def _ref1_link(gray, Bpts, contacts, log, cands=()):
    """page-8 control holes -> ref1 px (rc.geom) by matching the old pipeline's automatic holes (work/holes.json)."""
    C, kinds, cur, rg = _curated_set()
    ref = rg.load_ref_gray()
    auto = json.loads((RC_ROOT / "work" / "holes.json").read_text())
    O = np.array([rg.mm_to_px(h["x"], h["y"]) for h in auto], float)
    # start: the ribbon contacts (page-8 control drill dots) against holes-curated contacts (rc mm -> ref1 px)
    nos = [c["roland_no"] for c in contacts if c["ctrl_dot"] and f"P{c['roland_no']}" in cur["contacts"]]
    src = np.array([next(c["ctrl_dot"] for c in contacts if c["roland_no"] == k) for k in nos])
    dst = np.array([rg.mm_to_px(*cur["contacts"][f"P{k}"]) for k in nos])
    f0 = Sim.fit(src, dst)
    tol = MATCH_MM / rg.K
    f, i_s, i_d, d = match(Bpts, O, f0, tols=(1.0 / rg.K, 0.5 / rg.K, tol))
    M = affine_fit(Bpts[i_s], O[i_d])
    da = np.hypot(*(affine_apply(M, Bpts[i_s]) - O[i_d]).T)
    sv = np.linalg.svd(M[:, :2], compute_uv=False)
    e_contacts = np.hypot(*(f.apply(src) - dst).T) * rg.K
    raster = _same_raster(gray, ref, M)
    # curated table: page-8 holes in rc mm against the curated set
    R1 = f.apply(Bpts)
    in_ref1 = (R1[:, 0] >= 0) & (R1[:, 0] < rg.IMG_W) & (R1[:, 1] >= 0) & (R1[:, 1] < rg.IMG_H)
    Q = np.array([rg.px_to_mm(*p) for p in R1])
    tree = cKDTree(C)
    dq, jq = tree.query(Q)
    hit = dq <= MATCH_MM
    cur_hit = np.zeros(len(C), bool)
    cur_hit[jq[hit]] = True
    # a curated place with no page-8 hole: what page-8 candidate (any class) lies there?
    if len(cands):
        CA = np.array([rg.px_to_mm(*p) for p in f.apply(np.array([[c["x"], c["y"]] for c in cands], float))])
        dca, jca = cKDTree(CA).query(C)
    else:
        dca = np.full(len(C), np.inf)
        jca = np.zeros(len(C), int)
    miss_cls = collections.Counter((kinds[i], cands[jca[i]]["class"] if dca[i] <= MATCH_MM else "нет кандидата")
                                   for i in np.nonzero(~cur_hit)[0])
    by_kind = collections.Counter(kinds)
    by_kind_hit = collections.Counter(k for k, h in zip(kinds, cur_hit) if h)
    link = {
        "frame_in": "scan_px", "frame_out": "ref1_px",
        "what": ("нижняя копия control на стр. 8 -> kicad_pcb-reference-1.png: подобие по совпавшим отверстиям "
                 "(старые автоматические отверстия rc, work/holes.json), старт — 51 контакт шлейфа"),
        "n": int(len(i_s)), "n_page8_holes": int(len(Bpts)), "n_ref1_auto_holes": int(len(O)),
        "similarity": f.to_dict(), "residual_mm": _summ(d * rg.K), "residual_kind": "на парах (подгонка), rc мм",
        "affine": {"matrix_2x3": M.tolist(), "singular_values": sv.tolist(), "residual_mm": _summ(da * rg.K)},
        "contacts_start": {"n": len(nos), "residual_mm_after_fit": _summ(e_contacts)},
        "pairs": [{"scan_px": Bpts[a].tolist(), "ref1_px": O[b].tolist(), "d_mm": float(e * rg.K)}
                  for a, b, e in zip(i_s, i_d, d)],
    }
    curated = {
        "tol_mm": MATCH_MM, "frame": "rc_mm",
        "what": ("holes-curated.json: автоматические отверстия work/holes.json без remove, плюс parts, lugs, contacts, "
                 "jumpers, slots; одно место — одна запись (ближе 0.3 мм — одно)"),
        "n_curated_places": int(len(C)), "by_kind": dict(by_kind),
        "page8_holes_matched": int(hit.sum()), "page8_holes": int(len(Q)),
        "page8_holes_inside_ref1": int(in_ref1.sum()), "page8_holes_outside_ref1": int((~in_ref1).sum()),
        "curated_unmatched_by_kind_and_page8_class": {f"{k}/{c}": v for (k, c), v in sorted(miss_cls.items())},
        "curated_places_matched": int(cur_hit.sum()), "curated_matched_by_kind": dict(by_kind_hit),
        "match_d_mm": _summ(dq[hit]),
        "page8_unmatched": [{"scan_px": Bpts[i].tolist(), "rc_mm": Q[i].tolist(), "nearest_mm": float(dq[i]),
                             "inside_ref1": bool(in_ref1[i])} for i in np.nonzero(~hit)[0]],
        "curated_unmatched": [{"rc_mm": C[i].tolist(), "kind": kinds[i]} for i in np.nonzero(~cur_hit)[0]],
    }
    log(f"ref1 link: n {len(i_s)} scale {f.scale:.5f} rot {f.rot_deg:.4f} median {np.median(d) * rg.K:.3f} mm; "
        f"NCC {raster['ncc']:.4f}; curated {int(cur_hit.sum())}/{len(C)}, page8 {int(hit.sum())}/{len(Q)}")
    return f, M, link, curated, raster, rg


def run(out_data=SYNTH / "data" / "control", out_work=SYNTH / "work", images=True, log=print):
    out_data, out_work = pathlib.Path(out_data), pathlib.Path(out_work)
    out_data.mkdir(parents=True, exist_ok=True)
    out_work.mkdir(parents=True, exist_ok=True)
    gray = geom.load_scan()
    warp_path = register.WARP_JSON
    warp = register.load_warp(warp_path)
    wref = {"path": _rel(warp_path), "sha256": _sha(warp_path)}
    wp_path = SYNTH / "data" / "wire_pads.json"
    wire = json.loads(wp_path.read_text())

    # -------- copies and the hole classes of the chosen (bottom) copy
    warp_scale = float(np.sqrt(abs(np.linalg.det(warp.jacobian([2420.0, 1800.0])[0]))))
    gray_c = without_synth(gray)
    res, rel = _copies(gray_c, log, warp_scale)
    rb = res["bottom"]
    ol, hull, origin = holes.board_outline(gray_c, box=OUTLINE_BOX, seed=None)
    mounts_all = holes.find_mounting(gray_c, OUTLINE_BOX)
    hp = np.asarray(ol["copper_hull"], np.float32)
    mounts = []
    for q in mounts_all:
        q["hull_dist_px"] = float(cv2.pointPolygonTest(hp, (q["x"], q["y"]), True))
        if q["hull_dist_px"] > -60:
            mounts.append(q)
    edge, runs = holes.board_edge(hull, origin, mounts)
    edge_l = edge.tolist()
    for c in rb["candidates"]:
        if any(math.hypot(c["x"] - q["x"], c["y"] - q["y"]) < 4 for q in mounts):
            c["class"], c["why"] = "hole", "mounting ring"
        c["board"] = "control" if holes._poly_contains(edge_l, c["x"], c["y"]) else "outside"
        c["id"] = f"k{int(round(c['x'])):04d}_{int(round(c['y'])):04d}"
        c.pop("win", None)
    for g in rb["grid_candidates"]:
        g["board"] = "control" if holes._poly_contains(edge_l, g["x"], g["y"]) else "outside"
        g["id"] = f"kg{int(round(g['x'])):04d}_{int(round(g['y'])):04d}"
    counts = collections.Counter(c["class"] for c in rb["candidates"])
    counts_board = collections.Counter((c["board"], c["class"]) for c in rb["candidates"])
    Bpts = _hole_pts(rb)

    # -------- ribbon groups, contacts, pair
    groups = _ribbon(gray, wire)
    contacts = _contacts(groups, wire)
    # the classifier's holes on the control strips against the dot finder
    tree_b = cKDTree(Bpts)
    for c in contacts:
        if c["ctrl_dot"]:
            d, j = tree_b.query(c["ctrl_dot"])
            c["ctrl_dot_vs_class_hole_px"] = float(d)
    to_mm = warp.apply
    cdot = {c["roland_no"]: c["ctrl_pad_px"] for c in contacts if c["ctrl_pad_px"]}
    s_pad = {c["roland_no"]: c["synth_pad_px"] for c in contacts if c["synth_pad_px"]}
    ctick = {c["roland_no"]: c["ctrl_tick"] for c in contacts if c["ctrl_tick"]}
    stick = {c["roland_no"]: c["synth_tick"] for c in contacts if c["synth_tick"]}
    s3b = {c["roland_no"]: c["synth_tick_3b"] for c in contacts}
    pairs = {"pads": pair_stats(cdot, s_pad, RIBBON, to_mm),
             "ticks": pair_stats(ctick, stick, RIBBON, to_mm),
             "ctrl_dot_vs_synth_tick": pair_stats(cdot, stick, RIBBON, to_mm),
             "ctrl_dot_vs_synth_tick_3b": pair_stats(cdot, s3b, RIBBON, to_mm),
             "pads_synth_dot_seen": pair_stats(cdot, {c["roland_no"]: c["synth_dot"] for c in contacts
                                                      if c["synth_dot"]}, RIBBON, to_mm)}
    lines = []
    for g in groups:
        L = to_mm(np.array([[np.mean(g["frame_x"]), g["ctrl_line_y"]], [np.mean(g["frame_x"]), g["synth_line_y"]]]))
        lines.append({"first": g["first"], "last": g["last"], "ctrl_line_y_px": g["ctrl_line_y"],
                      "synth_line_y_px": g["synth_line_y"], "frame_x_px": g["frame_x"],
                      "line_gap_mm": float(np.hypot(*(L[1] - L[0]))), "extra_ink_runs": g["extra_runs"],
                      "ctrl_ticks": sum(t is not None for t in g["ctrl_ticks"]),
                      "synth_ticks": sum(t is not None for t in g["synth_ticks"]),
                      "ctrl_dots": sum(t is not None for t in g["ctrl_dots"]),
                      "synth_dots": sum(t is not None for t in g["synth_dots"])})
    # angle of the strips (all 51 control dots on one line) and of the synth ticks, roland_mm
    def _angle(d):
        P = to_mm(np.array(list(d.values()), float))
        s, _ = np.polyfit(P[:, 0], P[:, 1], 1)
        r = P[:, 1] - np.polyval(np.polyfit(P[:, 0], P[:, 1], 1), P[:, 0])
        return {"angle_deg": math.degrees(math.atan(s)), "straightness_rms_mm": float(np.sqrt((r ** 2).mean())),
                "n": len(P)}
    strip_lines = {"ctrl_dots": _angle({k: v for k, v in cdot.items()}), "ctrl_ticks": _angle(ctick),
                   "synth_ticks": _angle(stick)}

    # -------- scale and the Warp on the control area
    row_tab = _row_table(rb["rows"], warp, rb["dips"])
    sc_rows = holes.scale_from_rows(rb["rows"], rb["dips"])
    strip_pitch = []
    for (a, b) in RIBBON:
        nos = [k for k in range(a, b + 1) if any(c["roland_no"] == k and c["ctrl_dot"] for c in contacts)]
        P = np.array([next(c["ctrl_dot"] for c in contacts if c["roland_no"] == k) for k in nos], float)
        kk = np.array(nos, float)
        px_slope = float(np.polyfit(kk, P[:, 0], 1)[0])
        Pm = to_mm(P)
        sl = float(np.polyfit(kk, Pm[:, 0], 1)[0])
        strip_pitch.append({"first": a, "last": b, "n_dots": len(nos), "pitch_px": px_slope, "pitch_mm_warp": sl,
                            "residual_vs_2_50_mm_over_row": (sl - 2.50) * (b - a),
                            "residual_vs_2_54_mm_over_row": (sl - 2.54) * (b - a),
                            "mm_per_px_if_2_50": 2.50 / px_slope})
    wsum = sum((s["last"] - s["first"]) ** 2 for s in strip_pitch)
    strip_mmpx = sum((s["last"] - s["first"]) ** 2 * s["mm_per_px_if_2_50"] for s in strip_pitch) / wsum
    dip_rows = [r for r in row_tab if r["dip"] is not None or abs(r["p_px"] - 20.90) < 0.25]

    # -------- reference drawing link
    f_link, M_link, link, curated, raster, rg = _ref1_link(gray, Bpts, contacts, log, rb["candidates"])
    # rc mm of ref1 vs roland mm of page 8: map rc mm -> ref1 px -> scan px (inverse link) -> roland mm
    K = rg.K
    M_rcmm_to_ref1 = np.array([[1 / K, 0, rg.IMG_W / 2 - rg.CENTER_MM[0] / K],
                               [0, 1 / K, rg.IMG_H / 2 - rg.CENTER_MM[1] / K]])
    M_ref1_to_scan = affine_inv(M_link)
    # Warp is a similarity: its affine through four points is exact
    Wa = affine_fit(np.array([[0, 0], [5000, 0], [0, 4000], [5000, 4000]], float),
                    warp.apply(np.array([[0, 0], [5000, 0], [0, 4000], [5000, 4000]], float)))
    M_ref1_to_roland = affine_compose(Wa, M_ref1_to_scan)
    M_rcmm_to_roland = affine_compose(M_ref1_to_roland, M_rcmm_to_ref1)
    M_reg, reg, reg_err = _registration_affine()                   # ref1 px -> board mm
    M_board_to_roland = affine_compose(M_ref1_to_roland, affine_inv(M_reg))
    svr = np.linalg.svd(M_rcmm_to_roland[:, :2], compute_uv=False)
    svb = np.linalg.svd(M_board_to_roland[:, :2], compute_uv=False)
    cur = json.loads((RC_ROOT / "holes-curated.json").read_text())
    rc_base = cur["contacts"]["P92"][0] - cur["contacts"]["P1"][0]
    base_rc_in_roland = float(np.hypot(*(affine_apply(M_rcmm_to_roland, cur["contacts"]["P92"])[0]
                                         - affine_apply(M_rcmm_to_roland, cur["contacts"]["P1"])[0])))
    # each ribbon contact: control dot (page 8) against holes-curated contacts, rc mm
    for c in contacts:
        k = f"P{c['roland_no']}"
        if c["ctrl_dot"] and k in cur["contacts"]:
            q = rg.px_to_mm(*f_link.apply(np.array(c["ctrl_dot"])))
            c["ctrl_dot_vs_curated_mm"] = float(np.hypot(q[0] - cur["contacts"][k][0], q[1] - cur["contacts"][k][1]))
    cvc = [c["ctrl_dot_vs_curated_mm"] for c in contacts if "ctrl_dot_vs_curated_mm" in c]
    # axes of the 16 slide pots (holes-curated lugs, two per pot) in roland_mm: a rotation of the control copy
    # against the synth frame would show here (Warp's rotation comes from the synth board's DIP rows)
    tilt = []
    for ref, v in cur["lugs"].items():
        if ref.startswith("RV") and len(v) == 2:
            a_, b_ = affine_apply(M_rcmm_to_roland, np.array(v, float))
            tilt.append(math.degrees(math.atan2(b_[0] - a_[0], b_[1] - a_[1])))
    tilt = np.array(tilt)
    mount_xy = np.array([[q["x"], q["y"]] for q in mounts], float)
    n_ring_unmatched = sum(1 for q in curated["page8_unmatched"]
                           if len(mount_xy) and np.hypot(*(mount_xy - q["scan_px"]).T).min() < 4)
    curated["page8_unmatched_mounting_rings"] = int(n_ring_unmatched)

    warp_check = {
        "warp": {"model": warp.model, "mm_per_px": warp_scale, "sha256": wref["sha256"]},
        "rows": [r for r in row_tab if r["n"] >= 4],
        "strips_2_50": strip_pitch,
        "control_only_mm_per_px_if_strips_2_50": strip_mmpx,
        "control_only_vs_warp": strip_mmpx / warp_scale - 1,
        "dip_rows_2_54": dip_rows,
        "strip_lines": strip_lines,
        "base_1_92_mm": {"ctrl_dots_warp": pairs["pads"]["base_1_last_mm"].get("ctrl"),
                         "ctrl_ticks_warp": pairs["ticks"]["base_1_last_mm"].get("ctrl"),
                         "synth_ticks_warp": pairs["ticks"]["base_1_last_mm"].get("synth"),
                         "synth_ticks_3b_warp": pairs["ctrl_dot_vs_synth_tick_3b"]["base_1_last_mm"].get("synth"),
                         "curated_contacts_rc_mm": rc_base,
                         "curated_contacts_in_roland_mm": base_rc_in_roland,
                         "spec_mm": 426.2},
        "slider_axes_tilt_deg": {"n": int(len(tilt)), "mean": float(tilt.mean()), "sd": float(tilt.std()),
                                 "sem": float(tilt.std() / math.sqrt(len(tilt))),
                                 "what": "ось каждого движка (два ушка, holes-curated lugs) в roland_mm: + — низ вправо"},
        "rc_mm_to_roland_mm_scale": svr.tolist(),
        "board_mm_to_roland_mm_scale": svb.tolist(),
    }

    # -------- files
    meta_src = {"scan": {"path": _rel(geom.SCAN), "sha256": geom.SCAN_SHA256}, "warp": wref,
                "wire_pads": {"path": _rel(wp_path), "sha256": _sha(wp_path)},
                "synth_outline": {"path": _rel(SYNTH / "data" / "outline.json"),
                                  "sha256": _sha(SYNTH / "data" / "outline.json")},
                "ref1": {"path": _rel(rg.REF_PNG), "sha256": rg.REF_SHA256},
                "rc_holes": {"path": _rel(RC_ROOT / "work" / "holes.json"), "sha256": _sha(RC_ROOT / "work" / "holes.json")},
                "holes_curated": {"path": _rel(RC_ROOT / "holes-curated.json"),
                                  "sha256": _sha(RC_ROOT / "holes-curated.json")},
                "registration": {"path": _rel(RC_ROOT / "work" / "registration.json"),
                                 "sha256": _sha(RC_ROOT / "work" / "registration.json")},
                "code": {"path": _rel(__file__), "sha256": _sha(__file__)},
                "holes_code": {"path": _rel(holes.__file__), "sha256": _sha(holes.__file__)}}
    rows_out = [{k: v for k, v in r.items() if k != "idx"} for r in rb["rows"]]
    holes_json = {"frame": "scan_px", "task": "C-0", "copy": "bottom", "region": list(REGIONS["bottom"]),
                  "inputs": meta_src, "classes": {"hole": "отверстие", "letter": "буква (надписи и линии краски)",
                                                  "halftone": "растр (зерно печати меди)", "unclear": "неясно"},
                  "counts": dict(counts), "counts_by_board": {f"{b}/{k}": v for (b, k), v in sorted(counts_board.items())},
                  "candidates": sorted(rb["candidates"], key=lambda c: (c["x"], c["y"])),
                  "grid_candidates": rb["grid_candidates"], "rows": rows_out, "dips": rb["dips"],
                  "top_copy": {"region": list(REGIONS["top"]),
                               "counts": dict(collections.Counter(c["class"] for c in res["top"]["candidates"])),
                               "rows": len(res["top"]["rows"])},
                  "copies_relation": rel,
                  "note": "grid_candidates — только кандидаты для C-2 (по посадочным местам), не отверстия"}
    m_out = []
    for k, q in enumerate(sorted(mounts, key=lambda q: (q["x"], q["y"])), 1):
        m_out.append({"id": f"CMH{k}", "x": q["x"], "y": q["y"], "drawn_ring_d_out_mm": q["d_out_px"] * warp_scale,
                      "drawn_ring_d_in_mm": q["d_in_px"] * warp_scale, "hull_dist_px": q["hull_dist_px"],
                      "center_status": "скан", "d_mm": MOUNT_D_MM, "d_status": "оценка",
                      "d_source": "скан даёт только знак (кольцо ~1.3 мм), не диаметр; 3.2 мм под винт M3 — как у synth (Task 3a)"})
    hb = ol["copper_hull_bbox_px"]
    eb = np.array(edge).min(0).tolist() + np.array(edge).max(0).tolist()
    outline_json = {"frame": "scan_px", "task": "C-0", "copy": "bottom", "inputs": meta_src,
                    "copper_hull": {"polygon": ol["copper_hull"], "status": "скан",
                                    "what": "огибающая меди control board (нижняя копия, сглаженная)",
                                    "max_dev_px": ol["copper_hull_max_dev_px"], "max_dev_mm": ol["copper_hull_max_dev_mm"],
                                    "tol_mm": holes.OUTLINE_TOL_MM, "sigma_px": ol["copper_hull_sigma_px"], "bbox_px": hb},
                    "edge": {"polygon": edge_l, "status": "оценка",
                             "what": ("край на скане не нарисован: огибающая меди + отступ, крепёж с запасом, прямые "
                                      "участки со ступенями, углы скруглены — как у synth (Task 3a)"),
                             "margin_mm": holes.EDGE_MARGIN_MM, "mount_clear_mm": holes.MOUNT_CLEAR_MM,
                             "corner_mm": holes.EDGE_CORNER_MM, "runs": runs, "bbox_px": eb},
                    "mounting_holes": m_out,
                    "other_rings": [{"x": q["x"], "y": q["y"], "hull_dist_px": q["hull_dist_px"]}
                                    for q in mounts_all if q not in mounts]}
    scale_json = {"frame": "scan_px", "task": "C-0", "inputs": meta_src,
                  "axes_2_54_rows": sc_rows["axes"], "rows_2_54": sc_rows["rows"], "other_rows": sc_rows["other_rows"],
                  "dip_across": sc_rows["dip_across"], "warp_check": warp_check,
                  "outline": {"copper_hull_mm_warp": [(hb[2] - hb[0]) * warp_scale, (hb[3] - hb[1]) * warp_scale],
                              "edge_mm_warp": [(eb[2] - eb[0]) * warp_scale, (eb[3] - eb[1]) * warp_scale]}}

    def mm(p):
        return [round(float(v), 5) for v in to_mm(np.asarray(p, float))]
    holes_mm = {"frame": "roland_mm", "task": "C-0", "warp": wref,
                "source": {"path": _rel(out_data / "holes.json"), "frame": "scan_px"},
                "holes": [{"id": c["id"], "board": c["board"], "class": c["class"], "why": c.get("why"), "src": c["src"],
                           "src_px": [c["x"], c["y"]], "xy_mm": mm([c["x"], c["y"]])}
                          for c in holes_json["candidates"] if c["class"] == "hole"],
                "grid_candidates": [{"id": g["id"], "board": g["board"], "src": g["src"], "src_px": [g["x"], g["y"]],
                                     "xy_mm": mm([g["x"], g["y"]]), "status": "кандидат для C-2, не отверстие"}
                                    for g in rb["grid_candidates"]]}
    holes_mm["counts"] = {"holes": len(holes_mm["holes"]), "grid_candidates": len(holes_mm["grid_candidates"])}
    o_mm = {"frame": "roland_mm", "task": "C-0", "warp": wref,
            "source": {"path": _rel(out_data / "outline.json"), "frame": "scan_px"}}
    for key in ("copper_hull", "edge"):
        pm = to_mm(np.asarray(outline_json[key]["polygon"], float))
        o_mm[key] = {k: v for k, v in outline_json[key].items() if k not in ("polygon", "bbox_px", "runs")}
        o_mm[key].update(polygon_mm=np.round(pm, 5).tolist(),
                         bbox_mm=[*np.round(pm.min(0), 4).tolist(), *np.round(pm.max(0), 4).tolist()])
    o_mm["mounting_holes"] = [{**{k: v for k, v in m.items() if k not in ("x", "y")}, "src_px": [m["x"], m["y"]],
                               "xy_mm": mm([m["x"], m["y"]])} for m in m_out]
    for c in contacts:
        for k in ("ctrl_pad", "synth_pad"):
            c[k + "_mm"] = mm(c[k + "_px"]) if c.get(k + "_px") else None
    pair_mm = {"frame": "roland_mm", "task": "C-0", "warp": wref, "inputs": meta_src,
               "what": ("взаимное положение control (нижняя копия) и synth на стр. 8 по шести группам шлейфа: "
                        "dx = control − synth вдоль платы, dy = synth − control; шаг на номер по МНК; база 1 → 92"),
               "definitions": {
                   "pads": "control — центр точки сверла площадки (скан, 51 из 51); synth — точка сверла, где видна "
                           "(пик ≥ 235), иначе конец засечки + среднее смещение видимых точек synth (оценка)",
                   "pads_synth_dot_seen": "как pads, но только номера с видимой точкой сверла synth (обе — скан)",
                   "ticks": "засечка к засечке (x — центр линии засечки, y — её конец); построение чертежа",
                   "ctrl_dot_vs_synth_tick": "control — точка сверла, synth — конец засечки (мой замер)",
                   "ctrl_dot_vs_synth_tick_3b": "control — точка сверла, synth — src_xy Task 3b"},
               "groups": [{"first": a, "last": b} for a, b in RIBBON],
               "stats": pairs, "lines": lines, "contacts": contacts}
    for g, l in zip(pair_mm["groups"], lines):
        g.update(l)
    # synth mounting holes (Task 3a) against the control mounting rings: same column on the page?
    smh = json.loads((SYNTH / "data" / "outline.json").read_text())["mounting_holes"]
    cols = []
    for q in smh:
        k = min(range(len(m_out)), key=lambda i: abs(m_out[i]["x"] - q["x"]))
        a_, b_ = to_mm(np.array([q["x"], q["y"]])), to_mm(np.array([m_out[k]["x"], m_out[k]["y"]]))
        cols.append({"synth": q["id"], "control": m_out[k]["id"], "dx_px": m_out[k]["x"] - q["x"],
                     "dx_mm": float(b_[0] - a_[0]), "dy_mm": float(a_[1] - b_[1])})
    pair_mm["mounting_columns"] = cols
    link_json = {"frame": "mixed", "task": "C-0", "inputs": meta_src,
                 "frames": {"scan_px": "пиксели стр. 8", "ref1_px": "пиксели kicad_pcb-reference-1.png",
                            "rc_mm": "rc.geom.px_to_mm(ref1_px) — рамка старого конвейера control",
                            "board_mm": "sh101-control (KiCad), через work/registration.json (аффинная, ref1_px -> board_mm)",
                            "roland_mm": "Task 4 Warp (подобие) от scan_px"},
                 "page8_to_ref1": link, "same_raster": raster, "curated": curated,
                 "ref1_px_to_roland_mm": M_ref1_to_roland.tolist(),
                 "rc_mm_to_roland_mm": M_rcmm_to_roland.tolist(),
                 "rc_mm_to_roland_mm_singular_values": svr.tolist(),
                 "board_mm_to_roland_mm": M_board_to_roland.tolist(),
                 "board_mm_to_roland_mm_singular_values": svb.tolist(),
                 "registration_refit": {"what": "аффинная ref1_px -> board_mm, пересчитана по парам registration.json",
                                        "residual_mm_on_pairs": reg_err, "model_in_file": reg.get("model")},
                 "ribbon_contacts_vs_curated_mm": _summ(cvc)}

    def dump(obj, path):
        def conv(o):
            if isinstance(o, np.integer):
                return int(o)
            if isinstance(o, np.floating):
                return float(o)
            if isinstance(o, np.ndarray):
                return o.tolist()
            if isinstance(o, (tuple, set)):
                return list(o)
            if isinstance(o, complex):
                return [o.real, o.imag]
            raise TypeError(type(o))
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=conv))
    dump(holes_json, out_data / "holes.json")
    dump(outline_json, out_data / "outline.json")
    dump(scale_json, out_data / "scale.json")
    dump(holes_mm, out_data / "holes_mm.json")
    dump(o_mm, out_data / "outline_mm.json")
    dump(pair_mm, out_data / "pair_mm.json")
    dump(link_json, out_data / "ref1_link.json")
    if images:
        overlay(gray, holes_json, outline_json, contacts, groups, out_work / "control-geometry-overlay.png")
        residual_map(gray, link, rel, out_work / "control-residuals.png", f_link)
    return {"holes": holes_json, "outline": outline_json, "scale": scale_json, "pair": pair_mm, "link": link_json}


COLORS = {"hole": (0, 170, 0), "letter": (255, 80, 0), "halftone": (255, 0, 255), "unclear": (0, 0, 255),
          "grid-candidate": (0, 200, 255)}


def overlay(gray, hj, oj, contacts, groups, out_png, box=(380, 1490, 4600, 2470), fx=0.5):
    """Bottom control copy and the top of the synth board: class marks, copper envelope (green), estimated edge
    (red), mounting rings (blue), ribbon: control dots (cyan), synth pad estimates (magenta), ticks (yellow);
    then a strip of enlarged crops of the six cable groups."""
    x0, y0, x1, y1 = box
    img = cv2.cvtColor(gray[y0:y1, x0:x1], cv2.COLOR_GRAY2BGR)
    o = np.array([x0, y0])
    cv2.polylines(img, [(np.array(oj["copper_hull"]["polygon"]) - o).astype(np.int32)], True, (0, 160, 0), 2)
    cv2.polylines(img, [(np.array(oj["edge"]["polygon"]) - o).astype(np.int32)], True, (0, 0, 230), 2)
    for c in hj["candidates"] + hj["grid_candidates"]:
        cv2.circle(img, (int(round(c["x"] - x0)), int(round(c["y"] - y0))), 5, COLORS[c["class"]], 2)
    for m in oj["mounting_holes"]:
        cx, cy = int(round(m["x"] - x0)), int(round(m["y"] - y0))
        cv2.circle(img, (cx, cy), 13, (255, 0, 0), 2)
        cv2.putText(img, m["id"], (cx + 16, cy - 8), 0, 0.6, (255, 0, 0), 2)
    for c in contacts:
        for key, col in (("ctrl_dot", (255, 255, 0)), ("synth_pad_px", (255, 0, 255))):
            p = c.get(key)
            if p:
                cv2.circle(img, (int(round(p[0] - x0)), int(round(p[1] - y0))), 4, col, 1)
        for key in ("ctrl_tick", "synth_tick"):
            p = c.get(key)
            if p:
                cv2.drawMarker(img, (int(round(p[0] - x0)), int(round(p[1] - y0))), (0, 220, 255),
                               cv2.MARKER_TILTED_CROSS, 6, 1)
    full = cv2.resize(img, None, fx=fx, fy=fx, interpolation=cv2.INTER_AREA)
    crops = []
    for g in groups:
        a, b = g["frame_x"]
        cx0, cx1 = int(a) - 25 - x0, int(b) + 25 - x0
        cy0, cy1 = int(g["ctrl_line_y"]) - 45 - y0, int(g["synth_line_y"]) + 30 - y0
        crops.append(cv2.resize(img[cy0:cy1, cx0:cx1], None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST))
    h = max(c.shape[0] for c in crops)
    strip = np.hstack([cv2.copyMakeBorder(c, 0, h - c.shape[0], 4, 4, cv2.BORDER_CONSTANT, value=(255, 255, 255))
                       for c in crops])
    if strip.shape[1] > full.shape[1]:
        strip = cv2.resize(strip, (full.shape[1], int(strip.shape[0] * full.shape[1] / strip.shape[1])),
                           interpolation=cv2.INTER_AREA)
    strip = cv2.copyMakeBorder(strip, 0, 0, 0, full.shape[1] - strip.shape[1], cv2.BORDER_CONSTANT, value=(255, 255, 255))
    cv2.imwrite(str(out_png), np.vstack([full, strip]))


def residual_map(gray, link, rel, out_png, f_link, box=(380, 1490, 4600, 2140), fx=0.4, vec=300.0):
    """Residuals of the ref1 link at the matched holes (vector x vec, colour by size: green < 0.05 mm, orange
    < 0.1, red more) over the bottom control copy."""
    x0, y0, x1, y1 = box
    img = cv2.cvtColor(gray[y0:y1, x0:x1], cv2.COLOR_GRAY2BGR)
    img = (img * 0.55 + 110).astype(np.uint8)
    for p in link["pairs"]:
        s = np.array(p["scan_px"])
        dv = (np.array(p["ref1_px"]) - f_link.apply(s)) / f_link.scale * vec     # residual in scan px, enlarged
        col = (0, 170, 0) if p["d_mm"] < 0.05 else (0, 140, 255) if p["d_mm"] < 0.1 else (0, 0, 230)
        a = (int(round(s[0] - x0)), int(round(s[1] - y0)))
        b = (int(round(s[0] + dv[0] - x0)), int(round(s[1] + dv[1] - y0)))
        cv2.circle(img, a, 4, col, -1)
        cv2.line(img, a, b, col, 2)
    out = cv2.resize(img, None, fx=fx, fy=fx, interpolation=cv2.INTER_AREA)
    cv2.putText(out, f"ref1 link residuals x{vec:.0f} (green <0.05 mm, orange <0.10, red more); "
                     f"n {link['n']}, median {link['residual_mm']['median']:.3f} mm, p95 {link['residual_mm']['p95']:.3f}",
                (10, out.shape[0] - 10), 0, 0.5, (0, 0, 0), 1)
    cv2.imwrite(str(out_png), out)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Task C-0: control board geometry on page 8, pair with the synth board")
    ap.add_argument("--no-images", action="store_true")
    a = ap.parse_args()
    run(images=not a.no_images)
