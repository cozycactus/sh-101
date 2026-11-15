"""Raster crops of scan page 8 aligned to Roland millimetres (for the orig-pair Blender scene).

Run with the roland-copper venv:  mechanical/roland-copper/.venv/bin/python mechanical/blender/prep_pair_textures.py
Writes mechanical/blender/pair-textures/{control,synth}.png (8.2 px/mm, rows = +y mm like the scan) and boxes.json.
"""
import json
import os
import sys

import cv2
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SYN = os.path.join(ROOT, "mechanical", "roland-copper", "synth")
sys.path.insert(0, SYN)
from sc.register import load_warp  # noqa: E402
from sc.geom import load_scan  # noqa: E402

S = 8.2  # px per mm of the raster
OUT = os.path.join(ROOT, "mechanical", "blender", "pair-textures")
os.makedirs(OUT, exist_ok=True)

w = load_warp()
img = load_scan()
# px -> mm affine from three points (the model is a similarity, so exact)
P = np.array([[1000.0, 2000.0], [2000.0, 2000.0], [1000.0, 3000.0]])
Q = np.asarray(w.apply(P))
A = cv2.getAffineTransform(P.astype(np.float32), Q.astype(np.float32))  # px -> mm
Ainv = cv2.invertAffineTransform(A)                                      # mm -> px

boxes = {}
for name, path in (("synth", "data/outline_mm.json"), ("control", "data/control/outline_mm.json")):
    o = json.load(open(os.path.join(SYN, path)))
    poly = np.array(o["edge"]["polygon_mm"], float)
    x0, y0 = poly.min(0) - 2.0
    x1, y1 = poly.max(0) + 2.0
    W = int(round((x1 - x0) * S))
    H = int(round((y1 - y0) * S))
    # dst pixel (u, v) -> mm (x0 + u/S, y0 + v/S) -> src px via Ainv
    M = Ainv @ np.array([[1 / S, 0, x0], [0, 1 / S, y0], [0, 0, 1]])
    M = M[:2]
    crop = cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderValue=255)
    cv2.imwrite(os.path.join(OUT, name + ".png"), crop)
    boxes[name] = {"x0": float(x0), "y0": float(y0), "x1": float(x1), "y1": float(y1), "w_px": W, "h_px": H, "px_per_mm": S}
    print(name, crop.shape, boxes[name])
json.dump(boxes, open(os.path.join(OUT, "boxes.json"), "w"), indent=1)
