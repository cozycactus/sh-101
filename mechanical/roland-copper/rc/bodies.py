"""Slide-pot body outlines on the 052H398-1 drawing and the drawing's silk-to-drill offset (Task 5d, R48).

The originals RV10-RV25 are drawn as ~38 x 7 mm silkscreen rectangles.  fit_rect() finds the four edge
strokes of one rectangle near an expected box and fits a straight line through the stroke centres of each
edge (robust, row by row / column by column), so the result does not depend on the stroke width.

The silkscreen of the drawing is not registered exactly on its drill holes: resistor zigzags and jumper
dashes, which are drawn centred on the line between their two holes, sit ~0.35 mm right and ~0.5 mm low
(measured with perp_offset() / silk_shift()).  A silk outline therefore has to be moved back by that shift
before it is compared with holes.

Frames: drawing pixels (rc.geom) and board mm via rc.geom.px_to_mm / mm_to_px (the global transform the
curated holes use).  numpy only.
"""
import math

import numpy as np

from . import geom

DARK = 100          # silk / legend pixels are < 100; copper 120-200, paper >= 240 (RV13 window histogram)
STROKE_HALF = 0.45  # mm, half window around an edge stroke
STROKE_MAX = 0.6    # mm, a wider dark run is a crossing (text, another line), not the edge stroke


def dark_mask(img):
    return img < DARK


def robust_line(t, s, k=3.0, floor_px=1.5, iters=10):
    """Fit s = a + b t, dropping points further than max(k * median |residual|, floor_px).
    Returns (a, b, n_kept, n)."""
    t = np.asarray(t, float)
    s = np.asarray(s, float)
    if len(t) < 3:
        raise ValueError("too few stroke samples for a line")
    keep = np.ones(len(t), bool)
    for _ in range(iters):
        b, a = np.polyfit(t[keep], s[keep], 1)
        r = s - (a + b * t)
        nk = np.abs(r) < max(k * float(np.median(np.abs(r[keep]))), floor_px)
        if (nk == keep).all():
            break
        keep = nk
    return float(a), float(b), int(keep.sum()), int(len(t))


def _stroke_line(dark, vertical, peak, span):
    """Line through the centres of one edge stroke.  vertical: the stroke runs along y (x = a + b y),
    sampled on the rows in span around column peak; else along x (y = a + b x) on the columns in span."""
    hw = int(round(STROKE_HALF / geom.K))
    t, s = [], []
    for u in span:
        seg = dark[u, peak - hw:peak + hw + 1] if vertical else dark[peak - hw:peak + hw + 1, u]
        n = int(seg.sum())
        if n == 0 or n > STROKE_MAX / geom.K:
            continue
        t.append(u)
        s.append(float(np.where(seg)[0].mean()) + peak - hw)
    return robust_line(t, s)


def fit_rect(dark, box_mm, inset=1.0, search=1.2):
    """Fit the four edges of a drawn rectangle whose outline is expected near box_mm = (x0, y0, x1, y1).

    Each edge: the column (row) with the most dark pixels within +-search mm of the expected edge, then a
    robust line through the stroke centres, sampled inset mm away from the corners.  Returns a dict with
    the edge lines (pixels), corners and centre (mm), length (along y), width (along x), the mean
    long-edge angle from the y axis (deg) and the kept/total sample counts per edge."""
    x0, y0, x1, y1 = box_mm
    X0, Y0 = geom.mm_to_px(x0, y0)
    X1, Y1 = geom.mm_to_px(x1, y1)
    s, ins = search / geom.K, inset / geom.K
    lines = {}
    rows = np.arange(int(Y0 + ins), int(Y1 - ins))
    for name, xc in (("left", X0), ("right", X1)):
        cols = np.arange(int(xc - s), int(xc + s) + 1)
        peak = int(cols[np.argmax(dark[np.ix_(rows, cols)].mean(0))])
        lines[name] = _stroke_line(dark, True, peak, rows)
    cols = np.arange(int(X0 + ins), int(X1 - ins))
    for name, yc in (("top", Y0), ("bottom", Y1)):
        rws = np.arange(int(yc - s), int(yc + s) + 1)
        peak = int(rws[np.argmax(dark[np.ix_(rws, cols)].mean(1))])
        lines[name] = _stroke_line(dark, False, peak, cols)

    def corner(v, h):
        a1, b1 = lines[v][:2]           # x = a1 + b1 y
        a2, b2 = lines[h][:2]           # y = a2 + b2 x
        x = (a1 + b1 * a2) / (1 - b1 * b2)
        return np.array([x, a2 + b2 * x])

    c = {(v, h): corner(v, h) for v in ("left", "right") for h in ("top", "bottom")}
    centre_px = np.mean(list(c.values()), axis=0)
    width = float(np.mean([c["right", "top"][0] - c["left", "top"][0],
                           c["right", "bottom"][0] - c["left", "bottom"][0]])) * geom.K
    length = float(np.mean([c["left", "bottom"][1] - c["left", "top"][1],
                            c["right", "bottom"][1] - c["right", "top"][1]])) * geom.K
    angle = math.degrees(math.atan((lines["left"][1] + lines["right"][1]) / 2))
    return {"lines_px": lines,
            "corners_mm": {f"{v}-{h}": list(geom.px_to_mm(*p)) for (v, h), p in c.items()},
            "centre_mm": list(geom.px_to_mm(*centre_px)), "length": length, "width": width,
            "angle_deg": angle, "samples": {k: list(v[2:]) for k, v in lines.items()}}


def perp_offset(dark, a_mm, b_mm, end_skip=1.2, half=1.0):
    """Mean signed distance (mm) of the dark pixels from the line a -> b, over the part of the segment
    end_skip mm away from both ends and within +-half mm of the line.  Sign: along the left normal
    n = (-u_y, u_x) of the direction u = (b - a) / |b - a| (y down).  For a symbol drawn symmetric about
    its own centre line (resistor zigzag, jumper dashes) this is the offset of that centre line.
    Returns (offset_mm, unit direction u, normal n, n_pixels)."""
    a = np.array(geom.mm_to_px(*a_mm))
    b = np.array(geom.mm_to_px(*b_mm))
    d = b - a
    L = float(np.linalg.norm(d))
    u = d / L
    n = np.array([-u[1], u[0]])
    ts = np.arange(-half / geom.K, half / geom.K + 1)
    vals = []
    for s in np.arange(end_skip / geom.K, L - end_skip / geom.K, 0.5):
        q = (a + u * s)[None, :] + ts[:, None] * n[None, :]
        v = dark[np.round(q[:, 1]).astype(int), np.round(q[:, 0]).astype(int)]
        vals.extend(ts[v])
    if not vals:
        return None, u, n, 0
    return float(np.mean(vals)) * geom.K, u, n, len(vals)


def silk_shift(features):
    """features: [{"offset", "u", "n"}] from perp_offset.  Axis-aligned features measure one component
    each: a horizontal feature (|u_x| > 0.9) gives the y shift offset * n_y, a vertical one the x shift.
    Returns ((sx, sy), samples_x, samples_y), each component the median of its samples."""
    sx, sy = [], []
    for f in features:
        u, n, o = f["u"], f["n"], f["offset"]
        if abs(u[0]) > 0.9:
            sy.append(o * n[1])
        elif abs(u[1]) > 0.9:
            sx.append(o * n[0])
    if not sx or not sy:
        raise ValueError("silk shift needs horizontal and vertical features")
    return (float(np.median(sx)), float(np.median(sy))), sx, sy


def lug_line(lugs):
    """(midpoint, unit direction) of the line through two lug holes, the direction pointing from the
    lower lug (larger y) to the upper one."""
    p = sorted((np.asarray(q, float) for q in lugs), key=lambda q: -q[1])
    d = p[1] - p[0]
    return (p[0] + p[1]) / 2, d / np.linalg.norm(d)
