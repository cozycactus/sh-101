"""Task 9 run: work/copper_geom.json + work/board.json -> work/nets.json, work/artefacts.json,
work/nets/overview.png; prints the real-data report."""
import colorsys
import hashlib
import json
import pathlib
import sys
from collections import Counter

import cv2
import numpy as np
from shapely.ops import unary_union

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.nets import assign, drop_artefacts, pad_circle, track_geom, zone_geom  # noqa: E402
from rc.vectorize import Copper, Track, Zone  # noqa: E402

WORK = ROOT / "work"
UNANCHORED = [(251.6, 300.6), (447.8, 546.0)]
TASK5 = {f"RV{i}" for i in range(9, 26)} | {"S2", "S3", "SW4", "SW5", "S6", "S7"}
RES = 4.0   # px per mm in the overview


def load():
    g = json.loads((WORK / "copper_geom.json").read_text())
    cu = Copper([Track(t["pts"], t["width"], t["component"]) for t in g["tracks"]],
                [Zone(z["polygon"], z["holes"], z["component"]) for z in g["zones"]])
    pads = json.loads((WORK / "board.json").read_text())
    return cu, pads["pads"], pads["outline"]


def in_unanchored(x):
    return any(a <= x <= b for a, b in UNANCHORED)


def color(net):
    h = int(hashlib.md5(net.encode()).hexdigest()[:6], 16)
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, 0.65, 0.85)
    return int(b * 255), int(g * 255), int(r * 255)


def render(cu, assigned, conflicts, pads, outline, path):
    xs = [p[0] for p in outline]; ys = [p[1] for p in outline]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    W, H = int((x1 - x0) * RES) + 1, int((y1 - y0) * RES) + 1
    img = np.full((H, W, 3), 255, np.uint8)

    def px(pts):
        return np.round((np.asarray(pts, float) - [x0, y0]) * RES).astype(np.int32)

    def paint(item, col):
        g = item.get("geom", item)
        if item["kind"] == "track":
            pts = px(g["pts"])
            cv2.polylines(img, [pts], False, col, max(1, int(round(g["width"] * RES))), cv2.LINE_AA)
        else:
            cv2.fillPoly(img, [px(g["polygon"])], col)
            for h in g["holes"]:
                cv2.fillPoly(img, [px(h)], (255, 255, 255))

    for a in assigned:
        paint(a, color(a["net"]))
    for c in conflicts:
        if c["kind"] in ("multi_net", "floating", "overlap"):
            for it in c["geom"]:
                paint(it, (0, 0, 230))
    for p in pads:
        cx, cy = px([[p["x"], p["y"]]])[0]
        cv2.circle(img, (int(cx), int(cy)), max(1, int(max(p["w"], p["h"]) / 2 * RES)), (60, 60, 60), 1, cv2.LINE_AA)
    for c in conflicts:
        if c["kind"] == "touches_no_net_pad":
            cx, cy = px([[c["x"], c["y"]]])[0]
            cv2.circle(img, (int(cx), int(cy)), 8, (0, 140, 255), 1)
    cv2.polylines(img, [px(outline)], True, (0, 0, 0), 2)
    path.parent.mkdir(exist_ok=True)
    cv2.imwrite(str(path), img)


def main():
    cu, pads, outline = load()
    cu2, art, zero = drop_artefacts(cu, pads)
    assigned, conflicts = assign(cu2, pads)
    (WORK / "artefacts.json").write_text(json.dumps({"artefacts": art, "zero_length": zero}, indent=1))

    comp_geom = {}
    for t in cu2.tracks:
        comp_geom.setdefault(t.component, []).append(track_geom(t))
    for z in cu2.zones:
        comp_geom.setdefault(z.component, []).append(zone_geom(z))
    area = {c: unary_union(g).area for c, g in comp_geom.items()}
    total = sum(area.values())
    a_comps = {a["component"] for a in assigned}
    a_area = sum(area[c] for c in a_comps)
    kinds = Counter(c["kind"] for c in conflicts)
    kind_comps = {k: len({c["component"] for c in conflicts if c["kind"] == k}) for k in kinds}
    conflict_comps = {c["component"] for c in conflicts}
    summary = {"components": len(comp_geom), "assigned_components": len(a_comps),
               "conflict_entries": dict(kinds), "conflict_components": kind_comps,
               "any_conflict_components": len(conflict_comps),
               "area_total_mm2": round(total, 1), "area_assigned_mm2": round(a_area, 1),
               "assigned_share": round(a_area / total, 4),
               "artefacts": len(art), "zero_length": len(zero)}
    (WORK / "nets.json").write_text(json.dumps({"assigned": assigned, "conflicts": conflicts, "summary": summary}))

    print(json.dumps(summary, indent=1))
    hard = [c for c in conflicts if c["kind"] in ("multi_net", "floating")]
    for k in ("multi_net", "floating", "touches_no_net_pad", "overlap"):
        print(f"{k}: {kind_comps.get(k, 0)} components ({kinds.get(k, 0)} entries)")
    print("\n10 largest conflicts by area:")
    for c in sorted(conflicts, key=lambda c: -c["area"])[:10]:
        print(f"  comp {c['component']:>4} {c['kind']:<19} area {c['area']:8.2f}  at ({c['x']},{c['y']})  "
              f"nets {c['nets'][:4]} pads {c['pads'][:4]}{' with ' + str(c['with']) if 'with' in c else ''}")
    # unanchored / task-5 split, per conflicting component
    by_comp = {}
    for c in conflicts:
        by_comp.setdefault(c["component"], []).append(c)
    una = sum(1 for cs in by_comp.values() if in_unanchored(cs[0]["x"]))
    t5 = sum(1 for cs in by_comp.values() if any(p.split(".")[0] in TASK5 for c in cs for p in c["pads"]))
    print(f"\nconflict components in unanchored x-ranges: {una}, elsewhere: {len(by_comp) - una}")
    print(f"conflict components touching Task-5 parts' pads: {t5}, other: {len(by_comp) - t5}")
    anch_all = sum(1 for g in comp_geom.values() if in_unanchored(unary_union(g).representative_point().x))
    print(f"(all components in unanchored ranges: {anch_all} of {len(comp_geom)})")
    for k in ("multi_net", "floating", "touches_no_net_pad", "overlap"):
        cs = {c["component"]: c for c in conflicts if c["kind"] == k}
        u = sum(1 for c in cs.values() if in_unanchored(c["x"]))
        t = sum(1 for c in cs.values() if any(p.split(".")[0] in TASK5 for p in c["pads"]))
        print(f"  {k}: unanchored {u}/{len(cs)}, task5-pad {t}/{len(cs)}")
    print(f"artefacts {len(art)}, zero-length {len(zero)}")
    render(cu2, assigned, conflicts, pads, outline, WORK / "nets" / "overview.png")


if __name__ == "__main__":
    main()
