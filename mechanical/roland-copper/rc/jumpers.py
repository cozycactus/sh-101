"""Task 10: wire jumpers ("J") of the original board from the dashed lines of the drawing.

A jumper is a dashed line whose ends are original holes (R34).  The result links COPPER
COMPONENTS (work/copper_geom.json) rather than pads: today's board has no footprint pads at the
original jumper holes.  A dash that merely crosses a track is a silkscreen cut (Task 8b, R32),
never a jumper: a line is kept only when at least one end resolves to a hole.

find(jumper_mask, warp, holes, copper) -> [{"a","b","comp_a","comp_b","length","flag_a","flag_b",
"extended"}], a/b in board mm (hole centres where a hole was found).
flag_x: None | "ambiguous" (two holes within END_TOL of the end) | "no_hole" | "no_copper"
        | "extended" (the end was not at a hole: the line was prolonged to the next hole on it).
"no_hole": the last dash is printed over the pad's hole, so the hole was not detected; the end is
the dash end and comp_x is the copper component under it (within END_COPPER_TOL), if any.
Lines broken by a gap up to MERGE_GAP are merged when neither facing end is at a hole.
A line with no hole at either end is kept only when it is long and both ends lie on copper, or
very long with 4+ dashes (otherwise it is a silkscreen cut crossing a track, R32).
"""
import math

import cv2
import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree

END_TOL = 1.0        # mm, a dash-line end is at a hole within this
GAP_MAX = 2.0        # mm, gap between neighbouring dashes of one line
PERP_MAX = 0.35      # mm, sideways offset of a dash from the line
ANG_MAX = 12.0       # deg, orientation difference of dashes of one line
EXT_MAX = 3.0        # mm, how far past the last dash a hole may lie to prolong the line
EXT_PERP = 0.4       # mm, sideways distance of that hole from the line
COPPER_TOL = 0.3     # mm, hole centre this close to copper counts as on it
MIN_LEN = 1.5        # mm, shorter lines are not jumpers
MIN_AREA_PX = 4
END_COPPER_TOL = 0.5  # mm, copper under a dash end where no hole was detected
MERGE_GAP = 3.5      # mm, fragments of one line (no hole between them) are merged across this
MIN_LEN_NOHOLE = 6.0  # mm, line without any hole at its ends: at least this long and on copper at both ends
LONG_NOHOLE = 8.0     # mm, ... or at least this long with >= 4 dashes (a jumper is ~10 mm)


def _dashes(mask, warp):
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    out = []
    for i in range(1, n):
        if st[i][4] < MIN_AREA_PX:
            continue
        x, y, w, h = st[i][:4]
        ys, xs = np.nonzero(lab[y:y + h, x:x + w] == i)
        pts = np.column_stack([xs + x, ys + y]).astype(np.float32)
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(pts)
        a = math.radians(ang if rw >= rh else ang + 90)
        half = max(rw, rh) / 2
        p0 = (cx - half * math.cos(a), cy - half * math.sin(a))
        p1 = (cx + half * math.cos(a), cy + half * math.sin(a))
        m = warp.apply(np.array([p0, p1]))
        out.append((np.asarray(m[0]), np.asarray(m[1])))
    return out


def _group(dashes):
    """Union dashes that continue one another along a straight line."""
    n = len(dashes)
    par = list(range(n))

    def root(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i

    mid = [(a + b) / 2 for a, b in dashes]
    ang = [math.atan2(*(b - a)[::-1]) % math.pi for a, b in dashes]
    ln = [float(np.hypot(*(b - a))) for a, b in dashes]
    for i in range(n):
        u = np.array([math.cos(ang[i]), math.sin(ang[i])])
        for j in range(i + 1, n):
            d = abs(ang[i] - ang[j])
            if min(d, math.pi - d) > math.radians(ANG_MAX):
                continue
            v = mid[j] - mid[i]
            along, perp = abs(v @ u), abs(v[0] * u[1] - v[1] * u[0])
            if perp > PERP_MAX or along - (ln[i] + ln[j]) / 2 > GAP_MAX:
                continue
            par[root(i)] = root(j)
    groups = {}
    for i in range(n):
        groups.setdefault(root(i), []).append(i)
    return list(groups.values())


def _line_ends(members, dashes):
    pts = np.array([p for i in members for p in dashes[i]])
    c = pts.mean(0)
    _, _, vt = np.linalg.svd(pts - c)
    u = vt[0]
    t = (pts - c) @ u
    return c + u * t.min(), c + u * t.max(), u, len(members)


def _holes_near(p, holes, tol):
    out = [(math.hypot(h.x - p[0], h.y - p[1]), h) for h in holes]
    return sorted((d, h) for d, h in out if d <= tol)


def _extend(p, u, holes):
    """Hole on the line within EXT_MAX beyond the end p (u points away from the line)."""
    best = None
    for h in holes:
        v = np.array([h.x - p[0], h.y - p[1]])
        along, perp = v @ u, abs(v[0] * u[1] - v[1] * u[0])
        if 0 < along <= EXT_MAX and perp <= EXT_PERP and (best is None or along < best[0]):
            best = (along, h)
    return best[1] if best else None


class _Copper:
    def __init__(self, copper):
        self.geoms, self.comps = [], []
        for t in copper.get("tracks", []):
            if len(t["pts"]) > 1:
                self.geoms.append(LineString(t["pts"]).buffer(t["width"] / 2, 8))
                self.comps.append(t["component"])
        for z in copper.get("zones", []):
            self.geoms.append(Polygon(z["polygon"], [list(h) for h in z.get("holes", [])]).buffer(0))
            self.comps.append(z["component"])
        self.tree = STRtree(self.geoms)

    def at(self, x, y, tol=COPPER_TOL):
        pt = Point(x, y)
        best = None
        for i in self.tree.query(pt.buffer(tol)):
            d = self.geoms[i].distance(pt)
            if d <= tol and (best is None or d < best[0]):
                best = (d, self.comps[i])
        return best[1] if best else None


def _end(p, u, holes, cu):
    """Resolve one line end -> (xy, comp, flag)."""
    near = _holes_near(p, holes, END_TOL)
    flag = None
    if near:
        h = near[0][1]
        if len(near) > 1:
            flag = "ambiguous"
    else:
        h = _extend(p, u, holes)
        flag = "extended" if h else "no_hole"
    if h is None:
        return [round(float(p[0]), 3), round(float(p[1]), 3)], cu.at(p[0], p[1], END_COPPER_TOL), flag
    comp = cu.at(h.x, h.y)
    if comp is None and flag in (None, "extended"):
        flag = "no_copper"
    elif comp is None:
        flag = flag + "+no_copper"
    return [h.x, h.y], comp, flag


def _merge(groups, dashes, holes):
    """Merge line fragments that continue one another across a gap <= MERGE_GAP when neither
    facing end is at a hole (a hole between them would be a real end)."""
    changed = True
    while changed:
        changed = False
        info = [_line_ends(m, dashes) for m in groups]
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                ai, bi, ui, _ = info[i]
                aj, bj, uj, _ = info[j]
                d = abs(math.atan2(ui[1], ui[0]) - math.atan2(uj[1], uj[0])) % math.pi
                if min(d, math.pi - d) > math.radians(ANG_MAX):
                    continue
                best = min(((np.hypot(*(p - q)), p, q) for p in (ai, bi) for q in (aj, bj)),
                           key=lambda t: t[0])
                gap, p, q = best
                v = q - p
                if gap > MERGE_GAP or gap < 1e-9 or abs(v[0] * ui[1] - v[1] * ui[0]) > PERP_MAX * 2:
                    continue
                if _holes_near(p, holes, END_TOL) or _holes_near(q, holes, END_TOL):
                    continue
                groups[i] = groups[i] + groups[j]
                del groups[j]
                changed = True
                break
            if changed:
                break
    return groups


def find(jumper_mask, warp, holes, copper, rejected=None):
    """rejected: optional list that receives the dash lines dropped as not being jumpers."""
    dashes = _dashes(jumper_mask, warp)
    cu = _Copper(copper)
    res = []
    for members in _merge(_group(dashes), dashes, holes):
        a, b, u, nd = _line_ends(members, dashes)
        pa, ca, fa = _end(a, -u, holes, cu)
        pb, cb, fb = _end(b, u, holes, cu)
        length = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
        item = {"a": pa, "b": pb, "comp_a": ca, "comp_b": cb, "length": round(length, 3),
                "flag_a": fa, "flag_b": fb, "n_dashes": nd}
        holeless = fa == "no_hole" and fb == "no_hole"
        if length < MIN_LEN or (holeless and not (
                (length >= MIN_LEN_NOHOLE and ca is not None and cb is not None)
                or (length >= LONG_NOHOLE and nd >= 4))):
            if rejected is not None:
                rejected.append(item)
            continue
        res.append(item)
    res.sort(key=lambda r: (r["a"][0], r["a"][1]))
    return res
