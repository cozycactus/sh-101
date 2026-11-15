"""Drill holes, DIP grids and pad rows, board outline and mounting holes on the scan (Task 3a).  Frame: scan px.

candidates  every paper blob (grey > HOLE_PAPER_MIN after median-3) of drill-dot size ringed by copper
            (sc.mask.find_holes rule: >= RING_FRAC of a 1.5-4.5 px ring is copper or ink over copper).
classes     each candidate gets exactly one class (CLASSES):
              hole      drill dot: small, round, the ring round it closed (copper, or ink lines over the pad), at
                        most a few ink sectors (a lead or an outline crossing the pad);
              letter    ink graphics: the counter of a letter or digit, a white halo gap between ink and copper,
                        an outline or a jumper line (ring mostly ink, or open to paper, or big / long blob);
              halftone  a light speck of the copper print: low contrast, tiny, no ink round it;
              unclear   none of the above for sure.
            A candidate classed unclear that sits on a fitted row of holes (within GRID_SNAP_PX of a grid position)
            and has a closed non-paper ring is promoted to hole (why "grid").
rows, dips  holes on one line at the 2.54 mm pitch (links of 1 or 2 pitches) form rows (>= 3 holes, least-squares
            pitch per row); two parallel rows 7.62 / 15.24 mm apart with the same phase form a DIP.  Missing pins of
            a DIP (union of both rows' ranges) and interior gaps of a row become grid candidates where the scan is
            not paper (pad under ink): class "grid-candidate", src "dip-grid" / "row-gap".  They are only candidates
            for Task 5b (matched against footprints there), never holes.
outline     the synth board's copper envelope, smoothed within tol (two-sided), cut-outs and tabs kept.

Everything is in global scan px ("frame": "scan_px"); nominal mm = px * sc.geom.MM_PX (Task 4 replaces it).
"""
import math

import cv2
import numpy as np

from . import geom, mask

CLASSES = ("hole", "letter", "halftone", "unclear")
PITCH_PX = 2.54 / geom.MM_PX
DIP_ROWS_MM = (7.62, 15.24)

# candidate filter (as sc.mask.find_holes)
AREA_MIN, AREA_MAX, SIDE_MAX = 6, 160, 16
# classification
SECTORS = 12
HOLE_AREA_MAX = 30
HOLE_ELONG_MAX = 1.7
HOLE_PEAK_MIN = 232
HOLE_INK_SECT_MAX = 4
HOLE_CU_SECT_MIN = 6
LETTER_INK_SECT_MIN = 6
LETTER_AREA_MIN = 40
LETTER_ELONG = 1.8
HALFTONE_PEAK_MAX = 225         # barely above HOLE_PAPER_MIN: a light grain of the copper print
HALFTONE_AREA_MAX = 7
FAINT_PEAK_MIN, FAINT_DISC_CU = 224, 0.9     # a faint dot with no ink round it, deep in copper
DISC_CU_MIN = 0.72               # pure copper share of the pad disc (r + 5 px) round a hole
DISC_CU_GLYPH = 0.80             # ... when a glyph-sized ink piece touches the dot
GLYPH_WIN = 30                   # half-window for ink pieces near the dot
GLYPH_SIDE_MAX, GLYPH_AREA_MAX = 22, 160
# faint dots (src "peak")
PEAK_MIN = 200
PEAK_CONTRAST_MIN = 35
PEAK_RING_CU = 0.85
PEAK_SEP_PX = 4
PEAK_GRAIN_MAX = 45              # below: grain of the copper print (class halftone)
PEAK_HOLE_MIN = 55               # from: a faint drill dot (45-55: unclear unless on a grid)
# rows and grids
PERP_TOL_PX = 2.5
LINK_TOL_PX = 1.3
ROW_MIN = 3
ROW_OUTLIER_PX = 2.0
DIP_ACROSS_TOL_PX = 2.5
DIP_ROW_MIN = 4                  # holes in a row to pair it into a DIP (or to look for its hidden partner)
DIP_SIZES = (4, 7, 8, 9, 10, 12, 14, 20)     # pins per row of the packages on this board (and SIP / strips)
DIP_ODD_COST = 3.0
MERGE_GAP = 8                    # pitches of a hidden stretch inside one row
HIDDEN_FRAC = 0.75
HIDDEN_INK_SLACK_PX = 4          # the outline is drawn near, not exactly on, the pin centres
HIDDEN_VISIBLE_MAX = 0.25
HIDDEN_NEAR_PX = 8.0
ROW_GAP_MAX = 2
DIP_PHASE_TOL_PX = 2.5
GRID_SNAP_PX = 1.5
FILL_R_PX = 5
FILL_MIN = 0.8
NEAR_PX = 5.0


def _ring_stats(g, ink, cu, cx, cy, r):
    R = int(r) + 7
    yc, xc = int(round(cy)), int(round(cx))
    if yc - R < 0 or xc - R < 0 or yc + R + 1 > g.shape[0] or xc + R + 1 > g.shape[1]:
        return None
    sl = (slice(yc - R, yc + R + 1), slice(xc - R, xc + R + 1))
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
    dx, dy = xx - (cx - xc), yy - (cy - yc)
    d = np.hypot(dx, dy)
    ring = (d >= r + 1.5) & (d <= r + 4.5)
    gg = g[sl]
    pure = (gg >= mask.SPLIT_INK_CU) & (gg <= mask.SPLIT_CU_PAPER)
    inkm = ink[sl]
    pap = gg > mask.SPLIT_CU_PAPER
    sec = ((np.arctan2(dy, dx) + np.pi) / (2 * np.pi) * SECTORS).astype(int) % SECTORS
    n_cu = n_ink = n_pap = 0
    for s in range(SECTORS):
        m = ring & (sec == s)
        if not m.any():
            continue
        n_cu += pure[m].mean() >= 0.5
        n_ink += inkm[m].mean() >= 0.5
        n_pap += pap[m].mean() >= 0.5
    return {"ring_cu": float(cu[sl][ring].mean()), "ring_ink": float(inkm[ring].mean()),
            "n_cu": int(n_cu), "n_ink": int(n_ink), "n_pap": int(n_pap)}


def _pad_stats(g, ink, cx, cy, r, blob):
    """disc_cu: pure-copper share of the disc r + 5 px round the dot (dot excluded);
    near_glyph / near_line: ink pieces reaching within r + 3.5 px of the centre that are glyph-sized (a letter,
    digit or short stub inside the window) or longer (a lead, outline, line leaving the window)."""
    R = GLYPH_WIN
    yc, xc = int(round(cy)), int(round(cx))
    y0, y1 = max(0, yc - R), min(g.shape[0], yc + R + 1)
    x0, x1 = max(0, xc - R), min(g.shape[1], xc + R + 1)
    gg = g[y0:y1, x0:x1]
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dd = np.hypot(xx - cx, yy - cy)
    pure = (gg >= mask.SPLIT_INK_CU) & (gg <= mask.SPLIT_CU_PAPER)
    disc = (dd <= r + 5) & ~blob(y0, y1, x0, x1, dd)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink[y0:y1, x0:x1].astype(np.uint8), connectivity=8)
    gl = ln = 0
    H, W = gg.shape
    for i in np.unique(lab[(dd <= r + 3.5) & (lab > 0)]):
        bx, by, bw, bh, a = st[i]
        border = bx == 0 or by == 0 or bx + bw == W or by + bh == H
        if not border and max(bw, bh) <= GLYPH_SIDE_MAX and a <= GLYPH_AREA_MAX and min(bw, bh) >= 3:
            gl += 1
        else:
            ln += 1
    return {"disc_cu": float(pure[disc].mean()) if disc.any() else 0.0, "near_glyph": int(gl), "near_line": int(ln)}


def classify(f):
    """(class, why) of one candidate's features."""
    a, el, peak = f["area"], f["elong"], f["peak"]
    if f["n_ink"] >= LETTER_INK_SECT_MIN:
        return "letter", "ink ring"
    if a >= LETTER_AREA_MIN:
        return "letter", "big gap"
    if a > 12 and el > LETTER_ELONG:
        return "letter", "long gap"
    if f["n_pap"] >= 2:
        return "letter", "open to paper"
    if f["near_glyph"] and f["disc_cu"] < DISC_CU_GLYPH:
        return "letter", "glyph"
    if peak <= HALFTONE_PEAK_MAX and a <= HALFTONE_AREA_MAX and f["n_ink"] == 0:
        return "halftone", "faint speck"
    if (a <= HOLE_AREA_MAX and el <= HOLE_ELONG_MAX and f["n_ink"] <= HOLE_INK_SECT_MAX
            and f["n_cu"] >= HOLE_CU_SECT_MIN and f["n_pap"] == 0 and f["n_cu"] + f["n_ink"] >= SECTORS - 1
            and f["disc_cu"] >= DISC_CU_MIN):
        if peak >= HOLE_PEAK_MIN:
            return "hole", "dot in pad"
        if peak >= FAINT_PEAK_MIN and f["n_ink"] == 0 and f["disc_cu"] >= FAINT_DISC_CU:
            return "hole", "faint dot in pad"
    return "unclear", "rules"


def find_candidates(g, cu, ink):
    """Candidates in crop px with features (g median-filtered):
    src "paper"  paper blobs ringed by copper (the sc.mask.find_holes rule);
    src "peak"   faint dots: local grey maxima >= PEAK_MIN standing PEAK_CONTRAST_MIN above the median of a ring
                 3.5-5.5 px round them that is >= PEAK_RING_CU copper grey (drill dots too small or too grey to
                 pass the paper level, and the grain of the copper print), not within PEAK_SEP_PX of a paper blob."""
    paper = (g > mask.HOLE_PAPER_MIN).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(paper, connectivity=4)
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if not (AREA_MIN <= a <= AREA_MAX and 0.55 <= w / h <= 1.8 and max(w, h) <= SIDE_MAX):
            continue
        cx, cy = cen[i]
        r = math.sqrt(a / math.pi)
        rs = _ring_stats(g, ink, cu, cx, cy, r)
        if rs is None or rs["ring_cu"] < mask.RING_FRAC:
            continue
        blob = lab[y:y + h, x:x + w] == i
        f = {"src": "paper", "x": float(cx), "y": float(cy), "r_px": float(r), "area": int(a), "w": int(w),
             "h": int(h), "elong": float(max(w, h) / max(1, min(w, h))),
             "peak": int(g[y:y + h, x:x + w][blob].max()), "contrast": None}
        f.update(rs)
        f.update(_pad_stats(g, ink, cx, cy, r, lambda y0, y1, x0, x1, dd, i=i: lab[y0:y1, x0:x1] == i))
        f["class"], f["why"] = classify(f)
        out.append(f)
    out += _peak_candidates(g, cu, ink, [(f["x"], f["y"]) for f in out])
    return out


def _peak_candidates(g, cu, ink, have):
    gi = g.astype(np.int16)
    mx = cv2.dilate(g, np.ones((5, 5), np.uint8))
    ys, xs = np.nonzero((g == mx) & (g >= PEAK_MIN))
    R = 6
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
    d = np.hypot(xx, yy)
    ring = (d >= 3.5) & (d <= 5.5)
    have = np.asarray(have, float).reshape(-1, 2)
    out, taken = [], []
    for y, x in zip(ys, xs):
        if y < R or x < R or y >= g.shape[0] - R or x >= g.shape[1] - R:
            continue
        w = gi[y - R:y + R + 1, x - R:x + R + 1]
        rv = w[ring]
        if ((rv >= mask.SPLIT_INK_CU) & (rv <= mask.SPLIT_CU_PAPER)).mean() < PEAK_RING_CU:
            continue
        med = float(np.median(rv))
        con = float(gi[y, x] - med)
        if con < PEAK_CONTRAST_MIN:
            continue
        if len(have) and np.min(np.hypot(*(have - [x, y]).T)) < PEAK_SEP_PX:
            continue
        if any(abs(tx - x) + abs(ty - y) < PEAK_SEP_PX for tx, ty in taken):
            continue                                       # flat-topped peak: one candidate
        taken.append((x, y))
        dot = (w >= med + con / 2) & (d <= 3.5)
        nl, ll = cv2.connectedComponents(dot.astype(np.uint8), connectivity=8)
        dot = ll == ll[R, R]
        a = int(dot.sum())
        dy, dx = np.nonzero(dot)
        cx, cy = x + dx.mean() - R, y + dy.mean() - R
        bw, bh = int(np.ptp(dx) + 1), int(np.ptp(dy) + 1)
        r = math.sqrt(a / math.pi)
        rs = _ring_stats(g, ink, cu, cx, cy, max(r, 1.0))
        if rs is None:
            continue
        f = {"src": "peak", "x": float(cx), "y": float(cy), "r_px": float(r), "area": a, "w": bw, "h": bh,
             "elong": float(max(bw, bh) / max(1, min(bw, bh))), "peak": int(gi[y, x]), "contrast": con}
        f.update(rs)
        f.update(_pad_stats(g, ink, cx, cy, max(r, 1.0), lambda y0, y1, x0, x1, dd, r=r: dd <= r + 0.5))
        f["class"], f["why"] = classify_peak(f)
        out.append(f)
    return out


def classify_peak(f):
    """(class, why) of a faint-dot candidate."""
    if f["contrast"] < PEAK_GRAIN_MAX:
        return "halftone", "grain"
    if f["n_ink"] >= LETTER_INK_SECT_MIN:
        return "letter", "ink ring"
    if f["near_glyph"] and f["disc_cu"] < DISC_CU_GLYPH:
        return "letter", "glyph"
    if (f["contrast"] >= PEAK_HOLE_MIN and f["area"] <= HOLE_AREA_MAX and f["elong"] <= HOLE_ELONG_MAX
            and f["n_ink"] <= HOLE_INK_SECT_MAX and f["n_pap"] == 0 and f["n_cu"] >= HOLE_CU_SECT_MIN
            and f["n_cu"] + f["n_ink"] >= SECTORS - 1 and f["disc_cu"] >= DISC_CU_MIN):
        return "hole", "faint dot"
    return "unclear", "faint rules"


# ---------------------------------------------------------------- rows and DIP grids (global px, any frame)

def _uf(n):
    p = list(range(n))

    def find(i):
        while p[i] != i:
            p[i] = p[p[i]]
            i = p[i]
        return i

    def union(i, j):
        p[find(i)] = find(j)
    return find, union


def find_rows(pts, pitch=PITCH_PX):
    """Rows of points on one line at the pitch.  pts (N, 2).  Returns [{"axis": "x"|"y", "idx", "k", "a", "p",
    "rms", "perp": (c, slope), "n", "kmin", "kmax"}]; axis "x" = the row runs along x."""
    pts = np.asarray(pts, float).reshape(-1, 2)
    rows = []
    for ax in (0, 1):
        o = 1 - ax
        find, union = _uf(len(pts))
        for i in range(len(pts)):
            d_s = pts[:, ax] - pts[i, ax]
            d_t = np.abs(pts[:, o] - pts[i, o])
            for j in np.nonzero((d_s > 0) & (d_t < PERP_TOL_PX) & (d_s < 3 * pitch + 4))[0]:
                k = round(d_s[j] / pitch)
                if k in (1, 2, 3) and abs(d_s[j] - k * pitch) <= LINK_TOL_PX * k:
                    union(int(i), int(j))
        groups = {}
        for i in range(len(pts)):
            groups.setdefault(find(i), []).append(i)
        for idx in groups.values():
            if len(idx) < ROW_MIN:
                continue
            row = _fit_row(pts, sorted(idx, key=lambda q: pts[q, ax]), ax, pitch)
            if row is not None:
                rows.append(row)
    return rows


def _fit_row(pts, idx, ax, pitch):
    o = 1 - ax
    for _ in range(3):
        s = pts[idx, ax]
        k = np.round((s - s[0]) / pitch)
        if len(np.unique(k)) != len(k) or len(idx) < ROW_MIN:
            # two points on one grid position: keep the first of each
            _, first = np.unique(k, return_index=True)
            idx = [idx[q] for q in sorted(first)]
            if len(idx) < ROW_MIN:
                return None
            continue
        A = np.c_[np.ones_like(k), k]
        (a, p), *_ = np.linalg.lstsq(A, s, rcond=None)
        res = s - (a + p * k)
        bad = np.abs(res) > ROW_OUTLIER_PX
        if bad.any():
            idx = [q for q, b in zip(idx, bad) if not b]
            if len(idx) < ROW_MIN:
                return None
            continue
        t = pts[idx, o]
        slope, c = np.polyfit(s, t, 1)
        return {"axis": "xy"[ax], "idx": [int(q) for q in idx], "k": [int(q) for q in k], "a": float(a), "p": float(p),
                "rms": float(np.sqrt(np.mean(res ** 2))), "max_res": float(np.max(np.abs(res))),
                "perp": (float(c), float(slope)), "n": len(idx), "kmin": 0, "kmax": int(k.max())}
    return None


def row_point(row, k):
    ax = 0 if row["axis"] == "x" else 1
    s = row["a"] + row["p"] * k
    c, slope = row["perp"]
    q = [0.0, 0.0]
    q[ax] = s
    q[1 - ax] = c + slope * s
    return q


def merge_rows(rows, pts, pitch=PITCH_PX):
    """Join collinear rows with the same pitch phase and a gap of at most MERGE_GAP pitches (a row of pins with a
    stretch hidden under ink, as the 80C49's).  Returns refitted rows."""
    pts = np.asarray(pts, float).reshape(-1, 2)
    rows = list(rows)
    changed = True
    while changed:
        changed = False
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                r1, r2 = rows[i], rows[j]
                if r1["axis"] != r2["axis"]:
                    continue
                ax = 0 if r1["axis"] == "x" else 1
                e1 = (r1["a"], r1["a"] + r1["p"] * r1["kmax"])
                e2 = (r2["a"], r2["a"] + r2["p"] * r2["kmax"])
                gap = max(e2[0] - e1[1], e1[0] - e2[1])
                if gap <= 0 or gap > MERGE_GAP * pitch + 3:
                    continue
                t_ok = all(abs((r1["perp"][0] + r1["perp"][1] * s) - (r2["perp"][0] + r2["perp"][1] * s)) < PERP_TOL_PX
                           for s in (e1[0], e1[1], e2[0], e2[1]))
                ph = (r2["a"] - r1["a"]) / pitch
                if not t_ok or abs(ph - round(ph)) * pitch > DIP_PHASE_TOL_PX:
                    continue
                idx = sorted(set(r1["idx"]) | set(r2["idx"]), key=lambda q: pts[q, ax])
                m = _fit_row(pts, idx, ax, pitch)
                if m is None or m["rms"] > 0.6:
                    continue
                m["merged"] = True
                rows[i] = m
                del rows[j]
                changed = True
                break
            if changed:
                break
    return rows


def find_dips(rows):
    """Pairs of parallel rows 7.62 / 15.24 mm apart with the same pitch phase, overlapping along the row by at
    least half the shorter one; chosen greedily by fit (across-row error, phase error, a non-standard pin count
    costs DIP_ODD_COST px), each row in one DIP at most."""
    pairs = []
    for i, r1 in enumerate(rows):
        for j, r2 in enumerate(rows):
            if j <= i or r1["axis"] != r2["axis"] or min(r1["n"], r2["n"]) < DIP_ROW_MIN:
                continue
            p = (r1["p"] + r2["p"]) / 2
            s1 = (r1["a"], r1["a"] + r1["p"] * r1["kmax"])
            s2 = (r2["a"], r2["a"] + r2["p"] * r2["kmax"])
            ov = min(s1[1], s2[1]) - max(s1[0], s2[0])
            if ov < 0.5 * min(s1[1] - s1[0], s2[1] - s2[0]) - 1:
                continue
            mid = (max(s1[0], s2[0]) + min(s1[1], s2[1])) / 2
            across = abs((r2["perp"][0] + r2["perp"][1] * mid) - (r1["perp"][0] + r1["perp"][1] * mid))
            wmm = min(DIP_ROWS_MM, key=lambda w: abs(across - w / geom.MM_PX))
            e_across = abs(across - wmm / geom.MM_PX)
            ph = (r2["a"] - r1["a"]) / p
            e_ph = abs(ph - round(ph)) * p
            if e_across > DIP_ACROSS_TOL_PX or e_ph > DIP_PHASE_TOL_PX:
                continue
            off = int(round(ph))                                  # r2's k = 0 is r1's k = off
            kmin, kmax = min(0, off), max(r1["kmax"], off + r2["kmax"])
            n = int(kmax - kmin + 1)
            if n > max(DIP_SIZES):
                continue
            score = e_across + e_ph + (0 if n in DIP_SIZES else DIP_ODD_COST)
            pairs.append((score, i, j, {"rows": [i, j], "axis": r1["axis"], "row_px": float(across),
                                        "row_mm": float(across * geom.MM_PX), "row_nominal_mm": wmm,
                                        "n_per_row": n, "k_range": [kmin, kmax], "off": off, "hidden": False,
                                        "score": float(score)}))
    dips, used = [], set()
    for score, i, j, d in sorted(pairs, key=lambda t: t[0]):
        if i in used or j in used:
            continue
        dips.append(d)
        used.update((i, j))
    return dips


def _ink_at(g, x, y, r=2):
    xi, yi = int(round(x)), int(round(y))
    if yi - r < 0 or xi - r < 0 or yi + r + 1 > g.shape[0] or xi + r + 1 > g.shape[1]:
        return 0.0
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disc = np.hypot(xx, yy) <= r
    return float((g[yi - r:yi + r + 1, xi - r:xi + r + 1][disc] < mask.SPLIT_INK_CU).mean())


def hidden_rows(g, rows, dips, hole_pts, origin=(0, 0)):
    """A row of >= DIP_ROW_MIN holes not in any DIP whose partner row 7.62 / 15.24 mm away lies under ink (the
    package outline drawn over the pins): >= HIDDEN_FRAC of its positions have ink on the centre and no paper
    round it.  Adds hidden DIPs (rows [i, None])."""
    ox, oy = origin
    pts = np.asarray(hole_pts, float).reshape(-1, 2)
    in_dip = {q for d in dips for q in d["rows"] if q is not None}
    out = []
    for i, r in enumerate(rows):
        if i in in_dip or r["n"] < DIP_ROW_MIN or r["kmax"] + 1 < DIP_ROW_MIN:
            continue
        ax = 0 if r["axis"] == "x" else 1
        best = None
        for wmm in DIP_ROWS_MM:
            for sgn in (-1, 1):
                sh = sgn * wmm / geom.MM_PX
                qs = []
                for k in range(r["kmax"] + 1):
                    q = row_point(r, k)
                    q[1 - ax] += sh
                    qs.append(q)
                ok = vis = 0
                for q in qs:
                    if len(pts) and np.min(np.hypot(*(pts - q).T)) < HIDDEN_NEAR_PX:
                        ok += 1                               # a visible hole there counts as a pin
                        vis += 1
                        continue
                    inked = False
                    for dt in range(-HIDDEN_INK_SLACK_PX, HIDDEN_INK_SLACK_PX + 1):
                        u = list(q)
                        u[1 - ax] += dt
                        if _ink_at(g, u[0] - ox, u[1] - oy) >= 0.5:
                            inked = True
                            break
                    if inked and _not_paper(g, q[0] - ox, q[1] - oy) >= FILL_MIN:
                        ok += 1
                frac = ok / len(qs)
                if vis / len(qs) > HIDDEN_VISIBLE_MAX:
                    continue                                  # that is another visible row, not a hidden one
                if frac >= HIDDEN_FRAC and (best is None or frac > best[0]):
                    best = (frac, wmm, sh)
        if best:
            frac, wmm, sh = best
            out.append({"rows": [i, None], "axis": r["axis"], "row_px": float(abs(sh)), "row_mm": wmm,
                        "row_nominal_mm": wmm, "n_per_row": int(r["kmax"] + 1), "k_range": [0, int(r["kmax"])],
                        "off": 0, "hidden": True, "shift_px": float(sh), "hidden_frac": float(frac)})
    return out


def _not_paper(g, x, y, r=FILL_R_PX):
    xi, yi = int(round(x)), int(round(y))
    if yi - r < 0 or xi - r < 0 or yi + r + 1 > g.shape[0] or xi + r + 1 > g.shape[1]:
        return 0.0
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disc = np.hypot(xx, yy) <= r
    return float((g[yi - r:yi + r + 1, xi - r:xi + r + 1][disc] <= mask.SPLIT_CU_PAPER).mean())


def complete_grids(g, hole_pts, rows, dips, origin=(0, 0)):
    """Grid candidates (global px) at missing DIP pins and interior row gaps where the scan is not paper.
    g is the crop whose top-left is origin."""
    ox, oy = origin
    pts = np.asarray(hole_pts, float).reshape(-1, 2)
    out = []

    def add(q, src, ref):
        allp = np.r_[pts, np.array([[c["x"], c["y"]] for c in out]).reshape(-1, 2)]
        if len(allp) and np.min(np.hypot(*(allp - q).T)) < NEAR_PX:
            return
        fill = _not_paper(g, q[0] - ox, q[1] - oy)
        if fill >= FILL_MIN:
            out.append({"x": float(q[0]), "y": float(q[1]), "class": "grid-candidate", "src": src, "grid": ref,
                        "fill": fill})

    in_dip = set()
    for di, d in enumerate(dips):
        r1 = rows[d["rows"][0]]
        in_dip.update(q for q in d["rows"] if q is not None)
        for k in range(d["k_range"][0], d["k_range"][1] + 1):
            add(np.array(row_point(r1, k)), "dip-grid", f"dip{di}")
            if d["hidden"]:
                q = row_point(r1, k)
                q[0 if r1["axis"] == "y" else 1] += d["shift_px"]
                add(np.array(q), "dip-hidden", f"dip{di}")
            else:
                add(np.array(row_point(rows[d["rows"][1]], k - d["off"])), "dip-grid", f"dip{di}")
    for ri, r in enumerate(rows):
        if ri in in_dip:
            continue
        have = sorted(set(r["k"]))
        for k0, k1 in zip(have[:-1], have[1:]):
            if 1 < k1 - k0 <= ROW_GAP_MAX + 1:                 # short interior gaps only
                for k in range(k0 + 1, k1):
                    add(np.array(row_point(r, k)), "row-gap", f"row{ri}")
    return out


def promote_on_grid(cands, rows):
    """unclear candidates within GRID_SNAP_PX of a row's grid position (inside its range), ring closed -> hole."""
    for c in cands:
        if c["class"] != "unclear" or c["area"] > HOLE_AREA_MAX or c["n_pap"] > 0 or c["n_ink"] >= LETTER_INK_SECT_MIN:
            continue
        for ri, r in enumerate(rows):
            ax = 0 if r["axis"] == "x" else 1
            s = (c["x"], c["y"])[ax]
            k = round((s - r["a"]) / r["p"])
            if not (-1 <= k <= r["kmax"] + 1):
                continue
            q = row_point(r, k)
            if math.hypot(c["x"] - q[0], c["y"] - q[1]) <= GRID_SNAP_PX:
                c["class"], c["why"] = "hole", f"grid row{ri}"
                break
    return cands


def analyse(gray, origin=(0, 0), median=True):
    """One window: grey crop (raw scan grey unless median=False) whose top-left is origin (global px).
    Returns {"frame": "scan_px", "candidates", "rows", "dips", "grid_candidates"}, all in global px."""
    g = cv2.medianBlur(gray, geom.MEDIAN) if median else gray
    cu, ink = mask.copper_mask(g)
    ox, oy = origin
    cands = find_candidates(g, cu, ink)
    for c in cands:
        c["x"] += ox
        c["y"] += oy
    return _grids({"frame": "scan_px", "candidates": cands}, g, origin)


def _grids(res, g, origin):
    cands = res["candidates"]
    hp = [(c["x"], c["y"]) for c in cands if c["class"] == "hole"]
    rows = find_rows(hp)
    promote_on_grid(cands, rows)
    hp = [(c["x"], c["y"]) for c in cands if c["class"] == "hole"]
    rows = merge_rows(find_rows(hp), hp)
    dips = find_dips(rows)
    dips += hidden_rows(g, rows, dips, hp, origin)
    for r in rows:
        r["pts"] = [list(hp[q]) for q in r["idx"]]
    res.update(rows=rows, dips=dips, grid_candidates=complete_grids(g, hp, rows, dips, origin))
    return res


# ---------------------------------------------------------------- full board in overlapping windows

BOARD_BOX = (450, 2160, 4490, 2890)          # spec "Исходные данные"
SCAN_BOX = (430, 2120, 4515, 2910)           # read box: board box plus margin
WIN_W, WIN_H, OVERLAP = 1100, 800, 60


def windows(box=SCAN_BOX, w=WIN_W, h=WIN_H, overlap=OVERLAP):
    x0, y0, x1, y1 = box
    xs = list(range(x0, x1 - overlap, w - overlap)) or [x0]
    ys = list(range(y0, y1 - overlap, h - overlap)) or [y0]
    for y in ys:
        for x in xs:
            yield (x, y, min(x + w, x1), min(y + h, y1))


def analyse_board(gray, box=SCAN_BOX):
    """All candidates on the board: windows with overlap (a candidate belongs to the window whose core holds it),
    then rows / DIPs / grid candidates on the whole set (rows cross window borders)."""
    cands = []
    half = OVERLAP / 2
    for (x0, y0, x1, y1) in windows(box):
        sub = cv2.medianBlur(gray[y0:y1, x0:x1], geom.MEDIAN)
        cu, ink = mask.copper_mask(sub)
        for c in find_candidates(sub, cu, ink):
            gx, gy = c["x"] + x0, c["y"] + y0
            core_x0 = x0 + (half if x0 > box[0] else 0)
            core_y0 = y0 + (half if y0 > box[1] else 0)
            core_x1 = x1 - (half if x1 < box[2] else 0)
            core_y1 = y1 - (half if y1 < box[3] else 0)
            if core_x0 <= gx < core_x1 and core_y0 <= gy < core_y1:
                c["x"], c["y"] = gx, gy
                c["win"] = [x0, y0, x1, y1]
                cands.append(c)
    bx0, by0, bx1, by1 = box
    g = cv2.medianBlur(gray[by0:by1, bx0:bx1], geom.MEDIAN)
    return _grids({"frame": "scan_px", "candidates": cands}, g, (bx0, by0))


# ---------------------------------------------------------------- outline

def _closed_dev(a, b):
    """Two-sided max distance between closed polylines a and b (N, 2) px: points of each to the other's segments."""
    def one(p, q):
        q2 = np.r_[q, q[:1]]
        s0, s1 = q2[:-1], q2[1:]
        d = s1 - s0
        L = np.maximum((d ** 2).sum(1), 1e-12)
        best = np.full(len(p), np.inf)
        for i0 in range(0, len(s0), 512):
            a0, dd, LL = s0[i0:i0 + 512], d[i0:i0 + 512], L[i0:i0 + 512]
            t = np.clip(((p[:, None, :] - a0[None]) * dd[None]).sum(2) / LL[None], 0, 1)
            proj = a0[None] + t[..., None] * dd[None]
            best = np.minimum(best, np.hypot(*(p[:, None, :] - proj).transpose(2, 0, 1)).min(1))
        return best
    return float(max(one(a, b).max(), one(b, a).max()))


def outline_from_mask(m, smooth_px=1.5, tol_px=1.0, simplify_px=0.3):
    """Largest outer contour of a binary mask, smoothed (Gaussian along the contour, sigma halved until the
    two-sided deviation from the raw pixel contour is <= tol_px) and simplified.  Holes and notches are kept as
    they are in the mask.  Returns {"polygon": [[x, y]], "sigma_px", "max_dev_px", "raw_points"}."""
    cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=cv2.contourArea).reshape(-1, 2).astype(float)
    # pixel-edge contour: findContours gives pixel centres of the boundary pixels; shift half a pixel outward
    # is not done (the mask boundary is between pixels; the half-pixel is inside the tolerance and the caller's
    # offset)
    sigma = smooth_px
    from scipy.ndimage import gaussian_filter1d
    while True:
        s = np.c_[gaussian_filter1d(c[:, 0], sigma, mode="wrap"), gaussian_filter1d(c[:, 1], sigma, mode="wrap")] \
            if sigma > 0 else c.copy()
        ap = cv2.approxPolyDP(s.astype(np.float32).reshape(-1, 1, 2), simplify_px, True).reshape(-1, 2).astype(float)
        dev = _closed_dev(c, ap)
        if dev <= tol_px or sigma < 0.1:
            break
        sigma /= 2
    return {"polygon": ap.tolist(), "sigma_px": float(sigma), "max_dev_px": dev, "raw_points": int(len(c))}


SYNTH_SEED = (2700, 2500)        # a point inside the synth board copper (scan px)
OUTLINE_READ_BOX = (380, 2080, 4600, 2960)
OUTLINE_JOIN_PX = 15             # closing that joins the board's copper into one piece
OUTLINE_CLOSE_PX = 20            # closing of the filled piece: bridges dents between outer tracks (< ~5 mm)
OUTLINE_TOL_MM = 0.2
EDGE_MARGIN_MM = 1.0             # board edge beyond the outer copper: not drawn on the scan -> estimate


def _disc(r):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def synth_copper_hull(gray, box=OUTLINE_READ_BOX, seed=SYNTH_SEED):
    """Mask (crop of box) of the synth board's copper envelope: the copper piece holding `seed` (after joining
    neighbours within OUTLINE_JOIN_PX), its enclosed gaps filled (the board-number bay is enclosed by copper and
    falls inside), then closed with a OUTLINE_CLOSE_PX disc.  Switch board, power switch board S1 and the control
    board are separate pieces and drop out.
    Any region (Task C-0, the control board): box is the read box; seed None takes the largest piece in it."""
    x0, y0, x1, y1 = box
    g = cv2.medianBlur(gray[y0:y1, x0:x1], geom.MEDIAN)
    cu, _ = mask.copper_mask(g)
    m = cv2.morphologyEx(cu.astype(np.uint8), cv2.MORPH_CLOSE, _disc(OUTLINE_JOIN_PX // 2))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    if seed is None:
        k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA])) if n > 1 else 0
    else:
        k = lab[seed[1] - y0, seed[0] - x0]
    piece = (lab == k).astype(np.uint8)
    filled = piece.copy()
    ff = np.zeros((filled.shape[0] + 2, filled.shape[1] + 2), np.uint8)
    outside = filled.copy()
    cv2.floodFill(outside, ff, (0, 0), 1)
    filled = piece | (1 - outside)
    pad = OUTLINE_CLOSE_PX + 2
    big = cv2.copyMakeBorder(filled, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
    big = cv2.morphologyEx(big, cv2.MORPH_CLOSE, _disc(OUTLINE_CLOSE_PX))
    return big[pad:-pad, pad:-pad].astype(bool), (x0, y0)


def board_outline(gray, margin_mm=EDGE_MARGIN_MM, box=OUTLINE_READ_BOX, seed=SYNTH_SEED):
    """{"copper_hull": polygon (scan px, smoothed copper envelope, two-sided deviation <= OUTLINE_TOL_MM),
    "edge": hull offset outward by margin_mm (status estimate), ...}.  box / seed: region of another board
    (Task C-0); the defaults are the synth board of Task 3a."""
    from shapely.geometry import Polygon
    hull, (ox, oy) = synth_copper_hull(gray, box=box, seed=seed)
    tol_px = OUTLINE_TOL_MM / geom.MM_PX
    ol = outline_from_mask(hull, smooth_px=2.0, tol_px=tol_px)
    poly = np.array(ol["polygon"]) + [ox, oy]
    P = Polygon(poly)
    edge = P.buffer(margin_mm / geom.MM_PX, join_style=1, resolution=16).simplify(0.3)
    e = np.array(edge.exterior.coords)[:-1]
    bx0, by0, bx1, by1 = P.bounds
    ex0, ey0, ex1, ey1 = edge.bounds
    return {"copper_hull": poly.tolist(), "copper_hull_sigma_px": ol["sigma_px"],
            "copper_hull_max_dev_px": ol["max_dev_px"], "copper_hull_max_dev_mm": ol["max_dev_px"] * geom.MM_PX,
            "copper_hull_bbox_px": [bx0, by0, bx1, by1], "edge": e.tolist(), "edge_bbox_px": [ex0, ey0, ex1, ey1],
            "edge_margin_mm": margin_mm, "hull_area_px": float(P.area)}, hull, (ox, oy)


MOUNT_AREA = (30, 160)           # dark ring pixels of a small drawn ring
MOUNT_SIDE = (8, 15)
MOUNT_CLEAR_PX = (9, 18)         # no other dark pixel in this annulus round the ring (it sits on bare board)


def find_mounting(gray, box=OUTLINE_READ_BOX):
    """Small drawn rings standing alone on bare board (the scan's marks of mounting holes): grey < 200 ring of
    MOUNT_SIDE px with a light centre and an empty annulus round it.  Returns [{x, y, d_out_px, d_in_px}]."""
    x0, y0, x1, y1 = box
    g = cv2.medianBlur(gray[y0:y1, x0:x1], geom.MEDIAN)
    dark = (g < 200).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(dark, connectivity=8)
    out = []
    R = MOUNT_CLEAR_PX[1]
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
    d = np.hypot(xx, yy)
    ann = (d >= MOUNT_CLEAR_PX[0]) & (d <= MOUNT_CLEAR_PX[1])
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if not (MOUNT_AREA[0] <= a <= MOUNT_AREA[1] and MOUNT_SIDE[0] <= w <= MOUNT_SIDE[1]
                and MOUNT_SIDE[0] <= h <= MOUNT_SIDE[1]):
            continue
        cx, cy = x + w / 2 - 0.5, y + h / 2 - 0.5        # ring: centre of its box (centroid is biased by gaps)
        xi, yi = int(round(cx)), int(round(cy))
        if yi - R < 0 or xi - R < 0 or yi + R + 1 > g.shape[0] or xi + R + 1 > g.shape[1]:
            continue
        if g[yi, xi] < 200:
            continue                                      # filled dot, not a ring
        win = dark[yi - R:yi + R + 1, xi - R:xi + R + 1]
        if win[ann].mean() > 0.02:
            continue
        ring = lab[y:y + h, x:x + w] == i
        inner = (~ring) & (g[y:y + h, x:x + w] >= 200)
        # inner: light pixels enclosed by the ring (not connected to the box border)
        ni, li = cv2.connectedComponents(inner.astype(np.uint8), connectivity=4)
        border = set(np.unique(np.r_[li[0], li[-1], li[:, 0], li[:, -1]]))
        a_in = sum(int((li == k).sum()) for k in range(1, ni) if k not in border)
        out.append({"x": float(cx + x0), "y": float(cy + y0), "d_out_px": float((w + h) / 2),
                    "d_in_px": float(2 * math.sqrt(a_in / math.pi)) if a_in else 0.0, "ring_px": int(a)})
    return out


def _poly_contains(poly, x, y):
    return cv2.pointPolygonTest(np.asarray(poly, np.float32), (float(x), float(y)), False) >= 0


def scale_from_rows(rows, dips, min_n=5, max_rms=0.5):
    """Scale from the 2.54 mm pin rows of DIPs (visible rows with >= min_n holes, rms <= max_rms): per row pitch p
    (px per 2.54 mm), mm/px = 2.54 / p; per axis the span^2-weighted mean (long bases weigh most).  Visible DIP
    pairs give the across distance (7.62 / 15.24 mm) for the other axis.  Every other row with >= min_n holes is
    listed with the nearer of the 2.54 / 2.50 mm pitch hypotheses and its residual."""
    in_dip = {q: i for i, d in enumerate(dips) for q in d["rows"] if q is not None}
    use, other = [], []
    p254, p250 = 2.54 / geom.MM_PX, 2.50 / geom.MM_PX
    for i, r in enumerate(rows):
        if r["n"] < min_n:
            continue
        span = r["kmax"]
        q = {"row": i, "axis": r["axis"], "n": r["n"], "positions": r["kmax"] + 1, "span_pitches": span,
             "p_px": r["p"], "rms_px": r["rms"], "length_px": r["p"] * span, "first_px": r["pts"][0],
             "last_px": r["pts"][-1], "dip": in_dip.get(i)}
        if i in in_dip and r["rms"] <= max_rms:
            q.update(mm_per_px=2.54 / r["p"], length_nominal_mm=2.54 * span)
            use.append(q)
        else:
            hyp = 2.54 if abs(r["p"] - p254) <= abs(r["p"] - p250) else 2.50
            q.update(pitch_hypothesis_mm=hyp, pitch_mm_at_MM_PX=r["p"] * geom.MM_PX,
                     residual_px_per_pitch=r["p"] - hyp / geom.MM_PX,
                     residual_mm_over_row=(r["p"] - hyp / geom.MM_PX) * span * geom.MM_PX)
            other.append(q)
    out = {}
    for ax in ("x", "y"):
        u = [q for q in use if q["axis"] == ax]
        if not u:
            continue
        w = np.array([q["span_pitches"] ** 2 for q in u], float)
        p = np.array([q["p_px"] for q in u])
        pm = float((w * p).sum() / w.sum())
        sd = float(np.sqrt((w * (p - pm) ** 2).sum() / w.sum()))
        out[ax] = {"p_px": pm, "mm_per_px": 2.54 / pm, "px_per_mm": pm / 2.54, "weighted_sd_px": sd,
                   "rows": [q["row"] for q in u], "rel_to_MM_PX": (2.54 / pm) / geom.MM_PX - 1}
    across = [{"dip": i, "axis_across": "y" if d["axis"] == "x" else "x", "nominal_mm": d["row_nominal_mm"],
               "px": d["row_px"], "mm_per_px": d["row_nominal_mm"] / d["row_px"],
               "rel_to_MM_PX": d["row_nominal_mm"] / d["row_px"] / geom.MM_PX - 1}
              for i, d in enumerate(dips) if not d["hidden"]
              and all(rows[q]["rms"] <= max_rms and rows[q]["n"] >= DIP_ROW_MIN for q in d["rows"])]
    return {"rows": use, "other_rows": other, "axes": out, "dip_across": across}


MOUNT_CLEAR_MM = 4.0             # board round a mounting hole: screw head / boss (estimate)
EDGE_BAY_CLOSE_PX = 320          # horizontal closing: a dip in the top or bottom copper line narrower than this
                                 # (the board-number bay, ~29 mm) is board, not a cut-out
EDGE_STEP_PX = 25                # top / bottom runs: variation within a run up to this is one straight edge
EDGE_RUN_MIN_PX = 40             # a step shorter than this along x merges into its neighbour
EDGE_CORNER_MM = 1.0             # corner radius (estimate)
EDGE_END_RUN_PX = 120


def _runs(v, outward, step=EDGE_STEP_PX, wmin=EDGE_RUN_MIN_PX):
    """Piecewise-constant cover of v (one value per column): runs of near-equal values, each set to its outward
    extreme (outward = min for the top edge, max for the bottom); short runs merge into the more outward
    neighbour.  Returns [[x_start, x_end, value]] (x_end exclusive)."""
    runs = []
    i, n = 0, len(v)
    while i < n:
        j, lo, hi = i + 1, v[i], v[i]
        while j < n and max(hi, v[j]) - min(lo, v[j]) <= step:
            lo, hi = min(lo, v[j]), max(hi, v[j])
            j += 1
        runs.append([i, j, outward(lo, hi)])
        i = j
    changed = True
    while changed and len(runs) > 1:
        changed = False
        for k, (a, b, val) in enumerate(runs):
            if b - a >= wmin:
                continue
            nb = [q for q in (k - 1, k + 1) if 0 <= q < len(runs)]
            # into the more outward neighbour: the step moves over the short run, its columns stay covered
            q = min(nb, key=lambda t: (outward(runs[t][2], -1e9) != runs[t][2], 0)) if len(nb) == 1 else \
                (nb[0] if outward(runs[nb[0]][2], runs[nb[1]][2]) == runs[nb[0]][2] else nb[1])
            lo, hi = sorted((q, k))
            runs[lo] = [runs[lo][0], runs[hi][1], outward(runs[lo][2], runs[hi][2])]
            del runs[hi]
            changed = True
            break
    # an end run narrower than EDGE_END_RUN_PX is the rounded corner of the outer track, not a step
    while len(runs) > 1 and runs[0][1] - runs[0][0] < EDGE_END_RUN_PX:
        runs[1] = [runs[0][0], runs[1][1], outward(runs[0][2], runs[1][2])]
        del runs[0]
    while len(runs) > 1 and runs[-1][1] - runs[-1][0] < EDGE_END_RUN_PX:
        runs[-2] = [runs[-2][0], runs[-1][1], outward(runs[-2][2], runs[-1][2])]
        del runs[-1]
    # neighbouring runs within `step` of each other: one straight edge
    out = [runs[0]]
    for r in runs[1:]:
        if abs(r[2] - out[-1][2]) <= step:
            out[-1] = [out[-1][0], r[1], outward(out[-1][2], r[2])]
        else:
            out.append(r)
    return out


def board_edge(hull, origin, mounts, margin_mm=EDGE_MARGIN_MM):
    """Estimated board edge (scan px): the copper envelope plus the mounting holes' clearance discs, dips in the
    top / bottom line narrower than EDGE_BAY_CLOSE_PX filled, grown by margin_mm, then covered by straight
    horizontal runs joined by vertical steps (Roland's boards are cut with straight edges), corners rounded
    EDGE_CORNER_MM.  Cut-outs and tabs wider than EDGE_RUN_MIN_PX stay.  Returns (polygon, runs)."""
    from shapely.geometry import Polygon
    ox, oy = origin
    M = hull.astype(np.uint8).copy()
    rc = int(round(MOUNT_CLEAR_MM / geom.MM_PX))
    for q in mounts:
        cv2.circle(M, (int(round(q["x"] - ox)), int(round(q["y"] - oy))), rc, 1, -1)
    pad = EDGE_BAY_CLOSE_PX
    big = cv2.copyMakeBorder(M, 0, 0, pad, pad, cv2.BORDER_CONSTANT, value=0)
    big = cv2.morphologyEx(big, cv2.MORPH_CLOSE, np.ones((1, EDGE_BAY_CLOSE_PX), np.uint8))
    M = big[:, pad:-pad]
    mpx = int(round(margin_mm / geom.MM_PX))
    M = cv2.dilate(M, _disc(mpx))
    cols = np.nonzero(M.any(0))[0]
    x0, x1 = int(cols.min()), int(cols.max()) + 1
    top = np.array([np.nonzero(M[:, x])[0].min() for x in range(x0, x1)], float)
    bot = np.array([np.nonzero(M[:, x])[0].max() + 1 for x in range(x0, x1)], float)
    rt = _runs(top, lambda a, b: min(a, b))
    rb = _runs(bot, lambda a, b: max(a, b))
    pts = []
    for a, b, y in rt:
        pts += [(x0 + a, y), (x0 + b, y)]
    for a, b, y in reversed(rb):
        pts += [(x0 + b, y), (x0 + a, y)]
    P = Polygon(pts).buffer(0)
    r = EDGE_CORNER_MM / geom.MM_PX
    P = P.buffer(r, join_style=1, resolution=8).buffer(-2 * r, join_style=1, resolution=8) \
         .buffer(r, join_style=1, resolution=8)
    e = np.array(P.exterior.coords)[:-1] + [ox, oy]
    runs = {"top": [[x0 + a + ox, x0 + b + ox, y + oy] for a, b, y in rt],
            "bottom": [[x0 + a + ox, x0 + b + ox, y + oy] for a, b, y in rb]}
    return e, runs


# ---------------------------------------------------------------- full run: work/holes.json, work/scale.json, data/outline.json

def _mm(p):
    return [float(p[0] * geom.MM_PX), float(p[1] * geom.MM_PX)]


def _where(x, y, edge):
    if _poly_contains(edge, x, y):
        return "synth"
    if y < 2140:
        return "control"
    if x > 3300 and y > 2690:
        return "switch"
    if x < 860 and y < 2420:
        return "power-switch"
    return "outside"


def _match_reva(mounts_mm, reva_holes):
    """Rough look-up only: the translation (anchor pair) that best maps the Roland mounting holes onto Rev-A
    H1-H7 (Rev-A moved things, so residuals of several mm are expected)."""
    if not reva_holes or not mounts_mm:
        return None
    H = np.array([[h["x"], h["y"]] for h in reva_holes])
    M = np.array(mounts_mm)
    best = None
    for i in range(len(M)):
        for j in range(len(H)):
            t = H[j] - M[i]
            d = np.hypot(*((M + t)[:, None, :] - H[None]).transpose(2, 0, 1))
            cost = d.min(1).mean()
            if best is None or cost < best[0]:
                best = (cost, t, d)
    cost, t, d = best
    pairs = []
    for i in range(len(M)):
        j = int(d[i].argmin())
        pairs.append({"ref": reva_holes[j]["ref"], "residual_mm": float(d[i, j])})
    return {"translation_mm": t.tolist(), "mean_residual_mm": float(cost), "pairs": pairs}


def run(out_work=None, out_data=None, images=True):
    import json
    import pathlib
    synth = pathlib.Path(__file__).resolve().parents[1]
    out_work = pathlib.Path(out_work or synth / "work")
    out_data = pathlib.Path(out_data or synth / "data")
    gray = geom.load_scan()
    res = analyse_board(gray)
    ol, hull, origin = board_outline(gray)
    mounts_all = find_mounting(gray)
    hp = np.asarray(ol["copper_hull"], np.float32)
    mounts = [q for q in mounts_all if cv2.pointPolygonTest(hp, (q["x"], q["y"]), True) > -60]
    edge, runs = board_edge(hull, origin, mounts)
    edge_l = edge.tolist()

    cands = res["candidates"]
    for c in cands:
        if any(math.hypot(c["x"] - q["x"], c["y"] - q["y"]) < 4 for q in mounts_all):
            c["class"], c["why"] = "hole", "mounting ring"
        c["board"] = _where(c["x"], c["y"], edge_l)
        c["id"] = f"c{int(round(c['x'])):04d}_{int(round(c['y'])):04d}"
        c["mm"] = _mm((c["x"], c["y"]))
        c.pop("win", None)
    for g in res["grid_candidates"]:
        g["board"] = _where(g["x"], g["y"], edge_l)
        g["id"] = f"g{int(round(g['x'])):04d}_{int(round(g['y'])):04d}"
        g["mm"] = _mm((g["x"], g["y"]))
    import collections
    count = collections.Counter(c["class"] for c in cands)
    count_board = collections.Counter((c["board"], c["class"]) for c in cands)
    rows_out = [{k: v for k, v in r.items() if k != "idx"} for r in res["rows"]]
    holes_json = {
        "frame": "scan_px", "mm_per_px_nominal": geom.MM_PX, "scan": str(geom.SCAN.relative_to(geom.REPO)),
        "scan_sha256": geom.SCAN_SHA256, "box": list(SCAN_BOX), "windows": [list(w) for w in windows()],
        "classes": {"hole": "отверстие", "letter": "буква (надписи и линии краски)", "halftone": "растр (зерно печати меди)",
                    "unclear": "неясно"},
        "counts": dict(count), "counts_by_board": {f"{b}/{k}": v for (b, k), v in sorted(count_board.items())},
        "candidates": sorted(cands, key=lambda c: (c["x"], c["y"])),
        "grid_candidates": res["grid_candidates"], "rows": rows_out, "dips": res["dips"],
        "note": "grid_candidates are only candidates for Task 5b (matched against footprints there), not holes",
    }
    sc_ = scale_from_rows(res["rows"], res["dips"])
    # long bases: the 80C49 rows and the DIP-16 rows (visible rows of the DIPs)
    bases = []
    for i, d in enumerate(res["dips"]):
        for q in d["rows"]:
            if q is None:
                continue
            r = res["rows"][q]
            bases.append({"dip": i, "row": q, "axis": r["axis"], "n_visible": r["n"], "positions": r["kmax"] + 1,
                          "n_per_row": d["n_per_row"], "hidden_partner": d["hidden"], "p_px": r["p"], "rms_px": r["rms"],
                          "span_px": r["p"] * r["kmax"], "span_nominal_mm": 2.54 * r["kmax"],
                          "mm_per_px": 2.54 / r["p"], "first_px": r["pts"][0], "last_px": r["pts"][-1]})
    hb = ol["copper_hull_bbox_px"]
    eb = np.array(edge).min(0).tolist() + np.array(edge).max(0).tolist()
    wp = synth / "data" / "wire_pads.json"
    scale_json = {
        "frame": "scan_px", "mm_per_px_nominal": geom.MM_PX, "scan_sha256": geom.SCAN_SHA256,
        "axes": sc_["axes"], "rows": sc_["rows"], "other_rows": sc_["other_rows"], "dip_across": sc_["dip_across"],
        "dip_rows": bases,
        "outline": {"copper_hull_px": [hb[2] - hb[0], hb[3] - hb[1]],
                    "copper_hull_mm_nominal": [(hb[2] - hb[0]) * geom.MM_PX, (hb[3] - hb[1]) * geom.MM_PX],
                    "edge_px": [eb[2] - eb[0], eb[3] - eb[1]],
                    "edge_mm_nominal": [(eb[2] - eb[0]) * geom.MM_PX, (eb[3] - eb[1]) * geom.MM_PX],
                    "note": "no reference length for the outline: not an independent scale base"},
        "wire_pads_1_92": ({"status": "pending", "note": "data/wire_pads.json (Task 3b) not present; Task 4 fits it"}
                           if not wp.exists() else {"status": "present", "file": str(wp.relative_to(geom.REPO))}),
    }
    reva = synth / "work" / "reva.json"
    reva_holes = json.loads(reva.read_text())["holes"] if reva.exists() else []
    mounts = sorted(mounts, key=lambda q: (q["x"], q["y"]))
    m_out = []
    for k, q in enumerate(mounts, 1):
        m_out.append({"id": f"MH{k}", "x": q["x"], "y": q["y"], "mm": _mm((q["x"], q["y"])),
                      "drawn_ring_d_out_mm": q["d_out_px"] * geom.MM_PX, "drawn_ring_d_in_mm": q["d_in_px"] * geom.MM_PX,
                      "center_status": "скан", "d_mm": 3.2, "d_status": "оценка",
                      "d_source": ("скан даёт только знак (кольцо ~1.3 мм) — не диаметр; 3.2 мм под винт 3 мм "
                                   "(service manual: винты 3×10 мм при разборке/сборке, без привязки к плате), как H1–H7 Rev-A")})
    look = _match_reva([m["mm"] for m in m_out], reva_holes)
    outline_json = {
        "frame": "scan_px", "mm_per_px_nominal": geom.MM_PX, "scan": str(geom.SCAN.relative_to(geom.REPO)),
        "scan_sha256": geom.SCAN_SHA256,
        "copper_hull": {"polygon": ol["copper_hull"], "status": "скан",
                        "what": "огибающая меди synth board (сглаженная), вырезы и выступы сохранены",
                        "max_dev_px": ol["copper_hull_max_dev_px"], "max_dev_mm": ol["copper_hull_max_dev_mm"],
                        "tol_mm": OUTLINE_TOL_MM, "sigma_px": ol["copper_hull_sigma_px"], "bbox_px": hb},
        "edge": {"polygon": edge_l, "status": "оценка",
                 "what": ("край платы на скане не нарисован: огибающая меди + отступ, крепёж с запасом, прямые "
                          "участки (шаги по x), углы скруглены"),
                 "margin_mm": EDGE_MARGIN_MM, "mount_clear_mm": MOUNT_CLEAR_MM, "corner_mm": EDGE_CORNER_MM,
                 "bay_close_px": EDGE_BAY_CLOSE_PX, "runs": runs, "bbox_px": eb},
        "mounting_holes": m_out,
        "other_rings": [{"x": q["x"], "y": q["y"], "where": _where(q["x"], q["y"], edge_l)}
                        for q in mounts_all if q not in mounts],
        "reva_lookup": look,
        "decisions": [
            "Бухта с надписью 052H398-2 / SH-101 SYNTH BOARD — часть платы (заполнена горизонтальным закрытием).",
            "Кольца вне synth board (плата S1, switch board) в крепёж не входят.",
        ],
    }
    out_work.mkdir(parents=True, exist_ok=True)
    out_data.mkdir(parents=True, exist_ok=True)

    def dump(obj, path):
        def conv(o):
            if isinstance(o, (np.integer,)):
                return int(o)
            if isinstance(o, (np.floating,)):
                return float(o)
            if isinstance(o, np.ndarray):
                return o.tolist()
            if isinstance(o, tuple):
                return list(o)
            raise TypeError(type(o))
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=conv))
    dump(holes_json, out_work / "holes.json")
    dump(scale_json, out_work / "scale.json")
    dump(outline_json, out_data / "outline.json")
    if images:
        overlay(gray, holes_json, outline_json, out_work)
    return holes_json, scale_json, outline_json


COLORS = {"hole": (0, 170, 0), "letter": (255, 80, 0), "halftone": (255, 0, 255), "unclear": (0, 0, 255),
          "grid-candidate": (0, 200, 255)}


def overlay(gray, hj, oj, out_dir):
    """Class-coloured marks on the scan: green hole, blue letter, magenta halftone, red unclear, orange grid
    candidate; rows thin orange; copper hull green, estimated edge red; mounting holes blue rings."""
    x0, y0, x1, y1 = OUTLINE_READ_BOX
    img = cv2.cvtColor(gray[y0:y1, x0:x1], cv2.COLOR_GRAY2BGR)
    for r in hj["rows"]:
        p0, p1 = row_point(r, 0), row_point(r, r["kmax"])
        cv2.line(img, (int(p0[0] - x0), int(p0[1] - y0)), (int(p1[0] - x0), int(p1[1] - y0)), (0, 140, 255), 1)
    cv2.polylines(img, [(np.array(oj["copper_hull"]["polygon"]) - [x0, y0]).astype(np.int32)], True, (0, 160, 0), 2)
    cv2.polylines(img, [(np.array(oj["edge"]["polygon"]) - [x0, y0]).astype(np.int32)], True, (0, 0, 230), 2)
    for c in hj["candidates"] + hj["grid_candidates"]:
        cv2.circle(img, (int(round(c["x"] - x0)), int(round(c["y"] - y0))), 5, COLORS[c["class"]], 2)
    for m in oj["mounting_holes"]:
        cx, cy = int(round(m["x"] - x0)), int(round(m["y"] - y0))
        cv2.circle(img, (cx, cy), int(round(m["d_mm"] / 2 / geom.MM_PX)), (255, 0, 0), 2)
        cv2.putText(img, m["id"], (cx + 16, cy - 8), 0, 0.6, (255, 0, 0), 2)
    cv2.imwrite(str(out_dir / "holes-overlay-full.png"), cv2.resize(img, None, fx=0.35, fy=0.35, interpolation=cv2.INTER_AREA))
    w = img.shape[1]
    for i, a in enumerate(range(0, w, 1100)):
        cv2.imwrite(str(out_dir / f"holes-overlay-{i + 1}.png"), img[:, a:min(w, a + 1150)])


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Task 3a: holes, DIP grids, scale, outline and mounting holes on the scan")
    ap.add_argument("--no-images", action="store_true")
    a = ap.parse_args()
    hj, sj, oj = run(images=not a.no_images)
    print("candidates", len(hj["candidates"]), hj["counts"], "grid", len(hj["grid_candidates"]))
    print("scale", {k: round(v["mm_per_px"], 6) for k, v in sj["axes"].items()})
    print("mounting", len(oj["mounting_holes"]), "hull dev mm", round(oj["copper_hull"]["max_dev_mm"], 3))
