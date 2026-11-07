"""Actuator axes of the panel parts and placement with the axis fixed (ruling R17).

Panel-facing parts are placed by their actuator, not by a pin fit:
  slide pots RV10-RV25  lever line through the 2 original lug holes, body centred between them;
  S2, S3                shaft = centre of a circle fitted to the 12 original ring pins;
  SW4, SW5, S6, S7      actuator = centroid of the 4 original lug holes;
  RV9                   shaft = original body circle measured on the drawing (holes-curated "axes").
Only the rotation (0/90/180/270, KiCad sense) is then free; it is chosen by the smallest pin
max_dev, among rotations that keep a lever along its line and the pin function (func).
numpy + scipy only (also used from KiCad's Python).
"""
import math
import re
from collections import namedtuple

import numpy as np
from scipy.optimize import linear_sum_assignment

AxisFit = namedtuple("AxisFit", "kicad_rot dx dy max_dev pairs axis_err")
ROTS = (0, 90, 180, 270)
SLIDE_POTS = {f"RV{i}" for i in range(10, 26)}
ROTARY = {"S2", "S3"}
SLIDE_SWITCHES = {"SW4", "SW5", "S6", "S7"}


def kicad_rotate(pts, k):
    """Rotate local footprint coordinates by KiCad orientation k (degrees, visually CCW, y down):
    (x, y) -> (x cos k + y sin k, -x sin k + y cos k)."""
    pts = np.asarray(pts, float).reshape(-1, 2)
    t = math.radians(k)
    c, s = math.cos(t), math.sin(t)
    return np.c_[pts[:, 0] * c + pts[:, 1] * s, -pts[:, 0] * s + pts[:, 1] * c]


def circle_fit(points):
    """Least-squares (Kasa) circle through the points: (cx, cy, r, rms radial residual)."""
    p = np.asarray(points, float)
    a = np.c_[2 * p[:, 0], 2 * p[:, 1], np.ones(len(p))]
    b = (p ** 2).sum(axis=1)
    cx, cy, c = np.linalg.lstsq(a, b, rcond=None)[0]
    r = math.sqrt(c + cx * cx + cy * cy)
    res = np.hypot(p[:, 0] - cx, p[:, 1] - cy) - r
    return float(cx), float(cy), float(r), float(np.sqrt((res ** 2).mean()))


def lug_axis(lugs):
    """Midpoint of two lug holes and the direction of the line through them (degrees, atan2(dy, dx))."""
    (x0, y0), (x1, y1) = lugs
    return ((x0 + x1) / 2, (y0 + y1) / 2), math.degrees(math.atan2(y1 - y0, x1 - x0))


def axis_for(ref, curated, targets):
    """{'kind', 'centre', ['direction'], 'source'} of the original actuator of a panel part."""
    if ref in curated.get("axes", {}):
        return {"kind": "shaft", "centre": tuple(curated["axes"][ref]), "source": "holes-curated axes"}
    lugs = curated.get("lugs", {}).get(ref, [])
    if ref in SLIDE_POTS:
        if len(lugs) != 2:
            raise ValueError(f"{ref}: a slide pot needs exactly 2 lugs, got {len(lugs)}")
        c, ang = lug_axis(lugs)
        return {"kind": "lever", "centre": c, "direction": ang, "lugs": [tuple(p) for p in lugs],
                "source": "line through the 2 original lug holes"}
    if ref in ROTARY:
        cx, cy, r, rms = circle_fit(np.asarray(targets[ref][:12], float))
        return {"kind": "shaft", "centre": (cx, cy), "radius": r, "rms": rms,
                "source": "circle fitted to the 12 original ring pins"}
    if ref in SLIDE_SWITCHES:
        if len(lugs) != 4:
            raise ValueError(f"{ref}: a slide switch needs 4 lugs, got {len(lugs)}")
        p = np.asarray(lugs, float)
        return {"kind": "actuator", "centre": tuple(float(v) for v in p.mean(axis=0)),
                "source": "centroid of the 4 original lug holes"}
    raise ValueError(f"{ref}: no actuator axis rule")


# The one exception to R48 (user decision 2026-11-07, Task 5d fix 1): the placed mid-travel point of these
# sliders is moved along the original axis by this many mm (+ = towards pin 3, - = towards pin 1).
# RV24: 1.14 mm towards pin 1 so that its courtyard clears the courtyard (r 3.45) of the fixed M3 hole H6.
SLIDER_SHIFT = {"RV24": -1.14}
# Spec Amendment 3 (user decision 2026-11-07, Task 5h part B, ruling R59): all 16 sliders' mid-travel points sit at
# the height (board y) of LEVEL_REF's mid-travel point, each moved along its OWN original axis.  LEVEL_REF keeps its
# SLIDER_SHIFT; every other shift is computed from that level (level_shift), never typed in.
LEVEL_REF = "RV24"


def _along(centre, direction_deg, shift):
    a = math.radians(direction_deg)
    return (centre[0] + shift * math.cos(a), centre[1] + shift * math.sin(a))


def slider_level(curated):
    """Board y of LEVEL_REF's mid-travel target: its original body centre moved by SLIDER_SHIFT along its axis."""
    b = curated["bodies"]["parts"][LEVEL_REF]
    return _along(b["centre"], b["direction_deg"], SLIDER_SHIFT.get(LEVEL_REF, 0.0))[1]


def level_shift(centre, direction_deg, level):
    """Shift along the axis (+ = towards pin 3, the axis direction) that puts the mid-travel point at board
    y = level.  The slider axes are near vertical (|sin| ~ 1); a near-horizontal axis has no such shift."""
    s = math.sin(math.radians(direction_deg))
    if abs(s) < 0.5:
        raise ValueError(f"axis {direction_deg:.2f} deg is not a lever axis that can reach a height")
    return (level - centre[1]) / s


def slider_axis(ref, curated, level=None):
    """Lever axis of an original 30 mm slide pot (Task 5d, ruling R48): holes-curated "bodies" (written by
    tools/slider_bodies.py): the line through the 2 lug holes, mid-point = original body centre on it.
    'target' = where the new part's mid-travel point goes: on that axis, at board y = level (Amendment 3; default
    slider_level, LEVEL_REF's height).  'shift' = the distance along the axis from the centre (+ = towards pin 3):
    SLIDER_SHIFT for LEVEL_REF, computed from the level (level_shift) for every other slider."""
    b = curated["bodies"]["parts"][ref]
    lugs = [tuple(p) for p in curated["lugs"][ref]]
    if ref in SLIDER_SHIFT:
        shift = SLIDER_SHIFT[ref]
    else:
        shift = level_shift(b["centre"], b["direction_deg"], slider_level(curated) if level is None else level)
    target = _along(b["centre"], b["direction_deg"], shift)
    return {"kind": "lever", "centre": tuple(b["centre"]), "direction": b["direction_deg"], "lugs": lugs,
            "shift": shift, "target": target,
            "source": "holes-curated bodies: lug line, body centre from the drawn outline (Task 5d); mid-travel at "
                      f"{LEVEL_REF}'s height (Amendment 3, Task 5h)"}


def axis_line_err(centre, direction_deg, placed_centre, placed_dir, half_travel=15.0):
    """Largest distance between the original axis (centre, direction_deg) and the placed lever line
    (placed_centre, unit placed_dir) at the two travel ends +-half_travel from the placed mid-point."""
    u = np.array([math.cos(math.radians(direction_deg)), math.sin(math.radians(direction_deg))])
    n = np.array([-u[1], u[0]])
    pc = np.asarray(placed_centre, float)
    pd = np.asarray(placed_dir, float) / np.linalg.norm(placed_dir)
    return max(abs(float(np.dot(pc + s * pd - np.asarray(centre, float), n))) for s in (-half_travel, half_travel))


def _match(placed, target):
    d = np.linalg.norm(placed[:, None, :] - target[None, :, :], axis=2)
    r, c = linear_sum_assignment(d)
    return d, sorted((int(a), int(b)) for a, b in zip(r, c))


def _axis_err(axis, k, centre_board, lever_local):
    if axis["kind"] != "lever":
        return float(np.hypot(*(np.asarray(centre_board) - axis["centre"])))
    d = kicad_rotate([lever_local], k)[0]
    d = d / np.linalg.norm(d)
    n = np.array([-d[1], d[0]])
    pts = axis.get("lugs") or [axis["centre"]]
    return max(abs(float(np.dot(np.asarray(p) - centre_board, n))) for p in pts)


def place_on_axis(pads, target, centre_local, axis, lever_local=None, func=None, rotations=ROTS):
    """Put the footprint's local actuator point centre_local on axis['centre'] and pick the rotation.

    pads: local fit-pad coordinates; target: original pin holes.  For a lever axis only rotations
    that bring lever_local within 45 deg of the lug line are allowed.  func: {pad index: allowed
    target indices}.  Returns AxisFit (dx, dy = footprint position; axis_err = largest distance of
    the original lugs from the placed lever line, or of the placed centre from the axis centre)."""
    pads = np.asarray(pads, float).reshape(-1, 2)
    target = np.asarray(target, float).reshape(-1, 2)
    best = None
    for k in rotations:
        if axis["kind"] == "lever":
            d = kicad_rotate([lever_local], k)[0]
            a = math.degrees(math.atan2(d[1], d[0]))
            diff = abs((a - axis["direction"] + 90) % 180 - 90)
            if diff > 45:
                continue
        pos = np.asarray(axis["centre"], float) - kicad_rotate([centre_local], k)[0]
        placed = kicad_rotate(pads, k) + pos
        d, pairs = _match(placed, target)
        if func and any(j not in func[i] for i, j in pairs if i in func):
            continue
        md = max(d[i, j] for i, j in pairs)
        centre_board = kicad_rotate([centre_local], k)[0] + pos
        cand = AxisFit(k, float(pos[0]), float(pos[1]), float(md), pairs,
                       _axis_err(axis, k, centre_board, lever_local))
        if best is None or cand.max_dev < best.max_dev - 1e-9:
            best = cand
    if best is None:
        raise ValueError("no rotation satisfies the axis and pin-function constraints")
    return best


MOVABLE = re.compile(r"^(R|C|Q|U)\d+$|^D(35|38|39)$")   # not panel parts, connectors or mounting holes
