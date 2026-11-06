"""Task 10: wire jumpers ("J") of the original board from the dashed lines of the drawing.

A jumper is a ~10 mm dashed line whose ends are original holes or lands (R34).  The result links
COPPER COMPONENTS (work/copper_geom.json), not pads.  A dash line that merely crosses a track is a
silkscreen cut (Task 8b, R32), never a jumper: an end is only accepted at a hole or a LAND (a place
that is wider than a track: a pad or a pour, never a 0.7-1.0 mm track).

find(jumper_mask, warp, holes, copper, rejected=None, curated=()) ->
  [{"a","b","comp_a","comp_b","length","flag_a","flag_b","ambiguous_a","ambiguous_b","suspect",
    "n_dashes"}]   a/b in board mm.
flag_x says how the end was resolved:
  "hole"        a detected hole within END_TOL of the dash-line end (ambiguous_x: two holes there);
  "dash_on_pad" the last dash lies on a land (its hole is hidden under the dash): end = dash end;
  "extended"    the line is shorter than SHORT_LEN: prolonged along its direction to the hole, or
                else the land, that brings it nearest to the standard length STD_LEN (<= MAX_LEN);
  "curated"     end taken from holes-curated.json "jumpers" (hand-checked on a crop);
  None          unresolved (comp_x None).
suspect: length < SHORT_LEN.
"""

import math

import cv2
import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

END_TOL = 1.0        # mm, a dash-line end is at a hole within this
GAP_MAX = 2.0        # mm, gap between neighbouring dashes of one line
PERP_MAX = 0.35      # mm, sideways offset of a dash from the line
ANG_MAX = 12.0       # deg, orientation difference of dashes of one line
EXT_MAX = 3.0        # mm, how far past the last dash a hole may lie to prolong the line
EXT_PERP = 0.4       # mm, sideways distance of that hole from the line
HOLE_TOL = 0.6       # mm, copper this close to a hole centre (the drill cut-out is part of the pad)
COPPER_TOL = 0.3     # mm, hole centre this close to copper counts as on it
MIN_LEN = 7.0        # mm, shorter lines are not jumpers (the standard one is ~10 mm)
LAND_ERODE = 0.52    # mm, a land survives shrinking by this (tracks are <= 1.0 wide)
LAND_NEAR = 0.35     # mm, a point this close to a land core is on the land
SHORT_LEN = 9.5      # mm, shorter lines are extended / flagged suspect
STD_LEN = 10.0       # mm, standard jumper length
MAX_LEN = 11.3       # mm, longest accepted after extension
MIN_DASHES = 3       # a dashed line has at least this many dashes (two are a pair of symbol bars)
STEP = 0.1           # mm, walking step of the land search
CURATE_TOL = 1.5     # mm, curated end matches an automatic end within this
MIN_AREA_PX = 4
END_COPPER_TOL = 0.5  # mm, copper under a dash end where no hole was detected
MERGE_GAP = 3.5      # mm, fragments of one line (no hole between them) are merged across this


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
        self._core = {}

    def core(self, i):
        if i not in self._core:
            self._core[i] = self.geoms[i].buffer(-LAND_ERODE)
        return self._core[i]

    def at(self, x, y, tol=COPPER_TOL):
        pt = Point(x, y)
        best = None
        for i in self.tree.query(pt.buffer(tol)):
            d = self.geoms[i].distance(pt)
            if d <= tol and (best is None or d < best[0]):
                best = (d, self.comps[i])
        return best[1] if best else None


def _land(cu, p):
    """(comp, 1.0) when p is within LAND_NEAR of the core of a copper piece that stays non-empty
    after shrinking by LAND_ERODE (so a pad or a pour; a track of width <= 2*LAND_ERODE vanishes)."""
    pt = Point(float(p[0]), float(p[1]))
    best = None
    for i in cu.tree.query(pt.buffer(LAND_NEAR + LAND_ERODE + 0.1)):
        core = cu.core(i)
        if core.is_empty:
            continue
        d = core.distance(pt)
        if d <= LAND_NEAR and (best is None or d < best[0]):
            best = (d, cu.comps[i])
    return (best[1], 1.0) if best else None


def _land_comp(cu, x, y):
    """Component under a hole: a land if there is one, else copper within HOLE_TOL."""
    r = _land(cu, (x, y))
    return r[0] if r else cu.at(x, y, HOLE_TOL)


def _hole_end(p, holes, cu):
    near = _holes_near(p, holes, END_TOL)
    if not near:
        return None
    h = near[0][1]
    return [h.x, h.y], _land_comp(cu, h.x, h.y), len(near) > 1


def _land_end(p, u, cu):
    for s in (0.4, 0.2, 0.0, -0.2, -0.4, -0.6, -0.8, -1.0):
        q = p + u * s
        r = _land(cu, q)
        if r:
            return [round(float(p[0]), 3), round(float(p[1]), 3)], r[0]
    return None


def _extend_end(p, u, budget, length, holes, cu):
    """Walk from end p along u (<= budget mm): holes on the line first, then lands; choose the
    candidate whose total length is nearest STD_LEN."""
    best = None
    for h in holes:
        v = np.array([h.x - p[0], h.y - p[1]])
        s, perp = v @ u, abs(v[0] * u[1] - v[1] * u[0])
        if 0 < s <= budget and perp <= EXT_PERP:
            c = (abs(length + s - STD_LEN), [h.x, h.y], cu.at(h.x, h.y))
            if best is None or c[0] < best[0]:
                best = c
    if best and best[0] <= 1.2:
        return best[1], best[2]
    cand, prev = None, False
    for k in range(1, int(budget / STEP) + 1):
        q = p + u * (k * STEP)
        r = _land(cu, q)
        if r and not prev:                       # first point of each land run
            c = (abs(length + k * STEP - STD_LEN), [round(float(q[0]), 3), round(float(q[1]), 3)], r[0])
            if cand is None or c[0] < cand[0]:
                cand = c
        prev = bool(r)
    if cand:
        return cand[1], cand[2]
    return (best[1], best[2]) if best else None


def _resolve(a, b, u, length, holes, cu):
    out = []
    for p, d in ((a, -u), (b, u)):
        r = None
        if length >= SHORT_LEN - 0.5:
            h = _hole_end(p, holes, cu)
            if h:
                r = (h[0], h[1], "hole", h[2])
            else:
                le = _land_end(p, d, cu)
                if le:
                    r = (le[0], le[1], "dash_on_pad", False)
        out.append(r)
    for k, (p, d) in enumerate(((a, -u), (b, u))):
        if out[k] is None and length < SHORT_LEN:
            budget = MAX_LEN - length
            e = _extend_end(p, d, budget, length, holes, cu)
            if e:
                out[k] = (e[0], e[1], "extended", False)
    return out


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


def _curate(res, curated, cu):
    """Hand-checked ends (holes-curated.json "jumpers": [{"id","a":[x,y],"b":[x,y]}]) replace the
    ends of the automatic jumper whose two ends are within CURATE_TOL of them (either way round);
    a curated jumper without an automatic one is added."""
    for c in curated:
        ca, cb = c["a"], c["b"]
        hit = None
        for r in res:
            for flip in (False, True):
                x, y = (r["b"], r["a"]) if flip else (r["a"], r["b"])
                if math.dist(x, ca) <= CURATE_TOL * 2 and math.dist(y, cb) <= CURATE_TOL * 2:
                    hit = r
        item = {"a": list(ca), "b": list(cb), "n_dashes": 0, "ambiguous_a": False, "ambiguous_b": False}
        for k in "ab":
            p = item[k]
            comp = c.get("comp_" + k)
            if comp is None:
                r = _land(cu, p)
                comp = r[0] if r else cu.at(p[0], p[1], END_COPPER_TOL)
            item["comp_" + k], item["flag_" + k] = comp, "curated"
        item["length"] = round(math.dist(ca, cb), 3)
        item["suspect"] = item["length"] < SHORT_LEN
        item["curated_id"] = c.get("id")
        if hit is not None:
            item["n_dashes"] = hit["n_dashes"]
            res[res.index(hit)] = item
        else:
            res.append(item)
    return res


def find(jumper_mask, warp, holes, copper, rejected=None, curated=()):
    """rejected: optional list that receives dash lines dropped as not being jumpers."""
    dashes = _dashes(jumper_mask, warp)
    cu = _Copper(copper)
    res = []
    for members in _merge(_group(dashes), dashes, holes):
        a, b, u, nd = _line_ends(members, dashes)
        if nd < MIN_DASHES:
            continue
        length = float(np.hypot(*(b - a)))
        ea, eb = _resolve(a, b, u, length, holes, cu)
        pa, ca, fa, aa = ea if ea else ([round(float(a[0]), 3), round(float(a[1]), 3)], None, None, False)
        pb, cb, fb, ab = eb if eb else ([round(float(b[0]), 3), round(float(b[1]), 3)], None, None, False)
        L = math.dist(pa, pb)
        item = {"a": pa, "b": pb, "comp_a": ca, "comp_b": cb, "length": round(L, 3),
                "flag_a": fa, "flag_b": fb, "ambiguous_a": aa, "ambiguous_b": ab,
                "suspect": L < SHORT_LEN, "n_dashes": nd}
        if L < MIN_LEN or L > MAX_LEN + 0.7 or (fa is None and fb is None):
            if rejected is not None and nd >= 2:
                rejected.append(item)
            continue
        res.append(item)
    res = _curate(res, curated, cu)
    res.sort(key=lambda r: (r["a"][0], r["a"][1]))
    return res


def dash_mask(silk):
    """Dash strokes straight from the black strokes of the drawing (masks.silk, itself the
    median-3 threshold of the grey image): rc.segment's own jumper mask drops dashes printed over
    white paper and over pads, which truncates the lines.  A dash is a straight stroke 0.6-3.6 mm
    long and <= 0.7 mm thick; only dashes with a collinear neighbour are kept (see find())."""
    from .geom import K
    n, lab, st, _ = cv2.connectedComponentsWithStats(silk.astype(np.uint8), connectivity=8)
    keep = np.zeros(n, bool)
    lmin, lmax, wmax = 0.6 / K, 3.6 / K, 0.7 / K
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if area < 6 or max(w, h) > lmax * 1.4 or max(w, h) < lmin * 0.7:
            continue
        ys, xs = np.nonzero(lab[y:y + h, x:x + w] == i)
        (_, _), (rw, rh), _ = cv2.minAreaRect(np.column_stack([xs + x, ys + y]).astype(np.float32))
        ln, wd = max(rw, rh), min(rw, rh) + 1
        if lmin <= ln <= lmax and wd <= wmax and area >= 0.55 * ln * wd:
            keep[i] = True
    return keep[lab]
