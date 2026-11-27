#!/usr/bin/env python3
"""Raw pixel values of a scan as a character map, addressed in board millimetres.

Decide "copper, paper or ink" from numbers, never from a downscaled picture: a b/w panel makes light copper between two
ink strokes look like paper, and a resized grey crop blurs a 0.2 mm gap away.  Needs numpy and Pillow (or OpenCV).

  pixmap.py map IMAGE X0 X1 Y0 Y1 (--points P.json | --affine a b c d e f | --dpi D [--origin X Y]) [--step MM] [--ink 118] [--paper 230]
      one character per sample: '#' ink (value < --ink), '.' paper (value > --paper), otherwise a digit = value // 26
      (so 5-6 is solid copper on a typical grey scan, 7-8 is light: copper squeezed between ink strokes, or an edge pixel).
      Default step = one scan pixel, so a value is not printed twice.
  pixmap.py box IMAGE X0 X1 Y0 Y1 (...mapping...) [--ink 118] [--paper 230]
      mean value and the share of ink / paper / in-between samples in a small box: use it to compare a doubtful patch
      with a nearby patch of known copper and a patch of known paper.
  pixmap.py calibrate IMAGE X0 X1 Y0 Y1 (...mapping...)
      histogram of the window in steps of 16 grey levels: read the ink, copper and paper peaks off it and pass them
      as --ink / --paper.  Do this once per scan; thresholds of another scan do not carry over.

Mapping from board mm to image pixels, one of:
  --points P.json    [{"mm": [x, y], "px": [u, v]}, ...] three or more control points (pad centres) -> least-squares affine.
                     For a warped scan take the points around the place you are reading, not from across the board.
  --affine a b c d e f      u = a*x + b*y + c ;  v = d*x + e*y + f
  --dpi D [--origin X Y]    u = (x - X) * D / 25.4 ;  v = (y - Y) * D / 25.4
"""
import json
import sys

import numpy as np


def load_gray(path):
    try:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        return np.asarray(Image.open(path).convert("L"))
    except ImportError:
        import cv2
        return cv2.imread(path, cv2.IMREAD_GRAYSCALE)


def take(a, name, n, default=None):
    if name not in a:
        return default
    i = a.index(name)
    v = a[i + 1:i + 1 + n]
    del a[i:i + 1 + n]
    return v


def mapping(a):
    pts = take(a, "--points", 1)
    if pts:
        P = json.load(open(pts[0]))
        if len(P) < 3:
            sys.exit("--points needs at least three control points")
        A = np.array([[p["mm"][0], p["mm"][1], 1.0] for p in P])
        U = np.array([p["px"] for p in P], float)
        M, res, _, _ = np.linalg.lstsq(A, U, rcond=None)
        err = np.abs(A @ M - U).max()
        if err > 1.5:
            print("note: control points disagree with one affine by up to %.1f px -- use points nearer to the window" % err, file=sys.stderr)
        return M.T                         # 2 x 3
    aff = take(a, "--affine", 6)
    if aff:
        return np.array([float(v) for v in aff]).reshape(2, 3)
    dpi = take(a, "--dpi", 1)
    if dpi:
        k = float(dpi[0]) / 25.4
        o = take(a, "--origin", 2, ["0", "0"])
        return np.array([[k, 0, -k * float(o[0])], [0, k, -k * float(o[1])]])
    sys.exit("give the mm -> px mapping: --points, --affine or --dpi")


def sample(img, M, xs, ys):
    X, Y = np.meshgrid(xs, ys)
    u = M[0, 0] * X + M[0, 1] * Y + M[0, 2]
    v = M[1, 0] * X + M[1, 1] * Y + M[1, 2]
    ui, vi = np.floor(u).astype(int), np.floor(v).astype(int)
    ok = (ui >= 0) & (vi >= 0) & (ui < img.shape[1]) & (vi < img.shape[0])
    out = np.full(X.shape, -1, int)
    out[ok] = img[vi[ok], ui[ok]]
    return out


def main():
    a = sys.argv[1:]
    if len(a) < 6 or a[0] not in ("map", "box", "calibrate"):
        sys.exit(__doc__)
    cmd, path = a[0], a[1]
    ink = int(take(a, "--ink", 1, ["118"])[0])
    paper = int(take(a, "--paper", 1, ["230"])[0])
    step = take(a, "--step", 1)
    M = mapping(a)
    x0, x1, y0, y1 = (float(v) for v in a[2:6])
    img = load_gray(path)
    px_mm = 1.0 / np.sqrt(abs(np.linalg.det(M[:, :2])))        # size of one scan pixel on the board
    st = float(step[0]) if step else px_mm
    xs, ys = np.arange(x0, x1 + 1e-9, st), np.arange(y0, y1 + 1e-9, st)
    V = sample(img, M, xs, ys)
    if cmd == "calibrate":
        print("window %.2f-%.2f x %.2f-%.2f mm, one pixel = %.3f mm; histogram of grey values:" % (x0, x1, y0, y1, px_mm))
        vals = V[V >= 0]
        for lo in range(0, 256, 16):
            n = int(((vals >= lo) & (vals < lo + 16)).sum())
            print("  %3d-%3d %6d %s" % (lo, lo + 15, n, "*" * int(60 * n / max(1, len(vals)))))
        return
    if cmd == "box":
        vals = V[V >= 0]
        n = max(1, len(vals))
        print("box %.2f-%.2f x %.2f-%.2f mm: %d samples, mean %.0f, ink %.2f, paper %.2f, between %.2f" % (
            x0, x1, y0, y1, len(vals), vals.mean() if len(vals) else float("nan"),
            (vals < ink).sum() / n, (vals > paper).sum() / n, ((vals >= ink) & (vals <= paper)).sum() / n))
        return
    print("one pixel = %.3f mm, step %.3f mm; '#' < %d ink, '.' > %d paper, digit = value // 26" % (px_mm, st, ink, paper))
    print("      x: " + " ".join("%6.2f" % x for x in xs[::8]))
    for y, row in zip(ys, V):
        print("%7.2f  %s" % (y, "".join("?" if t < 0 else "#" if t < ink else "." if t > paper else str(min(9, t // 26)) for t in row)))


if __name__ == "__main__":
    main()
