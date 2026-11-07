"""Task 12b (.venv): real (uncapped) DRC of one window of a candidate board, and a render of it.

usage: window_drc.py measure <pcb> <outdir> [x0 y0 x1 y1]      -> <outdir>/window.json (+ prints a summary)
       window_drc.py render <pcb> <outdir> <out.png> [x0 y0 x1 y1 [px_per_mm]] [--drawing] [--marks]

measure (same method as drc_triage.measure, one strip instead of the whole board):
  1. full DRC with --refill-zones on a scratch copy  -> unconnected items (below KiCad's cap) and the capped sample;
  2. board_geom.py fill: pcbnew loads the copy (net propagation as DRC sees it), fills, plugin-saves a scratch copy;
     board_geom.py dump -> geom.json;
  3. a strip copy of the filled board that keeps the copper whose bbox reaches [x0 - 5, x1 + 5] (+ whole conflicting
     clusters), DRC without refill (so fills and propagated nets are the full board's); a capped type halves the strip.
  A violation counts for the window when its location (drc_triage.locate: midpoint of the two items' closest points,
  a dangling track's free end) lies inside, or when one of its items has an end (track end, via, pad centre) inside
  ("edge" items, listed separately).  Unconnected items come from the full run: inside when both ends are inside,
  edge when one is.  Items that involve J7 / J8 / J20 pads or /SWB_* nets are counted apart (*_5h): those parts
  leave the control board in Task 5h.  Never writes outside <outdir>; refuses candidate/, before/ and the working projects.
render: B.Cu with a file net green / no file net red, F.Cu blue, vias yellow, zone fills light, pads grey (no net:
  tan) with ref.pin labels, courtyards grey; --marks draws the window.json violations (errors magenta, warnings
  orange) and unconnected pairs (orange lines); --drawing puts the 052H398-1 drawing under the copper.
"""
import collections
import json
import math
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import drc_triage as dt  # noqa: E402
from adapt import COPPER_KINDS, top_blocks  # noqa: E402

PILOT = (200.0, 150.0, 300.0, 222.0)
FORBIDDEN = ("candidate", "before", "sh101-control", "sh101-sw-1u")
_NETF = re.compile(r'\(net "((?:[^"\\]|\\.)*)"\)')


def inside(p, win):
    return win[0] <= p[0] <= win[2] and win[1] <= p[1] <= win[3]


def item_ends(geom_index, item):
    """Points that count as an item's ends: track start/end, via centre, pad centre; zones none."""
    u = item.get("uuid")
    g = geom_index.get(u)
    if g is None:
        return [(item["pos"]["x"], item["pos"]["y"])] if "pos" in item else []
    if "start" in g:
        return [tuple(g["start"]), tuple(g["end"])]
    if "at" in g and "outline" not in g:
        return [tuple(g["at"])]
    return []


def window_class(loc, ends, win):
    """'inside' (location inside), 'edge' (location outside, an item end inside) or None."""
    if inside(loc, win):
        return "inside"
    if any(inside(e, win) for e in ends):
        return "edge"
    return None


def unconnected_class(ends, win):
    n = sum(1 for e in ends if inside(e, win))
    return "inside" if n == len(ends) and n else ("edge" if n else None)


def _safe(outdir):
    outdir = pathlib.Path(outdir).resolve()
    if any(p in outdir.parts for p in FORBIDDEN):
        raise SystemExit(f"refusing to write {outdir}: scratch copies only")
    return outdir


def _strip(ftext, fblocks, geom, a, b, outdir, tag, depth=0):
    keep = dt.keep_set(geom, a, b)
    pcb = dt.setup_project(outdir / f"strip_{tag}", pcb_text=dt.strip_text(ftext, keep, fblocks))
    d = dt.run_drc(pcb)
    raw = collections.Counter(v["type"] for v in d["violations"])
    capped = sorted(t for t, n in raw.items() if n >= dt.cap_of(t))
    if capped:
        if depth > 4:
            raise SystemExit(f"strip {a}-{b} still capped for {capped}")
        mid = round((a + b) / 2, 3)
        return (_strip(ftext, fblocks, geom, a, mid, outdir, tag + "a", depth + 1)
                + _strip(ftext, fblocks, geom, mid, b, outdir, tag + "b", depth + 1))
    return [(a, b, keep, d)]


def measure(pcb, outdir, win=PILOT):
    outdir = _safe(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    full_pcb = dt.setup_project(outdir / "full", pcb_src=pcb)
    full = dt.run_drc(full_pcb, refill=True)
    filled = dt.setup_project(outdir / "filled", pcb_text="")
    dt.kicad_py("fill", full_pcb, filled)
    gpath = outdir / "geom.json"
    dt.kicad_py("dump", filled, gpath)
    geom = json.loads(gpath.read_text())
    gi = {x["uuid"]: x for x in geom["tracks"] + geom["pads"] + geom["zones"]}
    shapes = dt.Shapes(geom)
    ftext = filled.read_text()
    fblocks = top_blocks(ftext)
    core = (win[0] - 5.0, win[2] + 5.0)
    res = {"pcb": str(pcb), "window": list(win), "inside": [], "edge": [], "unconnected_inside": [],
           "unconnected_edge": []}
    seen = set()
    for a, b, keep, d in _strip(ftext, fblocks, geom, core[0], core[1], outdir, "w"):
        fe = dt.free_end_fn(shapes, keep, core=(a, b))
        for v in d["violations"]:
            x, y = dt.locate(v, shapes, fe)
            if not (a <= x < b):
                continue
            k = dt.vkey(v)
            if k in seen:
                continue
            seen.add(k)
            ends = [e for i in v["items"] for e in item_ends(gi, i)]
            c = window_class((x, y), ends, win)
            if c:
                res[c].append({"type": v["type"], "severity": v["severity"], "description": v["description"],
                               "loc": [round(x, 3), round(y, 3)],
                               "items": [{"uuid": i.get("uuid"), "description": i["description"],
                                          "pos": [i["pos"]["x"], i["pos"]["y"]]} for i in v["items"]]})
    for v in full["unconnected_items"]:
        ends = [(i["pos"]["x"], i["pos"]["y"]) for i in v["items"]]
        c = unconnected_class(ends, win)
        if c:
            res["unconnected_" + c].append({"items": [{"uuid": i.get("uuid"), "description": i["description"],
                                                       "pos": [i["pos"]["x"], i["pos"]["y"]]} for i in v["items"]]})
    res["summary"] = summary(res)
    (outdir / "window.json").write_text(json.dumps(res, indent=1))
    return res


REMOVED_5H = ("of J7", "of J8", "of J20", "[/SWB_")


def is_5h(v):
    """A DRC item that involves a pad of J7 / J8 / J20 or a /SWB_* net: these parts and nets leave the control
    board in Task 5h (controller decision 2026-11-07), so the item is counted apart."""
    return any(k in i["description"] for i in v["items"] for k in REMOVED_5H)


def summary(res):
    s = {}
    for c in ("inside", "edge"):
        vs = res[c]
        s[c + "_5h"] = {"errors": sum(1 for v in vs if v["severity"] == "error" and is_5h(v)),
                        "warnings": sum(1 for v in vs if v["severity"] != "error" and is_5h(v))}
        vs = [v for v in vs if not is_5h(v)]
        s[c] = {"errors": sum(1 for v in vs if v["severity"] == "error"),
                "warnings": sum(1 for v in vs if v["severity"] != "error"),
                "by_type": dict(sorted(collections.Counter(v["type"] for v in vs).items()))}
    for c in ("unconnected_inside", "unconnected_edge"):
        s[c] = sum(1 for v in res[c] if not is_5h(v))
        s[c + "_5h"] = sum(1 for v in res[c] if is_5h(v))
    return s


# --- render --------------------------------------------------------------------------------------------------

def file_nets(text):
    out = {}
    for b in top_blocks(text):
        if b.kind in COPPER_KINDS:
            m = _NETF.search(text, b.start, b.end)
            out[b.uuid] = m.group(1) if m else ""
    return out


def render(pcb, geom, out, win, res=20.0, marks=None, drawing=False, labels=(), by_net=False):
    import cv2
    import numpy as np
    from shapely.geometry import LineString, Point, Polygon, box
    x0, y0, x1, y1 = win
    nx, ny = int(round((x1 - x0) * res)), int(round((y1 - y0) * res))
    img = np.full((ny, nx, 3), 255, np.uint8)
    if drawing:
        from rc.geom import load_ref_gray
        dr = dt.Drawing()
        X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) / res, y0 + (np.arange(ny) + 0.5) / res)
        P = dr.to_px(np.stack([X.ravel(), Y.ravel()], 1)).reshape(ny, nx, 2).astype(np.float32)
        g = cv2.remap(load_ref_gray(), P[..., 0], P[..., 1], cv2.INTER_LINEAR, borderValue=255)
        g = (255 - (255 - g.astype(np.float32)) * 0.45).astype(np.uint8)
        img = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    fnet = file_nets(pathlib.Path(pcb).read_text())
    wbox = box(x0 - 1, y0 - 1, x1 + 1, y1 + 1)

    def pix(coords):
        a = np.asarray(coords, float)
        return np.round(np.c_[(a[:, 0] - x0) * res, (a[:, 1] - y0) * res]).astype(np.int32)

    def polys(gm):
        return [p for p in (gm.geoms if hasattr(gm, "geoms") else [gm]) if p.geom_type == "Polygon" and not p.is_empty]

    def blend(gm, color, a):
        m = np.zeros((ny, nx), np.uint8)
        for p in polys(gm):
            cv2.fillPoly(m, [pix(p.exterior.coords)], 255)
            for h in p.interiors:
                cv2.fillPoly(m, [pix(h.coords)], 0)
        k = m > 0
        img[k] = (img[k] * (1 - a) + np.array(color) * a).astype(np.uint8)

    for z in geom["zones"]:
        if "B.Cu" not in z["layers"] and "F.Cu" not in z["layers"]:
            continue
        for ly, fl in z["fill"].items():
            for p in fl:
                pg = Polygon(p[0], p[1:])
                if box(*Polygon(p[0]).bounds).intersects(wbox):
                    col = (150, 215, 150) if fnet.get(z["uuid"]) else (150, 150, 235)
                    blend(pg, col if ly == "B.Cu" else (235, 190, 150), 0.6)
    palette = [(40, 150, 40), (150, 60, 160), (30, 120, 200), (20, 150, 150), (160, 120, 20), (90, 90, 200),
               (40, 100, 60), (200, 60, 120), (120, 160, 40), (60, 60, 120)]
    netcol, netpts = {}, collections.defaultdict(list)
    for t in geom["tracks"]:
        if t["type"] == "via":
            continue
        s = LineString([t["start"], t["end"]])
        if not s.intersects(wbox):
            continue
        sh = s.buffer(t["width"] / 2, 8)
        n = fnet.get(t["uuid"], "")
        if t["layers"] == ["F.Cu"]:
            blend(sh, (220, 110, 20), 0.55)
        elif not n:
            blend(sh, (40, 40, 210), 0.65)
        else:
            if by_net:
                col = netcol.setdefault(n, palette[len(netcol) % len(palette)])
            else:
                col = (40, 150, 40)
            blend(sh, col, 0.65)
        if by_net and wbox.buffer(-1).contains(s.interpolate(0.5, normalized=True)):
            netpts[n or "<none>"].append(s.interpolate(0.5, normalized=True))
    for p in geom["pads"]:
        if not wbox.contains(Point(p["at"])):
            continue
        rings = [r for rs in p["poly"].values() for r in rs]
        for r in rings[:1]:
            pg = Polygon(r)
            blend(pg, (130, 130, 130) if p["net"] else (110, 170, 210), 0.7)
            cv2.polylines(img, [pix(r)], True, (30, 30, 30), 1, cv2.LINE_AA)
        if p["drill"][0] > 0:
            cv2.circle(img, tuple(int(v) for v in pix([p["at"]])[0]), max(1, int(p["drill"][0] / 2 * res)),
                       (255, 255, 255), -1, cv2.LINE_AA)
        if res >= 15:
            c = pix([p["at"]])[0]
            cv2.putText(img, f"{p['ref']}.{p['num']}", (int(c[0]) + 3, int(c[1]) - 3), cv2.FONT_HERSHEY_SIMPLEX,
                        0.28 * res / 20, (0, 0, 0), 1, cv2.LINE_AA)
    for f in geom["footprints"]:
        for r in f["courtyard"]:
            if len(r) > 2 and Polygon(r).intersects(wbox):
                cv2.polylines(img, [pix(r)], True, (120, 120, 120), 1, cv2.LINE_AA)
    for t in geom["tracks"]:
        if t["type"] == "via" and wbox.contains(Point(t["at"])):
            c = tuple(int(v) for v in pix([t["at"]])[0])
            cv2.circle(img, c, max(2, int(t["size"] / 2 * res)), (0, 200, 230), -1, cv2.LINE_AA)
            cv2.circle(img, c, max(1, int(t["drill"] / 2 * res)), (255, 255, 255), -1, cv2.LINE_AA)
    if marks:
        for c in ("inside", "edge"):
            for v in marks.get(c, []):
                col = (200, 0, 200) if v["severity"] == "error" else (0, 140, 255)
                cv2.drawMarker(img, tuple(int(q) for q in pix([v["loc"]])[0]), col, cv2.MARKER_TILTED_CROSS,
                               max(6, int(res * 0.6)), 1, cv2.LINE_AA)
        for c in ("unconnected_inside", "unconnected_edge"):
            for v in marks.get(c, []):
                ps = pix([i["pos"] for i in v["items"]])
                cv2.line(img, tuple(int(q) for q in ps[0]), tuple(int(q) for q in ps[-1]), (0, 120, 255), 2,
                         cv2.LINE_AA)
    for n, pts in netpts.items():
        step_n = max(1, len(pts) // 3)
        for q in pts[::step_n][:3]:
            c = pix([(q.x, q.y)])[0]
            cv2.putText(img, n.replace("Net-(", "").replace(")", ""), (int(c[0]), int(c[1])), cv2.FONT_HERSHEY_SIMPLEX,
                        0.32, (0, 0, 0), 1, cv2.LINE_AA)
    for x, y, text in labels:
        c = pix([(x, y)])[0]
        cv2.putText(img, text, (int(c[0]), int(c[1])), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 160), 1, cv2.LINE_AA)
    step = 10 if (x1 - x0) > 30 else (5 if (x1 - x0) > 12 else 1)
    for xm in range(int(math.ceil(x0 / step) * step), int(x1) + 1, step):
        cv2.putText(img, str(xm), (int((xm - x0) * res) + 2, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 0, 0), 1)
    for ym in range(int(math.ceil(y0 / step) * step), int(y1) + 1, step):
        cv2.putText(img, str(ym), (2, int((ym - y0) * res) - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 0, 0), 1)
    cv2.imwrite(str(out), img)
    return out


def main(argv):
    if not argv or argv[0] not in ("measure", "render"):
        raise SystemExit(__doc__)
    flags = {a for a in argv if a.startswith("--")}
    args = [a for a in argv[1:] if not a.startswith("--")]
    if argv[0] == "measure":
        win = tuple(map(float, args[2:6])) if len(args) >= 6 else PILOT
        r = measure(pathlib.Path(args[0]).resolve(), args[1], win)
        print(json.dumps(r["summary"], indent=1))
    else:
        pcb, outdir, out = args[0], pathlib.Path(args[1]), args[2]
        win = tuple(map(float, args[3:7])) if len(args) >= 7 else PILOT
        res = float(args[7]) if len(args) >= 8 else 12.0
        geom = json.loads((outdir / "geom.json").read_text())
        marks = json.loads((outdir / "window.json").read_text()) if "--marks" in flags else None
        render(pcb, geom, out, win, res, marks, "--drawing" in flags, by_net="--nets" in flags)


if __name__ == "__main__":
    main(sys.argv[1:])
