"""Task 8 run: copper mask of the full drawing -> work/copper_geom.json (tracks + zones, board mm).

Task 8b step after the vectorisation: track ends cut apart by silk are re-joined (rc.join), then the
hand-checked joins of holes-curated.json "joins" are applied (Task 6b); automatic joints named in
"no_joins" are dropped (Task 9c fix round 1).  The
vectoriser's own output is kept as work/copper_geom.prejoin.json; work/copper_geom.json is the joined
copper, its meta gains "joins" (one dict per joint: a, b, gap, silk, angle, width, components =
original ids, target, lateral, score, fill, weak; curated ones also "curated": true and "id"),
"component_map" (old id -> new id, only the ids that change)
and "join" (constants and counts).  meta["components"] stays the per-source-component table of the
vectoriser (original ids).  The summary's "bridge" holds rc.segment's silk-bridge piece counts per rule.

Also prints counts / width histogram / runtime, checks the vectoriser's result (pre-join: the
joints deliberately cross silk, off the copper mask) against the mask and renders overlays to
work/vec/:
  vec_<window>.png  left: drawing mapped to board mm with zones (blue) and tracks (orange, drawn at
                    their width with round caps), centre-lines dark red, centre-line points more
                    than OFF_MM from copper magenta;
                    right: mask vs vector, green both, red vector only (excess), blue mask only (missed).
"""
import json
import pathlib
import sys
import time

import cv2
import numpy as np
import shapely
from shapely.geometry import LineString, Polygon

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc import join as JN  # noqa: E402
from rc import vectorize as V  # noqa: E402
from rc.geom import IMG_H, IMG_W, load_ref_gray  # noqa: E402
from rc.register import REG_JSON, Warp  # noqa: E402
from rc.segment import segment  # noqa: E402
from rc.targets import load_curated  # noqa: E402

OUT = ROOT / "work" / "copper_geom.json"
PREJOIN = ROOT / "work" / "copper_geom.prejoin.json"
VEC = ROOT / "work" / "vec"
WINDOWS = {"VR12-15": (200, 155, 270, 215), "S2": (105, 160, 135, 205), "IC17": (311, 185, 323, 204)}
RES = 20.0          # overlay px per mm
OFF_MM = 0.12       # a centre-line point farther than this from copper is "off copper" (~2 px)
CAP_MM = 0.1        # an end cap sticking out of the copper by more than this is counted
JN_BINS = (0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0)   # join gap histogram, mm


def inverse_affine(warp):
    """Least-squares affine mm -> px over the whole drawing (the warp is smooth)."""
    gx, gy = np.meshgrid(np.linspace(0, IMG_W, 40), np.linspace(0, IMG_H, 10))
    px = np.c_[gx.ravel(), gy.ravel()]
    mm = warp.apply(px)
    return np.linalg.lstsq(np.c_[mm, np.ones(len(mm))], px, rcond=None)[0]     # (3, 2)


def to_px(A, mm):
    mm = np.asarray(mm, float)
    return np.c_[mm, np.ones(len(mm))] @ A


def raster_mm(img, A, x0, y0, w, h, res, interp=cv2.INTER_NEAREST):
    """Sample a drawing-resolution image on the board-mm grid x0 + u/res, y0 + v/res."""
    M = np.array([[A[0, 0] / res, A[1, 0] / res, A[0, 0] * x0 + A[1, 0] * y0 + A[2, 0]],
                  [A[0, 1] / res, A[1, 1] / res, A[0, 1] * x0 + A[1, 1] * y0 + A[2, 1]]])
    return cv2.warpAffine(img, M, (w, h), flags=interp | cv2.WARP_INVERSE_MAP, borderValue=0)


def shapes(c):
    tr = [LineString(t.pts).buffer(t.width / 2, quad_segs=8) if len(t.pts) > 1 and LineString(t.pts).length > 0
          else shapely.Point(t.pts[0]).buffer(t.width / 2, quad_segs=8) for t in c.tracks]
    zo = [Polygon(z.polygon, z.holes) for z in c.zones]
    return tr, zo


def fill(canvas, geoms, x0, y0, res, val=1):
    for g in geoms:
        for p in V._polygons(g):
            ext = np.round((np.asarray(p.exterior.coords) - [x0, y0]) * res).astype(np.int32)
            cv2.fillPoly(canvas, [ext], val)
            for h in p.interiors:
                cv2.fillPoly(canvas, [np.round((np.asarray(h.coords) - [x0, y0]) * res).astype(np.int32)], 0)
    return canvas


def render(c, tr, zo, gray, cu, A, off_pts, name, box):
    x0, y0, x1, y1 = box
    w, h = int((x1 - x0) * RES), int((y1 - y0) * RES)
    win = shapely.box(x0, y0, x1, y1)
    g = raster_mm(gray, A, x0, y0, w, h, RES, cv2.INTER_LINEAR)
    m = raster_mm(cu.astype(np.uint8), A, x0, y0, w, h, RES) > 0
    img = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR).astype(np.float32)
    zm = fill(np.zeros((h, w), np.uint8), [z for z in zo if z.intersects(win)], x0, y0, RES)
    tm = fill(np.zeros((h, w), np.uint8), [t for t in tr if t.intersects(win)], x0, y0, RES)
    img[zm > 0] = img[zm > 0] * 0.55 + np.array([255, 120, 0]) * 0.45
    img[tm > 0] = img[tm > 0] * 0.55 + np.array([0, 150, 255]) * 0.45
    img = img.astype(np.uint8)
    for t in c.tracks:
        p = np.asarray(t.pts)
        if not LineString(p if len(p) > 1 else np.r_[p, p]).intersects(win):
            continue
        q = np.round((p - [x0, y0]) * RES).astype(np.int32)
        cv2.polylines(img, [q], False, (0, 0, 140), 1, cv2.LINE_AA)
        for e in (q[0], q[-1]):
            cv2.circle(img, tuple(int(v) for v in e), 2, (0, 0, 140), -1)
    for p in off_pts:
        if x0 <= p[0] <= x1 and y0 <= p[1] <= y1:
            cv2.circle(img, (int((p[0] - x0) * RES), int((p[1] - y0) * RES)), 4, (255, 0, 255), 2)
    v = (zm > 0) | (tm > 0)
    diff = np.full((h, w, 3), 255, np.uint8)
    diff[m & v] = (90, 200, 90)
    diff[v & ~m] = (40, 40, 230)
    diff[m & ~v] = (230, 120, 40)
    cv2.imwrite(str(VEC / f"vec_{name}.png"), np.hstack([img, diff]))
    return {"window": name, "box_mm": list(box), "mask_px": int(m.sum()), "vector_px": int(v.sum()),
            "precision": float((m & v).sum() / max(v.sum(), 1)), "recall": float((m & v).sum() / max(m.sum(), 1))}


def cross_component(c, tr, lab, A, x0, y0, W, H, res, min_px=3):
    """Tracks whose copper (drawn at their width) covers >= min_px mask pixels of another component."""
    labm = raster_mm(lab.astype(np.float32), A, x0, y0, W, H, res).astype(np.int64)
    out = []
    for i, (t, g) in enumerate(zip(c.tracks, tr)):
        bx0, by0, bx1, by1 = g.bounds
        u0, v0 = max(int((bx0 - x0) * res) - 1, 0), max(int((by0 - y0) * res) - 1, 0)
        u1, v1 = min(int((bx1 - x0) * res) + 2, W), min(int((by1 - y0) * res) + 2, H)
        m = fill(np.zeros((v1 - v0, u1 - u0), np.uint8), [g], x0 + u0 / res, y0 + v0 / res, res) > 0
        ids, n = np.unique(labm[v0:v1, u0:u1][m], return_counts=True)
        for j, k in zip(ids, n):
            if j and j != t.component and k >= min_px:
                p = np.asarray(t.pts)
                out.append({"track": i, "component": t.component, "other": int(j), "px": int(k),
                            "width": t.width, "at_mm": np.round(p[len(p) // 2], 2).tolist()})
    return out


def main():
    VEC.mkdir(parents=True, exist_ok=True)
    gray = load_ref_gray()
    t = time.time()
    seg_stats = {}
    masks = segment(gray, stats=seg_stats)
    cu = masks.copper
    t_seg = time.time() - t
    warp = Warp.load(REG_JSON)
    stats = {}
    t = time.time()
    c = V.vectorize(cu, warp, stats)
    t_vec = time.time() - t
    comps = stats["components"]
    area = sum(x["area_mm2"] for x in comps)
    zarea = sum(x["area_mm2"] for x in comps if x["kind"] == "zone")
    lens = [float(np.hypot(*np.diff(np.asarray(tk.pts), axis=0).T).sum()) for tk in c.tracks]
    widths = sorted({tk.width for tk in c.tracks})
    hist = {f"{w:.1f}": {"tracks": sum(1 for tk in c.tracks if tk.width == w),
                         "length_mm": round(sum(L for tk, L in zip(c.tracks, lens) if tk.width == w), 1)}
            for w in widths}
    # centre-line points off copper
    A = inverse_affine(warp)
    _, lab, _, _ = cv2.connectedComponentsWithStats(cu.astype(np.uint8), connectivity=8)
    filled = V._fill_small_holes(cu, lab) > 0          # a pad-centre end inside a drill hole is on copper
    far = cv2.distanceTransform((~filled).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    off, off_tracks = [], set()
    for i, tk in enumerate(c.tracks):
        p = np.asarray(tk.pts)
        q = np.round(to_px(A, p)).astype(int)
        q[:, 0] = q[:, 0].clip(0, IMG_W - 1)
        q[:, 1] = q[:, 1].clip(0, IMG_H - 1)
        bad = far[q[:, 1], q[:, 0]] * V.K > OFF_MM
        if bad.any():
            off_tracks.add(i)
            off.extend(p[bad].tolist())
    n_pts = sum(len(tk.pts) for tk in c.tracks)
    # round end caps that stick out of the copper
    dtin = cv2.distanceTransform(filled.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    caps = []
    for i, tk in enumerate(c.tracks):
        q = np.round(to_px(A, [tk.pts[0], tk.pts[-1]])).astype(int)
        over = tk.width / 2 - dtin[q[:, 1].clip(0, IMG_H - 1), q[:, 0].clip(0, IMG_W - 1)] * V.K
        caps += [round(float(o), 3) for o in over if o > CAP_MM]
    tr, zo = shapes(c)
    bx = warp.apply(np.array([[0, 0], [IMG_W, IMG_H]], float))
    bx0, by0, bx1, by1 = np.floor(bx.min(0)).tolist() + np.ceil(bx.max(0)).tolist()
    res_all = 1 / V.K
    W, H = int((bx1 - bx0) * res_all), int((by1 - by0) * res_all)
    m_all = raster_mm(cu.astype(np.uint8), A, bx0, by0, W, H, res_all) > 0
    v_all = fill(np.zeros((H, W), np.uint8), zo + tr, bx0, by0, res_all) > 0
    overall = {"precision": float((m_all & v_all).sum() / v_all.sum()), "recall": float((m_all & v_all).sum() / m_all.sum())}
    wins = [render(c, tr, zo, gray, cu, A, off, n, b) for n, b in WINDOWS.items()]
    cross = cross_component(c, tr, lab, A, bx0, by0, W, H, res_all)
    report = {
        "runtime_s": {"segment": round(t_seg, 2), "vectorize": round(t_vec, 2),
                      **{k: round(v, 2) for k, v in stats.items() if k.startswith("t_")}},
        "bridge": seg_stats["bridge"],
        "components": {"total": len(comps), "tracks": sum(1 for x in comps if x["kind"] == "tracks"),
                       "zones": sum(1 for x in comps if x["kind"] == "zone"),
                       "zone_area_share": round(zarea / area, 4), "area_mm2": round(area, 1)},
        "tracks": len(c.tracks), "zones": len(c.zones), "zone_holes": sum(len(z.holes) for z in c.zones),
        "track_length_mm": round(sum(lens), 1), "track_points": n_pts,
        "short_tracks_lt_0.3mm": sum(1 for L in lens if L < 0.3), "dots": stats["dots"], "rings": stats["rings"],
        **{k: stats[k] for k in ("polylines", "spurs_pruned", "width_cuts", "tips_pulled_back",
                                 "junction_connectors")},
        "caps_off_copper": {"threshold_mm": CAP_MM, "ends": len(caps), "of_ends": 2 * len(c.tracks),
                            "worst_mm": max(caps, default=0.0)},
        "width_hist": hist,
        "off_copper": {"threshold_mm": OFF_MM, "points": len(off), "of_points": n_pts, "tracks": len(off_tracks)},
        "coverage_overall": overall, "windows": wins, "cross_component_overlaps": cross,
        "zone_components": [x for x in comps if x["kind"] == "zone"],
    }
    meta = {"source": "rc.segment copper mask of kicad_pcb-reference-1.png", "warp": warp.model,
            "units": "board mm", "constants": {k: getattr(V, k) for k in (
                "ZONE_P95_MM", "DP_MM", "STEP_MM", "WIDTH_ROUND_MM", "WIDTH_MIN_MM", "WIDTH_BIAS_PX",
                "HOLE_FILL_MM2", "ZONE_HOLE_MIN_MM2", "ZONE_CLOSE_PX", "ZONE_MIN_MM2", "SPUR_K", "SPUR_PX",
                "SPLIT_DW_MM", "SPLIT_MIN_MM", "SMOOTH_MM", "CHUNK_MM", "TIP_TOL_PX")},
            "components": comps}
    V.save(c, PREJOIN, meta)
    jstats = {}
    t = time.time()
    cur = load_curated()
    cj, joins = JN.join_silk_cuts(c, masks, warp, jstats, curated=cur.get("joins", []),
                                  no_joins=cur.get("no_joins", []))
    cmap = jstats.pop("component_map")
    gaps = np.array([j["gap"] for j in joins])
    report["join"] = {"runtime_s": round(time.time() - t, 2), **jstats,
                      "by_target": {k: sum(1 for j in joins if j["target"] == k) for k in ("end", "track", "zone")},
                      "gap_hist_mm": {f"{a:.2f}-{b:.2f}": int(((gaps > a) & (gaps <= b)).sum())
                                      for a, b in zip(JN_BINS[:-1], JN_BINS[1:])},
                      "components_after": len({tk.component for tk in cj.tracks} | {z.component for z in cj.zones})}
    # joint end points rounded as V.save rounds the track points, so they match the file exactly
    joins_out = [{**j, "a": [round(v, 5) for v in j["a"]], "b": [round(v, 5) for v in j["b"]]} for j in joins]
    jmeta = {**meta, "joins": joins_out, "component_map": {str(k): v for k, v in sorted(cmap.items())},
             "join": {"source": "rc.join.join_silk_cuts on the vectoriser output (copper_geom.prejoin.json)",
                      "constants": {k: getattr(JN, k) for k in (
                          "GAP_MAX_MM", "ANGLE_MIN_DEG", "SILK_MIN", "DW_MAX_MM", "TAN_NEAR_MM", "TAN_FAR_MM",
                          "SIDE_MIN_LEN_MM", "EVIDENCE_FRAC", "WEAK_FILL", "SILK_RIM_PX", "HOLE_PX",
                          "CURATED_TOL_MM", "NO_JOIN_TOL_MM")},
                      "stats": report["join"]}}
    V.save(cj, OUT, jmeta)
    (VEC / "summary.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "zone_components"}, indent=1))


if __name__ == "__main__":
    main()
