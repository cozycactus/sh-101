"""Task 12: copper repairs by the schematic -- the copper is fitted to the netlist, never the other way round.

Every repair is a record in data/curation.json "repairs" (Roland mm, "frame": "roland_mm"), applied to the board copper of
any region (a pilot window or the whole board, Task 13a) before the nets are assigned:

    {"id": "r12-<window>-NN", "window": <name>, "kind": <kind>, "what": ..., "why": ..., "checked": ..., "frame_png": ...,
     <kind parameters>}

kinds
    cut         copper of `comps` (9a copper components; all comps when absent) inside the disc `at`, `r_mm` is removed:
                track elements are trimmed (arcs stay arcs), zones lose the disc.  With `elements` only those track
                elements are trimmed (zones untouched).  For two nets on one piece of copper (a short of the drawing,
                or a fit / zone that closed a paper gap) -- cut at the shortest place; pads are never cut.
    bridge      a straight track a -> b (`width_mm` from the width set, `comp` of the copper it continues) where the
                schematic needs a connection that Roland's copper does not show (a break under the ink, or Rev-A needs
                it); a and b are the nearest points of the two pieces, the track ends go `into_mm` (BRIDGE_INTO_MM)
                further into them.
    pad_fix     pad `pad` moved to `xy` (a 5b prediction that sits on foreign copper) or dropped (`drop`: true).
    narrow      track elements `elements` get the narrower width `width_mm` (axis unchanged: no copper moved, the edges
                come in by (w_old - w_new) / 2).
    drop        track elements / zones `elements` left out (a fit artefact over paper, the copper of the scan stays as
                its fillet / pour).
                (Task 12b) A `cut` none of whose `elements` meets its disc any more (9c renumbers the elements on
                every rebuild) cuts the track elements of the one chain whose axis passes nearest
                its centre and that meet its disc instead (row "elements_resolved"); zones stay untouched as before.
    shift       track elements `elements` translated by `offset_mm` (|offset| <= MAX_SHIFT_MM, user rule R14); the
                neighbours' shared ends follow, so the chain stays connected.

Rule R14 (user): a repair that moves Roland's copper by more than MAX_SHIFT_MM or takes the place of a part is not made
here -- it is reported as a question (`check_limits`).  Rule R23 (user, 15 Nov 2026) is stricter: Roland's copper is not
moved at all -- only `bridge` (new copper where the scan breaks under the ink or Rev-A needs a connection) and `cut` (a
short cut at its shortest place) are made without a question (`R23_KINDS`); `narrow`, `shift`, `drop` and a moved
`pad_fix` wait for the user's answer.

Geometry: an element is {"id", "type": "seg"|"arc", "start", "mid", "end", "width_mm", "comp", ...} in Roland mm.
split_piece cuts it by any keep(point) predicate (bisection on the parameter, arcs stay arcs on the same circle).
"""
import math

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box as shp_box
from shapely.ops import unary_union

MAX_SHIFT_MM = 2.0
R23_KINDS = ("cut", "bridge")            # made without a question under R23
WIDTH_SET = (0.4, 0.5, 0.6, 0.8, 1.0, 1.27, 1.5, 2.0)
# Task 13b-3e (user 24.11, class "thin track"): bridges only; mirrored in tools/make_orig_sch.CLASS_WIDTHS and the orig .kicad_dru / .kicad_pro
BRIDGE_CLASS_WIDTHS = (0.25, 0.3)
KINDS = ("cut", "bridge", "pad_fix", "narrow", "drop", "shift")
MIN_PIECE_MM = 0.02
BRIDGE_INTO_MM = 0.15    # a bridge end reaches this far into the copper it joins (KiCad sees the end inside)


# ---------------------------------------------------------------- piece geometry
def _circle(e):
    (ax, ay), (bx, by), (cx, cy) = e["start"], e["mid"], e["end"]
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    ux = ((ax ** 2 + ay ** 2) * (by - cy) + (bx ** 2 + by ** 2) * (cy - ay) + (cx ** 2 + cy ** 2) * (ay - by)) / d
    uy = ((ax ** 2 + ay ** 2) * (cx - bx) + (bx ** 2 + by ** 2) * (ax - cx) + (cx ** 2 + cy ** 2) * (bx - ax)) / d
    return np.array([ux, uy])


def param(e):
    """t in [0, 1] -> point on the element (exact circle for arcs)."""
    a, b = np.asarray(e["start"], float), np.asarray(e["end"], float)
    c = _circle(e) if e["type"] == "arc" else None
    if c is None:
        return lambda t: a + (b - a) * t, None
    m = np.asarray(e["mid"], float)
    r = float(np.hypot(*(a - c)))
    t0, tm, t1 = (math.atan2(q[1] - c[1], q[0] - c[0]) for q in (a, m, b))
    s1, sm = (t1 - t0) % (2 * math.pi), (tm - t0) % (2 * math.pi)
    sweep = s1 if sm <= s1 else s1 - 2 * math.pi

    def f(t):
        ang = t0 + sweep * t
        return c + r * np.array([math.cos(ang), math.sin(ang)])
    return f, (c, r, sweep)


def length(e):
    f, arc = param(e)
    if arc is None:
        return float(np.hypot(*(np.asarray(e["end"], float) - e["start"])))
    return abs(arc[2]) * arc[1]


def sub_piece(e, ta, tb, suffix):
    """The part t in [ta, tb] of element e as a new element (id e.id + suffix); arcs stay arcs."""
    f, arc = param(e)
    s, en = f(ta), f(tb)
    out = dict(e, id=f"{e['id']}{suffix}", start=[float(v) for v in s], end=[float(v) for v in en])
    out["mid"] = [float(v) for v in (f((ta + tb) / 2) if arc is not None else (s + en) / 2)]
    if arc is not None and abs(arc[2] * (tb - ta)) * arc[1] < 1e-3:       # a tiny arc -> a segment
        out["type"] = "seg"
    out["parent"] = e.get("parent", e["id"])
    return out


def split_piece(e, keep, n=None, iters=40):
    """Cut element e by keep(point) -> [(sub_element, start_cut, end_cut)] of the kept runs (start_cut / end_cut: the
    end is a cut, not an original end).  Crossings found on n samples, refined by bisection."""
    L = length(e)
    n = n or max(16, int(math.ceil(L / 0.05)))
    f, _ = param(e)
    ts = np.linspace(0, 1, n + 1)
    ks = [bool(keep(f(t))) for t in ts]
    if all(ks):
        return [(e, False, False)]
    if not any(ks):
        return []

    def cross(lo, hi, k_lo):
        for _ in range(iters):
            mid = (lo + hi) / 2
            if bool(keep(f(mid))) == k_lo:
                lo = mid
            else:
                hi = mid
        return lo if k_lo else hi
    runs, i = [], 0
    while i <= n:
        if not ks[i]:
            i += 1
            continue
        j = i
        while j + 1 <= n and ks[j + 1]:
            j += 1
        ta = 0.0 if i == 0 else cross(ts[i - 1], ts[i], False)
        tb = 1.0 if j == n else cross(ts[j], ts[j + 1], True)
        runs.append((ta, tb, i != 0, j != n))
        i = j + 1
    out = []
    for k, (ta, tb, cs, ce) in enumerate(runs):
        if (tb - ta) * L < MIN_PIECE_MM:
            continue
        sub = e if (ta == 0.0 and tb == 1.0) else sub_piece(e, ta, tb, f"~{k}")
        out.append((sub, cs, ce))
    return out


def element_poly(e, step=0.1):
    f, arc = param(e)
    n = 1 if arc is None else max(2, int(math.ceil(length(e) / step)))
    pts = np.array([f(t) for t in np.linspace(0, 1, n + 1)])
    g = LineString(pts) if np.ptp(pts, axis=0).any() else Point(pts[0])
    return g.buffer(float(e["width_mm"]) / 2, quad_segs=8)


def zone_poly(z):
    p = Polygon(z["outline"], [h for h in z.get("holes", []) if len(h) >= 3])
    return p if p.is_valid else p.buffer(0)


def poly_rings(g, min_area=1e-3):
    """shapely (Multi)Polygon -> [{"outline", "holes"}] (mm lists)."""
    out = []
    for p in getattr(g, "geoms", [g]):
        if p.is_empty or p.geom_type != "Polygon" or p.area < min_area:
            continue
        out.append({"outline": [list(map(float, q)) for q in list(p.exterior.coords)[:-1]],
                    "holes": [[list(map(float, q)) for q in list(h.coords)[:-1]] for h in p.interiors]})
    return out


def rect_keep(rect, margin):
    x0, y0, x1, y1 = rect
    return lambda p: x0 + margin <= p[0] <= x1 - margin and y0 + margin <= p[1] <= y1 - margin


# ---------------------------------------------------------------- repairs
def _sel(comps):
    s = set(comps or [])
    return (lambda c: True) if not s else (lambda c: c in s)


def apply(items, repairs, log=None):
    """Apply repair records to board copper items {"elements", "tapers", "zones", "pads"} (lists of dicts, Roland mm).
    Returns (new items, rows) -- one row per repair: what changed, the largest copper move (mm), R14 check."""
    el = [dict(e) for e in items["elements"]]
    tp = [dict(z) for z in items.get("tapers", [])]
    zs = [dict(z) for z in items.get("zones", [])]
    pads = [dict(p) for p in items.get("pads", [])]
    rows = []
    for r in repairs:
        k = r["kind"]
        if k not in KINDS:
            raise ValueError(f"repair {r.get('id')}: kind {k!r}")
        row = {"id": r["id"], "kind": k, "changed": 0, "move_mm": 0.0}
        if k == "cut":
            c, rad = np.asarray(r["at"], float), float(r["r_mm"])
            disc = Point(*c).buffer(rad, quad_segs=32)
            ok = _sel(r.get("comps"))
            only = set(r.get("elements") or [])            # optional: only these track elements (and no zones)
            if only and not any((e["id"] in only or e.get("parent") in only)
                                and element_poly(e).intersects(disc.buffer(e["width_mm"] / 2)) for e in el):
                # Task 12b: element ids are renumbered by every 9c rebuild; the record keeps its place -- the track
                # elements meeting the disc stand in for the named ones
                near = [e for e in el if ok(e.get("comp"))
                        and element_poly(e).intersects(disc.buffer(e["width_mm"] / 2))]
                if near:                                   # the one chain whose axis passes nearest the point
                    best = min(near, key=lambda e: element_poly(dict(e, width_mm=0.001)).distance(Point(*c)))
                    chain = best.get("chain") or best["id"].split(".")[0]
                    near = [e for e in near if (e.get("chain") or e["id"].split(".")[0]) == chain]
                only = {e["id"] for e in near}
                row["elements_resolved"] = sorted(only)
            for p in pads:
                if ok(p.get("comp")) and Point(*p["xy"]).distance(Point(*c)) < rad + p["d"] / 2 and not r.get(
                        "pads_ok"):
                    raise ValueError(f"repair {r['id']}: cut disc meets pad {p['id']}")
            new = []
            for e in el:
                if not ok(e.get("comp")) or (only and e["id"] not in only and e.get("parent") not in only) or \
                        not element_poly(e).intersects(disc.buffer(e["width_mm"] / 2)):
                    new.append(e)
                    continue
                w2 = e["width_mm"] / 2
                parts = split_piece(e, lambda q: math.hypot(q[0] - c[0], q[1] - c[1]) > rad + w2)
                new += [s for s, _, _ in parts]
                row["changed"] += 1
            el = new
            for lst in (() if only else (zs, tp)):
                out = []
                for z in lst:
                    if not ok(z.get("comp")) or not zone_poly(z).intersects(disc):
                        out.append(z)
                        continue
                    rest = poly_rings(zone_poly(z).difference(disc))
                    row["changed"] += 1
                    for i, q in enumerate(rest):
                        out.append(dict(z, id=z["id"] if len(rest) == 1 else f"{z['id']}~{i}", **q))
                lst[:] = out
        elif k == "bridge":
            a, b = np.asarray(r["a"], float), np.asarray(r["b"], float)
            u = b - a
            if np.hypot(*u) > 1e-9:                        # the ends go BRIDGE_INTO_MM into the copper they join
                u = u / np.hypot(*u)
                ov = float(r.get("into_mm", BRIDGE_INTO_MM))
                a, b = a - u * ov, b + u * ov
            if r["width_mm"] not in WIDTH_SET + BRIDGE_CLASS_WIDTHS:
                raise ValueError(f"repair {r['id']}: width {r['width_mm']} not in the set")
            el.append({"id": f"r.{r['id']}", "type": "seg", "start": a.tolist(), "end": b.tolist(),
                       "mid": ((a + b) / 2).tolist(), "width_mm": float(r["width_mm"]), "comp": r.get("comp"),
                       "chain": None, "repair": r["id"], "frame": "roland_mm"})
            row["changed"] = 1
            row["added_mm"] = round(float(np.hypot(*(b - a))), 3)
        elif k == "pad_fix":
            hit = [p for p in pads if p["id"] == r["pad"]]
            if not hit:
                raise ValueError(f"repair {r['id']}: no pad {r['pad']}")
            if r.get("drop"):
                pads = [p for p in pads if p["id"] != r["pad"]]
            else:
                p = hit[0]
                row["move_mm"] = round(float(np.hypot(*(np.asarray(r["xy"], float) - p["xy"]))), 3)
                p["xy"] = [float(v) for v in r["xy"]]
                if "d" in r:
                    p["d"] = float(r["d"])
            row["changed"] = 1
        elif k == "narrow":
            if r["width_mm"] not in WIDTH_SET:
                raise ValueError(f"repair {r['id']}: width {r['width_mm']} not in the set")
            ids = set(r["elements"])
            for e in el:
                if e["id"] in ids or e.get("parent") in ids:
                    row["move_mm"] = max(row["move_mm"], round((e["width_mm"] - r["width_mm"]) / 2, 3))
                    e["width_mm"] = float(r["width_mm"])
                    row["changed"] += 1
        elif k == "drop":
            ids = set(r["elements"])
            n0 = len(el) + len(zs) + len(tp)
            el = [e for e in el if e["id"] not in ids and e.get("parent") not in ids]
            zs = [z for z in zs if z["id"] not in ids]
            tp = [z for z in tp if z["id"] not in ids]
            row["changed"] = n0 - len(el) - len(zs) - len(tp)
        elif k == "shift":
            off = np.asarray(r["offset_mm"], float)
            ids = set(r["elements"])
            moved = {}
            for e in el:
                if e["id"] in ids or e.get("parent") in ids:
                    for key in ("start", "mid", "end"):
                        old = tuple(np.round(e[key], 9))
                        e[key] = (np.asarray(e[key], float) + off).tolist()
                        moved[old] = e[key]
                    row["changed"] += 1
            for e in el:                                   # neighbours' shared ends follow
                if e["id"] in ids or e.get("parent") in ids:
                    continue
                for key in ("start", "end"):
                    q = tuple(np.round(e[key], 9))
                    if q in moved:
                        e[key] = list(moved[q])
                        e["mid"] = ((np.asarray(e["start"]) + e["end"]) / 2).tolist() if e["type"] == "seg" else e["mid"]
            row["move_mm"] = round(float(np.hypot(*off)), 3)
        row["r14_ok"] = row["move_mm"] <= MAX_SHIFT_MM
        rows.append(row)
        log and log(f"repair {r['id']} {k}: {row}")
    rest = {k: v for k, v in items.items() if k not in ("elements", "tapers", "zones", "pads")}   # jumpers, ...
    return {**rest, "elements": el, "tapers": tp, "zones": zs, "pads": pads}, rows


def check_limits(repair, part_boxes=()):
    """R14: (ok, why).  A repair moving copper by more than MAX_SHIFT_MM, or a bridge / shift that crosses the body of
    a part (part_boxes: [(ref, shapely polygon)]), is a question for the user, not a repair."""
    k = repair["kind"]
    if k not in R23_KINDS and not repair.get("user_ok"):
        return False, f"R23: {k} moves or redraws Roland copper -- a question for the user"
    if k == "shift" and float(np.hypot(*repair["offset_mm"])) > MAX_SHIFT_MM:
        return False, f"shift {float(np.hypot(*repair['offset_mm'])):.2f} mm > {MAX_SHIFT_MM} mm"
    if k == "pad_fix" and not repair.get("drop") and "from" in repair:
        d = float(np.hypot(*(np.asarray(repair["xy"], float) - repair["from"])))
        if d > MAX_SHIFT_MM:
            return False, f"pad moved {d:.2f} mm > {MAX_SHIFT_MM} mm"
    if k == "bridge":
        ln = LineString([repair["a"], repair["b"]])
        for ref, poly in part_boxes:
            if ln.crosses(poly) and ref not in repair.get("parts_ok", []):
                return False, f"bridge crosses the body of {ref}"
    return True, ""


def for_window(curation, name=None):
    """Repair records of a window (all when name is None), in file order."""
    rs = list((curation or {}).get("repairs", []))
    return rs if name is None else [r for r in rs if r.get("window") in (name, "*")]


def disc_union(points, r):
    return unary_union([Point(*p).buffer(r) for p in points])


def rect_poly(rect):
    return shp_box(*rect)
