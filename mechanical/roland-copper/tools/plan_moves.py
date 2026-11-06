"""Clear new courtyard overlaps around the replaced panel parts by moving the other part (ruling R17).

usage: plan_moves.py <before_courtyards.json> <candidate_courtyards.json> <candidate.kicad_pcb>
                     <targets.json> <moves.json>
(courtyard JSON from tools/dump_courtyards.py)

A pair of courtyards is "new" when it overlaps on the candidate but not on the working (before)
board and one of the two is a replaced BOM part.  The other part must be movable (rc.axes.MOVABLE:
R, C, Q, U, D35/D38/D39 - never a connector, mounting hole, LED, switch or pot).  It moves by the
smallest displacement that clears every courtyard it did not already overlap on the working board,
with a 0.02 mm gap, at most 3 mm; otherwise the script stops.  Only the footprint's own
(at x y [rot]) line changes in the PCB text (footprint contents are relative, nets unchanged).
moves.json also lists, per moved part, its pad-to-original-hole distances before and after.
"""
import json
import math
import pathlib
import re
import sys

import numpy as np
from scipy.optimize import linear_sum_assignment
from shapely.affinity import translate
from shapely.geometry import MultiPoint, Point, Polygon
from shapely.ops import nearest_points, unary_union

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from rc.axes import MOVABLE  # noqa: E402
from rc.targets import BOM_REFS  # noqa: E402
from splice import blocks_by_ref  # noqa: E402

GAP = 0.02
MAX_MOVE = 3.0
AREA_EPS = 1e-6


def polys(fp):
    return [Polygon(p) for p in fp["courtyard"] if len(p) >= 3]


def shape(fp):
    ps = polys(fp)
    return unary_union(ps) if ps else None


def overlap_pairs(cy):
    refs = sorted(r for r in cy if shape(cy[r]) is not None)
    shp = {r: shape(cy[r]) for r in refs}
    out = set()
    for i, a in enumerate(refs):
        for b in refs[i + 1:]:
            if shp[a].intersects(shp[b]) and shp[a].intersection(shp[b]).area > AREA_EPS:
                out.add((a, b))
    return out


def minkowski_forbidden(q, p_rel):
    """Positions of P's origin at which P (p_rel, relative to its origin) meets q: q (+) (-p_rel),
    from convex hulls (conservative for non-convex courtyards)."""
    qp = np.asarray(q.convex_hull.exterior.coords)
    pp = np.asarray(p_rel.convex_hull.exterior.coords)
    pts = (qp[:, None, :] - pp[None, :, :]).reshape(-1, 2)
    return MultiPoint([tuple(v) for v in pts]).convex_hull


def plan_one(ref, cy, keep_overlapping):
    fp = cy[ref]
    px, py = fp["pos"]
    p_rel = translate(shape(fp), -px, -py)
    forb = [minkowski_forbidden(shape(cy[o]), p_rel) for o in cy
            if o != ref and o not in keep_overlapping and shape(cy[o]) is not None]
    region = unary_union(forb).buffer(GAP, join_style=2)
    here = Point(px, py)
    if not region.contains(here):
        return 0.0, 0.0
    q = nearest_points(region.boundary, here)[0]
    d = np.array([q.x - px, q.y - py])
    dist = float(np.hypot(*d))
    d = d * (dist + 1e-3) / dist                     # just outside the boundary
    if region.contains(Point(px + d[0], py + d[1])):
        raise SystemExit(f"{ref}: nearest boundary point is not free")
    return float(d[0]), float(d[1])


def holes(pads, tg):
    """Hungarian pad<->original-hole pairs: [[pad, hole x, hole y, distance], ...]."""
    if not tg:
        return []
    p = np.asarray([[x, y] for _, x, y in pads])
    t = np.asarray(tg)
    d = np.linalg.norm(p[:, None] - t[None], axis=2)
    r, c = linear_sum_assignment(d)
    return [[pads[i][0], round(float(t[j][0]), 3), round(float(t[j][1]), 3), round(float(d[i, j]), 3)]
            for i, j in zip(r, c)]


def move_in_text(text, ref, dx, dy):
    blk = blocks_by_ref(text, {ref})[ref]
    m = re.search(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)((?: [-\d.]+)?)\)", blk)
    x, y = float(m.group(1)) + dx, float(m.group(2)) + dy
    fmt = lambda v: f"{v:.4f}".rstrip("0").rstrip(".")
    new_blk = blk[:m.start()] + f"\n\t\t(at {fmt(x)} {fmt(y)}{m.group(3)})" + blk[m.end():]
    if text.count(blk) != 1:
        raise SystemExit(f"{ref}: block not unique")
    return text.replace(blk, new_blk)


def main(before_json, cand_json, pcb, targets_json, moves_json):
    before, cand = json.load(open(before_json)), json.load(open(cand_json))
    targets = json.load(open(targets_json))
    bom = set(BOM_REFS)
    old_pairs, new_pairs = overlap_pairs(before), overlap_pairs(cand)
    fresh = sorted(p for p in new_pairs - old_pairs if bom & set(p))
    movers = {}
    for a, b in fresh:
        if a in bom and b in bom:
            raise SystemExit(f"new overlap between two panel parts {a}/{b}: needs a ruling")
        other = b if a in bom else a
        if not MOVABLE.match(other):
            raise SystemExit(f"new overlap {a}/{b}: {other} is not a movable part (R17)")
        movers.setdefault(other, []).append(a if other == b else b)
    moves = []
    text = pathlib.Path(pcb).read_text()
    for ref in sorted(movers):
        keep = {o for p in old_pairs if ref in p for o in p if o != ref}
        dx, dy = plan_one(ref, cand, keep)
        dist = math.hypot(dx, dy)
        if dist > MAX_MOVE:
            raise SystemExit(f"{ref}: needs {dist:.2f} mm (> {MAX_MOVE} mm)")
        pads_before = cand[ref]["pads"]
        pads_after = [[n, x + dx, y + dy] for n, x, y in pads_before]
        cand[ref]["pos"] = [cand[ref]["pos"][0] + dx, cand[ref]["pos"][1] + dy]
        cand[ref]["courtyard"] = [[[x + dx, y + dy] for x, y in poly] for poly in cand[ref]["courtyard"]]
        cand[ref]["pads"] = pads_after
        text = move_in_text(text, ref, dx, dy)
        moves.append({"ref": ref, "dx": round(dx, 4), "dy": round(dy, 4), "dist": round(dist, 4),
                      "reason": "courtyard overlap with " + ", ".join(sorted(movers[ref])),
                      "kept_preexisting_overlaps": sorted(keep),
                      "holes_before": holes(pads_before, targets.get(ref, [])),
                      "holes_after": holes(pads_after, targets.get(ref, []))})
    left = sorted(p for p in overlap_pairs(cand) - old_pairs if bom & set(p))
    if left:
        raise SystemExit(f"new overlaps remain after the moves: {left}")
    pathlib.Path(pcb).write_text(text)
    json.dump({"pairs_before": sorted(old_pairs), "new_pairs_before_moves": fresh, "moves": moves},
              open(moves_json, "w"), indent=1)
    for m in moves:
        print(f"{m['ref']}: dx={m['dx']:+.3f} dy={m['dy']:+.3f} ({m['dist']:.3f} mm) - {m['reason']}")
        print("   holes before:", m["holes_before"])
        print("   holes after: ", m["holes_after"])


if __name__ == "__main__":
    main(*sys.argv[1:6])
