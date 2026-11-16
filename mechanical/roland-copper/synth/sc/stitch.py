"""Task 12b: a track continues through a line of ink drawn over it (stitch), for any region.  Frame: scan px.

Why: rc.join (Task 8) joins skeleton tips.  At a zigzag, a label or an outline the pieces of a cut track are short
(1-1.5 mm at 0.6-0.7 mm width), the skeleton tip veers into the acute corner of the slanted cut and the end-end rule
reads a lateral offset of 0.4-0.6 mm (> w/2) between ends that continue each other on the scan
(work/task-12b/diag-r109.txt).  Here the cut is read from the copper edges themselves.

face        the copper pixels of one copper component that touch one ink body (8-connected occluder: not copper, not
            paper) through a 4-neighbour, split into 8-connected runs.  A face with fewer than FACE_MIN_PX pixels is
            left out.
axis        at a face: the local direction of its track from the normals of the copper's paper edges within
            DIR_R_MM of the face (structure tensor of the gradient of the smoothed component; the track axis is the
            eigenvector across the dominant normal).  Coherence (l1 - l2) / (l1 + l2) < COHERENCE_MIN (a blob, a pad,
            a corner) -> no axis, the face is not used.  The axis points out of the copper through the face: per face
            pixel p, the component's copper is at p - OUT_PROBE_PX u and not at p + OUT_PROBE_PX u; the sign with
            more such pixels wins, and when fewer than OUT_COS_MIN of the face pixels vote for it (an ink line along
            a track side: copper ahead and behind) the face is not used.
width       median of the copper runs across the axis at stations 1 .. DIR_R_MM behind the face centre (a run that
            reaches WIDTH_MAX_MM is a pour or a pad: the face is not used).
pair        faces A, B of DIFFERENT copper components on the SAME ink body, with
              gap      |B - A| (face centre to face centre) <= GAP_MAX_MM;
              direction  angle(u_A, -u_B) <= DIR_MAX_DEG (the same direction on both sides);
              faces    each face cut to the other track's band (|offset from the mean axis u = unit(u_A - u_B)|
                       <= its width / 2 + 1 px): a face that widens into a bend or a junction keeps only the part
                       facing the other track; the face centres below are those of the cut faces;
              ahead    (B - A) . u > 0;
              lateral  |(B - A) x u| <= LAT_MAX_FRAC * min(w) + LAT_PX (1 px of quantisation);
              width    |w_A - w_B| <= the step of the width set at min(w) (sc.fit.WIDTH_SET_MM) + WIDTH_TOL_PX;
              band     in the band of half-width min(w)/2 - 1 px around A-B: paper <= PAPER_MAX_PX, no copper of a
                       third component except specks wholly inside the band grown by 2 px;
              line     the ink beside the track (at lateral offsets min(w)/2 + 1 .. + 3 px on either side, along the
                       pair direction through the gap) is as long as the gap: gap - 1 px <= the longest such ink run +
                       INK_SLACK_PX.  So the gap is exactly the width of an ink line that is also seen on paper beside
                       the track; a gap that only paper or a blob confined to the track explains is not stitched.
            score = direction / DIR_MAX + lateral / its limit + |dw| / tolerance (lower is better);
            greedy by score, every face in at most one stitch.
stroke      the convex hull of the two faces' pixels within min(w)/2 + 1 px of the pair axis, drawn over non-paper
            pixels only (a stitch never paints paper).
passes      the pairs are found again on copper | stitches until a pass adds none (at most PASSES): a sliver
            between two cuts in a row gets an axis once it is stitched to its track.
vetoes      curation "no_joins" {"at": [x, y]} also vetoes a stitch whose segment passes within max(the veto
            tolerance, min(w) / 2 + 2 px) of "at" (a vetoed rc.join joint and a stitch of the same two pieces have
            different end points: skeleton tips and face centres).  A stitch over a piece kept as ink by hand
            (curation "pieces_ink") is vetoed as well.
"""
import math

import cv2
import numpy as np
from scipy import ndimage as ndi

from . import geom

K = geom.MM_PX
FACE_MIN_PX = 3
DIR_R_MM = 1.2
COHERENCE_MIN = 0.5
OUT_COS_MIN = 0.5
OUT_PROBE_PX = 2.0
WIDTH_MAX_MM = 2.2
GAP_MAX_MM = 2.5
DIR_MAX_DEG = 40.0
LAT_MAX_FRAC = 0.35
LAT_PX = 1.0
WIDTH_TOL_PX = 2.0
PAPER_MAX_PX = 2
INK_SLACK_PX = 2.0
PASSES = 3
GLYPH_DIR_DEG = 10.0
GLYPH_GAP_MM = 1.6
WIDTH_SET_MM = (0.4, 0.5, 0.6, 0.8, 1.0, 1.27, 1.5, 2.0)   # = sc.fit.WIDTH_SET_MM (tests check)

PARAMS = {"stitch_face_min_px": FACE_MIN_PX, "stitch_dir_r_mm": DIR_R_MM, "stitch_coherence_min": COHERENCE_MIN,
          "stitch_out_cos_min": OUT_COS_MIN, "stitch_out_probe_px": OUT_PROBE_PX, "stitch_width_max_mm": WIDTH_MAX_MM, "stitch_gap_max_mm": GAP_MAX_MM,
          "stitch_dir_max_deg": DIR_MAX_DEG, "stitch_lat_max_frac": LAT_MAX_FRAC, "stitch_lat_px": LAT_PX,
          "stitch_width_tol_px": WIDTH_TOL_PX, "stitch_paper_max_px": PAPER_MAX_PX,
          "stitch_ink_slack_px": INK_SLACK_PX, "stitch_passes": PASSES, "stitch_glyph_dir_deg": GLYPH_DIR_DEG,
          "stitch_glyph_gap_mm": GLYPH_GAP_MM}


def width_step(w_mm):
    """Step of the width set at w (the gap to the next set value above the set value nearest w)."""
    s = WIDTH_SET_MM
    i = min(range(len(s)), key=lambda k: abs(s[k] - w_mm))
    if i + 1 < len(s):
        return s[i + 1] - s[i]
    return s[i] - s[i - 1]


def _angle(u, v):
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u, v))))))


def faces(cu, occ, lab=None):
    """[{"comp", "occ", "px": (N, 2) xy}] faces of copper components on occluder bodies (module docstring)."""
    from skimage.measure import label as sklabel
    if lab is None:
        _, lab = cv2.connectedComponents(cu.astype(np.uint8), connectivity=8)
    _, olab = cv2.connectedComponents(occ.astype(np.uint8), connectivity=8)
    H, W = cu.shape
    nb = np.zeros((H, W), np.int32)
    for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
        sh = np.zeros_like(olab)
        ys = slice(max(dy, 0), H + min(dy, 0))
        yd = slice(max(-dy, 0), H + min(-dy, 0))
        xs = slice(max(dx, 0), W + min(dx, 0))
        xd = slice(max(-dx, 0), W + min(-dx, 0))
        sh[yd, xd] = olab[ys, xs]
        nb = np.where((nb == 0) & (sh > 0), sh, nb)
    fm = cu & (nb > 0)
    key = np.zeros((H, W), np.int64)
    key[fm] = lab[fm].astype(np.int64) * (int(olab.max()) + 1) + nb[fm]
    fl = sklabel(key, background=0, connectivity=2)
    out = []
    for i, sl in enumerate(ndi.find_objects(fl), 1):
        if sl is None:
            continue
        ys, xs = np.nonzero(fl[sl] == i)
        if len(ys) < FACE_MIN_PX:
            continue
        ys, xs = ys + sl[0].start, xs + sl[1].start
        out.append({"comp": int(lab[ys[0], xs[0]]), "occ": int(nb[ys[0], xs[0]]),
                    "px": np.stack([xs, ys], 1).astype(float)})
    return out, olab


def _run(lab, c, q, n, wmax):
    """Copper run of component c across direction n through q: (length px, centre point) or None."""
    H, W = lab.shape
    x, y = int(round(q[0])), int(round(q[1]))
    if not (0 <= x < W and 0 <= y < H) or lab[y, x] != c:
        return None
    ext = []
    for sgn in (1, -1):
        t = 0.0
        while t < wmax:
            p = q + sgn * (t + 0.5) * n
            xi, yi = int(round(p[0])), int(round(p[1]))
            if not (0 <= xi < W and 0 <= yi < H) or lab[yi, xi] != c:
                break
            t += 0.5
        ext.append(t)
    if sum(ext) >= wmax:
        return float(sum(ext)), q
    return float(sum(ext)) + 1.0, q + (ext[0] - ext[1]) / 2 * n


def face_geometry(f, lab, paper, grad):
    """Adds "c" (centre), "u" (outward axis), "w_px", "coh" to a face, or returns None (module docstring)."""
    c = f["comp"]
    P = f["px"]
    pc = P.mean(0)
    R = DIR_R_MM / K
    H, W = lab.shape
    x0, y0 = max(int(pc[0] - R - 2), 0), max(int(pc[1] - R - 2), 0)
    x1, y1 = min(int(pc[0] + R + 3), W), min(int(pc[1] + R + 3), H)
    L = lab[y0:y1, x0:x1] == c
    ys, xs = np.mgrid[y0:y1, x0:x1]
    near = L & (np.hypot(xs - pc[0], ys - pc[1]) <= R)
    if near.sum() < 6:
        return None
    # paper edges of the component near the face
    pap = paper[y0:y1, x0:x1]
    padj = np.zeros_like(L)
    padj[1:, :] |= pap[:-1, :]
    padj[:-1, :] |= pap[1:, :]
    padj[:, 1:] |= pap[:, :-1]
    padj[:, :-1] |= pap[:, 1:]
    edge = near & padj
    gx, gy = grad[0][y0:y1, x0:x1][edge], grad[1][y0:y1, x0:x1][edge]
    if len(gx) < 4:
        return None
    T = np.array([[np.sum(gx * gx), np.sum(gx * gy)], [np.sum(gx * gy), np.sum(gy * gy)]])
    ev, V = np.linalg.eigh(T)
    if ev[1] <= 0:
        return None
    coh = float((ev[1] - ev[0]) / (ev[1] + ev[0]))
    u = V[:, 0]                                    # across the dominant normal = along the track
    # outward sign by the face pixels: copper of the component behind (p - OUT_PROBE_PX u), not ahead
    def _c(q):
        xi, yi = np.round(q[:, 0]).astype(int), np.round(q[:, 1]).astype(int)
        ok = (xi >= 0) & (yi >= 0) & (xi < W) & (yi < H)
        r = np.zeros(len(q), bool)
        r[ok] = lab[yi[ok], xi[ok]] == c
        return r
    ahead, behind = _c(P + OUT_PROBE_PX * u), _c(P - OUT_PROBE_PX * u)
    fwd, back = int(np.sum(behind & ~ahead)), int(np.sum(ahead & ~behind))
    if back > fwd:
        u = -u
    cos = max(fwd, back) / len(P)
    if coh < COHERENCE_MIN or cos < OUT_COS_MIN:
        return None
    n = np.array([-u[1], u[0]])
    wmax = WIDTH_MAX_MM / K
    runs = []
    for s in np.arange(1.5, R + 1e-9, 1.0):
        r = _run(lab, c, pc - s * u, n, wmax)
        if r is not None:
            runs.append(r[0])
    if len(runs) < 2:
        return None
    w = float(np.median(runs))
    if w >= wmax:
        return None
    return dict(f, c=pc, u=u, w_px=w, coh=coh, out_cos=cos)


def _band(shape, a, b, hw):
    """Pixels (ys, xs) of the band of half-width hw around a-b, and their (t, s) coordinates."""
    d = b - a
    L = math.hypot(*d)
    u = d / L
    n = np.array([-u[1], u[0]])
    corners = np.array([a + n * hw, a - n * hw, b + n * hw, b - n * hw])
    x0, y0 = np.floor(corners.min(0)).astype(int)
    x1, y1 = np.ceil(corners.max(0)).astype(int)
    H, W = shape
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, W - 1), min(y1, H - 1)
    ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1]
    rx, ry = xs - a[0], ys - a[1]
    t, s = rx * u[0] + ry * u[1], rx * n[0] + ry * n[1]
    inb = (t >= 0) & (t <= L) & (np.abs(s) <= hw)
    return ys[inb], xs[inb]


def ink_beside(occ_body, a, b, hw):
    """Longest run of the ink body along a-b at lateral offsets hw + 1 .. hw + 3 px on either side (px)."""
    d = b - a
    L = math.hypot(*d)
    u = d / L
    n = np.array([-u[1], u[0]])
    H, W = occ_body.shape
    best = 0.0
    ts = np.arange(-L - 4.0, 2 * L + 4.0 + 1e-9, 0.5)
    for off in (1.0, 2.0, 3.0):
        for sgn in (1, -1):
            p = a[None, :] + (sgn * (hw + off)) * n[None, :] + ts[:, None] * u[None, :]
            xi, yi = np.round(p[:, 0]).astype(int), np.round(p[:, 1]).astype(int)
            ok = (xi >= 0) & (yi >= 0) & (xi < W) & (yi < H)
            on = np.zeros(len(ts), bool)
            on[ok] = occ_body[yi[ok], xi[ok]]
            # the run that covers the middle of the gap (t = L / 2) or the nearest run within the gap
            mid = int(np.argmin(np.abs(ts - L / 2)))
            if not on[max(mid - int(L), 0):mid + int(L) + 1].any():
                continue
            # runs
            idx = np.flatnonzero(np.diff(np.r_[0, on.astype(np.int8), 0]))
            for s0, s1 in zip(idx[::2], idx[1::2]):
                lo, hi = ts[s0], ts[s1 - 1]
                if hi >= -1.0 and lo <= L + 1.0:
                    best = max(best, hi - lo + 0.5)
    return best


def _seg_dist(q, a, b):
    d = b - a
    L2 = float(d @ d)
    t = 0.0 if L2 < 1e-12 else min(max(float((q - a) @ d) / L2, 0.0), 1.0)
    return math.hypot(*(q - (a + t * d)))


def _restrict(P, c, u, hw):
    """Face pixels within hw of the line through c along u."""
    n = np.array([-u[1], u[0]])
    return P[np.abs((P - c) @ n) <= hw]


def pair_check(A, B, lab, paper, olab, area):
    """(ok, record) of a face pair (module docstring).  record["ca"], ["cb"]: the face centres used (each face
    restricted to the other's band)."""
    d0 = B["c"] - A["c"]
    rec = {"gap_px": round(math.hypot(*d0), 2)}
    if math.hypot(*d0) > GAP_MAX_MM / K:
        return False, dict(rec, why="gap")
    dirang = _angle(A["u"], -B["u"])
    rec["dir_deg"] = round(dirang, 1)
    if dirang > DIR_MAX_DEG:
        return False, dict(rec, why="direction")
    um = A["u"] - B["u"]
    um = um / max(math.hypot(*um), 1e-9)
    w = min(A["w_px"], B["w_px"])
    rec["w_px"] = [round(A["w_px"], 2), round(B["w_px"], 2)]
    # each face cut to the other track's band (a face that widens into a bend or a junction)
    Bp = _restrict(B["px"], A["c"], um, A["w_px"] / 2 + 1.0)
    if len(Bp) == 0:
        return False, dict(rec, why="lateral")
    Ap = _restrict(A["px"], Bp.mean(0), um, B["w_px"] / 2 + 1.0)
    if len(Ap) == 0:
        return False, dict(rec, why="lateral")
    ca, cb = Ap.mean(0), Bp.mean(0)
    d = cb - ca
    g = math.hypot(*d)
    along = float(d @ um)
    lat = abs(float(d[0] * um[1] - d[1] * um[0]))
    rec.update(gap_px=round(g, 2), along_px=round(along, 2), lat_px=round(lat, 2))
    if along <= 0:
        return False, dict(rec, why="behind")
    if g > GAP_MAX_MM / K:
        return False, dict(rec, why="gap")
    if lat > LAT_MAX_FRAC * w + LAT_PX + 1e-9:
        return False, dict(rec, why="lateral")
    tol = width_step(w * K) / K + WIDTH_TOL_PX
    dw = abs(A["w_px"] - B["w_px"])
    rec["dw_tol_px"] = round(tol, 2)
    if dw > tol + 1e-9:
        return False, dict(rec, why="width")
    hw = max(w / 2 - 1.0, 0.5)
    if g >= 1.0:
        ys, xs = _band(lab.shape, ca, cb, hw)
        pp = int(paper[ys, xs].sum())
        rec["paper_px"] = pp
        if pp > PAPER_MAX_PX:
            return False, dict(rec, why="paper")
        third = set(np.unique(lab[ys, xs]).tolist()) - {0, A["comp"], B["comp"]}
        if third:
            ys2, xs2 = _band(lab.shape, ca, cb, hw + 2.0)
            inside = np.bincount(lab[ys2, xs2].ravel(), minlength=lab.max() + 1)
            for t in third:
                if inside[t] < area[t]:
                    return False, dict(rec, why="third")
        beside = ink_beside(olab == A["occ"], ca, cb, w / 2)
    else:
        beside = 0.0
    rec["ink_beside_px"] = round(float(beside), 2)
    if g - 1.0 > beside + INK_SLACK_PX:
        # a glyph about as wide as the track hides it whole (the "8" of R128): no line beside, but the two sides
        # are one straight track -- accepted only when strictly aligned and the gap shows no paper at all
        strict = (rec.get("paper_px", 0) == 0 and dirang <= GLYPH_DIR_DEG and lat <= LAT_PX
                  and dw <= WIDTH_TOL_PX and g * K <= GLYPH_GAP_MM)
        if not strict:
            return False, dict(rec, why="line")
        rec["glyph"] = True
    score = dirang / DIR_MAX_DEG + lat / (LAT_MAX_FRAC * w + LAT_PX) + dw / max(tol, 1e-6)
    rec.update(score=round(score, 4), ca=ca.tolist(), cb=cb.tolist(), axis=um.tolist())
    return True, rec


def stroke(shape, A, B, paper, rec):
    """Mask of the stitch: hull of the two faces near the pair axis, non-paper pixels only."""
    w = min(A["w_px"], B["w_px"])
    a, b = np.asarray(rec["ca"]), np.asarray(rec["cb"])
    u = np.asarray(rec["axis"])
    pts = np.vstack([_restrict(F["px"], (a + b) / 2, u, w / 2 + 1.0) for F in (A, B)])
    m = np.zeros(shape, np.uint8)
    if len(pts) >= 3:
        hull = cv2.convexHull(np.round(pts).astype(np.int32))
        cv2.fillConvexPoly(m, hull, 1)
    else:
        cv2.line(m, tuple(int(round(v)) for v in a), tuple(int(round(v)) for v in b), 1, max(int(round(w)), 1))
    return m.astype(bool) & ~paper


def _pass(cu, paper, no_joins_px=(), veto_tol_px=4.0, holes=None, forbid=None):
    """One pass of the stitches (module docstring).  cu, paper: bool crop arrays; no_joins_px: veto points in crop px;
    holes: optional bool mask of drill holes (a face on a hole ring is still a face; holes are paper anyway);
    forbid: optional bool mask of ink kept as ink by hand (curation "pieces_ink"): a stitch over it is vetoed.
    Returns (mask, [records], stats)."""
    occ = ~cu & ~paper
    _, lab = cv2.connectedComponents(cu.astype(np.uint8), connectivity=8)
    area = np.bincount(lab.ravel())
    fs, olab = faces(cu, occ, lab)
    sm_ = cv2.GaussianBlur(cu.astype(np.float32), (0, 0), 1.0)
    grad = (cv2.Sobel(sm_, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(sm_, cv2.CV_32F, 0, 1, ksize=3))
    geo = [face_geometry(f, lab, paper, grad) for f in fs]
    good = [g for g in geo if g is not None]
    by_occ = {}
    for i, f in enumerate(good):
        by_occ.setdefault(f["occ"], []).append(i)
    cands = []
    why = {}
    for o, idx in by_occ.items():
        for ii, i in enumerate(idx):
            for j in idx[ii + 1:]:
                A, B = good[i], good[j]
                if A["comp"] == B["comp"]:
                    continue
                if math.hypot(*(B["c"] - A["c"])) > GAP_MAX_MM / K:
                    continue
                ok, rec = pair_check(A, B, lab, paper, olab, area)
                if ok:
                    cands.append((rec["score"], i, j, rec))
                else:
                    why[rec["why"]] = why.get(rec["why"], 0) + 1
    cands.sort(key=lambda t: t[0])
    used = set()
    mask = np.zeros(cu.shape, bool)
    recs = []
    vetoed = 0
    veto_hits = set()
    nj = [np.asarray(q, float) for q in no_joins_px]
    for score, i, j, rec in cands:
        if i in used or j in used:
            continue
        A, B = good[i], good[j]
        ca_, cb_ = np.asarray(rec["ca"]), np.asarray(rec["cb"])
        lim = max(veto_tol_px, min(A["w_px"], B["w_px"]) / 2 + 2.0)
        hit = [k for k, q in enumerate(nj) if _seg_dist(q, ca_, cb_) <= lim]
        if hit:
            vetoed += 1
            veto_hits.update(hit)
            continue
        st = stroke(cu.shape, A, B, paper, rec)
        if forbid is not None and (st & forbid).any():
            vetoed += 1
            continue
        used.update((i, j))
        mask |= st
        recs.append(dict(rec, a=rec["ca"], b=rec["cb"], comps=[A["comp"], B["comp"]],
                         width_mm=round(min(A["w_px"], B["w_px"]) * K, 3), gap_mm=round(rec["gap_px"] * K, 3),
                         px=int(st.sum())))
    mask &= ~cu
    stats = {"faces": len(fs), "faces_with_axis": len(good), "candidates": len(cands), "stitches": len(recs),
             "vetoed": vetoed, "veto_hits": sorted(veto_hits), "rejected": why}
    return mask, recs, stats


def stitches(cu, paper, no_joins_px=(), veto_tol_px=4.0, holes=None, forbid=None, passes=None):
    """Stitches of a region (module docstring): passes of _pass on copper | the stitches so far, until a pass adds
    none (at most PASSES).  A track cut twice in a row (a zigzag and then a circle outline, R112 / VR8) leaves a
    sliver between the cuts too small for an axis; once the sliver is stitched to the track, the merged copper has
    one.  cu, paper: bool crop arrays; no_joins_px: veto points in crop px; forbid: optional bool mask of ink kept as
    ink by hand (curation "pieces_ink"): a stitch over it is vetoed.  Returns (mask, [records], stats)."""
    passes = PASSES if passes is None else passes
    mask = np.zeros(cu.shape, bool)
    recs, stats = [], {}
    for k in range(passes):
        m, r, st = _pass(cu | mask, paper, no_joins_px, veto_tol_px, holes, forbid)
        for x in r:
            x["pass"] = k + 1
        recs += r
        mask |= m
        for key, v in st.items():
            if key == "rejected" and k == 0:
                stats[key] = v
            elif key == "veto_hits":
                stats[key] = sorted(set(stats.get(key, [])) | set(v))
            elif isinstance(v, (int, float)) and key != "rejected":
                stats[key] = stats.get(key, 0) + v if key in ("stitches", "vetoed") else stats.get(key, v)
        stats.setdefault("per_pass", []).append(st["stitches"])
        if not r:
            break
    return mask & ~cu, recs, stats


# ---- Task 12b round 1: wide copper and pours through a thin ink line ------------------------------------------------
WIDE_GAP_MAX_PX = 8          # the ink crossed (line + its rims): at most this many px along a straight walk
WIDE_DIRS = 16               # walk directions (half circle)
WIDE_CONTACT_MIN_MM = 0.5    # the bridged ink runs at least this long along the line
WIDE_HOLE_MM = 1.2           # a drill hole this close to the bridged ink: a pad beside the line -- left
WIDE_REACH_MIN_MM = 1.0      # each side reaches at least this far away from the line ...
WIDE_REACH_FRAC = 0.5        # ... and this share of the contact length
WIDE_PARAMS = {"stitch_wide_gap_max_px": WIDE_GAP_MAX_PX, "stitch_wide_dirs": WIDE_DIRS,
               "stitch_wide_contact_min_mm": WIDE_CONTACT_MIN_MM, "stitch_wide_hole_mm": WIDE_HOLE_MM,
               "stitch_wide_reach_min_mm": WIDE_REACH_MIN_MM, "stitch_wide_reach_frac": WIDE_REACH_FRAC}
PARAMS.update(WIDE_PARAMS)


def _shift(a, dx, dy):
    """out[y, x] = a[y + dy, x + dx] (0 outside)."""
    H, W = a.shape
    out = np.zeros_like(a)
    if abs(dx) >= W or abs(dy) >= H:
        return out
    ys, yd = (slice(dy, H), slice(0, H - dy)) if dy >= 0 else (slice(0, H + dy), slice(-dy, H))
    xs, xd = (slice(dx, W), slice(0, W - dx)) if dx >= 0 else (slice(0, W + dx), slice(-dx, W))
    out[yd, xd] = a[ys, xs]
    return out


def _walk_lab(occ, lab, d, limit):
    """For every pixel: the first non-ink pixel along direction d within limit + 1 steps -> (its copper label, steps)."""
    first_lab = np.zeros(occ.shape, np.int32)
    first_k = np.zeros(occ.shape, np.int16)
    alive = np.ones(occ.shape, bool)
    for k in range(1, limit + 2):
        dx, dy = int(round(k * d[0])), int(round(k * d[1]))
        o = _shift(occ, dx, dy)
        stop = alive & ~o
        first_lab[stop] = _shift(lab, dx, dy)[stop]
        first_k[stop] = k
        alive &= o
    return first_lab, first_k


def wide_stitches(cu, paper, forbid=None, no_joins_px=(), veto_tol_px=4.0, holes=None):
    """Wide copper or a pour cut by a thin ink line (lead lines of resistors over a pour, R99 / R100): an ink pixel is
    bridged when a straight walk (WIDE_DIRS directions) both ways leaves the ink on copper of two different pieces A,
    B within WIDE_GAP_MAX_PX in all.  The bridged pixels of one ink body and one pair (A, B) are accepted as copper
    when they run along the line for >= WIDE_CONTACT_MIN_MM, both sides are THICK (sc.joins.thick_share: >= 0.85 mm
    of copper where they meet the line; a track meeting the line is the face stitches' case) and the line is no
    boundary (sc.joins.edge_run: the copper of a side running on alone along the line beyond the contact for
    EDGE_RUN_MM).  Both sides running on alone: a line between two copper areas -- left; one side only: a lead line
    crossing a pour whose edges are not square to it (R99 / R100) -- allowed.  Left as well: a drill hole (holes)
    within WIDE_HOLE_MM of the bridged ink (a pad beside a part outline, Task 8's dangerous case), and a side that
    reaches away from the line less than max(WIDE_REACH_MIN_MM, WIDE_REACH_FRAC x contact) (two tracks running
    along both sides of a line or of a zigzag row: a short, not a crossing).  And, as Task 8 does for its boundary
    pieces, a wide stitch never joins two pieces that both hold a drill hole (judged with the wide stitches accepted
    before it): the first full-board run joined neighbouring pads of headers and transistors across their outlines
    (net conflicts 12 -> 31).  A bridged set over a hand-kept ink piece (forbid) or within the veto distance of a no_joins point is left.
    Returns (mask, [records], stats)."""
    from . import joins as J
    occ = ~cu & ~paper
    _, lab = cv2.connectedComponents(cu.astype(np.uint8), connectivity=8)
    _, olab = cv2.connectedComponents(occ.astype(np.uint8), connectivity=8)
    rows = []
    ang = np.linspace(0, np.pi, WIDE_DIRS, endpoint=False)
    for a in ang:
        d = np.array([math.cos(a), math.sin(a)])
        fl, fk = _walk_lab(occ, lab, d, WIDE_GAP_MAX_PX)
        bl, bk = _walk_lab(occ, lab, -d, WIDE_GAP_MAX_PX)
        m = occ & (fl > 0) & (bl > 0) & (fl != bl) & (fk + bk - 1 <= WIDE_GAP_MAX_PX)
        ys, xs = np.nonzero(m)
        A, B = fl[ys, xs], bl[ys, xs]
        rows.append(np.stack([np.minimum(A, B), np.maximum(A, B), olab[ys, xs], ys, xs], 1))
    R = np.unique(np.concatenate(rows), axis=0) if rows else np.zeros((0, 5), int)
    pairs = {}
    if len(R):
        cut = np.flatnonzero(np.any(np.diff(R[:, :3], axis=0) != 0, axis=1)) + 1
        for blk in np.split(R, cut):
            pairs[tuple(int(v) for v in blk[0, :3])] = blk[:, 3:5]
    H, W = cu.shape
    mask = np.zeros((H, W), bool)
    recs, why = [], {}
    pad = int(math.ceil(J.POUR_TAIL_MM / K)) + J.POUR_TOL_PX + 6
    # pieces holding a drill hole (a pad); a wide stitch may not join two such pieces (Task 8's rule for the boundary
    # pieces: accepted only where no net can be shorted), judged with the wide stitches accepted so far
    padded = set()
    if holes is not None:
        hl = lab[cv2.dilate(holes.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)]
        padded = set(np.unique(hl[hl > 0]).tolist())
    parent = {}
    veto_hits = set()
    hole_rej = []

    def find(a):
        while parent.get(a, a) != a:
            a = parent[a]
        return a
    nj = [np.asarray(q, float) for q in no_joins_px]
    for (A, B, o), P_ in sorted(pairs.items(), key=lambda t: -len(t[1])):
        if len(P_) < 3:
            why["small"] = why.get("small", 0) + 1
            continue
        c = P_[:, ::-1].astype(float)
        cc = c - c.mean(0)
        length = float(np.ptp(cc @ np.linalg.eigh(np.cov(cc.T))[1][:, 1])) + 1.0
        if length * K < WIDE_CONTACT_MIN_MM:
            why["short"] = why.get("short", 0) + 1
            continue
        y0, x0 = max(int(P_[:, 0].min()) - pad, 0), max(int(P_[:, 1].min()) - pad, 0)
        y1, x1 = min(int(P_[:, 0].max()) + pad + 1, H), min(int(P_[:, 1].max()) + pad + 1, W)
        P = np.zeros((y1 - y0, x1 - x0), bool)
        P[P_[:, 0] - y0, P_[:, 1] - x0] = True
        P = cv2.morphologyEx(P.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)).astype(bool) & \
            occ[y0:y1, x0:x1]
        L = lab[y0:y1, x0:x1]
        XA, XB = L == A, L == B
        th = [J.thick_share(P, XA), J.thick_share(P, XB)]
        if min(th) < J.THICK_SHARE:
            why["thin"] = why.get("thin", 0) + 1
            continue
        run = J.edge_run(P, occ[y0:y1, x0:x1], XA, XB, paper[y0:y1, x0:x1])
        both = min(run) * K >= J.EDGE_RUN_MM
        near_hole = False
        hole_sides = []
        if holes is not None:
            hd = cv2.dilate(P.astype(np.uint8), cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (2 * int(WIDE_HOLE_MM / K) + 1,) * 2)).astype(bool)
            hh = hd & holes[y0:y1, x0:x1]
            near_hole = bool(hh.any())
            if near_hole:
                # Task 13a: whose copper holds the near hole -- side A / B (a pad ring beside the line) or a third
                # piece (a pad of other copper that only happens to be within WIDE_HOLE_MM)
                hl_ = cv2.dilate(hh.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
                owners = set(np.unique(L[hl_]).tolist()) - {0}
                hole_sides = sorted({"A" if o == A else "B" if o == B else "other" for o in owners}) or ["none"]
        if both:
            why["boundary"] = why.get("boundary", 0) + 1
            continue
        if near_hole:
            why["hole"] = why.get("hole", 0) + 1
            hole_rej.append({"at": c.mean(0).tolist(), "comps": [int(A), int(B)], "hole_sides": hole_sides,
                             "contact_mm": round(length * K, 3), "edge_run_px": list(run)})
            continue
        # a line crossing a copper area: each side reaches away from the line at least WIDE_REACH_FRAC of the contact
        # (and WIDE_REACH_MIN_MM); two tracks running along both sides of a line reach only their width
        u_ = np.linalg.eigh(np.cov(cc.T))[1][:, 1]
        n_ = np.array([-u_[1], u_[0]])
        ys_, xs_ = np.mgrid[y0:y1, x0:x1]
        tt = (xs_ - c.mean(0)[0]) * u_[0] + (ys_ - c.mean(0)[1]) * u_[1]
        ss = (xs_ - c.mean(0)[0]) * n_[0] + (ys_ - c.mean(0)[1]) * n_[1]
        strip = np.abs(tt) <= length / 2
        reach = []
        for X in (XA, XB):
            v = np.abs(ss[strip & X])
            reach.append(float(np.percentile(v, 90)) if len(v) else 0.0)
        need = max(WIDE_REACH_MIN_MM / K, WIDE_REACH_FRAC * length)
        if min(reach) < need:
            why["along"] = why.get("along", 0) + 1
            continue
        mid = c.mean(0)
        if forbid is not None and (forbid[y0:y1, x0:x1] & P).any():
            why["forbid"] = why.get("forbid", 0) + 1
            continue
        hit = [k for k, q in enumerate(nj) if math.hypot(*(mid - q)) <= max(veto_tol_px, length / 2)]
        if hit:
            why["veto"] = why.get("veto", 0) + 1
            veto_hits.update(hit)
            continue
        ra, rb = find(A), find(B)
        if ra != rb and ra in padded and rb in padded:
            why["pads_both"] = why.get("pads_both", 0) + 1
            continue
        if ra != rb:
            parent[rb] = ra
            if rb in padded:
                padded.add(ra)
        mask[y0:y1, x0:x1] |= P
        recs.append({"kind": "wide", "at": mid.tolist(), "comps": [A, B], "px": int(P.sum()),
                     "contact_mm": round(length * K, 3), "thick": [round(v, 3) for v in th],
                     "edge_run_px": list(run)})
    mask &= ~cu
    return mask, recs, {"wide": len(recs), "wide_rejected": why, "wide_veto_hits": sorted(veto_hits),
                        "wide_hole_rejected": hole_rej}
