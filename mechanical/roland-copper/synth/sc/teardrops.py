"""Curved teardrops at track ends on pads (pilot 1 build_pcb.py), in Roland mm.  Task 10 refines them.

teardrop(center, pts_from_pad, pad_r, w) -> (K, 2) polygon or None
    from a pad of radius pad_r at center along the track polyline (mm, starting at / near the pad): the flare meets
    the track TD_LEN beyond the pad edge, is TD_PAD_W x pad_r wide at the pad centre and has concave (quadratic
    Bezier) sides that hug the track and then open.
"""
import numpy as np

TD_LEN = 0.9
TD_PAD_W = 0.75


def teardrop(center, pts_from_pad, pad_r, w, k=10):
    c = np.asarray(center, float)
    pts = np.asarray(pts_from_pad, float)
    d = np.hypot(*(pts - c).T)
    L = pad_r + TD_LEN
    i = int(np.argmax(d >= L)) if np.any(d >= L) else len(d) - 1
    q = pts[i]
    u = q - c
    n0 = np.hypot(*u)
    if n0 < pad_r * 0.8:
        return None
    u = u / n0
    nrm = np.array([-u[1], u[0]])
    hw_pad = TD_PAD_W * pad_r
    a1, a2 = q + nrm * w / 2, q - nrm * w / 2
    b1, b2 = c + nrm * hw_pad, c - nrm * hw_pad

    def bez(p0, p1, ctrl):
        t = np.linspace(0, 1, k)[:, None]
        return (1 - t) ** 2 * p0 + 2 * (1 - t) * t * ctrl + t ** 2 * p1

    side1 = bez(b1, a1, c + u * (0.55 * n0) + nrm * (w / 2))
    side2 = bez(a2, b2, c + u * (0.55 * n0) - nrm * (w / 2))
    return np.r_[side1, side2, [c - u * (0.3 * pad_r)]]
