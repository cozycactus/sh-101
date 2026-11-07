"""Task 8b report: work/copper_geom.prejoin.json vs work/copper_geom.json (written by
tools/vectorize_copper.py) -> work/join/report.json and crops work/join/*.png; prints the summary.

nets       rc.nets.drop_artefacts + assign on both versions (rc.nets / tools/assign_nets.py unchanged):
           components with each conflict kind before / after.  "new multi_net" = after-components
           with conflict multi_net none of whose source components was multi_net before.
per join   the nets each source component touches, from the NET SOURCES of Task 9b (R33,
           tools/assign_nets.py): today's pads of the kept parts (not RV9-RV25, S2, S3, SW4, SW5, S6,
           S7, D37, J*, H*) and the virtual connector contacts (holes-curated "contacts", the pin's net;
           the S1 "unconnected" ones carry none).  A replaced part's today pad sits mm away from the
           original pin (Task 5d moved the sliders), so it says nothing about a join (Task 9c):
           same_net, floating (one side touches no net source), different_nets (both one net, not the
           same: a bad join), with_multi_net (a side already touches 2+ nets: inconclusive).  Only joins
           whose two sides BOTH touch a net ("net_checkable") are tested by nets at all; the others rest
           on the geometry alone.  The "nets_before" / "nets_after" summaries keep the Task 9 rule
           (every today pad).
weak       joins marked weak by rc.join (gap > WEAK_FILL raw silk), for review in Task 12.
examples   the free ends of the components named in the Task 9 diagnosis, joined or not.
crops      named windows (R176, R18x/R189/R191, J dash at x~194.7) and sheets of every join: the
           drawing with silk (red) and J dashes (magenta) tinted, pre-join centre-lines (blue; the
           joined components red), zones outlined (cyan), joints yellow.
"""
import json
import pathlib
import sys
from collections import Counter, defaultdict

import cv2
import numpy as np
from shapely.strtree import STRtree

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from rc.geom import load_ref_gray  # noqa: E402
from rc.join import free_ends, inverse_warp, _Drawing  # noqa: E402
from rc.nets import assign, drop_artefacts, pad_circle, track_geom, zone_geom  # noqa: E402
from rc.register import REG_JSON, Warp  # noqa: E402
from rc.segment import segment  # noqa: E402
from rc.vectorize import Copper, Track, Zone  # noqa: E402
from rc.targets import load_curated  # noqa: E402
from assign_nets import not_source, virtual_contacts  # noqa: E402

WORK = ROOT / "work"
OUT = WORK / "join"
WINDOWS = {"r176": (213.5, 159.0, 225.5, 168.5), "r188_r189": (370.0, 201.5, 386.0, 211.0),
           "r189_r191": (380.0, 203.0, 402.0, 213.0), "j_x194": (190.0, 163.5, 200.0, 171.0)}
EXAMPLES = {"R176 zigzag across the top bus": [2, 10, 6, 34, 14, 44, 50],
            "labels R18x / R189 / R191": [318, 335, 342],
            "vertical silk on the bottom-edge track": [389, 390],
            "J dash across the bus at x~194.7": [44, 50, 65, 76],
            "jumper-ended pieces, silk at the other end": [97, 339, 382]}
TILE, PER_ROW, ROWS = 300, 5, 4


def load(path):
    g = json.loads(path.read_text())
    return (Copper([Track(t["pts"], t["width"], t["component"]) for t in g["tracks"]],
                   [Zone(z["polygon"], z["holes"], z["component"]) for z in g["zones"]]), g["meta"])


def conflicts(cu, pads):
    cu2, art, _ = drop_artefacts(cu, pads)
    a, c = assign(cu2, pads)
    kinds = defaultdict(set)
    for x in c:
        kinds[x["kind"]].add(x["component"])
    return {"components": len({t.component for t in cu2.tracks} | {z.component for z in cu2.zones}),
            "assigned": len({x["component"] for x in a}), "artefacts": len(art),
            "floating_area_mm2": round(sum(x["area"] for x in c if x["kind"] == "floating"), 1),
            **{k: len(v) for k, v in sorted(kinds.items())}}, kinds


def touched_nets(cu, pads):
    circles = [pad_circle(p) for p in pads]
    tree = STRtree(circles)
    out = defaultdict(set)
    for t in cu.tracks:
        if len(t.pts) > 1:
            out[t.component].update(pads[int(i)]["net"] for i in tree.query(track_geom(t), predicate="intersects"))
    for z in cu.zones:
        out[z.component].update(pads[int(i)]["net"] for i in tree.query(zone_geom(z), predicate="intersects"))
    return {c: sorted(n for n in v if n) for c, v in out.items()}


def net_sources(pads, curated):
    """Task 9b net sources (R33): kept parts' pads + the virtual connector contacts that carry a net."""
    return ([p for p in pads if not not_source(p["ref"])]
            + [c for c in virtual_contacts(curated, pads) if not c["unconnected"]])


def net_class(na, nb):
    if len(na) > 1 or len(nb) > 1:
        return "with_multi_net"
    if not na or not nb:
        return "floating"
    return "same_net" if na == nb else "different_nets"


class Painter:
    def __init__(self, gray, masks, warp, pre, joins):
        self.gray, self.m, self.pre, self.joins = gray, masks, pre, joins
        self.to_px = inverse_warp(warp)

    def crop(self, box, size=None, focus=()):
        x0, y0, x1, y1 = box
        p = self.to_px([[x0, y0], [x1, y1]])
        X0, Y0 = np.floor(p.min(0)).astype(int).clip(0)
        X1, Y1 = np.ceil(p.max(0)).astype(int)
        X1, Y1 = min(X1, self.gray.shape[1]), min(Y1, self.gray.shape[0])
        z = (size or 1600) / max(X1 - X0, 1)
        img = cv2.cvtColor(self.gray[Y0:Y1, X0:X1], cv2.COLOR_GRAY2BGR).astype(np.float32)
        for mask, col in ((self.m.silk, (0, 0, 255)), (self.m.jumper, (255, 0, 255))):
            s = mask[Y0:Y1, X0:X1]
            img[s] = img[s] * 0.5 + np.array(col) * 0.5
        img = cv2.resize(img.astype(np.uint8), None, fx=z, fy=z, interpolation=cv2.INTER_NEAREST)
        o = np.array([X0, Y0], float)

        def P(pts):
            return np.round((self.to_px(pts) - o) * z).astype(np.int32)
        lw = max(1, int(round(z / 4)))
        for zz in self.pre.zones:
            cv2.polylines(img, [P(zz.polygon)], True, (200, 200, 0), lw, cv2.LINE_AA)
        bx = np.array([x0 - 3, y0 - 3, x1 + 3, y1 + 3])
        for t in self.pre.tracks:
            q = np.asarray(t.pts)
            if not ((q[:, 0] > bx[0]) & (q[:, 0] < bx[2]) & (q[:, 1] > bx[1]) & (q[:, 1] < bx[3])).any():
                continue
            col = (0, 0, 200) if t.component in focus else (255, 90, 0)
            cv2.polylines(img, [P(q)], False, col, lw, cv2.LINE_AA)
            for e in (q[0], q[-1]):
                cv2.circle(img, tuple(int(v) for v in P([e])[0]), lw + 1, col, -1)
        for j in self.joins:
            a, b = np.array(j["a"]), np.array(j["b"])
            if not (bx[0] < a[0] < bx[2] and bx[1] < a[1] < bx[3]):
                continue
            q = P([a, b])
            cv2.line(img, tuple(map(int, q[0])), tuple(map(int, q[1])), (0, 0, 0), 2 * lw + 3)
            cv2.line(img, tuple(map(int, q[0])), tuple(map(int, q[1])), (0, 255, 255), 2 * lw)
        return img


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    pre, _ = load(WORK / "copper_geom.prejoin.json")
    post, meta = load(WORK / "copper_geom.json")
    joins = meta["joins"]
    cmap = {int(k): v for k, v in meta["component_map"].items()}
    pads = json.loads((WORK / "board.json").read_text())["pads"]

    before, kb = conflicts(pre, pads)
    after, ka = conflicts(post, pads)
    members = defaultdict(set)
    for c in {t.component for t in pre.tracks} | {z.component for z in pre.zones}:
        members[cmap.get(c, c)].add(c)
    new_multi = sorted(c for c in ka.get("multi_net", ()) if not members[c] & kb.get("multi_net", set()))

    nets = touched_nets(pre, net_sources(pads, load_curated()))
    per_join = []
    for k, j in enumerate(joins):
        a, b = j["components"]
        na, nb = nets.get(a, []), nets.get(b, [])
        per_join.append({"join": k, "components": j["components"], "target": j["target"],
                         "class": net_class(na, nb), "nets": [na, nb], "at": [round(v, 2) for v in j["a"]]})
    classes = Counter(p["class"] for p in per_join)

    # clearance of each joint (drawn at its width) to copper of components outside its merged group
    geoms = [(cmap.get(t.component, t.component), track_geom(t)) for t in pre.tracks if len(t.pts) > 1]
    geoms += [(cmap.get(z.component, z.component), zone_geom(z)) for z in pre.zones]
    gtree = STRtree([g for _, g in geoms])
    clear = []
    for k, j in enumerate(joins):
        jg = track_geom(Track([j["a"], j["b"]], j["width"], None))
        grp = cmap.get(j["components"][0], j["components"][0])
        d = min((jg.distance(geoms[int(i)][1]) for i in gtree.query(jg.buffer(1.0))
                 if geoms[int(i)][0] != grp), default=1.0)
        clear.append((round(float(d), 3), k))

    warp = Warp.load(REG_JSON)
    gray = load_ref_gray()
    masks = segment(gray)
    drawing = _Drawing(masks, warp)
    ends = free_ends(pre)        # the prejoin file is rounded to 1e-5 mm, the joins are not: match within 1e-4
    examples = {}
    for name, comps in EXAMPLES.items():
        rows = []
        for e in ends:
            if e.comp not in comps:
                continue
            partner = next((j for j in joins if e.comp in j["components"] and min(
                np.hypot(*(np.asarray(j[k]) - e.p)) for k in ("a", "b")) < 1e-4), None)
            rows.append({"component": e.comp, "end": [round(float(v), 2) for v in e.p],
                         "pad_end": drawing.on_hole(e.p), "joined": partner is not None,
                         "with": [c for c in partner["components"] if c != e.comp] if partner else None,
                         "target": partner["target"] if partner else None})
        examples[name] = {"ends": len(rows), "joined": sum(r["joined"] for r in rows), "detail": rows}

    gaps = np.array([j["gap"] for j in joins])
    report = {"joins": len(joins), "by_target": dict(Counter(j["target"] for j in joins)),
              "gap_mm": {"min": float(gaps.min()), "median": float(np.median(gaps)), "max": float(gaps.max())},
              "silk_min": min(j["silk"] for j in joins), "angle_min": min(j["angle"] for j in joins),
              "nets_before": before, "nets_after": after, "new_multi_net_components": new_multi,
              "join_net_classes": dict(classes),
              "net_checkable": sum(1 for p in per_join if p["nets"][0] and p["nets"][1]),
              "weak": [{"join": k, "components": j["components"], "target": j["target"], "gap": j["gap"],
                        "fill": j["fill"], "at": [round(v, 2) for v in j["a"]]}
                       for k, j in enumerate(joins) if j.get("weak")],
              "joint_clearance_mm": {"lt_0.4": sum(1 for d, _ in clear if d < 0.4),
                                     "overlap": sum(1 for d, _ in clear if d <= 0),
                                     "worst": [{"join": k, "mm": d} for d, k in sorted(clear)[:8]]},
              "joins_different_nets": [p for p in per_join if p["class"] == "different_nets"],
              "joins_with_multi_net": [p for p in per_join if p["class"] == "with_multi_net"],
              "examples": examples}
    (OUT / "report.json").write_text(json.dumps(report, indent=1))

    pt = Painter(gray, masks, warp, pre, joins)
    focus = {c for cs in EXAMPLES.values() for c in cs}
    for name, box in WINDOWS.items():
        cv2.imwrite(str(OUT / f"{name}.png"), pt.crop(box, 1600, focus))
    tiles = []
    for k, j in enumerate(joins):
        c = (np.array(j["a"]) + np.array(j["b"])) / 2
        img = pt.crop((c[0] - 2.5, c[1] - 2.5, c[0] + 2.5, c[1] + 2.5), TILE, set(j["components"]))
        img = cv2.resize(img, (TILE, TILE))
        pj = per_join[k]
        cv2.rectangle(img, (0, 0), (TILE, 30), (255, 255, 255), -1)
        cv2.putText(img, f"#{k} {j['target']} g{j['gap']:.2f} s{j['silk']:.2f} a{j['angle']:.0f} w{j['width']}",
                    (3, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (0, 0, 0), 1)
        cv2.putText(img, f"{j['components']} {pj['class']}{' WEAK' if j.get('weak') else ''}", (3, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.36,
                    (0, 0, 200) if pj["class"] == "different_nets" or j.get("weak") else (0, 0, 0), 1)
        tiles.append(img)
    per = PER_ROW * ROWS
    for s in range(0, len(tiles), per):
        t = tiles[s:s + per]
        t += [np.full((TILE, TILE, 3), 255, np.uint8)] * (per - len(t))
        sheet = np.vstack([np.hstack(t[r * PER_ROW:(r + 1) * PER_ROW]) for r in range(ROWS)])
        cv2.imwrite(str(OUT / f"all_{s // per:02d}.png"), sheet)
    print(json.dumps({k: v for k, v in report.items() if k not in ("examples", "joins_with_multi_net")}, indent=1))
    for name, ex in examples.items():
        print(f"{name}: {ex['joined']}/{ex['ends']} free ends joined")
        for r in ex["detail"]:
            print("   ", r)


if __name__ == "__main__":
    main()
