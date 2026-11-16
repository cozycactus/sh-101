"""Task 13a: pictures of the whole `orig` board -- overview and 20 mm pieces (scan / new / overlay).

python -m sc.origboard pictures      (after `build`: reads work/task-13a/orig/orig.kicad_pcb, refilled by the DRC)

new      the B.Cu copper KiCad has after the fill (tools/board_copper.py), pads with their drill, F.Cu J wires
         (magenta), via rings, footprint courtyards (thin yellow; the power block and draft parts orange) with references.
overlay  the scan, our copper tinted blue with its edge; red = scan copper (9a) we do not cover, green = our copper
         on paper.
"""
import json
import math
import pathlib

import cv2
import numpy as np

from . import board as B, fit, geom, register

SYNTH = pathlib.Path(__file__).resolve().parents[1]
WORK = SYNTH / "work"

PIECES = [  # (name, centre x, y Roland mm) -- 20 mm pieces
    ("VR8", 370.0, 282.0),
    ("P1-P7", 94.0, 268.0),
    ("P6-P12", 108.0, 268.0),
    ("T1-corner", 66.0, 306.0),
    ("T1-corner-right", 84.0, 306.0),
    ("gap4", 287.0, 302.0),
    ("VCO", 336.0, 300.0),
    ("P83-P92", 495.0, 266.0),
]


def _j(p):
    return json.loads(pathlib.Path(p).read_text())


def _polys(lst):
    for p in lst:
        yield np.asarray(p["outline"], float), [np.asarray(h, float) for h in p.get("holes", [])]


class Frame:
    def __init__(self, box_mm, warp, pad_px=10):
        self.warp = warp
        q = fit._mm_to_px(warp, np.array([[box_mm[0], box_mm[1]], [box_mm[2], box_mm[1]], [box_mm[0], box_mm[3]],
                                          [box_mm[2], box_mm[3]]], float))
        self.x0, self.y0 = (np.floor(q.min(axis=0)) - pad_px).astype(int)
        self.x1, self.y1 = (np.ceil(q.max(axis=0)) + pad_px).astype(int)
        self.shape = (int(self.y1 - self.y0), int(self.x1 - self.x0))

    def p(self, X, S=1.0):
        return (fit._mm_to_px(self.warp, np.asarray(X, float).reshape(-1, 2)) - (self.x0, self.y0)) * S


def raster(cp, fr, S):
    """Our B.Cu copper (tracks, pads, filled zones) as a mask in the frame (scale S)."""
    h, w = fr.shape
    m = np.zeros((int(h * S), int(w * S)), np.uint8)
    for kind in ("tracks", "pads"):
        for it in cp[kind]:
            if kind == "pads" and it["drill"] >= min(it["size"]) - 1e-3:
                continue                                     # NPTH (MH): a hole, no copper
            for o, hs in _polys(it["poly"]):
                cv2.fillPoly(m, [np.round(fr.p(o, S)).astype(np.int32)], 1)
                for hh in hs:
                    cv2.fillPoly(m, [np.round(fr.p(hh, S)).astype(np.int32)], 0)
    for z in cp["zones"]:
        for o, hs in _polys(z["filled"]):
            cv2.fillPoly(m, [np.round(fr.p(o, S)).astype(np.int32)], 1)
            for hh in hs:
                cv2.fillPoly(m, [np.round(fr.p(hh, S)).astype(np.int32)], 0)
    return m.astype(bool)


def scan_O(fr, S):
    gz = np.load(WORK / "graph.npz")
    origin = np.asarray(gz["origin"], int)
    H, W = gz["filled"].shape
    O = np.zeros(fr.shape, bool)
    xs0, ys0 = max(fr.x0, origin[0]), max(fr.y0, origin[1])
    xs1, ys1 = min(fr.x1, origin[0] + W), min(fr.y1, origin[1] + H)
    if xs1 > xs0 and ys1 > ys0:
        O[ys0 - fr.y0:ys1 - fr.y0, xs0 - fr.x0:xs1 - fr.x0] = gz["filled"][ys0 - origin[1]:ys1 - origin[1],
                                                                            xs0 - origin[0]:xs1 - origin[0]]
    return cv2.resize(O.astype(np.uint8), (int(fr.shape[1] * S), int(fr.shape[0] * S)),
                      interpolation=cv2.INTER_NEAREST).astype(bool)


def panels(gray, cp, doc, facts, fr, S, labels=True, special=()):
    h, w = fr.shape
    g = gray[max(fr.y0, 0):fr.y1, max(fr.x0, 0):fr.x1]
    g = cv2.copyMakeBorder(g, max(0, -fr.y0), h - g.shape[0] - max(0, -fr.y0), max(0, -fr.x0),
                           w - g.shape[1] - max(0, -fr.x0), cv2.BORDER_CONSTANT, value=255)
    big = cv2.resize(g, (int(w * S), int(h * S)), interpolation=cv2.INTER_CUBIC if S > 1 else cv2.INTER_AREA)
    N = raster(cp, fr, S)
    O = scan_O(fr, S)
    new = np.full(big.shape + (3,), 255, np.uint8)
    new[N] = (60, 120, 210)
    lw = max(1, int(round(S / 2)))
    for t in doc["tracks"]:
        if t.get("layer") == "F.Cu":
            q = np.round(fr.p([t["start"], t["end"]], S)).astype(np.int32)
            cv2.line(new, tuple(q[0]), tuple(q[1]), (200, 0, 200), max(1, int(0.6 / 0.1215 * S)), cv2.LINE_AA)
    for v in doc["vias"]:
        c = np.round(fr.p(v["xy"], S)[0]).astype(int)
        cv2.circle(new, tuple(c), max(1, int(v["d"] / 2 / 0.1215 * S)), (200, 0, 200), -1)
        cv2.circle(new, tuple(c), max(1, int(v["drill"] / 2 / 0.1215 * S)), (255, 255, 255), -1)
    from . import origboard as Ob
    for f in doc["footprints"]:
        for q in f["pads"]:
            if q.get("drop") or "xy" not in q:
                continue
            c = np.round(fr.p(q["xy"], S)[0]).astype(int)
            if q.get("drill"):
                cv2.circle(new, tuple(c), max(1, int(q["drill"] / 2 / 0.1215 * S)), (255, 255, 255), -1)
        fa = facts.get(f.get("lib") or "") if f.get("lib") else None
        if fa and fa.get("courtyard"):
            poly = Ob.courtyard_poly({"xy": f["xy"], "rot": f.get("rot", 0.0)}, fa["courtyard"])
            q = np.round(fr.p(np.asarray(poly.exterior.coords), S)).astype(np.int32)
            col = (0, 140, 255) if f["ref"] in special else (0, 200, 220)
            cv2.polylines(new, [q], True, col, lw, cv2.LINE_AA)
            if labels and S >= 2:
                c = q.mean(axis=0).astype(int)
                cv2.putText(new, f["ref"], (int(c[0]) - 10, int(c[1])), cv2.FONT_HERSHEY_SIMPLEX, 0.35 * S / 2,
                            (0, 0, 0), 1, cv2.LINE_AA)
    vis = cv2.cvtColor(big, cv2.COLOR_GRAY2BGR).astype(float)
    vis[N] = 0.55 * vis[N] + 0.45 * np.array([230, 120, 30])
    vis[O & ~N] = 0.4 * vis[O & ~N] + 0.6 * np.array([0, 0, 255])
    vis[N & ~O] = 0.4 * vis[N & ~O] + 0.6 * np.array([0, 170, 0])
    edge = cv2.morphologyEx(N.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).astype(bool)
    vis[edge] = (180, 60, 0)
    return cv2.cvtColor(big, cv2.COLOR_GRAY2BGR), new, vis.astype(np.uint8), {"covered": float((O & N).sum() / max(O.sum(), 1)),
                                                                              "extra": float((N & ~O).sum() / max(N.sum(), 1))}


def _title(img, t):
    out = cv2.copyMakeBorder(img, 28, 0, 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    cv2.putText(out, t, (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 1, cv2.LINE_AA)
    return out


def all_pictures(out_dir, pieces=PIECES, half=10.0):
    out_dir = pathlib.Path(out_dir)
    pic = out_dir / "pictures"
    pic.mkdir(parents=True, exist_ok=True)
    board = out_dir / "orig.kicad_pcb"
    doc = _j(out_dir / "orig.doc.json")
    facts = _j(out_dir / "libs.json")
    cp = B.kicad_copper(board, out_dir / "orig.copper.json")
    warp = register.Warp.load()
    gray = cv2.medianBlur(geom.load_scan(), 3)
    pp = _j(SYNTH / "data" / "power-place.json")
    special = {p["ref"] for p in pp["parts"] + pp.get("draft_parts", [])}
    edge = np.asarray(doc["edge_poly"], float)
    box = [*(edge.min(axis=0) - 1), *(edge.max(axis=0) + 1)]
    fr = Frame(box, warp)
    S = 0.5
    sc, nw, ov, m = panels(gray, cp, doc, facts, fr, S, labels=False, special=special)
    sep = np.full((10, sc.shape[1], 3), 255, np.uint8)
    over = np.vstack([_title(sc, "scan 300 dpi (page 8)"), sep, _title(nw, "new: B.Cu after fill, F.Cu J magenta, courtyards"),
                      sep, _title(ov, "overlay: blue ours, red scan copper not covered, green ours on paper")])
    paths = {"overview": str(pic / "overview.png")}
    cv2.imwrite(paths["overview"], over)
    res = {"overview": {"covered": round(m["covered"], 4), "extra": round(m["extra"], 4)}}
    for name, cx, cy in pieces:
        fr2 = Frame([cx - half, cy - half, cx + half, cy + half], warp, pad_px=0)
        S2 = 4
        a, b_, c, m2 = panels(gray, cp, doc, facts, fr2, S2, special=special)
        sep = np.full((a.shape[0], 8, 3), 255, np.uint8)
        trip = np.hstack([a, sep, b_, sep, c])
        trip = _title(trip, f"{name}: x {cx - half:.0f}-{cx + half:.0f}, y {cy - half:.0f}-{cy + half:.0f} mm Roland  "
                            f"| scan | new | overlay   covered {m2['covered']:.3f} extra {m2['extra']:.3f}")
        p = pic / f"piece-{name}.png"
        cv2.imwrite(str(p), trip)
        paths[name] = str(p)
        res[name] = {"centre": [cx, cy], "covered": round(m2["covered"], 4), "extra": round(m2["extra"], 4)}
    (pic / "pictures.json").write_text(json.dumps({"paths": paths, "metrics": res}, indent=1))
    print(json.dumps(res))
    return paths, res
