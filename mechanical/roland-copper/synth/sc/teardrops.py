"""Curved teardrops at track ends on pads (pilot 1 build_pcb.py), in Roland mm.  Task 10 refines them.

teardrop(center, pts_from_pad, pad_r, w[, length, pad_w]) -> (K, 2) polygon or None
    from a pad of radius pad_r at center along the track polyline (mm, starting at / near the pad): the flare meets
    the track `length` (TD_LEN) beyond the pad edge, is pad_w (TD_PAD_W) x pad_r wide at the pad centre and has concave
    (quadratic Bezier) sides that hug the track and then open.
fit_teardrop(center, pts, pad_r, w, scan, n0, m2p) -> (polygon, variant) or (None, None)   (Task 10)
    the largest of PARAMS["td_variants"] (length, pad_w) whose NEW copper (outside the board copper n0) lies on the
    scan copper (within td_tol_px) except at most td_out_max of it: the teardrop follows Roland's drawing -- a full
    flare where Roland drew one, a smaller one or none at a plain join.  The pad itself keeps KiCad's own teardrop
    settings (SetTeardropsEnabled / SetTeardropCurved, tools/build_pcb.py).
"""
import numpy as np

TD_LEN = 0.9
TD_PAD_W = 0.75
PARAMS = {
    "td_variants": ((TD_LEN, TD_PAD_W), (0.6, 0.6), (0.4, 0.5)),   # (length beyond the pad edge mm, width x pad_r)
    "td_out_max": 0.2,          # share of the new copper allowed off the scan copper
    "td_tol_px": 0,             # scan copper tolerance (px) for that share (VCO: 1 px lets 85 flares in, 0 px 77, extra 0.0630 -> 0.0622)
    "td_step_mm": 0.05,         # the track polyline is resampled at this step before the flare is placed
}


def dense(pts, step=PARAMS["td_step_mm"]):
    pts = np.asarray(pts, float)
    if len(pts) < 2:
        return pts
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
    if s[-1] <= 0:
        return pts[:1]
    t = np.linspace(0, s[-1], max(int(np.ceil(s[-1] / step)) + 1, 2))
    return np.c_[np.interp(t, s, pts[:, 0]), np.interp(t, s, pts[:, 1])]


def teardrop(center, pts_from_pad, pad_r, w, k=10, length=TD_LEN, pad_w=TD_PAD_W):
    c = np.asarray(center, float)
    pts = np.asarray(pts_from_pad, float)
    d = np.hypot(*(pts - c).T)
    L = pad_r + length
    i = int(np.argmax(d >= L)) if np.any(d >= L) else len(d) - 1
    q = pts[i]
    u = q - c
    n0 = np.hypot(*u)
    if n0 < pad_r * 0.8:
        return None
    u = u / n0
    nrm = np.array([-u[1], u[0]])
    hw_pad = pad_w * pad_r
    a1, a2 = q + nrm * w / 2, q - nrm * w / 2
    b1, b2 = c + nrm * hw_pad, c - nrm * hw_pad

    def bez(p0, p1, ctrl):
        t = np.linspace(0, 1, k)[:, None]
        return (1 - t) ** 2 * p0 + 2 * (1 - t) * t * ctrl + t ** 2 * p1

    side1 = bez(b1, a1, c + u * (0.55 * n0) + nrm * (w / 2))
    side2 = bez(a2, b2, c + u * (0.55 * n0) - nrm * (w / 2))
    return np.r_[side1, side2, [c - u * (0.3 * pad_r)]]


def fit_teardrop(center, pts, pad_r, w, scan, n0, m2p, params=None):
    """See the module docstring.  scan, n0: bool rasters (same shape); m2p: (K, 2) mm -> raster px."""
    import cv2
    P = dict(PARAMS, **(params or {}))
    pts = dense(pts, P["td_step_mm"])
    H, W = scan.shape
    tol = int(P["td_tol_px"])
    for i, (ln, pw) in enumerate(P["td_variants"]):
        poly = teardrop(center, pts, pad_r, w, length=ln, pad_w=pw)
        if poly is None:
            continue
        from skimage.draw import polygon as _polygon
        q = m2p(poly)
        x0, y0 = np.floor(q.min(axis=0)).astype(int) - tol - 2
        x1, y1 = np.ceil(q.max(axis=0)).astype(int) + tol + 3
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, W), min(y1, H)
        if x1 <= x0 or y1 <= y0:
            continue
        m = np.zeros((y1 - y0, x1 - x0), bool)
        rr, cc = _polygon(q[:, 1] - y0, q[:, 0] - x0, m.shape)       # pixel centres inside (unbiased)
        m[rr, cc] = True
        new = m & ~n0[y0:y1, x0:x1]
        nn = int(new.sum())
        if nn == 0:
            return poly, i
        ok = scan[y0:y1, x0:x1].astype(np.uint8)
        if tol:
            ok = cv2.dilate(ok, np.ones((2 * tol + 1, 2 * tol + 1), np.uint8))
        out = int((new & ~ok.astype(bool)).sum())
        if out <= P["td_out_max"] * nn:
            return poly, i
    return None, None
