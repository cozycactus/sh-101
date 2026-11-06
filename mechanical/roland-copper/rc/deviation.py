"""Best fit of a current footprint's pads onto the original pin layout (target)."""
from collections import namedtuple

import numpy as np
from scipy.optimize import linear_sum_assignment

Fit = namedtuple("Fit", "rot dx dy max_dev pairs extra_pads missing_targets kicad_rot")

ITERATIONS = 3


def _rotate(pts, deg):
    t = np.radians(deg)
    c, s = np.cos(t), np.sin(t)
    return pts @ np.array([[c, s], [-s, c]])


def _match(pts, target, shift):
    d = np.linalg.norm((pts + shift)[:, None, :] - target[None, :, :], axis=2)
    r, c = linear_sum_assignment(d)
    return r, c


def _fit_rot(pts, target, rot):
    best = None
    rp = _rotate(pts, rot)
    for i in range(len(rp)):
        for j in range(len(target)):
            shift = target[j] - rp[i]
            for _ in range(ITERATIONS):
                r, c = _match(rp, target, shift)
                shift = shift + (target[c] - (rp[r] + shift)).mean(axis=0)
            r, c = _match(rp, target, shift)
            dev = np.linalg.norm(target[c] - (rp[r] + shift), axis=1)
            md = float(dev.max())
            if best is None or md < best[0] - 1e-12:
                best = (md, shift, r, c)
    return best


def best_fit(pads, target, rotations=(0, 90, 180, 270)):
    """pads, target: (n,2) / (m,2) arrays in mm, y down (KiCad board coordinates).

    rot (degrees): pads are rotated about the origin (0, 0) of the given coordinates as
        x' = x*cos(t) - y*sin(t),  y' = x*sin(t) + y*cos(t)
    which is visually CLOCKWISE on screen (y down), then shifted by (dx, dy).
    kicad_rot = (-rot) % 360: the angle to pass to FOOTPRINT.SetOrientationDegrees (KiCad's
    positive angle is visually counter-clockwise) so that the footprint's LOCAL pad
    coordinates (relative to the footprint origin) land on the targets before the shift
    (dx, dy), which then is the footprint position offset.  Pass local coordinates if you
    want kicad_rot / dx,dy to be used directly as orientation / position."""
    pads = np.asarray(pads, float).reshape(-1, 2)
    target = np.asarray(target, float).reshape(-1, 2)
    if len(pads) == 0 or len(target) == 0:
        return Fit(0, 0.0, 0.0, float("nan"), [], list(range(len(pads))), list(range(len(target))), 0)
    best = None
    for rot in rotations:
        md, shift, r, c = _fit_rot(pads, target, rot)
        if best is None or md < best[0] - 1e-9:
            best = (md, rot, shift, r, c)
    md, rot, shift, r, c = best
    pairs = sorted((int(a), int(b)) for a, b in zip(r, c))
    extra = [i for i in range(len(pads)) if i not in set(r.tolist())]
    missing = [j for j in range(len(target)) if j not in set(c.tolist())]
    return Fit(rot, float(shift[0]), float(shift[1]), md, pairs, extra, missing, (-rot) % 360)
