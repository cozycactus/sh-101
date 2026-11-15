"""Pilot step 3: draw geom.json over the scan and alone; coverage numbers.

Usage: render.py <out dir> [scale]
Writes <out>/overlay.png (scan + new copper), <out>/copper.png (new copper alone, blue on white),
<out>/diff.png (red = scan copper not covered, green = new copper outside the scan copper), <out>/metrics.json.
"""
import json
import math
import pathlib
import sys

import cv2
import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon

PAD_D_MM = 2.0


def piece_pts(p, k=24):
    a, b = np.array(p["start"]), np.array(p["end"])
    if p["type"] == "seg":
        return np.array([a, b])
    m = np.array(p["mid"])
    # circle through a, m, b
    ax, ay = a; bx, by = m; cx, cy = b
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax**2 + ay**2) * (by - cy) + (bx**2 + by**2) * (cy - ay) + (cx**2 + cy**2) * (ay - by)) / d
    uy = ((ax**2 + ay**2) * (cx - bx) + (bx**2 + by**2) * (ax - cx) + (cx**2 + cy**2) * (bx - ax)) / d
    c = np.array([ux, uy]); r = np.hypot(*(a - c))
    t0 = math.atan2(ay - uy, ax - ux); tm = math.atan2(by - uy, bx - ux); t1 = math.atan2(cy - uy, cx - ux)
    def norm(t):
        return (t - t0) % (2 * math.pi)
    s1, sm = norm(t1), norm(tm)
    sweep = s1 if sm <= s1 else s1 - 2 * math.pi
    ang = t0 + np.linspace(0, sweep, k)
    return c + r * np.c_[np.cos(ang), np.sin(ang)]


def tangent(p, where):
    """Exact unit tangent of a piece at its start or end, in the direction of travel."""
    a, b = np.array(p["start"]), np.array(p["end"])
    if p["type"] == "seg":
        d = b - a
        return d / np.hypot(*d)
    m = np.array(p["mid"])
    ax, ay = a; bx, by = m; cx, cy = b
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax**2 + ay**2) * (by - cy) + (bx**2 + by**2) * (cy - ay) + (cx**2 + cy**2) * (ay - by)) / d
    uy = ((ax**2 + ay**2) * (cx - bx) + (bx**2 + by**2) * (ax - cx) + (cx**2 + cy**2) * (bx - ax)) / d
    c = np.array([ux, uy])
    q, ref = (a, m - a) if where == "start" else (b, b - m)
    r = q - c
    t = np.array([-r[1], r[0]]) / np.hypot(*r)
    return t if t @ ref > 0 else -t


def shapes(g):
    mm = g["mm_per_px"]
    polys = []
    for t in g["tracks"]:
        pts = np.concatenate([piece_pts(p) for p in t["pieces"]])
        w = max(t["width_px"], 0.3 / mm)
        polys.append(LineString(pts).buffer(w / 2, quad_segs=8))
    for z in g["zones"]:
        if len(z["outline"]) >= 3:
            polys.append(Polygon(z["outline"], [h for h in z["holes"] if len(h) >= 3]).buffer(0))
    for x, y in g["holes"]:
        polys.append(Point(x, y).buffer(PAD_D_MM / mm / 2, quad_segs=8))
    return shapely.union_all(polys)


def raster(geom, shape, scale=1.0):
    m = np.zeros(shape, np.uint8)
    gs = getattr(geom, "geoms", [geom])
    for p in gs:
        if p.is_empty:
            continue
        ext = (np.array(p.exterior.coords) * scale).round().astype(np.int32)
        cv2.fillPoly(m, [ext], 1)
        for h in p.interiors:
            cv2.fillPoly(m, [(np.array(h.coords) * scale).round().astype(np.int32)], 0)
    return m.astype(bool)


def main():
    out = pathlib.Path(sys.argv[1])
    S = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    z = np.load(out / "mask.npz")
    g = json.load(open(out / "geom.json"))
    gray, cu = z["gray"], z["copper"]
    geom = shapes(g)
    new = raster(geom, cu.shape)
    # pads are drawn at 2 mm; the scan holes are white dots inside them: count copper with drill dots filled
    inter = (new & cu).sum()
    metrics = {"orig_covered": round(float(inter / cu.sum()), 4),
               "extra": round(float((new & ~cu).sum() / new.sum()), 4),
               **g["stats"]}
    # kink check inside chains: angle between end tangent of piece i and start tangent of piece i+1
    kinks, kinks_in = [], []
    for t in g["tracks"]:
        P = t["pieces"]
        anc = np.array([a[:2] for a in t.get("anchors", [])]) if t.get("anchors") else np.zeros((0, 2))
        rad = np.array([a[2] for a in t.get("anchors", [])]) if t.get("anchors") else np.zeros(0)
        for p, q in zip(P[:-1], P[1:]):
            u, v = tangent(p, "end"), tangent(q, "start")
            k = math.degrees(math.acos(np.clip(u @ v, -1, 1)))
            j = np.array(p["end"])
            if len(anc) and np.any(np.hypot(*(anc - j).T) <= rad):
                kinks_in.append(k)          # hidden under the pad / junction copper
            else:
                kinks.append(k)
    radii = [p["r"] * g["mm_per_px"] for t in g["tracks"] for p in t["pieces"] if p["type"] == "arc"]
    metrics["arc_r_min_mm"] = round(min(radii), 3) if radii else None
    metrics["arcs_r_below_0.3mm"] = int(sum(r < 0.3 for r in radii))
    lens = [np.hypot(*(np.array(p["end"]) - p["start"])) * g["mm_per_px"] for t in g["tracks"] for p in t["pieces"]]
    metrics["piece_len_median_mm"] = round(float(np.median(lens)), 3)
    metrics["kink_max_deg"] = round(max(kinks), 2) if kinks else 0
    metrics["kinks_over_2deg_visible"] = int(sum(k > 2 for k in kinks))
    metrics["kinks_over_2deg_under_pads"] = int(sum(k > 2 for k in kinks_in))
    metrics["kink_p99_deg"] = round(float(np.percentile(kinks, 99)), 2) if kinks else 0
    json.dump(metrics, open(out / "metrics.json", "w"), indent=1)
    print(json.dumps(metrics))

    big = cv2.resize(gray, None, fx=S, fy=S, interpolation=cv2.INTER_CUBIC)
    newS = raster(shapely.affinity.scale(geom, S, S, origin=(0, 0)), big.shape)
    vis = cv2.cvtColor(big, cv2.COLOR_GRAY2BGR).astype(float)
    vis[newS] = 0.5 * vis[newS] + 0.5 * np.array([230, 120, 30])
    edge = cv2.morphologyEx(newS.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).astype(bool)
    vis[edge] = (180, 60, 0)
    cv2.imwrite(str(out / "overlay.png"), vis.astype(np.uint8))
    cop = np.full(big.shape + (3,), 255, np.uint8)
    cop[newS] = (200, 125, 70)
    for x, y in g["holes"]:
        cv2.circle(cop, (int(x * S), int(y * S)), int(0.4 / g["mm_per_px"] * S), (255, 255, 255), -1)
    cv2.imwrite(str(out / "copper.png"), cop)
    d = np.full(cu.shape + (3,), 255, np.uint8)
    d[cu & new] = (200, 200, 200)
    d[cu & ~new] = (0, 0, 255)
    d[new & ~cu] = (0, 170, 0)
    cv2.imwrite(str(out / "diff.png"), cv2.resize(d, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST))


if __name__ == "__main__":
    main()
