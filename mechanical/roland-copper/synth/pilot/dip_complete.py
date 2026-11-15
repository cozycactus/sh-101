"""Pilot step 1c: complete DIP pad rows hidden under package outlines.

A column (or row) of >= 4 detected holes on the 2.54 mm pitch is a DIP side when copper lies at the same
pitch positions 7.62 mm or 15.24 mm across; the missing holes of both sides are added at those positions
(within the run's extent) when the copper there is a pad blob (>= PAD_FILL of a 0.6 mm disc is copper).
Usage: dip_complete.py <out dir>     (updates <out>/holes.json; added holes are flagged "dip")
"""
import json
import pathlib
import sys

import numpy as np

PITCH = 20.90
ROW_W = (7.62, 15.24)
MM_PX = 2.54 / PITCH
PAD_FILL = 0.8


def main():
    out = pathlib.Path(sys.argv[1])
    H = json.load(open(out / "holes.json"))
    cu = np.load(out / "mask.npz")["copper"]
    pts = np.array([h[:2] for h in H["holes"]])
    added = []
    for ax in (1, 0):                                  # columns (vertical runs: same x) then rows
        other = 1 - ax
        for i in range(len(pts)):
            same = np.nonzero(np.abs(pts[:, other] - pts[i, other]) < 2.5)[0]
            v = np.sort(pts[same, ax])
            k = np.round((v - v[0]) / PITCH)
            ok = np.abs(v - v[0] - k * PITCH) < 2.5
            if ok.sum() < 4:
                continue
            ks = np.unique(k[ok]).astype(int)
            base = pts[i, other]
            for wmm in ROW_W:
                for sgn in (-1, 1):
                    across = base + sgn * wmm / MM_PX
                    for kk in range(ks.min(), ks.max() + 1):
                        q = np.zeros(2)
                        q[ax] = v[0] + kk * PITCH
                        q[other] = across
                        if q[0] < 5 or q[1] < 5 or q[0] > cu.shape[1] - 5 or q[1] > cu.shape[0] - 5:
                            continue
                        allp = np.r_[pts, np.array(added).reshape(-1, 2)]
                        if np.min(np.hypot(*(allp - q).T)) < 6:
                            continue
                        yy, xx = np.mgrid[-5:6, -5:6]
                        disc = np.hypot(xx, yy) <= 5
                        win = cu[int(round(q[1])) - 5:int(round(q[1])) + 6, int(round(q[0])) - 5:int(round(q[0])) + 6]
                        if win.shape == disc.shape and win[disc].mean() >= PAD_FILL:
                            # the side must have >= 2 copper-confirmed positions to count as a DIP side
                            added.append(q.tolist())
    # keep only additions that come in groups of >= 2 on one line (a lone blob is not a DIP side)
    A = np.array(added).reshape(-1, 2)
    keep = [a for a in A if (np.sum((np.abs(A[:, 0] - a[0]) < 2.5) | (np.abs(A[:, 1] - a[1]) < 2.5)) >= 3)]
    for a in keep:
        H["holes"].append([float(a[0]), float(a[1]), 2.0, 1.0, "dip"])
    json.dump(H, open(out / "holes.json", "w"), indent=1)
    print("added", len(keep), "of", len(added), "candidates; holes now", len(H["holes"]))


if __name__ == "__main__":
    main()
