"""Metrics, pictures and the live page (pilot 1 render.py, in the package).

metrics(geom, mask) -> dict
    covered = |O & N| / |O|, extra = |N \\ O| / |N| on the window raster (O = scan copper mask, N = new copper:
    tracks at their board width (>= 0.3 mm), pours with their holes, pads at their diameter), plus kinks (angle
    between the exact end tangent of a piece and the start tangent of the next; joins inside a pad / junction disc
    counted apart), arc radii and piece lengths.  Task 14b moves this to the filled KiCad board.
images(geom, mask, out_dir) -> {name: path}: scan.png, copper.png, overlay.png, diff.png (window only).
write_live(data_path, ...) -> dict: updates work/live-data.json, which work/live.html loads.
"""
import datetime
import json
import math
import pathlib

import cv2
import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon

from . import fit
from .geom import MM_PX

WIDTH_MIN_MM = 0.3


def shapes_mm(geom):
    polys = []
    for t in geom["tracks"]:
        pts = fit.polyline(t["pieces"], k=24)
        polys.append(LineString(pts).buffer(max(t["width_mm"], WIDTH_MIN_MM) / 2, quad_segs=8))
    for z in geom["zones"]:
        if len(z["outline"]) >= 3:
            polys.append(Polygon(z["outline"], [h for h in z["holes"] if len(h) >= 3]).buffer(0))
    for p in geom["pads"]:
        polys.append(Point(*p["xy"]).buffer(p["d"] / 2, quad_segs=8))
    return shapely.union_all(polys)


def to_px(g, origin, scale=1.0):
    """Roland mm geometry -> window px (times scale)."""
    g = affinity.scale(g, 1 / MM_PX, 1 / MM_PX, origin=(0, 0))
    g = affinity.translate(g, -origin[0], -origin[1])
    return affinity.scale(g, scale, scale, origin=(0, 0)) if scale != 1 else g


def raster(g, shape):
    m = np.zeros(shape, np.uint8)
    for p in getattr(g, "geoms", [g]):
        if p.is_empty or p.geom_type != "Polygon":
            continue
        cv2.fillPoly(m, [np.array(p.exterior.coords).round().astype(np.int32)], 1)
        for h in p.interiors:
            cv2.fillPoly(m, [np.array(h.coords).round().astype(np.int32)], 0)
    return m.astype(bool)


def _deg(u, v):
    return math.degrees(math.acos(np.clip(u @ v, -1, 1)))


def metrics(geom, mask):
    cu = mask["copper"]
    new = raster(to_px(shapes_mm(geom), mask["origin"]), cu.shape)
    m = {"orig_covered": round(float((new & cu).sum() / cu.sum()), 4),
         "extra": round(float((new & ~cu).sum() / new.sum()), 4)}
    kinks, kinks_in = [], []
    for t in geom["tracks"]:
        P = t["pieces"]
        anc = np.array([a[:2] for a in t["anchors"]]) if t.get("anchors") else np.zeros((0, 2))
        rad = np.array([a[2] for a in t["anchors"]]) if t.get("anchors") else np.zeros(0)
        for p, q in zip(P[:-1], P[1:]):
            k = _deg(fit.piece_tangent(p, "end"), fit.piece_tangent(q, "start"))
            j = np.array(p["end"])
            (kinks_in if len(anc) and np.any(np.hypot(*(anc - j).T) <= rad) else kinks).append(k)
    radii = [p["r"] for t in geom["tracks"] for p in t["pieces"] if p["type"] == "arc"]
    lens = [np.hypot(*(np.array(p["end"]) - p["start"])) for t in geom["tracks"] for p in t["pieces"]]
    m.update({
        "arcs": sum(p["type"] == "arc" for t in geom["tracks"] for p in t["pieces"]),
        "segments": sum(p["type"] == "seg" for t in geom["tracks"] for p in t["pieces"]),
        "zones": len(geom["zones"]), "pads": len(geom["pads"]), "teardrops": len(geom.get("teardrops", [])),
        "arc_r_min_mm": round(min(radii), 3) if radii else None,
        "arcs_r_below_0.3mm": int(sum(r < 0.3 for r in radii)),
        "piece_len_median_mm": round(float(np.median(lens)), 3) if lens else None,
        "kink_max_deg": round(max(kinks), 2) if kinks else 0,
        "kinks_over_0.1deg_visible": int(sum(k > 0.1 for k in kinks)),
        "kinks_over_2deg_visible": int(sum(k > 2 for k in kinks)),
        "kinks_over_2deg_under_pads": int(sum(k > 2 for k in kinks_in)),
        "kink_p99_deg": round(float(np.percentile(kinks, 99)), 2) if kinks else 0,
    })
    m.update(geom.get("stats", {}))
    return m


def images(geom, mask, out_dir, scale=2):
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    gray, cu = mask["gray"], mask["copper"]
    S = scale
    big = cv2.resize(gray, None, fx=S, fy=S, interpolation=cv2.INTER_CUBIC)
    newS = raster(to_px(shapes_mm(geom), mask["origin"], S), big.shape)
    paths = {}
    cv2.imwrite(str(out / "scan.png"), big)
    paths["scan"] = out / "scan.png"
    vis = cv2.cvtColor(big, cv2.COLOR_GRAY2BGR).astype(float)
    vis[newS] = 0.5 * vis[newS] + 0.5 * np.array([230, 120, 30])
    edge = cv2.morphologyEx(newS.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).astype(bool)
    vis[edge] = (180, 60, 0)
    cv2.imwrite(str(out / "overlay.png"), vis.astype(np.uint8))
    paths["overlay"] = out / "overlay.png"
    cop = np.full(big.shape + (3,), 255, np.uint8)
    cop[newS] = (200, 125, 70)
    ox, oy = mask["origin"]
    for p in geom["pads"]:
        x, y = (np.array(p["xy"]) / MM_PX - (ox, oy)) * S
        cv2.circle(cop, (int(round(x)), int(round(y))), int(round(p["drill"] / 2 / MM_PX * S)), (255, 255, 255), -1)
    cv2.imwrite(str(out / "copper.png"), cop)
    paths["copper"] = out / "copper.png"
    new = raster(to_px(shapes_mm(geom), mask["origin"]), cu.shape)
    d = np.full(cu.shape + (3,), 255, np.uint8)
    d[cu & new] = (200, 200, 200)
    d[cu & ~new] = (0, 0, 255)
    d[new & ~cu] = (0, 170, 0)
    cv2.imwrite(str(out / "diff.png"), cv2.resize(d, None, fx=S, fy=S, interpolation=cv2.INTER_NEAREST))
    paths["diff"] = out / "diff.png"
    return paths


# ---------------------------------------------------------------- live page
LIVE_DEFAULT = {"title": "Synth board Rev-B — медь Roland 052H398-2", "updated": None, "windows": [], "tasks": []}


def write_live(data_path, tasks=None, window=None, note=None):
    """Update the live page data (JSON, loaded by work/live.html) and return it.

    tasks   list of {"task", "status", "date"[, "note"]}; merged into the journal by "task" (new ones appended).
    window  {"name", "title", "images": {"scan", "new", "overlay", "diff"} (paths relative to the page),
            "metrics": {...}, "pilot": {...}}; replaces the window of the same name.
    The file is rewritten atomically; everything not passed is kept as it was."""
    p = pathlib.Path(data_path)
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        data = json.loads(json.dumps(LIVE_DEFAULT))
    for k, v in LIVE_DEFAULT.items():
        data.setdefault(k, json.loads(json.dumps(v)))
    for t in tasks or []:
        for row in data["tasks"]:
            if row["task"] == t["task"]:
                row.update(t)
                break
        else:
            data["tasks"].append(dict(t))
    if window:
        data["windows"] = [w for w in data["windows"] if w["name"] != window["name"]] + [window]
    if note is not None:
        data["note"] = note
    data["updated"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.replace(p)
    return data


def main(argv=None):
    """python -m sc.report live [--task "Task 2a" --status "в работе" --date 2026-11-16 --note ...]"""
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["live"])
    ap.add_argument("--data", default=str(pathlib.Path(__file__).resolve().parents[1] / "work" / "live-data.json"))
    ap.add_argument("--task")
    ap.add_argument("--status")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    ap.add_argument("--note")
    a = ap.parse_args(argv)
    tasks = None
    if a.task:
        row = {"task": a.task, "status": a.status or "", "date": a.date}
        if a.note:
            row["note"] = a.note
        tasks = [row]
    d = write_live(a.data, tasks=tasks)
    print(f"{a.data}: {len(d['tasks'])} tasks, {len(d['windows'])} windows, updated {d['updated']}")


if __name__ == "__main__":
    main()
