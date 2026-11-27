"""Task 8: copper joins across ink on page 8, for any region (synth, control, a window).  Frame: scan px.

Input is the Task 7 region mask (sc.mask.region_mask: copper, ink, rejected pieces, dashed lines) and the drill holes
of the region (Task 3a / C-0 classes, scan px).  Output: the joints, the decisions on the Task 7 pieces that stayed
ink, the J jumper layer and a joined copper mask for Task 9a.

joints     rc.join on the region (its rules and constants, which are in mm and so hold at this scale):
           vectorize   rc.vectorize of the copper mask through a pure scale warp (mm = crop px * sc.geom.MM_PX, so
                       every px <-> mm step is exact; rc.vectorize's own drawing scale rc.geom.K, used only for the
                       hole-filling area, is set to MM_PX while it runs);
           free ends   rc.join.free_ends; an end on a drill hole (holes drawn as discs, grown HOLE_PX) is a pad end;
           candidates  end - end (rc.join.end_end_candidates) and end - side (rc.join's end - side rule, every target
                       component kept, not only the best one, so that ties can be seen); then
           paper       NEW at this scale: inside the joint's band (half-width w/2 - 1 px around a-b, own copper left
                       out) at most PAPER_MAX_PX or PAPER_MAX_FRAC of the pixels may be paper (grey > split 2).  A
                       track hidden under ink shows only ink there; a lead line or an outline drawn on paper beside a
                       stub is thinner than the track and leaves paper at both sides of it (rc.join's silk share counts
                       a station closed at half silk, which a 3 px line passes);
           along       a candidate whose gap stations have own copper on both flanks for > ALONG_MAX of them runs along
                       a line between its two sides instead of crossing an ink body: dropped (flank_along);
           ties        per free end, the best candidate score of each target component; when the two best components
                       are within TIE_SCORE, the end is a tie: none of its candidates is used, it goes to review;
           matching    rc.join.match (maximum-weight matching, every end in at most one joint);
           vetoes      curation "no_joins" [{"id", "at": [x, y]}]: the automatic joint whose midpoint is within
                       VETO_TOL_PX of "at" is dropped (ValueError when none or two are there);
           manual      curation "joins" [{"id", "a", "b", "w_px"}]: a joint a -> b drawn as given (each end within
                       MANUAL_TOL_PX of copper, else ValueError).
           A joint is drawn as a straight stroke of its width (rc.join: the narrower end's width; end - side: the
           end's width), only over non-paper pixels; if that does not connect a to b the whole stroke is drawn and the
           joint is marked "forced".
pieces     every Task 7 piece that stayed ink (rejected layer, 8-connected), with its Task 7 rule (nearest piece
           centre of mask "pieces") and the copper components it touches (>= speck): decision
             "joined"  a joint stroke covers >= 1 px of it;
             "copper"  two sides, both THICK (>= THICK_SHARE of the contact pixels within THICK_R_PX + 1.5 px of the side
                       eroded by a disc of THICK_R_PX: >= 0.85 mm of copper where it meets the line), and no boundary
                       signature: along the stroke's tails (ink within POUR_TAIL_MM beyond the piece) neither side's
                       copper runs on alone (the side within 1.5 px, paper within LINE_PX on the other side, the other
                       side farther than LINE_PX) for EDGE_RUN_MM or more (edge_run).  A thin line (<= 4 px) with wide
                       copper directly on both sides and edges that cross it is a part outline / label drawn over one
                       copper area.  Thin sides (a track running along the line, or a track meeting it: the joints'
                       case) stay ink.
             boundary  thick sides with the signature: accepted all the same when the two sides belong to one copper
                       group already or one of the groups holds no drill hole (no net can be shorted by it, judged on
                       copper | joints | other accepted pieces); otherwise left ink and sent to review, one item per pair
                       of groups (an IC outline along a row of pads and a pour, a lead line along a pour edge);
             "ink"     anything else (sideways lines between tracks, "many"), or curation "pieces_ink" [{"id", "at"}].
           Pieces accepted by hand are curation "bridge_accept" (Task 7 key, applied by sc.mask, so they are copper
           before this step).
jumpers    the dashed lines (sc.mask.jumpers), collinear pieces chained (a dash on copper is copper, it splits a
           line): "outline" when an end lies within OUTLINE_MM of another dashed line crossing it (a box corner); "J"
           when one end has a drill hole within J_END_MM beyond it and the other a hole or copper, or both ends copper
           and the length within J_PITCH_MM (the 10 mm jumper pitch of this page); else "other".  A J runs between
           its pad points (hole centres, or the line end on copper) and is its own layer (F.Cu wires), never copper of
           the mask; its evidence is recorded and the final choice of the J is Task 11 (nets).
review     ties and boundary pieces, ids "rv-<why>-<x>-<y>"; one is closed by any curation entry (joins, no_joins,
           pieces_ink, bridge_accept, reviewed) with "resolves": <id> (a piece accepted by bridge_accept is copper and
           drops out of the review).
stitches   Task 12b (sc.stitch): a track seen on both sides of an ink line with the same width and direction is
           continued through the line (copper faces, not skeleton tips); then wide copper / pours through a thin
           line (sc.stitch.wide_stitches: thick on both sides, no boundary signature, no drill hole beside a
           one-sided edge run).  rc.join and the pieces still read the
           mask copper alone (with the stitches in its input rc.join's end - side rays ran along a line into a
           stitched pad: a new short at the header by "93", cf-779), a piece under a stitch is "joined", and the
           boundary groups are judged on copper | stitch | joint | accepted.  "joined" = copper | stitch | joint |
           accepted.  An automatic joint with >= SUPERSEDE_PX px over a stitch (grown 1 px) is dropped: it explains the
           same crossing from skeleton tips (a wrong one tied two parallel tracks across a diode line, cf-74).
dangling   free ends (not on a drill hole) that no joint uses and whose next DANGLE_MM runs mostly over ink: listed for
           9a / 11 (most are skeleton tips at letters and zigzags inside copper, not cut tracks).
"""
import contextlib
import math

import cv2
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points
from shapely.strtree import STRtree

import sc  # noqa: F401  (puts rc on sys.path)
from rc import join as rj  # noqa: E402
from rc import vectorize as rv  # noqa: E402
from rc.register import Warp  # noqa: E402
from rc.segment import Masks  # noqa: E402

from . import geom  # noqa: E402
from . import mask as sm  # noqa: E402
from . import stitch as stitch_mod  # noqa: E402

PAPER_MAX_PX = 2
PAPER_MAX_FRAC = 0.05
TIE_SCORE = 0.15
ALONG_MAX = 0.5
POUR_TAIL_MM = 1.5
POUR_TOL_PX = 4
THICK_R_PX = 3
THICK_SHARE = 0.6
EDGE_RUN_MM = 1.0
LINE_PX = 5
J_END_MM = 1.6
J_LAT_MM = 1.0
J_PITCH_MM = (9.4, 10.6)
J_LEN_MIN_MM = 2.5
J_MERGE_DEG = 5.0
J_MERGE_LAT_MM = 0.3
J_MERGE_GAP_MM = 3.0
OUTLINE_MM = 1.0
VETO_TOL_PX = 4.0
DANGLE_MM = 1.0
MANUAL_TOL_PX = 4.0
SUPERSEDE_PX = 3       # Task 12b: an automatic joint with this many px over a stitch (grown 1 px) is dropped
J_W_PX = 3

PARAMS = {"join_gap_max_mm": rj.GAP_MAX_MM, "join_angle_min_deg": rj.ANGLE_MIN_DEG, "join_silk_min": rj.SILK_MIN,
          "join_dw_max_mm": rj.DW_MAX_MM, "join_side_min_len_mm": rj.SIDE_MIN_LEN_MM,
          "join_paper_max_px": PAPER_MAX_PX, "join_paper_max_frac": PAPER_MAX_FRAC, "join_tie_score": TIE_SCORE, "join_along_max": ALONG_MAX,
          "join_pour_tail_mm": POUR_TAIL_MM, "join_pour_tol_px": POUR_TOL_PX, "join_thick_r_px": THICK_R_PX,
          "join_thick_share": THICK_SHARE, "join_edge_run_mm": EDGE_RUN_MM, "join_line_px": LINE_PX, "join_jumper_end_mm": J_END_MM, "join_jumper_lat_mm": J_LAT_MM, "join_jumper_pitch_mm": list(J_PITCH_MM),
          "join_jumper_len_min_mm": J_LEN_MIN_MM, "join_jumper_merge": [J_MERGE_DEG, J_MERGE_LAT_MM, J_MERGE_GAP_MM],
          "join_outline_mm": OUTLINE_MM, "join_veto_tol_px": VETO_TOL_PX, "join_supersede_px": SUPERSEDE_PX}

K = geom.MM_PX
_SRC = np.array([[0.0, 0.0], [1000.0, 0.0], [0.0, 1000.0], [1000.0, 1000.0]])


def scale_warp():
    """crop px -> mm = px * MM_PX (affine, exact both ways)."""
    return Warp(_SRC, _SRC * K, np.zeros(4), model="affine")


@contextlib.contextmanager
def _rc_scale():
    old = rv.K
    rv.K = K
    try:
        yield
    finally:
        rv.K = old


def vectorize(copper):
    """rc.vectorize of a crop mask, mm = crop px * MM_PX."""
    with _rc_scale():
        return rv.vectorize(copper, scale_warp())


def hole_mask(shape, origin, holes):
    m = np.zeros(shape, np.uint8)
    for x, y, r in holes:
        cv2.circle(m, (int(round(x - origin[0])), int(round(y - origin[1]))), max(1, int(round(r))), 1, -1)
    return m.astype(bool)


# ---- candidates --------------------------------------------------------------------------------------------------

def _side_candidates(copper, ends, drawing, rej):
    """rc.join's end - side rule (end_side_candidates), keeping the best candidate per (end, target component)."""
    free_at = {}
    for e in ends:
        free_at.setdefault(e.track, []).append(e.p)
    geoms, owners = [], []
    for i, t in enumerate(copper.tracks):
        if len(t.pts) < 2 or LineString(t.pts).length <= 0:
            continue
        geoms.append(LineString(t.pts).buffer(t.width / 2, 16))
        owners.append(("track", i))
    for i, z in enumerate(copper.zones):
        from shapely.geometry import Polygon
        geoms.append(Polygon(z.polygon, [list(h) for h in z.holes]))
        owners.append(("zone", i))
    if not geoms:
        return []
    tree = STRtree(geoms)
    best = {}
    for e in ends:
        if not np.any(e.t):
            continue
        if e.length < rj.SIDE_MIN_LEN_MM:
            rej["short_end_track"] += 1
            continue
        p = Point(e.p)
        ray = LineString([e.p, e.p + e.t * rj.GAP_MAX_MM])
        for k in tree.query(ray):
            kind, idx = owners[int(k)]
            obj = copper.tracks[idx] if kind == "track" else copper.zones[idx]
            if obj.component == e.comp:
                continue
            g = geoms[int(k)]
            s = rj._first_entry(ray, g)
            if s is None or s <= 0:
                continue
            hit = e.p + e.t * s
            foot = None
            if kind == "track":
                line = LineString(obj.pts)
                sf = line.project(Point(hit))
                foot = np.asarray(obj.pts[0] if sf <= rj.EPS else obj.pts[-1] if sf >= line.length - rj.EPS
                                  else line.interpolate(sf).coords[0], float)
                if any(math.hypot(*(foot - q)) <= obj.width / 2 + rj.EPS for q in free_at.get(idx, ())):
                    rej["at_free_end"] += 1
                    continue
            d_near = np.asarray(nearest_points(g, p)[0].coords[0]) - e.p
            dn = math.hypot(*d_near)
            ang = 180.0 - (rj._angle(e.t, d_near / dn) if dn > rj.EPS else 0.0)
            if ang < rj.ANGLE_MIN_DEG:
                rej["facing"] += 1
                continue
            silk, npx, third, fill = drawing.silk_frac(e.p, hit, e.w, {e.comp, obj.component})
            if third:
                rej["crosses"] += 1
                continue
            if silk < rj.SILK_MIN:
                rej["silk"] += 1
                continue
            chord = LineString([hit, hit + e.t * (e.w + 1.0)]).intersection(g).length
            inside = hit + e.t * min(e.w / 2, chord / 2)
            margin, across = rj._cross_section(g, inside, e.t, e.w)
            if margin < rj.EVIDENCE_FRAC * min(e.w, across):
                rej["no_copper_evidence"] += 1
                continue
            b = inside if kind == "zone" else foot
            c = {"a": e.id, "b": ("side", e.id, int(obj.component)), "target": kind, "target_index": idx,
                 "target_component": int(obj.component), "gap": s, "angle": ang, "lateral": 0.0, "silk": silk,
                 "fill": fill, "gap_px": npx, "third_px": third, "width": e.w, "b_pt": b,
                 "score": rj._score(silk, s, ang)}
            key = (e.id, int(obj.component))
            if key not in best or c["score"] > best[key]["score"]:
                best[key] = c
    return list(best.values())


def band_paper(a_px, b_px, w_px, lab, own, paper):
    """(paper px, non-own px) in the band of half-width max(w/2 - 1, 0.5) around a-b (crop px)."""
    a, b = np.asarray(a_px, float), np.asarray(b_px, float)
    d = b - a
    L = math.hypot(*d)
    if L < 1e-9:
        return 0, 0
    u = d / L
    n = np.array([-u[1], u[0]])
    hw = max(w_px / 2 - 1.0, 0.5)
    H, W = paper.shape
    x0, y0 = np.floor(np.minimum(a, b) - hw - 1).astype(int)
    x1, y1 = np.ceil(np.maximum(a, b) + hw + 1).astype(int)
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, W - 1), min(y1, H - 1)
    if x1 < x0 or y1 < y0:
        return 0, 0
    ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1]
    t = (xs - a[0]) * u[0] + (ys - a[1]) * u[1]
    s = (xs - a[0]) * n[0] + (ys - a[1]) * n[1]
    m = (t >= 0) & (t <= L) & (np.abs(s) <= hw)
    m &= ~np.isin(lab[y0:y1 + 1, x0:x1 + 1], list(own))
    return int((paper[y0:y1 + 1, x0:x1 + 1] & m).sum()), int(m.sum())


def flank_along(a_px, b_px, w_px, lab, own):
    """Share of the joint's gap stations (1 px along a-b whose centre is not own copper) that have own copper on BOTH
    flanks (w/2 + 1.5 and w/2 + 2.5 px off the axis): the joint then runs along a line between its two sides instead
    of crossing an ink body."""
    a, b = np.asarray(a_px, float), np.asarray(b_px, float)
    d = b - a
    L = math.hypot(*d)
    if L < 1:
        return 0.0
    u = d / L
    n = np.array([-u[1], u[0]])
    H, W = lab.shape
    own = np.array(sorted(own))

    def at(p):
        x = np.clip(np.round(p[:, 0]).astype(int), 0, W - 1)
        y = np.clip(np.round(p[:, 1]).astype(int), 0, H - 1)
        return np.isin(lab[y, x], own)
    t = np.arange(0.0, L + 1e-9, 1.0)
    c = a + t[:, None] * u
    gap = ~at(c)
    if not gap.any():
        return 0.0
    side = []
    for sgn in (1, -1):
        s = np.zeros(len(t), bool)
        for off in (w_px / 2 + 1.5, w_px / 2 + 2.5):
            s |= at(c + sgn * off * n)
        side.append(s)
    return float((side[0] & side[1] & gap).sum() / gap.sum())


def _resolve(cands, ends):
    """Ties -> (usable candidates, [tie records])."""
    per = {}
    for k, c in enumerate(cands):
        sides = [(c["a"], ends[c["b"]].comp if c["target"] == "end" else c["target_component"])]
        if c["target"] == "end":
            sides.append((c["b"], ends[c["a"]].comp))
        for end_id, comp in sides:
            d = per.setdefault(end_id, {})
            if comp not in d or c["score"] > cands[d[comp]]["score"]:
                d[comp] = k
    tie_ends, ties = set(), []
    for end_id, d in per.items():
        if len(d) < 2:
            continue
        ks = sorted(d.values(), key=lambda k: -cands[k]["score"])
        if cands[ks[0]]["score"] - cands[ks[1]]["score"] < TIE_SCORE:
            tie_ends.add(end_id)
            ties.append((end_id, [cands[k] for k in ks]))
    ok = [c for c in cands if c["a"] not in tie_ends and not (c["target"] == "end" and c["b"] in tie_ends)]
    return ok, ties


# ---- pieces --------------------------------------------------------------------------------------------------------

def thick_share(P, X, r_px=None):
    """Share of the contact pixels of copper X with piece P that lie within r + 1.5 px of X eroded by a disc of
    radius r: X is at least 2r + 1 px thick where it meets the line."""
    r = THICK_R_PX if r_px is None else r_px
    C = cv2.dilate(P.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & ~P & X
    if not C.any():
        return 0.0
    E = cv2.erode(X.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    if not E.any():
        return 0.0
    dE = ndi.distance_transform_edt(~E.astype(bool))
    return float((dE[C] <= r + 1.5).mean())


def edge_run(P, ink, XA, XB, paper, tol_px=None, tail_mm=None):
    """One-sided copper along the stroke beyond the piece: (rA, rB) = the farthest (px from P) tail pixel of the stroke
    (ink within tail_mm of P, beyond it) that has side A (B) within 1.5 px, paper within LINE_PX on its other side
    and no copper of the other side within LINE_PX; runs up to tol_px count as 0 (an edge meeting the line
    obliquely).  (0, 0): both sides end where the piece ends, the copper edges continue across the line (a line drawn
    over one copper area); a run of EDGE_RUN_MM: the line follows the edge of one side (a boundary)."""
    tol_px = POUR_TOL_PX if tol_px is None else tol_px
    tail_px = (POUR_TAIL_MM if tail_mm is None else tail_mm) / K
    dP = ndi.distance_transform_edt(~P)
    dA = ndi.distance_transform_edt(~XA)
    dB = ndi.distance_transform_edt(~XB)
    dpap = ndi.distance_transform_edt(~paper)
    tail = ink & ~P & (dP <= tail_px)
    out = []
    for d1, d2 in ((dA, dB), (dB, dA)):
        one = tail & (d1 <= 1.5) & (d2 > LINE_PX) & (dpap <= LINE_PX)
        run = float(dP[one].max()) if one.any() else 0.0
        out.append(round(run, 2) if run > tol_px else 0.0)
    return tuple(out)


# ---- jumpers -------------------------------------------------------------------------------------------------------

def merge_dashed(lines):
    """Chain collinear dashed lines (a dash lying on copper is copper in the mask, which splits a J line in two):
    directions within J_MERGE_DEG, sideways offset <= J_MERGE_LAT_MM, end gap <= J_MERGE_GAP_MM."""
    L = [{"a": np.asarray(x["a"], float), "b": np.asarray(x["b"], float), "dashes": int(x.get("dashes") or 0),
          "parts": 1} for x in lines]
    changed = True
    while changed:
        changed = False
        for i in range(len(L)):
            for j in range(i + 1, len(L)):
                p, q = L[i], L[j]
                up = (p["b"] - p["a"]) / max(np.hypot(*(p["b"] - p["a"])), 1e-9)
                uq = (q["b"] - q["a"]) / max(np.hypot(*(q["b"] - q["a"])), 1e-9)
                if abs(up @ uq) < math.cos(math.radians(J_MERGE_DEG)):
                    continue
                lat = max(abs((q[k] - p["a"]) @ np.array([-up[1], up[0]])) for k in ("a", "b"))
                if lat * K > J_MERGE_LAT_MM:
                    continue
                pts = np.array([p["a"], p["b"], q["a"], q["b"]])
                t = (pts - p["a"]) @ up
                gap = max(min(t[2:]) - max(t[:2]), min(t[:2]) - max(t[2:]))
                if gap * K > J_MERGE_GAP_MM:
                    continue
                L[i] = {"a": p["a"] + up * t.min(), "b": p["a"] + up * t.max(), "dashes": p["dashes"] + q["dashes"],
                        "parts": p["parts"] + q["parts"]}
                del L[j]
                changed = True
                break
            if changed:
                break
    return L


def classify_jumpers(lines, holes, copper=None, origin=(0, 0)):
    """lines: [{"a", "b", "dashes"}] scan px (sc.mask jumper_lines); holes [(x, y, r)] scan px; copper: crop mask at
    origin.  Collinear pieces are chained first (merge_dashed).  Each end: "hole" (a drill hole within J_END_MM
    beyond it, <= J_LAT_MM sideways), else "copper" (copper within 2 px of the end: a pad whose drill dot is not on the
    drawing), else "none".  Class "outline": an end within OUTLINE_MM of another dashed line crossing it at > 30 deg
    (a corner of a dashed box); "J": not an outline, >= J_LEN_MIN_MM, one end on a hole and the other on a hole or
    copper; else "other".  A J runs between its pad points (hole centre, or the line end on copper)."""
    lines = merge_dashed(lines)
    H = np.array([[h[0], h[1]] for h in holes], float).reshape(-1, 2)
    tree = cKDTree(H) if len(H) else None
    out = []
    for i, L in enumerate(lines):
        a, b = L["a"], L["b"]
        length = float(np.hypot(*(b - a)))
        u = (b - a) / max(length, 1e-9)
        ends = []
        for p, d in ((a, -u), (b, u)):
            best = None
            if tree is not None:
                for j in tree.query_ball_point(p, J_END_MM / K):
                    v = H[j] - p
                    if v @ d < -0.4 / K or abs(v[0] * d[1] - v[1] * d[0]) * K > J_LAT_MM:
                        continue
                    dist = float(np.hypot(*v))
                    if best is None or dist < best[1]:
                        best = (j, dist)
            if best:
                ends.append(("hole", H[best[0]], int(best[0]), round(best[1] * K, 3)))
                continue
            on_cu = False
            if copper is not None:
                x, y = int(round(p[0] - origin[0])), int(round(p[1] - origin[1]))
                win = copper[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3]
                on_cu = bool(win.any())
            ends.append(("copper", p, None, 0.0) if on_cu else ("none", p, None, None))
        corner = False
        for j, M in enumerate(lines):
            if j == i:
                continue
            um = (M["b"] - M["a"]) / max(np.hypot(*(M["b"] - M["a"])), 1e-9)
            if abs(u @ um) > math.cos(math.radians(30)):
                continue
            seg = LineString([M["a"], M["b"]])
            if any(seg.distance(Point(p)) * K <= OUTLINE_MM for p in (a, b)):
                corner = True
                break
        kinds = [e[0] for e in ends]
        rec = {"line_a": a.tolist(), "line_b": b.tolist(), "length_mm": round(length * K, 3), "dashes": L["dashes"],
               "parts": L["parts"], "ends": kinds, "a": ends[0][1].tolist(), "b": ends[1][1].tolist(),
               "holes": [e[2] for e in ends], "end_gap_mm": [e[3] for e in ends]}
        if corner:
            rec["class"] = "outline"
        elif length * K >= J_LEN_MIN_MM and "hole" in kinds and "none" not in kinds:
            rec["class"] = "J"
            rec["evidence"] = "hole+hole" if kinds == ["hole", "hole"] else "hole+copper"
        elif kinds == ["copper", "copper"] and J_PITCH_MM[0] <= length * K <= J_PITCH_MM[1]:
            rec["class"] = "J"
            rec["evidence"] = "copper+copper, 10 mm pitch"
        else:
            rec["class"] = "other"
        out.append(rec)
    return out


# ---- curation helpers ----------------------------------------------------------------------------------------------

def _in_box(origin, shape, xy):
    x, y = xy[0] - origin[0], xy[1] - origin[1]
    return 0 <= x < shape[1] and 0 <= y < shape[0]


def _stroke(shape, a, b, w_px):
    m = np.zeros(shape, np.uint8)
    cv2.line(m, (int(round(a[0] * 8)), int(round(a[1] * 8))), (int(round(b[0] * 8)), int(round(b[1] * 8))), 1,
             max(1, int(round(w_px))), lineType=cv2.LINE_8, shift=3)
    return m.astype(bool)


def _nearest_label(lab, xy, tol):
    x, y = int(round(xy[0])), int(round(xy[1]))
    r = int(math.ceil(tol))
    H, W = lab.shape
    y0, y1, x0, x1 = max(y - r, 0), min(y + r + 1, H), max(x - r, 0), min(x + r + 1, W)
    sub = lab[y0:y1, x0:x1]
    yy, xx = np.nonzero(sub)
    if not len(yy):
        return 0
    d = np.hypot(xx + x0 - xy[0], yy + y0 - xy[1])
    k = int(np.argmin(d))
    return int(sub[yy[k], xx[k]]) if d[k] <= tol else 0


def _rid(why, xy):
    return f"rv-{why}-{int(round(xy[0]))}-{int(round(xy[1]))}"


# ---- the region ----------------------------------------------------------------------------------------------------

def region_joins(gray, reg, holes=(), curation=None, splits=None, mask_result=None, extra_pads=()):
    """Joins of a region (module docstring).  gray: the whole scan (scan px); reg: sc.mask.region; holes [(x, y, r_px)]
    scan px; curation: dict (sc.mask keys + "joins", "no_joins", "pieces_ink"); mask_result: a precomputed
    sc.mask.region_mask of the same region and curation (else computed here).
    Returns {"frame": "scan_px", "origin", "box", "splits", "gray", "copper", "joined", "added", "joint", "accepted",
    "jlayer", "joins", "review", "pieces", "jumpers", "stats"}; arrays are the padded crop of the mask."""
    cur = curation or {}
    m = mask_result if mask_result is not None else sm.region_mask(gray, reg, splits=splits, curation=cur)
    origin = tuple(int(v) for v in m["origin"])
    ox, oy = origin
    cu0, ink, g = m["copper"], m["ink"], m["gray"]
    s2 = m["splits"][1]
    paper = g > s2
    shape = cu0.shape
    # ---- Task 12b: tracks continued through ink lines (sc.stitch), before rc.join (which then sees them joined)
    nj_px = [np.asarray(sp["at"], float) - origin for sp in cur.get("no_joins", []) if _in_box(origin, shape, sp["at"])]
    plab0, _ = ndi.label(m["rejected"], structure=np.ones((3, 3)))
    forbid = np.zeros(shape, bool)
    for sp in cur.get("pieces_ink", []):
        if not _in_box(origin, shape, sp["at"]):
            continue
        q = np.asarray(sp["at"], float) - origin
        x_, y_ = int(round(q[0])), int(round(q[1]))
        r_ = int(math.ceil(sm.ACCEPT_TOL_PX))
        win = plab0[max(y_ - r_, 0):y_ + r_ + 1, max(x_ - r_, 0):x_ + r_ + 1]
        for i_ in np.unique(win[win > 0]).tolist():
            forbid |= plab0 == i_
    stitch, stitch_recs, stitch_stats = stitch_mod.stitches(cu0, paper, nj_px, VETO_TOL_PX, forbid=forbid)
    nj_stitch = set(stitch_stats.get("veto_hits", []))
    cu = cu0          # rc.join, the pieces and the J lines see the mask copper as before Task 12b
    _, lab = cv2.connectedComponents(cu.astype(np.uint8), connectivity=8)
    holes_in = [(x, y, r) for x, y, r in holes if _in_box(origin, shape, (x, y))]
    hm = hole_mask(shape, origin, holes_in)
    # Task 12b round 1: wide copper and pours through a thin ink line (sc.stitch.wide_stitches)
    # extra_pads: pin points without a drill dot (the DIP grid completion of Task 3a) count as pads for the wide stitch
    hm_w = hm | hole_mask(shape, origin, [(x, y, 2.0) for x, y in extra_pads if _in_box(origin, shape, (x, y))])
    wide, wide_recs, wide_stats = stitch_mod.wide_stitches(cu0 | stitch, paper, forbid, nj_px, VETO_TOL_PX, holes=hm_w)
    stitch = stitch | wide
    stitch_stats.update(wide_stats)
    nj_stitch |= set(wide_stats.get("wide_veto_hits", []))
    stats = {}

    # ---- automatic joints
    copper_v = vectorize(cu)
    warp = scale_warp()
    drawing = rj._Drawing(Masks(cu, ink, hm, m.get("jumper", np.zeros(shape, bool))), warp)
    ends = rj.free_ends(copper_v)
    pad_n = sum(drawing.on_hole(e.p) for e in ends)
    ends = [e._replace(id=k) for k, e in enumerate(e for e in ends if not drawing.on_hole(e.p))]
    stats.update(free_ends=len(ends), pad_ends=int(pad_n), tracks=len(copper_v.tracks), zones=len(copper_v.zones))
    rs = {}
    ee = rj.end_end_candidates(ends, drawing, rs)
    from collections import Counter
    rej = Counter()
    es = _side_candidates(copper_v, ends, drawing, rej)
    rs["end_side_rejected"] = dict(rej)
    cands = []
    n_paper = n_along = 0
    for c in ee + es:
        a = ends[c["a"]].p / K
        b = (ends[c["b"]].p if c["target"] == "end" else np.asarray(c["b_pt"], float)) / K
        tc = ends[c["b"]].comp if c["target"] == "end" else c["target_component"]
        pp, nn = band_paper(a, b, c["width"] / K, lab, {ends[c["a"]].comp, tc}, paper)
        if pp > max(PAPER_MAX_PX, PAPER_MAX_FRAC * nn):
            n_paper += 1
            continue
        fa = flank_along(a, b, c["width"] / K, lab, {ends[c["a"]].comp, tc})
        if fa > ALONG_MAX:
            n_along += 1
            continue
        c = dict(c, a_px=a, b_px=b, paper_px=pp, band_px=nn, tcomp=int(tc), along=fa)
        if c["target"] != "end":
            c["b"] = ("side", c["a"], int(tc))
        cands.append(c)
    rs["paper"] = n_paper
    rs["along"] = n_along
    stats["rejected"] = rs
    stats["candidates"] = {"end": sum(c["target"] == "end" for c in cands),
                           "side": sum(c["target"] != "end" for c in cands)}
    usable, ties = _resolve(cands, ends)
    chosen = rj.match(usable)

    review = []
    for end_id, cs in ties:
        e = ends[end_id]
        at = (e.p / K + origin).tolist()
        review.append({"id": _rid("tie", at), "why": "tie", "at": at,
                       "candidates": [{"target": c["target"], "b": (np.asarray(c["b_px"]) + origin).tolist()
                                       if c["a"] == end_id else (np.asarray(c["a_px"]) + origin).tolist(),
                                       "score": round(c["score"], 4), "gap_mm": round(c["gap"], 3),
                                       "angle": round(c["angle"], 2)} for c in cs]})

    # vetoes
    vetoed = []
    k_in = -1
    for sp in cur.get("no_joins", []):
        if not _in_box(origin, shape, sp["at"]):
            continue
        k_in += 1
        q = np.asarray(sp["at"], float) - origin
        hit = [c for c in chosen if math.hypot(*((c["a_px"] + c["b_px"]) / 2 - q)) <= VETO_TOL_PX]
        if not hit and (k_in in nj_stitch or sp.get("kind") == "wide"):
            # a stitch veto (Task 12b); a "wide" veto may find nothing when the wide stitch is no longer proposed
            vetoed.append({"id": sp.get("id"), "stitch": True, "hit": k_in in nj_stitch})
            continue
        if len(hit) != 1:
            raise ValueError(f"no_joins {sp.get('id')!r}: {len(hit)} automatic joints within {VETO_TOL_PX} px of "
                             f"scan px {tuple(sp['at'])} (need exactly one)")
        chosen.remove(hit[0])
        vetoed.append({"id": sp.get("id"), "a": (hit[0]["a_px"] + origin).tolist(),
                       "b": (hit[0]["b_px"] + origin).tolist()})

    joins = []
    for c in chosen:
        joins.append({"kind": "auto", "target": c["target"], "a_px": c["a_px"], "b_px": c["b_px"],
                      "width_mm": round(float(c["width"]), 3), "gap_mm": round(float(c["gap"]), 3),
                      "angle": round(float(c["angle"]), 2), "silk": round(float(c["silk"]), 3),
                      "fill": round(float(c["fill"]), 3), "weak": bool(c["fill"] > rj.WEAK_FILL),
                      "score": round(float(c["score"]), 4), "paper_px": int(c["paper_px"]),
                      "components": [int(ends[c["a"]].comp), int(c["tcomp"])]})
    for sp in cur.get("joins", []):
        if not (_in_box(origin, shape, sp["a"]) and _in_box(origin, shape, sp["b"])):
            continue
        a, b = np.asarray(sp["a"], float) - origin, np.asarray(sp["b"], float) - origin
        la, lb = _nearest_label(lab, a, MANUAL_TOL_PX), _nearest_label(lab, b, MANUAL_TOL_PX)
        if not la or not lb:
            raise ValueError(f"joins {sp.get('id')!r}: an end has no copper within {MANUAL_TOL_PX} px")
        w = float(sp.get("w_px", 4))
        # Task C4-g2: optional "via" (scan px) -- a polyline join along an ink line (copper under an outline arc): only
        # the two ends need copper; one manual joint per segment, id "<id>#<k>" (without "via": one joint, as before)
        pts = [a] + [np.asarray(v, float) - origin for v in sp.get("via", [])] + [b]
        for k, (u, v) in enumerate(zip(pts[:-1], pts[1:])):
            pp, _ = band_paper(u, v, w, lab, {la, lb}, paper)
            joins.append({"kind": "manual", "id": sp.get("id") if len(pts) == 2 else f"{sp.get('id')}#{k}",
                          "target": "manual", "a_px": u, "b_px": v,
                          "width_mm": round(w * K, 3), "gap_mm": round(float(np.hypot(*(v - u))) * K, 3),
                          "paper_px": int(pp), "components": [la, lb], "why": sp.get("why"),
                          "resolves": sp.get("resolves")})

    # Task 12b: an automatic joint over a stitch explains the same ink crossing with weaker evidence (skeleton tips):
    # dropped ("superseded"), whether it repeats the stitch or ties other pieces (that is how a wrong joint across
    # a diode line tied two parallel tracks, cf-74)
    superseded = []
    if stitch.any():
        sdil = cv2.dilate(stitch.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        _, slab = cv2.connectedComponents((cu | stitch).astype(np.uint8), connectivity=8)
        keep_j = []
        for j in joins:
            if j["kind"] == "auto":
                st0 = _stroke(shape, j["a_px"], j["b_px"], j["width_mm"] / K) & ~paper
                ov = int((st0 & sdil).sum())
                if ov >= SUPERSEDE_PX:
                    la, lb = _nearest_label(slab, j["a_px"], 2.5), _nearest_label(slab, j["b_px"], 2.5)
                    superseded.append({"a": (j["a_px"] + origin).tolist(), "b": (j["b_px"] + origin).tolist(),
                                       "overlap_px": ov, "same": bool(la and la == lb)})
                    continue
            keep_j.append(j)
        joins = keep_j

    # draw the joints
    joint = np.zeros(shape, bool)
    for j in joins:
        st = _stroke(shape, j["a_px"], j["b_px"], j["width_mm"] / K)
        add = st & ~paper
        test = cu | joint | add
        _, tl = cv2.connectedComponents(test.astype(np.uint8), connectivity=8)
        la = _nearest_label(tl, j["a_px"], 2.5)
        lb = _nearest_label(tl, j["b_px"], 2.5)
        j["forced"] = not (la and la == lb)
        joint |= st if j["forced"] else add
        mid = (j["a_px"] + j["b_px"]) / 2 + origin
        j["id"] = j.get("id") or f"sj-{int(round(mid[0]))}-{int(round(mid[1]))}"
        j["a"] = (j.pop("a_px") + origin).tolist()
        j["b"] = (j.pop("b_px") + origin).tolist()
    joint &= ~cu

    # ---- Task 7 pieces that stayed ink
    rejected = m["rejected"] & ~joint & ~stitch
    plab, npc = ndi.label(m["rejected"], structure=np.ones((3, 3)))
    t7 = [p for p in m.get("pieces", []) if not p["restored"]]
    T7 = np.array([p["at"] for p in t7], float).reshape(-1, 2)
    t7tree = cKDTree(T7) if len(T7) else None
    area = np.bincount(lab.ravel())
    big = area >= sm.SPECK_PX
    big[0] = False
    keep_ink = [(np.asarray(sp["at"], float) - origin, sp) for sp in cur.get("pieces_ink", [])
                if _in_box(origin, shape, sp["at"])]
    used_keep = set()
    disputed = []
    accepted = np.zeros(shape, bool)
    pieces = []
    H, W = shape
    pad = int(math.ceil(POUR_TAIL_MM / K)) + POUR_TOL_PX + 4
    for i, sl in enumerate(ndi.find_objects(plab), 1):
        y0, x0 = max(sl[0].start - pad, 0), max(sl[1].start - pad, 0)
        y1, x1 = min(sl[0].stop + pad, H), min(sl[1].stop + pad, W)
        P = plab[y0:y1, x0:x1] == i
        ys, xs = np.nonzero(P)
        at = np.array([xs.mean() + x0, ys.mean() + y0])
        rule = ""
        if t7tree is not None:
            _, k = t7tree.query(at + origin)
            rule = t7[k]["rule"]
        L = lab[y0:y1, x0:x1]
        g3 = cv2.dilate(P.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & ~P
        sides = [s for s in np.unique(L[g3]).tolist() if s and big[s]]
        kk = int(np.argmin(np.hypot(xs + x0 - at[0], ys + y0 - at[1])))
        rec = {"rule": rule, "px": int(P.sum()), "at": (at + origin).tolist(),
               "on": [int(xs[kk] + x0 + ox), int(ys[kk] + y0 + oy)], "sides": len(sides)}
        if (joint[y0:y1, x0:x1] | stitch[y0:y1, x0:x1])[P].any():
            rec["decision"] = "joined"
        else:
            rec["decision"] = "ink"
            if len(sides) == 2:
                XA, XB = L == sides[0], L == sides[1]
                th = [thick_share(P, XA), thick_share(P, XB)]
                rec["thick"] = [round(v, 3) for v in th]
                if min(th) >= THICK_SHARE:
                    run = edge_run(P, ink[y0:y1, x0:x1], XA, XB, paper[y0:y1, x0:x1])
                    rec["edge_run_px"] = list(run)
                    rec["decision"] = "copper" if max(run) * K < EDGE_RUN_MM else "boundary"
                    if rec["decision"] == "boundary":
                        disputed.append((len(pieces), (y0, y1, x0, x1), i, sides))
            for k, (q, sp) in enumerate(keep_ink):
                if np.min(np.hypot(xs + x0 - q[0], ys + y0 - q[1])) <= sm.ACCEPT_TOL_PX:
                    rec["decision"] = "ink"
                    rec["manual"] = sp.get("id")
                    used_keep.add(k)
            if rec["decision"] == "copper":
                accepted[y0:y1, x0:x1] |= P
        pieces.append(rec)
    for k, (q, sp) in enumerate(keep_ink):
        if k not in used_keep:
            raise ValueError(f"pieces_ink {sp.get('id')!r}: no ink piece within {sm.ACCEPT_TOL_PX} px of "
                             f"scan px {tuple(sp['at'])}")
    # boundary-signature pieces: accepted unless they would join two copper groups that both hold drill holes
    # (judged against the copper with every other joint and accepted piece); those go to review, one item per pair
    # of groups
    _, blab = cv2.connectedComponents((cu | stitch | joint | accepted).astype(np.uint8), connectivity=8)
    padded = set()
    for x, y, rr in holes_in:
        g_ = _nearest_label(blab, (x - ox, y - oy), rr + 2.5)
        if g_:
            padded.add(g_)
    pairs = {}
    for k_, (y0, y1, x0, x1), i, sides in disputed:
        rec = pieces[k_]
        if rec.get("manual"):
            continue
        L = lab[y0:y1, x0:x1]
        B_ = blab[y0:y1, x0:x1]
        ga, gb = (int(np.bincount(B_[L == s_]).argmax()) for s_ in sides)
        if ga == gb or not (ga in padded and gb in padded):
            rec["decision"] = "copper"
            rec["boundary_irrelevant"] = True
            # Task 13a: why it is irrelevant -- "same" (both sides one group already: the piece changes no
            # connectivity) or "bare" (one side's group holds no drill hole: the piece gives it the other's copper)
            rec["irrelevant_why"] = "same" if ga == gb else "bare"
            accepted[y0:y1, x0:x1] |= plab[y0:y1, x0:x1] == i
        else:
            rec["decision"] = "ink"
            pairs.setdefault(tuple(sorted((ga, gb))), []).append(k_)
    for (ga, gb), ks in pairs.items():
        at = pieces[ks[0]]["at"]
        rid = _rid("boundary", at)
        for k_ in ks:
            pieces[k_]["review"] = rid
        review.append({"id": rid, "why": "boundary", "at": at, "pieces": [pieces[k_]["on"] for k_ in ks],
                       "edge_run_px": [pieces[k_]["edge_run_px"] for k_ in ks]})

    # ---- jumpers
    jl = classify_jumpers(m.get("jumper_lines", []), holes_in, cu, origin)
    jlayer = np.zeros(shape, bool)
    for L_ in jl:
        if L_["class"] == "J":
            jlayer |= _stroke(shape, np.asarray(L_["a"]) - origin, np.asarray(L_["b"]) - origin, J_W_PX)

    # ---- review closed by curation
    resolved = {e.get("resolves") for k in ("joins", "no_joins", "pieces_ink", "bridge_accept", "reviewed")
                for e in cur.get(k, []) if e.get("resolves")}
    for rv_ in review:
        rv_["resolved"] = rv_["id"] in resolved
    added = stitch | joint | accepted
    joined = cu0 | added
    # free ends (not on a drill hole) that no joint uses and that stop at ink: cut tracks left open (for 9a / 11)
    used = set()
    for c in chosen:
        used.add(c["a"])
        if c["target"] == "end":
            used.add(c["b"])
    dangling = []
    steps = np.arange(1.0, DANGLE_MM / K + 1e-9, 1.0)
    for e in ends:
        if e.id in used or not np.any(e.t):
            continue
        q = e.p / K + steps[:, None] * e.t[None, :]
        xi, yi = np.round(q[:, 0]).astype(int), np.round(q[:, 1]).astype(int)
        ok = (xi >= 0) & (yi >= 0) & (xi < shape[1]) & (yi < shape[0])
        xi, yi = xi[ok], yi[ok]
        out_cu = ~cu[yi, xi]
        if out_cu.sum() < 3:
            continue
        x, y = int(round(e.p[0] / K)), int(round(e.p[1] / K))
        if ink[yi, xi][out_cu].mean() >= 0.5:
            dangling.append({"at": [x + ox, y + oy], "w_mm": e.w, "track_mm": round(float(e.length), 3),
                             "tie": e.id in {t[0] for t in ties}})
    nb_before = int((area[1:] >= 1).sum())
    _, lab2 = cv2.connectedComponents(joined.astype(np.uint8), connectivity=8)
    stats.update({
        "auto": sum(j["kind"] == "auto" for j in joins), "manual": sum(j["kind"] == "manual" for j in joins),
        "vetoed": len(vetoed), "weak": sum(bool(j.get("weak")) for j in joins),
        "forced": sum(j["forced"] for j in joins),
        "by_target": {t: sum(j["target"] == t for j in joins) for t in ("end", "track", "zone", "manual")},
        "ties": len(ties), "review": len(review), "review_open": sum(not r["resolved"] for r in review),
        "pieces": len(pieces), "pieces_by_decision": {d: sum(p["decision"] == d for p in pieces)
                                                      for d in ("joined", "copper", "ink")},
        "pieces_by_rule": {r_: {d: sum(p["decision"] == d for p in pieces if p["rule"] == r_)
                                for d in ("joined", "copper", "ink")} for r_ in ("sideways", "pour", "many")},
        "joint_px": int(joint.sum()), "accepted_px": int(accepted.sum()),
        "components_before": nb_before, "components_after": int(lab2.max()),
        "jumpers": {c: sum(L_["class"] == c for L_ in jl) for c in ("J", "outline", "other")},
        "dangling_ends": len(dangling),
        "rejected_px_left": int((rejected & ~accepted).sum()),
        "stitch": dict(stitch_stats, px=int(stitch.sum()), superseded_joints=len(superseded),
                       superseded_other=sum(not x["same"] for x in superseded))})
    stitches = [dict(r_, a=(np.asarray(r_["a"]) + origin).tolist(), b=(np.asarray(r_["b"]) + origin).tolist(),
                     ca=None, cb=None) for r_ in stitch_recs]
    for r_ in stitches:
        r_.pop("ca")
        r_.pop("cb")
        mid = (np.asarray(r_["a"]) + r_["b"]) / 2
        r_["id"] = f"st-{int(round(mid[0]))}-{int(round(mid[1]))}"
    for r_ in wide_recs:
        r_["at"] = (np.asarray(r_["at"]) + origin).tolist()
        r_["id"] = f"sw-{int(round(r_['at'][0]))}-{int(round(r_['at'][1]))}"
    return {"frame": "scan_px", "origin": origin, "box": tuple(reg["box"]), "splits": tuple(m["splits"]),
            "gray": g, "copper": cu0, "joined": joined, "added": added, "joint": joint, "accepted": accepted,
            "stitch": stitch, "stitches": stitches, "wide_stitches": wide_recs, "superseded": superseded,
            "jlayer": jlayer, "joins": joins, "vetoed": vetoed, "review": review, "pieces": pieces, "jumpers": jl,
            "ends": [{"at": (e.p / K + origin).tolist(), "w_mm": e.w, "comp": int(e.comp)} for e in ends],
            "dangling": dangling,
            "stats": stats}


# ---- whole-region run: python -m sc.joins [--outline data/outline.json --holes work/holes.json --name synth] ------

COLORS = {"copper": (40, 140, 255), "joint": (0, 170, 0), "manual": (255, 0, 255), "accepted": (230, 200, 0),
          "ink_piece": (0, 0, 255), "jlayer": (255, 120, 0), "review": (0, 0, 255), "end": (160, 0, 160)}   # BGR


def load_holes(path, box=None):
    """[(x, y, r_px)] of the class-"hole" candidates of a Task 3a / C-0 holes.json (scan px), inside box if given."""
    import json
    import pathlib
    d = json.loads(pathlib.Path(path).read_text())
    if d.get("frame") != "scan_px":
        raise ValueError(f"{path}: frame {d.get('frame')!r}, need scan_px")
    out = [(float(c["x"]), float(c["y"]), float(c.get("r_px", 2.0))) for c in d["candidates"] if c["class"] == "hole"]
    if box is not None:
        x0, y0, x1, y1 = box
        out = [h for h in out if x0 <= h[0] < x1 and y0 <= h[1] < y1]
    return out


def overlay(r, box=None, scale=1, ends=False):
    """Picture: grey scan, copper (orange), automatic joints (green), manual (magenta), pour pieces accepted (cyan),
    pieces left as ink (red), J (blue), review points (red rings)."""
    ox, oy = r["origin"]
    sl = (slice(None), slice(None)) if box is None else (slice(box[1] - oy, box[3] - oy), slice(box[0] - ox, box[2] - ox))
    x0, y0 = (0, 0) if box is None else (box[0] - ox, box[1] - oy)
    v = cv2.cvtColor(r["gray"][sl], cv2.COLOR_GRAY2BGR).astype(float)

    def paint(m, col, a):
        v[m] = (1 - a) * v[m] + a * np.array(col, float)
    paint(r["copper"][sl], COLORS["copper"], 0.5)
    inkp = np.zeros(r["copper"].shape, bool)
    paint(r["accepted"][sl], COLORS["accepted"], 0.85)
    man = np.zeros(r["copper"].shape, bool)
    for j in r["joins"]:
        if j["kind"] == "manual":
            man |= _stroke(man.shape, np.asarray(j["a"]) - (ox, oy), np.asarray(j["b"]) - (ox, oy), j["width_mm"] / K)
    paint((r["joint"] & ~man)[sl], COLORS["joint"], 0.85)
    paint((man & r["joint"])[sl], COLORS["manual"], 0.85)
    paint(r["jlayer"][sl], COLORS["jlayer"], 0.6)
    if "rejected_left" in r:
        inkp = r["rejected_left"]
        paint(inkp[sl], COLORS["ink_piece"], 0.7)
    v = v.astype(np.uint8)
    if scale != 1:
        v = cv2.resize(v, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST if scale > 1 else cv2.INTER_AREA)
    for q in r["review"]:
        c = ((np.asarray(q["at"]) - (ox, oy) - (x0, y0)) * scale).round().astype(int)
        cv2.circle(v, tuple(int(t) for t in c), max(4, int(6 * scale)), (0, 0, 255) if not q["resolved"] else
                   (0, 150, 0), max(1, int(round(scale))))
    if ends:
        for e in r["ends"]:
            c = ((np.asarray(e["at"]) - (ox, oy) - (x0, y0)) * scale).round().astype(int)
            cv2.circle(v, tuple(int(t) for t in c), max(1, int(scale)), COLORS["end"], -1)
    return v


def crop_png(r, at, path, half=36, scale=6, gray_full=None):
    """Zoom of one place: left the scan alone (median-3 grey), right the overlay."""
    ox, oy = r["origin"]
    H, W = r["copper"].shape
    x, y = int(round(at[0])), int(round(at[1]))
    box = (max(x - half, ox), max(y - half, oy), min(x + half, ox + W), min(y + half, oy + H))
    a = cv2.cvtColor(r["gray"][box[1] - oy:box[3] - oy, box[0] - ox:box[2] - ox], cv2.COLOR_GRAY2BGR)
    a = cv2.resize(a, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    b = overlay(r, box, scale=scale, ends=True)
    c = ((np.asarray(at, float) - box[:2]) * scale).round().astype(int)
    cv2.circle(b, (int(c[0]), int(c[1])), 3 * scale, (255, 0, 255), 2)          # the place decided / to decide
    cv2.imwrite(str(path), np.hstack([a, np.full((a.shape[0], 6, 3), 255, np.uint8), b]))


def _joins_step(scan, reg, holes, curation, splits, extra_pads=()):
    gray = geom.load_scan(scan)
    m = sm.region_mask(gray, reg, splits=splits, curation=curation)
    r = region_joins(gray, reg, holes=holes, curation=curation, mask_result=m, extra_pads=extra_pads)
    r["rejected_left"] = m["rejected"] & ~r["joint"] & ~r["accepted"] & ~r["stitch"]
    return r


def run(outline, holes_path, name, curation_path, out_dir, cache_dir=None, log=print):
    import hashlib
    import json
    import pathlib
    import sys
    from . import pipeline, register
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    reg = sm.outline_region(outline, name=name)
    cur_p = pathlib.Path(curation_path)
    cur = json.loads(cur_p.read_text()) if cur_p.exists() else {}
    if cur and cur.get("frame") != "scan_px":
        raise ValueError(f"{cur_p}: frame must be scan_px")
    if cur.get("scan_sha256") not in (None, geom.SCAN_SHA256):
        raise ValueError(f"{cur_p}: scan_sha256 differs from sc.geom.SCAN_SHA256")
    holes = load_holes(holes_path, (reg["box"][0] - reg["pad"], reg["box"][1] - reg["pad"],
                                    reg["box"][2] + reg["pad"], reg["box"][3] + reg["pad"]))
    keys = ("bridge_accept", "bridge_reject", "cuts", "joins", "no_joins", "pieces_ink", "reviewed")
    cur_j = {k: cur.get(k, []) for k in keys}
    hd = json.loads(pathlib.Path(holes_path).read_text())
    extra = [(float(c["x"]), float(c["y"])) for c in hd.get("grid_candidates", [])]
    r = pipeline.step(f"joins-{name}", {"scan": geom.SCAN, "reg": reg, "holes": holes, "curation": cur_j,
                                        "splits": tuple(geom.MASK_SPLITS), "extra_pads": extra}, _joins_step,
                      cache_dir=cache_dir, log=log,
                      code_deps=(geom, sm, stitch_mod, sys.modules[__name__], rj, rv))
    warp = register.load_warp()
    mm = lambda p: [round(float(v), 4) for v in warp.apply(np.asarray(p, float))]   # noqa: E731
    sha = lambda p: hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()       # noqa: E731
    rel = lambda p: str(pathlib.Path(p).resolve().relative_to(geom.REPO))          # noqa: E731
    inputs = {"scan": {"path": rel(geom.SCAN), "sha256": geom.SCAN_SHA256},
              "outline": {"path": rel(outline), "sha256": sha(outline)},
              "holes": {"path": rel(holes_path), "sha256": sha(holes_path)},
              "curation": {"path": rel(cur_p), "sha256": sha(cur_p) if cur_p.exists() else None},
              "params": {"path": rel(pathlib.Path(__file__).parents[1] / "data" / "params.json"),
                         "sha256": sha(pathlib.Path(__file__).parents[1] / "data" / "params.json")},
              "joins_code_sha256": sha(__file__), "mask_code_sha256": sha(sm.__file__),
              "rc_join_sha256": sha(rj.__file__), "rc_vectorize_sha256": sha(rv.__file__)}
    for j in r["joins"]:
        j["mm_a"], j["mm_b"] = mm(j["a"]), mm(j["b"])
    for q in r["review"]:
        q["mm"] = mm(q["at"])
    for L_ in r["jumpers"]:
        L_["mm_a"], L_["mm_b"] = mm(L_["a"]), mm(L_["b"])
    doc = {"frame": "scan_px", "frame_mm": "roland_mm (mm_* fields, sc.register warp)", "region": name,
           "origin": list(r["origin"]), "box": list(r["box"]), "inputs": inputs, "params": PARAMS,
           "stats": r["stats"], "joins": r["joins"], "stitches": r["stitches"], "wide_stitches": r["wide_stitches"],
           "stitch_params": stitch_mod.PARAMS,
           "superseded": r["superseded"],
           "vetoed": r["vetoed"], "review": r["review"],
           "dangling_ends": r["dangling"],
           "jumpers": r["jumpers"],
           "pieces": [p for p in r["pieces"] if p["rule"] in ("pour", "many") or p["decision"] != "ink"],
           "layers": "joins.npz: joined = copper | added; added = stitch | joint | accepted; stitch = Task 12b tracks continued through ink lines (sc.stitch); joint = joint strokes (non-paper "
                     "pixels); accepted = pour pieces with continuing edges; jlayer = J jumpers (hole to hole, "
                     "F.Cu, not copper of the mask); rejected_left = Task 7 ink pieces left as ink"}
    (out / "joins.json").write_text(json.dumps(doc, indent=1))
    np.savez_compressed(out / "joins.npz", frame="scan_px", origin=np.array(r["origin"]), box=np.array(r["box"]),
                        scan_sha256=geom.SCAN_SHA256, joined=r["joined"], added=r["added"], joint=r["joint"],
                        accepted=r["accepted"], jlayer=r["jlayer"], rejected_left=r["rejected_left"],
                        stitch=r["stitch"])
    cv2.imwrite(str(out / "joins-overview.png"), overlay(r))
    for sub, items in (("joins-manual", [(j["id"], (np.asarray(j["a"]) + j["b"]) / 2) for j in r["joins"]
                                         if j["kind"] == "manual"]
                        + [(v["id"], (np.asarray(v["a"]) + v["b"]) / 2) for v in r["vetoed"] if "a" in v]
                        + [(p.get("manual"), p["at"]) for p in r["pieces"] if p.get("manual")]
                        + [(e["id"], e["at"]) for e in cur.get("bridge_accept", []) if e.get("resolves")
                           and _in_box(r["origin"], r["copper"].shape, e["at"])]),
                       ("joins-review", [(q["id"], q["at"]) for q in r["review"]])):
        d = out / sub
        d.mkdir(exist_ok=True)
        for f in d.glob("*.png"):
            f.unlink()
        for i, at in items:
            crop_png(r, at, d / f"{i}.png")
    return r, doc


def main(argv=None):
    import argparse
    import json
    import pathlib
    synth = pathlib.Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser(description="copper joins across ink of a board region of page 8")
    ap.add_argument("--outline", default=str(synth / "data" / "outline.json"))
    ap.add_argument("--holes", default=str(synth / "work" / "holes.json"))
    ap.add_argument("--name", default="synth")
    ap.add_argument("--curation", default=str(synth / "data" / "curation.json"))
    ap.add_argument("--out", default=str(synth / "work"))
    a = ap.parse_args(argv)
    r, doc = run(a.outline, a.holes, a.name, a.curation, a.out)
    print(json.dumps(doc["stats"]))


if __name__ == "__main__":
    main()
