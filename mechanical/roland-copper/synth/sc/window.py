"""One window through the package: scan -> mask -> graph -> arcs and pours in Roland mm -> metrics, pictures.

python -m sc.window vco [--out work/vco] [--no-images]
Steps (sc.pipeline, cached under work/cache): mask-<name> (scan file, window, mask code), geom-<name> (mask, params,
graph / fit / pours / teardrops code).  Writes <out>/geom.json ("frame": "roland_mm"), holes.json ("frame": "scan_px"),
spurs.json (journal of pruned spurs, scan px), metrics.json and the pictures; tools/build_pcb.py turns geom.json into
a KiCad board.
"""
import json
import pathlib

import cv2
import numpy as np

from . import fit, geom, graph, mask, pipeline, pours, report, teardrops
from .geom import MM_PX, px_to_mm

SYNTH = pathlib.Path(__file__).resolve().parents[1]
PARAMS = {"disc_mm": 2.0, "tol_mm": fit.TOL_MM, "bias_mm": fit.BIAS_MM, "flat_deg": fit.FLAT_DEG, "pad_d_mm": 2.0, "drill_mm": 0.8, "width_step_mm": 0.05,
          "width_min_mm": 0.3, "edge_px": [-2, -2, 525, 455]}
PILOT_PARAMS = dict(PARAMS, bias_mm=None, flat_deg=None)      # pilot 1 behaviour, to check the port


def _mask_step(scan, win):
    return mask.window_mask(geom.load_scan(scan), win)


def hole_component(lab, x, y, r=6):
    """Copper component of a pad: the most common non-zero label within r px of the hole centre."""
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    m = np.hypot(xx, yy) <= r
    ys_ = np.clip(int(round(y)) + yy[m], 0, lab.shape[0] - 1)
    xs_ = np.clip(int(round(x)) + xx[m], 0, lab.shape[1] - 1)
    v = lab[ys_, xs_]
    v = v[v > 0]
    return int(np.bincount(v).argmax()) if len(v) else 0


def board_width(w_mm, p):
    return round(max(round(w_mm / p["width_step_mm"]) * p["width_step_mm"], p["width_min_mm"]), 4)


def _geom_step(m, params):
    p = params
    cu, origin = m["copper"], m["origin"]
    holes = np.array([h[:2] for h in m["holes"]], float).reshape(-1, 2)
    filled = graph.fill_small(cu)
    pour = pours.local_pours(filled, p["disc_mm"])
    _, lab = cv2.connectedComponents(filled.astype(np.uint8), connectivity=8)
    chs, stats, journal = graph.chains(filled & ~pour, holes, pour, lab)

    tracks = []
    for ch in chs:
        anchors = [{"xy": px_to_mm(e["xy"], origin), "kind": e["kind"], "r": e["r"] * MM_PX} for e in ch["ends"]]
        w_meas = ch["width_px"] * MM_PX
        pcs = fit.fit_chain(px_to_mm(ch["pts"], origin), anchors, w_meas, p["tol_mm"], bias_mm=p["bias_mm"],
                            flat_deg=p["flat_deg"])
        if not pcs:
            continue
        w = board_width(w_meas, p)
        tracks.append({
            "id": f"t{len(tracks) + 1}", "comp": ch["comp"], "width_mm": w, "width_meas_mm": round(w_meas, 4),
            "pieces": pcs, "frame": "roland_mm",
            "ends": [{"kind": e["kind"], "ref": e["ref"]} for e in ch["ends"]],
            # anchor discs (x, y, radius mm): joins inside them are hidden under pad / junction copper
            "anchors": [[*px_to_mm(e["xy"], origin).tolist(),
                         (graph.PAD_R_PX if e["kind"] == "pad" else max(e["r"] / 0.9, ch["width_px"] / 2)) * MM_PX]
                        for e in ch["ends"]],
        })
    pads = [{"id": f"p{i + 1}", "xy": px_to_mm(h[:2], origin).tolist(), "comp": hole_component(lab, h[0], h[1]),
             "src": h[4], "d": p["pad_d_mm"], "drill": p["drill_mm"], "frame": "roland_mm"}
            for i, h in enumerate(m["holes"])]
    zones = pours.pour_zones(pour, origin, lab)

    tds = []
    for t in tracks:
        pl = fit.polyline(t["pieces"])
        for k, e in enumerate(t["ends"]):
            if e["kind"] != "pad":
                continue
            pad = pads[e["ref"]]
            poly = teardrops.teardrop(pad["xy"], pl if k == 0 else pl[::-1], pad["d"] / 2, t["width_mm"])
            if poly is not None:
                tds.append({"id": f"td{len(tds) + 1}", "track": t["id"], "pad": pad["id"], "comp": t["comp"],
                            "outline": poly.tolist(), "frame": "roland_mm"})
    e = p["edge_px"]
    edge = px_to_mm([[e[0], e[1]], [e[2], e[3]]], origin).ravel().tolist()
    stats.update({"tracks": len(tracks), "zone_components": len({z["comp"] for z in zones})})
    return {"frame": "roland_mm", "mm_per_px": MM_PX, "scale_note": "temporary: roland_mm = scan px * MM_PX (Task 4)",
            "window": {"name": m.get("name"), "box_px": list(m["box"]), "origin_px": list(origin)},
            "edge": edge, "tracks": tracks, "zones": zones, "pads": pads, "teardrops": tds,
            "stats": stats, "spurs": journal}


def run(name, out_dir=None, cache_dir=None, images=True, log=print, params=None, tag=""):
    win = geom.window(name)
    out = pathlib.Path(out_dir or SYNTH / "work" / name)
    out.mkdir(parents=True, exist_ok=True)
    m = pipeline.step(f"mask-{name}", {"scan": geom.SCAN, "win": win}, _mask_step, cache_dir=cache_dir, log=log,
                      code_deps=(mask, geom))
    m = dict(m, name=name)
    g = pipeline.step(f"geom-{name}{tag}", {"m": m, "params": params or PARAMS}, _geom_step, cache_dir=cache_dir, log=log,
                      code_deps=(graph, fit, pours, teardrops, geom))
    met = report.metrics(g, m)
    json.dump({k: v for k, v in g.items() if k != "spurs"}, open(out / "geom.json", "w"))
    json.dump({"frame": "scan_px", "origin": list(m["origin"]), "window": list(m["box"]),
               "holes": m["holes"], "dip_candidates": m["dip_candidates"]}, open(out / "holes.json", "w"), indent=1)
    json.dump({"frame": "scan_px", "origin": list(m["origin"]), "spurs": g["spurs"]}, open(out / "spurs.json", "w"))
    json.dump(met, open(out / "metrics.json", "w"), indent=1)
    imgs = report.images(g, m, out) if images else {}
    return {"geom": g, "mask": m, "metrics": met, "images": imgs, "out": out}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--out")
    ap.add_argument("--no-images", action="store_true")
    ap.add_argument("--pilot", action="store_true", help="pilot 1 behaviour (bias_mm=None, flat_deg=None)")
    ap.add_argument("--live", action="store_true", help="put this window on work/live.html (default mode only)")
    a = ap.parse_args(argv)
    r = run(a.name, a.out, images=not a.no_images, params=PILOT_PARAMS if a.pilot else None,
            tag="-pilot" if a.pilot else "")
    print(json.dumps(r["metrics"]))
    if a.live and not a.pilot:
        work = SYNTH / "work"
        rel = lambda p: str(pathlib.Path(p).resolve().relative_to(work.resolve()))  # noqa: E731
        pilot_m = work / f"{a.name}-pilot" / "metrics.json"
        pilot1 = SYNTH / "pilot" / "out" / "metrics.json"
        win = geom.window(a.name)
        report.write_live(work / "live-data.json", window={
            "name": a.name, "title": win.get("note", a.name), "box_px": list(win["box"]),
            "images": {k: rel(v) for k, v in r["images"].items()},
            "metrics": r["metrics"],
            "pilot_mode": json.loads(pilot_m.read_text()) if pilot_m.exists() else None,
            "pilot1": json.loads(pilot1.read_text()) if pilot1.exists() else None,
        })


if __name__ == "__main__":
    main()
