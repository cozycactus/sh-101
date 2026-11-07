"""Task 8b: re-join track ends that the drawing's silkscreen cut apart.

Black silk printed over the copper (part labels, resistor zigzags, part outlines, the dashes of
wire jumpers J) is cut out of the copper mask by rc.segment together with its 1 px rim, so one
original track becomes several components whose facing ends are 0.15-2.5 mm apart.  Neighbouring
bus tracks are only 0.5-0.7 mm apart, so a distance rule would short them; the rule below joins
only ends that continue each other across silk.

Rule
----
free end     an endpoint of a track of length > 0 that no other track of its component shares
             (coordinates rounded to KEY_NDIGITS) and that lies in no zone of its component.  An
             end on a drill hole of the holes mask (within HOLE_PX) is a pad, never a cut: it is not
             joined (two pads 2.54 mm apart with silk between would otherwise face each other).
tangent      outgoing unit direction at a free end: the chord from the point TAN_FAR_MM back along
             the track to the point TAN_NEAR_MM back (both capped at the track length; the near
             point is never more than a quarter of the length back).  The last few tenths of a mm
             are left out because a skeleton tip at a slanted cut veers toward the acute corner.
end - end    two free ends a, b of DIFFERENT components with
               gap |b - a| <= GAP_MAX_MM (centre-line end to centre-line end);
               angle between the outgoing tangents >= ANGLE_MIN_DEG (they face each other);
               the gap runs forward: (b - a) . u >= 0, u = unit(t_a - t_b) the mean axis;
               lateral offset |(b - a) x u| <= half the narrower width;
               |w_a - w_b| <= DW_MAX_MM;
               the band a-b crosses no copper of a third component, and silk(a, b) >= SILK_MIN.
end - side   a free end a whose track is >= SIDE_MIN_LEN_MM long (a shorter spur or a sliver between
             letters has no usable direction) and the copper of another component: a zone, or a
             track buffered by w/2 away from that track's own free ends (those are the end - end
             case; a track's end on a pad is a valid target: a label can cut a track just before
             the pad).  The ray from a along t_a must enter that copper within GAP_MAX_MM; gap = the
             distance to the entry point.  Facing: the angle between t_a and the direction from a
             to the NEAREST point of that copper is <= 180 - ANGLE_MIN_DEG, i.e. the end points at
             the copper rather than running past it; it is reported as angle = 180 - that angle,
             comparable with end - end.  The band a-entry crosses no third copper and
             silk(a, entry) >= SILK_MIN.  No width rule: a branch may be narrower than what it meets.
             Copper evidence (a solid silk body reads silk = 1.0 whatever lies behind it, so silk
             alone says nothing about WHERE the track went): at the joint's end inside the target,
             depth d = min(w/2, chord/2) past the entry along the ray, the target's copper must
             extend >= EVIDENCE_FRAC * min(w, c) to BOTH sides of the continued centre-line (c = the
             target's width across the ray there).  The continued track then enters the copper at
             the projected entry point instead of grazing its edge or a corner beside it: a target
             offset sideways fails, a narrower target must hold the centre-line in its middle half,
             and a ray meeting a wide target's edge at less than ~27 deg (tan = 0.5 at d = w/2) fails,
             so the tangent must be consistent with entering the target there.
silk(p, q)   on the drawing (through the inverse warp): the band of half-width w/2 (w = the
             narrower track width; the end's width for a side) around the segment p-q is cut into
             1 px stations along the segment.  A station whose pixels are at least half copper of
             the two components being joined is their own copper (a cap) and is left out; every
             other station is a gap station, closed when at least half of its other pixels are on
             the silk mask grown by SILK_RIM_PX (the anti-aliased rim rc.segment also cuts out of
             the copper).  silk = closed / gap stations.  Paper and copper of a third component
             count against; a gap station that is mostly third copper rejects the candidate.  (Per
             station rather than per pixel: the ragged copper edge beside a cap would otherwise
             count as paper and a 0.25 mm J dash across a 0.6 mm track reads ~0.45.)
weak         every join whose gap is more than WEAK_FILL raw silk (fill = share of raw, not grown,
             silk among the non-own pixels of the gap stations) is marked "weak": a thin stroke with
             its rim reads 0.5-0.85, a solid symbol body or a silk line along the track > 0.9.
assignment   score = 1 + (silk - SILK_MIN) / (1 - SILK_MIN) + (1 - gap / GAP_MAX_MM)
             + (angle - ANGLE_MIN_DEG) / (180 - ANGLE_MIN_DEG); every free end takes part in at
             most one join; the joins are a maximum-weight matching (networkx) on the ends, the best
             end - side candidate of an end being an edge to a node of its own.
joint        a straight track a -> b with the NARROWER width of the two ends (a wider joint would
             stick out of the narrower track and eat its clearance; a side joint has the end's
             width).  For a zone, b is the ray's entry point moved min(w/2, half the chord inside)
             into the zone; for a track, b is the point of its centre-line nearest to the entry and
             the track is split there, so the junction is an exact shared point as rc.vectorize
             writes junctions (and rc.nets does not see the joint's end as free).
components   joined components merge into the smallest original id (component_map: old -> new for
             the ids that change); each join records the original ids.
curated      hand-checked joins (holes-curated.json "joins": [{"id", "a": [x, y], "b": [x, y]}], board mm
             = the frame of copper_geom.json; Task 6b) are applied after the automatic ones, one spec
             after the other (free ends and components recomputed after each, so a later spec cannot
             reuse an end or join two ends that are already one component): for a and for b the free
             track end nearest the point within CURATED_TOL_MM is taken; ValueError when there is
             none, when free ends of two different components lie within CURATED_TOL_MM (ambiguous),
             or when both ends are on one component.  The joint is a track end to end with the
             narrower width; the record has "curated": True, the spec's "id", components = the
             ORIGINAL ids of the two end tracks (as the automatic joins), weak = False (hand-checked).

no_joins     hand-checked vetoes (holes-curated.json "no_joins": [{"id", "at": [x, y]}], board mm; Task 9c fix
             round 1, R52): the automatic joint whose midpoint lies within NO_JOIN_TOL_MM of "at" is dropped
             after the matching (its ends are not re-matched); ValueError when no automatic joint or more than
             one lies there.  The dropped joints are reported in stats["dropped"].

Precondition: `copper` is rc.vectorize.vectorize(masks.copper, warp) output, i.e. component ids are
the 8-connected labels of masks.copper (used to leave the joined components' own copper out of the
band); join_silk_cuts checks it at the free ends (>= 90 % on their own label) and raises
ValueError otherwise, e.g. for copper that was already joined.
"""
import math
from collections import Counter, defaultdict, namedtuple

import cv2
import networkx as nx
import numpy as np
from shapely import prepared
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points
from shapely.strtree import STRtree

from .vectorize import Copper, Track, Zone, jacobians

GAP_MAX_MM = 3.0          # brief
ANGLE_MIN_DEG = 150.0     # controller note
SILK_MIN = 0.6            # brief
DW_MAX_MM = 0.3           # brief
TAN_NEAR_MM = 0.4         # tangent chord: from TAN_FAR_MM back to TAN_NEAR_MM back from the end
TAN_FAR_MM = 1.5
SIDE_MIN_LEN_MM = 1.0     # an end - side join needs an end track at least this long (spurs, slivers)
EVIDENCE_FRAC = 0.25      # copper evidence: target copper >= this * min(w, its width) to both sides
WEAK_FILL = 0.9           # a join whose gap is more than this share raw silk is marked weak
SILK_RIM_PX = 1           # rc.segment cuts silk grown by 1 px out of the copper
HOLE_PX = 2               # an end within this of a drill-hole pixel is a pad end
KEY_NDIGITS = 4           # as rc.nets
CURATED_TOL_MM = 0.3      # controller (fix round 1): a curated end lies within this of its point, alone
NO_JOIN_TOL_MM = 0.5      # controller (Task 9c fix round 1): a no_joins point names the joint whose midpoint is this close
EPS = 1e-9

End = namedtuple("End", "id track side p t w comp length")


def _key(p):
    return (round(float(p[0]), KEY_NDIGITS), round(float(p[1]), KEY_NDIGITS))


def _cum(p):
    return np.r_[0.0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]


def _at(p, c, s):
    """Point at arc length s of polyline p (cumulative lengths c)."""
    s = min(max(s, 0.0), c[-1])
    k = min(int(np.searchsorted(c, s, side="right")) - 1, len(p) - 2)
    seg = c[k + 1] - c[k]
    f = 0.0 if seg <= 0 else (s - c[k]) / seg
    return p[k] + (p[k + 1] - p[k]) * f


def tangent(pts, side):
    """Outgoing unit direction at end `side` (0 = pts[0], 1 = pts[-1]) of a polyline."""
    p = np.asarray(pts, float)
    p = p if side == 0 else p[::-1]   # p[0] is the end, walking back along the track
    c = _cum(p)
    L = c[-1]
    near = min(TAN_NEAR_MM, L / 4)
    far = min(TAN_FAR_MM, L)
    d = _at(p, c, near) - _at(p, c, far)
    n = math.hypot(*d)
    if n < EPS:
        d = p[0] - p[-1]
        n = math.hypot(*d)
    return d / n if n > EPS else np.zeros(2)


def inverse_warp(warp):
    """mm -> drawing px.  Exact for an affine warp (its matrix inverted); other models are refined
    from the affine inverse by Newton steps on warp.apply."""
    A = np.asarray(warp.affine, float)             # [px, 1] @ A = mm
    L, t = A[:2].T, A[2]
    Li = np.linalg.inv(L)

    def f(mm):
        mm = np.atleast_2d(np.asarray(mm, float))
        px = (mm - t) @ Li.T
        if warp.model != "affine":
            for _ in range(4):
                J = jacobians(warp, px)
                px = px + np.linalg.solve(J, (mm - warp.apply(px))[..., None])[..., 0]
        return px
    return f


class _Drawing:
    """The masks and the warp, for sampling the silk band between two board-mm points."""

    def __init__(self, masks, warp):
        cu = np.asarray(masks.copper, bool)
        _, self.lab, _, _ = cv2.connectedComponentsWithStats(cu.astype(np.uint8), connectivity=8)
        k = 2 * SILK_RIM_PX + 1
        self.silk_raw = np.asarray(masks.silk, bool)
        self.silk = cv2.dilate(np.asarray(masks.silk, np.uint8), np.ones((k, k), np.uint8)).astype(bool)
        self.holes = cv2.dilate(np.asarray(masks.holes, np.uint8),
                                np.ones((2 * HOLE_PX + 1, 2 * HOLE_PX + 1), np.uint8)).astype(bool)
        self.H, self.W = cu.shape
        self.to_px = inverse_warp(warp)
        self.warp = warp

    def px_per_mm(self, px):
        return 1.0 / math.sqrt(abs(np.linalg.det(jacobians(self.warp, px)[0])))

    def label_at(self, mm):
        """Copper label at a board-mm point (0 = no copper / outside)."""
        x, y = np.round(self.to_px(mm)[0]).astype(int)
        return int(self.lab[y, x]) if 0 <= x < self.W and 0 <= y < self.H else 0

    def on_hole(self, mm):
        x, y = np.round(self.to_px(mm)[0]).astype(int)
        return bool(0 <= x < self.W and 0 <= y < self.H and self.holes[y, x])

    def silk_frac(self, p, q, w, own):
        """Silk share along the gap p-q.  The band of half-width w/2 around the segment, in drawing
        pixels, is cut into 1 px stations along it.  A station with at least half of its pixels on
        copper of the components `own` is their own copper (a cap) and is left out; every other
        station is a gap station, closed by silk when at least half of its non-own pixels are silk
        (+ rim).  Paper and copper of a third component count against.
        -> (closed / gap stations, gap stations, gap stations whose majority is third-component copper,
            fill = share of raw (not grown) silk among the non-own pixels of the gap stations)."""
        a, b = self.to_px(np.array([p, q], float))
        d = b - a
        L = math.hypot(*d)
        if L < EPS:
            return 0.0, 0, 0, 0.0
        u = d / L
        n = np.array([-u[1], u[0]])
        hw = max(w / 2 * self.px_per_mm((a + b)[None] / 2), 0.5)
        corners = np.array([a + n * hw, a - n * hw, b + n * hw, b - n * hw])
        x0, y0 = np.floor(corners.min(0)).astype(int)
        x1, y1 = np.ceil(corners.max(0)).astype(int)
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, self.W - 1), min(y1, self.H - 1)
        if x1 < x0 or y1 < y0:
            return 0.0, 0, 0, 0.0
        ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1]
        rx, ry = xs - a[0], ys - a[1]
        tt, ss = rx * u[0] + ry * u[1], rx * n[0] + ry * n[1]
        inb = (tt >= 0) & (tt <= L) & (np.abs(ss) <= hw)
        k = np.floor(tt[inb]).astype(int)
        lab = self.lab[y0:y1 + 1, x0:x1 + 1][inb]
        own_m = np.isin(lab, list(own))
        silk_m = self.silk[y0:y1 + 1, x0:x1 + 1][inb] & ~own_m
        raw_m = self.silk_raw[y0:y1 + 1, x0:x1 + 1][inb] & ~own_m
        third_m = (lab > 0) & ~own_m
        m = int(np.floor(L)) + 1
        tot = np.bincount(k, minlength=m)
        own_c = np.bincount(k, own_m, m)
        non = tot - own_c
        gap = (tot > 0) & (own_c < tot / 2)
        if not gap.any():
            return 0.0, 0, 0, 0.0
        closed = gap & (np.bincount(k, silk_m, m) >= non / 2)
        third = gap & (np.bincount(k, third_m, m) >= non / 2)
        ing = gap[k] & ~own_m                       # non-own pixels of the gap stations
        fill = float(raw_m[ing].mean()) if ing.any() else 0.0
        return float(closed.sum() / gap.sum()), int(gap.sum()), int(third.sum()), fill


def free_ends(copper):
    """Free ends of the tracks: [End(id, track index, side 0/1, point, outgoing tangent, width,
    component, track length)]."""
    cnt = Counter()
    for t in copper.tracks:
        if len(t.pts) >= 2:
            cnt[(t.component, _key(t.pts[0]))] += 1
            cnt[(t.component, _key(t.pts[-1]))] += 1
    zones_of = defaultdict(list)
    for z in copper.zones:
        zones_of[z.component].append(prepared.prep(Polygon(z.polygon, [list(h) for h in z.holes]).buffer(1e-6)))
    out = []
    for i, t in enumerate(copper.tracks):
        p = np.asarray(t.pts, float)
        if len(p) < 2 or _cum(p)[-1] <= 0:
            continue
        for side, e in ((0, p[0]), (1, p[-1])):
            if cnt[(t.component, _key(e))] != 1:
                continue
            if any(g.contains(Point(e)) for g in zones_of[t.component]):
                continue
            out.append(End(len(out), i, side, e, tangent(p, side), float(t.width), t.component, float(_cum(p)[-1])))
    return out


def _score(silk, gap, angle):
    return (1.0 + (silk - SILK_MIN) / (1.0 - SILK_MIN) + (1.0 - gap / GAP_MAX_MM)
            + (angle - ANGLE_MIN_DEG) / (180.0 - ANGLE_MIN_DEG))


def _angle(u, v):
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u, v))))))


def end_end_candidates(ends, drawing, stats=None):
    out = []
    if len(ends) < 2:
        return out
    P = np.array([e.p for e in ends])
    tree = STRtree([Point(p) for p in P])
    rej = Counter()
    for e in ends:
        for j in tree.query(Point(e.p).buffer(GAP_MAX_MM)):
            f = ends[int(j)]
            if f.id <= e.id or f.comp == e.comp:
                continue
            g = f.p - e.p
            gap = math.hypot(*g)
            if gap > GAP_MAX_MM:
                continue
            ang = _angle(e.t, f.t)
            if ang < ANGLE_MIN_DEG:
                rej["angle"] += 1
                continue
            u = e.t - f.t
            u = u / math.hypot(*u)
            along, lateral = float(g @ u), abs(float(g[0] * u[1] - g[1] * u[0]))
            w = min(e.w, f.w)
            if along < 0:
                rej["behind"] += 1
                continue
            if lateral > w / 2 + EPS:
                rej["lateral"] += 1
                continue
            if abs(e.w - f.w) > DW_MAX_MM + 1e-6:
                rej["width"] += 1
                continue
            silk, npx, third, fill = drawing.silk_frac(e.p, f.p, w, {e.comp, f.comp})
            if third:
                rej["crosses"] += 1
                continue
            if silk < SILK_MIN:
                rej["silk"] += 1
                continue
            out.append({"a": e.id, "b": f.id, "target": "end", "gap": gap, "angle": ang, "lateral": lateral,
                        "silk": silk, "fill": fill, "gap_px": npx, "third_px": third, "width": w, "score": _score(silk, gap, ang)})
    if stats is not None:
        stats["end_end_rejected"] = dict(rej)
    return out


def _first_entry(ray, geom):
    """Distance along `ray` (LineString from its start) to where it first meets geom, or None."""
    inter = ray.intersection(geom)
    if inter.is_empty:
        return None
    pts = []
    for g in getattr(inter, "geoms", [inter]):
        if g.is_empty:
            continue
        pts.extend(g.coords)
    return min(ray.project(Point(c)) for c in pts) if pts else None


def _cross_section(g, c, t, w):
    """Copper of g across the direction t through the point c (inside g): -> (margin, width), margin =
    how far g extends to the nearer side of c, width = the extent of the piece holding c (both
    capped at w + 1 mm); (0, 0) if c is not on g."""
    n = np.array([-t[1], t[0]])
    L = w + 1.0
    seg = LineString([c - n * L, c + n * L]).intersection(g)
    for part in getattr(seg, "geoms", [seg]):
        if part.is_empty or part.geom_type != "LineString":
            continue
        o = (np.asarray(part.coords) - c) @ n
        lo, hi = float(o.min()), float(o.max())
        if lo <= 1e-9 and hi >= -1e-9:
            return min(-lo, hi), hi - lo
    return 0.0, 0.0


def end_side_candidates(copper, ends, drawing, stats=None):
    """Best end - side candidate per free end (dict keyed by end id)."""
    free_at = defaultdict(list)               # track index -> its free end points
    for e in ends:
        free_at[e.track].append(e.p)
    geoms, owners = [], []
    for i, t in enumerate(copper.tracks):
        if len(t.pts) < 2 or LineString(t.pts).length <= 0:
            continue
        geoms.append(LineString(t.pts).buffer(t.width / 2, 16))
        owners.append(("track", i))
    for i, z in enumerate(copper.zones):
        geoms.append(Polygon(z.polygon, [list(h) for h in z.holes]))
        owners.append(("zone", i))
    tree = STRtree(geoms)
    best, rej = {}, Counter()
    for e in ends:
        if not np.any(e.t):
            continue
        if e.length < SIDE_MIN_LEN_MM:
            rej["short_end_track"] += 1
            continue
        p = Point(e.p)
        ray = LineString([e.p, e.p + e.t * GAP_MAX_MM])
        for k in tree.query(ray):
            kind, idx = owners[int(k)]
            obj = copper.tracks[idx] if kind == "track" else copper.zones[idx]
            if obj.component == e.comp:
                continue
            g = geoms[int(k)]
            s = _first_entry(ray, g)
            if s is None or s <= 0:
                continue
            hit = e.p + e.t * s
            if kind == "track":
                line = LineString(obj.pts)
                sf = line.project(Point(hit))
                foot = np.asarray(obj.pts[0] if sf <= EPS else obj.pts[-1] if sf >= line.length - EPS
                                  else line.interpolate(sf).coords[0], float)
                # near a free end of that track this is the end - end case
                if any(math.hypot(*(foot - q)) <= obj.width / 2 + EPS for q in free_at[idx]):
                    rej["at_free_end"] += 1
                    continue
            d_near = np.asarray(nearest_points(g, p)[0].coords[0]) - e.p
            dn = math.hypot(*d_near)
            ang = 180.0 - (_angle(e.t, d_near / dn) if dn > EPS else 0.0)
            if ang < ANGLE_MIN_DEG:
                rej["facing"] += 1
                continue
            silk, npx, third, fill = drawing.silk_frac(e.p, hit, e.w, {e.comp, obj.component})
            if third:
                rej["crosses"] += 1
                continue
            if silk < SILK_MIN:
                rej["silk"] += 1
                continue
            chord = LineString([hit, hit + e.t * (e.w + 1.0)]).intersection(g).length
            inside = hit + e.t * min(e.w / 2, chord / 2)
            margin, across = _cross_section(g, inside, e.t, e.w)
            if margin < EVIDENCE_FRAC * min(e.w, across):
                rej["no_copper_evidence"] += 1
                continue
            b = inside if kind == "zone" else foot
            c = {"a": e.id, "b": ("side", e.id), "target": kind, "target_index": idx,
                 "target_component": obj.component, "gap": s, "angle": ang, "lateral": 0.0, "silk": silk, "fill": fill,
                 "gap_px": npx, "third_px": third, "width": e.w, "b_pt": b, "score": _score(silk, s, ang)}
            if e.id not in best or c["score"] > best[e.id]["score"]:
                best[e.id] = c
    if stats is not None:
        stats["end_side_rejected"] = dict(rej)
    return best


def match(cands):
    """Maximum-weight matching: each node (a candidate's "a" / "b") in at most one chosen candidate."""
    G = nx.Graph()
    for k, c in enumerate(cands):
        if G.has_edge(c["a"], c["b"]) and G[c["a"]][c["b"]]["weight"] >= c["score"]:
            continue
        G.add_edge(c["a"], c["b"], weight=c["score"], k=k)
    m = nx.max_weight_matching(G)
    return [cands[G[u][v]["k"]] for u, v in sorted(m, key=lambda e: G[e[0]][e[1]]["k"])]


def component_map(joins):
    """Union of the joined components -> {old id: new id} for every id that changes; new = the
    smallest id of its group."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for j in joins:
        a, b = (find(c) for c in j["components"])
        if a != b:
            parent[max(a, b)] = min(a, b)
    return {c: find(c) for c in list(parent) if find(c) != c}


def _split(pts, at):
    """Split polyline pts at the points `at` (on it) -> list of polylines sharing the split points."""
    p = np.asarray(pts, float)
    line = LineString(p)
    c = _cum(p)
    cuts = sorted({float(line.project(Point(q))): tuple(q) for q in at}.items())
    out, cur, k = [], [p[0]], 0
    for s, q in cuts:
        if s <= EPS or s >= c[-1] - EPS:
            continue
        while k + 1 < len(p) and c[k + 1] < s - EPS:
            k += 1
            cur.append(p[k])
        if k + 1 < len(p) and abs(c[k + 1] - s) <= EPS:
            k += 1
        cur.append(np.asarray(q))
        out.append(cur)
        cur = [np.asarray(q)]
    cur.extend(p[k + 1:])
    out.append(cur)
    return [[[float(x), float(y)] for x, y in s] for s in out]


def _record(e, f, drawing, w):
    """Joint dict for an end - end pair (angle, lateral, silk measured as for the automatic joins)."""
    g = f.p - e.p
    u = e.t - f.t
    u = u / math.hypot(*u) if math.hypot(*u) > EPS else g / max(math.hypot(*g), EPS)
    silk, _, _, fill = drawing.silk_frac(e.p, f.p, w, {drawing.label_at(e.p), drawing.label_at(f.p)})
    ang = _angle(e.t, f.t)
    gap = math.hypot(*g)
    return {"a": [float(e.p[0]), float(e.p[1])], "b": [float(f.p[0]), float(f.p[1])], "gap": round(gap, 4),
            "silk": round(silk, 4), "angle": round(ang, 2), "width": w, "components": [int(e.comp), int(f.comp)],
            "target": "end", "lateral": round(abs(float(g[0] * u[1] - g[1] * u[0])), 4),
            "score": round(_score(silk, gap, ang), 4), "fill": round(fill, 4)}


def _curated_end(ends, q, sp, key):
    """The free end nearest q within CURATED_TOL_MM; ValueError when none or ambiguous."""
    near = [(math.hypot(*(e.p - q)), e) for e in ends if math.hypot(*(e.p - q)) <= CURATED_TOL_MM]
    if not near:
        raise ValueError(f"curated join {sp.get('id')!r}: no free track end within {CURATED_TOL_MM} mm "
                         f"of {key} = {[float(v) for v in q]}")
    comps = sorted({e.comp for _, e in near})
    if len(comps) > 1:
        raise ValueError(f"curated join {sp.get('id')!r}: ambiguous {key} = {[float(v) for v in q]}, free ends of "
                         f"components {comps} within {CURATED_TOL_MM} mm")
    return min(near, key=lambda de: de[0])[1]


def curated_joins(copper, specs, drawing, orig=None):
    """Apply hand-checked joins one by one (module docstring, "curated").  orig: original component id
    per track of `copper` (default: its component).  -> (Copper, joins, component_map)."""
    tracks, zones = list(copper.tracks), list(copper.zones)
    orig = [t.component for t in tracks] if orig is None else list(orig)
    joins, pairs = [], []
    for sp in specs:
        cur = Copper(tracks, zones)
        ends = free_ends(cur)
        e, f = (_curated_end(ends, np.asarray(sp[k], float), sp, k) for k in ("a", "b"))
        if e.comp == f.comp:
            raise ValueError(f"curated join {sp.get('id')!r}: both ends are on component {e.comp}")
        w = min(e.w, f.w)
        rec = _record(e, f, drawing, w)
        rec["components"] = [int(orig[e.track]), int(orig[f.track])]
        joins.append({**rec, "weak": False, "curated": True, "id": sp.get("id")})
        pairs.append({"components": [e.comp, f.comp]})
        lo, hi = sorted((e.comp, f.comp))
        tracks = [Track(t.pts, t.width, lo if t.component == hi else t.component) for t in tracks]
        tracks.append(Track([rec["a"], rec["b"]], w, lo))
        orig.append(orig[e.track])
        zones = [Zone(z.polygon, z.holes, lo if z.component == hi else z.component) for z in zones]
    return Copper(tracks, zones), joins, component_map(pairs)


def _drop_no_joins(chosen, ends, no_joins):
    """Remove from `chosen` the automatic joint named by each no_joins spec (module docstring) -> dropped."""
    def mid(c):
        b = ends[c["b"]].p if c["target"] == "end" else np.asarray(c["b_pt"], float)
        return (ends[c["a"]].p + b) / 2
    dropped = []
    for sp in no_joins:
        q = np.asarray(sp["at"], float)
        hit = [c for c in chosen if math.hypot(*(mid(c) - q)) <= NO_JOIN_TOL_MM]
        if len(hit) != 1:
            raise ValueError(f"no_joins {sp.get('id')!r}: {len(hit)} automatic joints within {NO_JOIN_TOL_MM} mm of "
                             f"{[float(v) for v in q]} (need exactly one)")
        c = hit[0]
        chosen.remove(c)
        b = ends[c["b"]].p if c["target"] == "end" else np.asarray(c["b_pt"], float)
        tgt = ends[c["b"]].comp if c["target"] == "end" else c["target_component"]
        dropped.append({"id": sp.get("id"), "a": [float(v) for v in ends[c["a"]].p], "b": [float(v) for v in b],
                        "components": [int(ends[c["a"]].comp), int(tgt)]})
    return dropped


def join_silk_cuts(copper, masks, warp, stats=None, curated=(), no_joins=()):
    """-> (Copper with the joints added and the components merged, joins).  joins: one dict per
    joint {"a", "b" (board mm), "gap", "silk", "angle", "width", "components": [i, j] (original ids),
    "target": "end" | "track" | "zone", "lateral", "score", "fill", "weak"}; the `curated` joins
    (holes-curated.json "joins") follow the automatic ones; `no_joins` (holes-curated.json "no_joins") veto
    automatic joints.  `stats`, if a dict, gets counts."""
    stats = {} if stats is None else stats
    drawing = _Drawing(masks, warp)
    ends = free_ends(copper)
    stats["free_ends"] = len(ends)
    labs = [(drawing.label_at(e.p), e.comp) for e in ends]
    labs = [(lab, c) for lab, c in labs if lab]
    if labs and sum(lab == c for lab, c in labs) < 0.9 * len(labs):     # 682/682 on the drawing
        raise ValueError("track component ids are not the 8-connected labels of masks.copper "
                         "(already joined copper?)")
    stats["ends_on_own_label"] = f"{sum(lab == c for lab, c in labs)}/{len(labs)}"
    pad = [e for e in ends if drawing.on_hole(e.p)]
    ends = [e._replace(id=k) for k, e in enumerate(e for e in ends if not drawing.on_hole(e.p))]
    stats["pad_ends"] = len(pad)
    ee = end_end_candidates(ends, drawing, stats)
    es = end_side_candidates(copper, ends, drawing, stats)
    stats["candidates"] = {"end": len(ee), "side": len(es)}
    chosen = match(ee + list(es.values()))
    stats["dropped"] = _drop_no_joins(chosen, ends, no_joins)
    stats["no_joins"] = len(no_joins)
    joins, splits, new_tracks = [], defaultdict(list), []
    for c in chosen:
        e = ends[c["a"]]
        if c["target"] == "end":
            f = ends[c["b"]]
            a, b, comps = e.p, f.p, [e.comp, f.comp]
        else:
            a, b, comps = e.p, np.asarray(c["b_pt"], float), [e.comp, c["target_component"]]
            if c["target"] == "track":
                splits[c["target_index"]].append(b)
        joins.append({"a": [float(a[0]), float(a[1])], "b": [float(b[0]), float(b[1])],
                      "gap": round(c["gap"], 4), "silk": round(c["silk"], 4), "angle": round(c["angle"], 2),
                      "width": c["width"], "components": [int(x) for x in comps], "target": c["target"],
                      "lateral": round(c["lateral"], 4), "score": round(c["score"], 4),
                      "fill": round(c["fill"], 4), "weak": bool(c["fill"] > WEAK_FILL)})
        new_tracks.append(([joins[-1]["a"], joins[-1]["b"]], c["width"], comps[0]))
    cmap = component_map(joins)
    tracks, orig = [], []
    for i, t in enumerate(copper.tracks):
        cid = cmap.get(t.component, t.component)
        parts = _split(t.pts, splits[i]) if i in splits else [t.pts]
        tracks.extend(Track(p, t.width, cid) for p in parts)
        orig.extend(t.component for _ in parts)
    tracks.extend(Track(p, w, cmap.get(c, c)) for p, w, c in new_tracks)
    orig.extend(c for _, _, c in new_tracks)
    zones = [Zone(z.polygon, z.holes, cmap.get(z.component, z.component)) for z in copper.zones]
    out = Copper(tracks, zones)
    if curated:
        out, cjoins, cmap2 = curated_joins(out, curated, drawing, orig)
        joins.extend(cjoins)
        ids = {t.component for t in copper.tracks} | {z.component for z in copper.zones}
        final = {c: cmap2.get(cmap.get(c, c), cmap.get(c, c)) for c in ids}
        cmap = {c: n for c, n in final.items() if n != c}
    stats["joins"] = len(joins)
    stats["curated"] = len(curated)
    stats["weak"] = sum(j["weak"] for j in joins)
    stats["component_map"] = cmap
    return out, joins
