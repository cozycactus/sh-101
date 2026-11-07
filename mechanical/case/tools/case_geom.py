"""Geometry generator and checks for the sloped plywood 4U case (Task 2).

Coordinates
  s : along the panel plane from the lower front edge of the 1U row (s=0), up the slope.
  d : perpendicular to the panel, positive BEHIND it into the box; d=0 is the panel
      underside (= bar top face); the panel face is at d = -panel_t.
  Cheek plane (mm): x = s*cos(t) + d*sin(t), y = y0 + s*sin(t) - d*cos(t);
  x=0 at (s=0,d=0); y=0 is the underside of floor and cheeks, floor top at y=ply_t.
Sources: docs/superpowers/specs/2026-11-07-case-plywood-4u-design.md (Amendments 1-2),
plan Global Constraints, .superpowers/sdd/.../task-2-context.md. No Tiptop rails, no
rail_axis_offset: all three rails are aluminium bars.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

import shapely.geometry as sg

PANEL_JSON = Path(__file__).resolve().parents[3] / "panels" / "sh101-panel-3u" / "panel.json"
PARTS_JSON = Path(__file__).resolve().parents[1] / "parts.json"
OUT_JSON = Path(__file__).resolve().parents[1] / "out" / "geometry.json"


class CaseError(Exception):
    """Impossible case geometry."""


def panel_cols() -> list:
    """Unique x of the panel rail holes, sorted (read-only from panel.json)."""
    rh = json.loads(PANEL_JSON.read_text())["rail_holes"]
    return sorted({round(h["x"], 3) for h in rh})


def _load_jack() -> dict:
    return json.loads(PARTS_JSON.read_text())["dc_jack"]


@dataclass
class Params:
    tilt_deg: float = 20.0
    ply_t: float = 12.0              # nominal; measure on the sheet
    depth_3u: float = 41.3
    depth_1u: float = 35.0           # assumption until the 1U panel spec
    rail_depth: float = 10.0
    clearance: float = 5.0
    panel_t: float = 1.6
    inner_w: float = 528.72
    power_zone: tuple = (120.0, 80.0, 35.0)   # width, depth (along x), height
    cable_pass: float = 15.0
    max_back_extra: float = 60.0     # assumption: max extra case depth the zone may cost
    # bars (Amendment 2)
    bar_t: float = 8.0
    bar_len: float = 528.3
    bar_w_outer: float = 12.0
    bar_w_mid: float = 20.0
    m4_depth: float = 4.0
    m4_edge_min: float = 5.0
    m3_axes: tuple = ((5.4,), (39.05, 49.875), (172.375,))
    # rows (s from the lower edge of the 1U row)
    row_1u: float = 44.45
    row_3u: float = 133.35
    panel_1u: tuple = (2.4, 42.05)
    panel_3u: tuple = (46.875, 175.375)
    # holes
    m4_hole_d: float = 4.5
    screw_hole_d: float = 4.0
    screw_csk_d: float = 8.0
    screw_edge: float = 12.0
    screw_pitch_max: float = 120.0
    standoff_d: float = 2.5          # M3 pilot in wood, assumption
    # DC jack (parts.json dc_jack)
    jack: dict = field(default_factory=_load_jack)
    jack_clear: float = 0.3
    jack_remaining: float = 3.0      # wall left after the counterbore
    jack_cb_d: float = 22.0          # ASSUMPTION: nut AF not stated in datasheet
    jack_corner_min: float = 15.0


@dataclass
class Case:
    params: Params
    inner_w: float
    outer_w: float
    y0: float
    floor_top: float
    plank_inner: float
    back_inner: float
    front_h: float
    back_h: float
    depth: float
    cheek: list
    top_edge: tuple
    cheek_holes: list
    parts: list
    bars: list
    power_zone: dict
    dc_jack: dict
    env: dict
    env_d: dict


def _xy(s, d, y0, th):
    return (s * math.cos(th) + d * math.sin(th), y0 + s * math.sin(th) - d * math.cos(th))


def _env(p, y0, th):
    d1u = p.depth_1u + p.panel_t
    d3u = p.depth_3u + p.panel_t
    rect = lambda s0, s1, dd: [_xy(s0, 0, y0, th), _xy(s1, 0, y0, th),
                               _xy(s1, dd, y0, th), _xy(s0, dd, y0, th)]
    return ({"1U": rect(*p.panel_1u, d1u), "3U": rect(*p.panel_3u, d3u)},
            {"1U": d1u, "3U": d3u})


def _bars(p, th):
    top = p.row_1u + p.row_3u                 # 177.8
    mid_c = p.row_1u
    spec = [("1U-bottom", 0.0, p.bar_w_outer, p.m3_axes[0]),
            ("mid", mid_c - p.bar_w_mid / 2, mid_c + p.bar_w_mid / 2, p.m3_axes[1]),
            ("3U-top", top - p.bar_w_outer, top, p.m3_axes[2])]
    cols = panel_cols()
    m3_cols = [round(x - cols[0] + 7.62, 3) for x in cols]
    bars = []
    for name, s0, s1, axes in spec:
        bars.append({"name": name, "s0": s0, "s1": s1, "d0": 0.0, "d1": p.bar_t,
                     "len": p.bar_len, "m3_axes": list(axes), "m4_s": (s0 + s1) / 2,
                     "m4_d": p.m4_depth, "m3_cols_x": list(m3_cols)})
        if m3_cols[-1] >= p.bar_len - 2.5:
            raise CaseError("bar M3 column too close to the bar end")
    bounds = [(0.0, p.row_1u), (0.0, top), (p.row_1u, top)]
    for b, (lo, hi) in zip(bars, bounds):
        if b["s0"] < lo - 1e-9 or b["s1"] > hi + 1e-9:
            raise CaseError(f"bar {b['name']} s {b['s0']:.2f}..{b['s1']:.2f} leaves its row {lo}..{hi}")
        if p.bar_t > p.rail_depth:
            raise CaseError(f"bar {b['name']} thicker than rail_depth")
        for a in b["m3_axes"]:
            if not (b["s0"] < a < b["s1"]):
                raise CaseError(f"bar {b['name']} does not cover its M3 axis s={a}")
    for a, b in zip(bars, bars[1:]):
        if a["s1"] > b["s0"] + 1e-9:
            raise CaseError(f"bar {a['name']} intersects bar {b['name']}")
    return bars


def _gap_dist(box, polys, y0, p):
    return min(box.distance(sg.Polygon(q)) for q in polys)


def _line_y(x, y0, th, panel_t):
    xf, yf = -panel_t * math.sin(th), y0 + panel_t * math.cos(th)
    return yf + (x - xf) * math.tan(th)


def build(p: Params) -> Case:
    th = math.radians(p.tilt_deg)
    t = p.ply_t
    floor_top = t
    bars = _bars(p, th)

    # height rule: smallest y0 putting every envelope `clearance` above the floor top
    env0, env_d = _env(p, 0.0, th)
    y0 = floor_top + p.clearance - min(y for q in env0.values() for _, y in q)
    env, _ = _env(p, y0, th)

    # horizontal extents
    plank_inner = min(0.0, min(x for x, _ in env["1U"]) - p.clearance)
    x_front = plank_inner - t
    back_inner = max(x for q in env.values() for x, _ in q) + p.clearance

    # power zone, flush against the back wall; the wall moves back if the pass needs it
    zw, zd, zh = p.power_zone
    base_back = back_inner
    while True:
        box = sg.box(back_inner - zd, floor_top, back_inner, floor_top + zh)
        ok = all(box.distance(sg.Polygon(q)) >= p.cable_pass - 1e-9 for q in env.values())
        if ok:
            break
        back_inner += 0.1
        if back_inner - base_back > p.max_back_extra:
            raise CaseError(f"power zone {zw:g}x{zd:g}x{zh:g} does not fit: back wall would "
                            f"move more than {p.max_back_extra:g} mm back (pass {p.cable_pass:g} mm)")
    back_inner = round(back_inner, 3)
    x_back = back_inner + t

    # cheek contour
    xf_line = -p.panel_t * math.sin(th)
    s_top = p.row_1u + p.row_3u
    xs_top = s_top * math.cos(th) - p.panel_t * math.sin(th)
    y_top_back = _line_y(xs_top, y0, th, p.panel_t)
    y_front = _line_y(x_front, y0, th, p.panel_t)
    cheek = [(x_front, 0.0), (x_back, 0.0), (x_back, y_top_back), (xs_top, y_top_back),
             (x_front, y_front)]
    top_edge = ((x_front, y_front), (xs_top, y_top_back))
    floor_len = x_back - x_front

    # cheek holes
    holes = []
    for b in bars:
        x, y = _xy(b["m4_s"], b["m4_d"], y0, th)
        b["m4_cheek"] = (x, y)
        holes.append((x, y, p.m4_hole_d, "rail_m4"))
        b["m3_cheek"] = [_xy(a, 0.0, y0, th) for a in b["m3_axes"]]
    poly = sg.Polygon(cheek)
    for b in bars:
        dist = poly.exterior.distance(sg.Point(b["m4_cheek"]))
        if dist < p.m4_edge_min - 1e-9:
            raise CaseError(f"M4 hole of bar {b['name']} is {dist:.2f} mm from the cheek edge "
                            f"(min {p.m4_edge_min:g})")

    def spread(lo, hi):
        n = max(1, math.ceil((hi - lo) / p.screw_pitch_max))
        return [lo + (hi - lo) * i / n for i in range(n + 1)]

    e = p.screw_edge
    sc = lambda x, y: holes.append((x, y, p.screw_hole_d, "screw"))
    for x in spread(x_front + e, x_back - e):                    # floor edge
        sc(x, t / 2)
    for y in spread(floor_top + e, y_top_back - e):              # back wall edge
        sc(x_back - t / 2, y)
    ytop_plank = _line_y(x_front + t / 2, y0, th, p.panel_t)
    for y in spread(floor_top + e, ytop_plank - e):              # front plank edge
        sc(x_front + t / 2, y)

    # power zone (floor part coordinates: u from the front edge, v across the width)
    zx1 = back_inner
    zx0 = zx1 - zd
    u0 = zx0 - x_front
    v0 = (p.inner_w - zw) / 2
    ins = 6.0
    zhs = [(u0 + ins, v0 + ins), (u0 + zd - ins, v0 + ins),
           (u0 + ins, v0 + zw - ins), (u0 + zd - ins, v0 + zw - ins)]
    power_zone = {"w": zw, "depth": zd, "h": zh, "x0": zx0, "x1": zx1, "u0": u0, "v0": v0,
                  "holes": [(u, v, p.standoff_d) for u, v in zhs],
                  "note": "centred across the width; against the back wall"}

    # DC jack in the back wall
    back_h = y_top_back - floor_top
    jy = ((floor_top + zh) + y_top_back) / 2 - floor_top
    jx = p.inner_w / 2
    cb_depth = t - p.jack_remaining
    mx = p.jack["max_panel_t"]
    if not (2.0 - 1e-9 <= p.jack_remaining <= mx + 1e-9):
        raise CaseError(f"jack counterbore leaves {p.jack_remaining:g} mm wall; need 2.0..{mx:g}")
    hole_d = p.jack["hole_d"] + p.jack_clear
    dc_jack = {"x": jx, "y": jy, "hole_d": hole_d, "cb_d": p.jack_cb_d, "cb_depth": cb_depth,
               "remaining": t - cb_depth, "max_panel_t": mx, "side": "inside",
               "note": "max_panel_t and cb_d are ASSUMPTIONS (datasheet silent)"}

    parts = [
        {"name": "floor", "w": p.inner_w, "h": floor_len, "holes": [], "pockets": [],
         "standoffs": power_zone["holes"], "bevel_top_deg": 0.0},
        {"name": "back", "w": p.inner_w, "h": back_h,
         "holes": [(jx, jy, hole_d)],
         "pockets": [{"kind": "counterbore", "x": jx, "y": jy, "d": p.jack_cb_d,
                      "depth": cb_depth, "side": "inside"}], "bevel_top_deg": 0.0},
        {"name": "plank", "w": p.inner_w,
         "h": _line_y(plank_inner, y0, th, p.panel_t) - floor_top,
         "holes": [], "pockets": [], "bevel_top_deg": p.tilt_deg},
    ]

    c = Case(params=p, inner_w=p.inner_w, outer_w=p.inner_w + 2 * t, y0=y0,
             floor_top=floor_top, plank_inner=plank_inner, back_inner=back_inner,
             front_h=y_front, back_h=y_top_back, depth=floor_len, cheek=cheek,
             top_edge=top_edge, cheek_holes=holes, parts=parts, bars=bars,
             power_zone=power_zone, dc_jack=dc_jack, env=env, env_d=env_d)
    bad = check(c)
    if bad:
        raise CaseError("; ".join(bad))
    return c


def top_edge_angle(c: Case) -> float:
    (xa, ya), (xb, yb) = c.cheek[4], c.cheek[3]
    return math.degrees(math.atan2(yb - ya, xb - xa))


def check(c: Case) -> list[str]:
    p = c.params
    out: list[str] = []
    tol = 1e-6
    if abs(c.inner_w - 528.72) > 0.2:
        out.append(f"inner width {c.inner_w:.2f} not 528.72 +-0.2")
    if abs(c.outer_w - c.inner_w - 2 * p.ply_t) > tol:
        out.append("outer width != inner + 2*ply_t")
    ang = top_edge_angle(c)
    if abs(ang - 20.0) > 0.2:
        out.append(f"cheek top edge angle {ang:.2f} deg not 20 +-0.2")
    for name, q in c.env.items():
        lo = min(y for _, y in q) - c.floor_top
        if lo < p.clearance - tol:
            out.append(f"envelope {name} {lo:.2f} mm above floor (< {p.clearance:g})")
        bk = c.back_inner - max(x for x, _ in q)
        if bk < p.clearance - tol:
            out.append(f"envelope {name} {bk:.2f} mm from back wall (< {p.clearance:g})")
        fr = min(x for x, _ in q) - c.plank_inner
        if fr < p.clearance - tol:
            out.append(f"envelope {name} {fr:.2f} mm from front plank (< {p.clearance:g})")
    if c.plank_inner > tol:
        out.append("front plank rear face passes s=0")
    poly = sg.Polygon(c.cheek)
    for x, y, d, k in c.cheek_holes:
        if k == "rail_m4" and poly.exterior.distance(sg.Point(x, y)) < p.m4_edge_min - tol:
            out.append(f"M4 hole at ({x:.1f},{y:.1f}) closer than {p.m4_edge_min:g} mm to the edge")
    for a, b in zip(c.bars, c.bars[1:]):
        if a["s1"] > b["s0"] + tol:
            out.append(f"bars {a['name']}/{b['name']} intersect")
    z = c.power_zone
    box = sg.box(z["x0"], c.floor_top, z["x1"], c.floor_top + z["h"])
    for name, q in c.env.items():
        pq = sg.Polygon(q)
        if box.intersection(pq).area > tol:
            out.append(f"power zone intersects envelope {name}")
        if box.distance(pq) < p.cable_pass - tol:
            out.append(f"power zone pass to {name} < {p.cable_pass:g} mm")
    if z["x1"] > c.back_inner + tol or z["x0"] < c.plank_inner:
        out.append("power zone outside the box")
    j = c.dc_jack
    if not (2.0 - tol <= j["remaining"] <= j["max_panel_t"] + tol):
        out.append(f"jack wall {j['remaining']:.2f} mm outside 2.0..{j['max_panel_t']}")
    back = next(q for q in c.parts if q["name"] == "back")
    if not (p.jack_corner_min <= j["x"] <= back["w"] - p.jack_corner_min
            and p.jack_corner_min <= j["y"] <= back["h"] - p.jack_corner_min):
        out.append("jack closer than 15 mm to the back-wall corners")
    return out


def sheet_parts(c: Case) -> list[dict]:
    xs = [x for x, _ in c.cheek]
    ys = [y for _, y in c.cheek]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    items = [{"name": "cheek_L", "w": w, "h": h}, {"name": "cheek_R", "w": w, "h": h}]
    items += [{"name": q["name"], "w": q["w"], "h": q["h"]} for q in c.parts]
    return items


def pack_sheet(parts, sheet_w, sheet_h, kerf):
    """Shelf packing. Each part takes (w+kerf) x (h+kerf). Returns [(name, x, y, rotated)].
    Each part is laid with its long side along the sheet length; rotated means w/h swapped."""
    items = []
    for q in parts:
        w, h = q["w"], q["h"]
        rot = h > w
        if rot:
            w, h = h, w
        items.append((q["name"], w, h, rot))
    items.sort(key=lambda t: -t[2])
    res, x, y, shelf = [], 0.0, 0.0, 0.0
    for name, w, h, rot in items:
        if x + w > sheet_w + 1e-9:
            x, y, shelf = 0.0, y + shelf, 0.0
        if x + w > sheet_w + 1e-9 or y + h > sheet_h + 1e-9:
            raise CaseError(f"sheet {sheet_w:g}x{sheet_h:g} too small for part {name}")
        res.append((name, x, y, rot))
        x += w + kerf
        shelf = max(shelf, h + kerf)
    return res


def write_geometry(c: Case, path=OUT_JSON):
    pj = json.loads(PARTS_JSON.read_text())
    pl = pj["plywood"]
    pk = pack_sheet(sheet_parts(c), pl["sheet_w"], pl["sheet_h"], pl["kerf"])
    prm = asdict(c.params)
    prm["jack"] = {k: c.params.jack[k] for k in ("mpn", "hole_d", "max_panel_t", "flange_d", "thread")}
    doc = {
        "date": "2026-11-07",
        "dimensions_mm": {
            "cheek_front_height": round(c.front_h, 3), "cheek_back_height": round(c.back_h, 3),
            "cheek_depth": round(c.depth, 3), "outer_width": round(c.outer_w, 3),
            "inner_width": c.inner_w, "y0_panel_plane_at_s0": round(c.y0, 3),
            "plank_inner_x": round(c.plank_inner, 3), "back_inner_x": round(c.back_inner, 3),
            "top_edge_angle_deg": round(top_edge_angle(c), 4),
        },
        "params": prm,
        "bars": [{k: v for k, v in b.items()} for b in c.bars],
        "parts": c.parts, "power_zone": c.power_zone, "dc_jack": c.dc_jack,
        "cheek": c.cheek, "cheek_holes": c.cheek_holes,
        "sheet_layout": pk,
        "source_notes": {
            "ply_t": "nominal 12 mm until measured on the sheet (plan Global Constraints)",
            "depth_1u": "35 mm is an ASSUMPTION until the 1U panel spec",
            "depth_3u": "41.3 mm, spec",
            "max_panel_t": "4.0 mm ASSUMPTION (CLIFF datasheet silent; parts.json)",
            "jack_remaining": "3.0 mm designed wall after the counterbore, controller ruling M5",
            "jack_cb_d": "22 mm ASSUMPTION: nut AF not stated in the datasheet",
            "jack_position": "centred across width, mid-height between power zone top and back "
                             "wall top (the inside nut protrudes ~6 mm toward the 3U envelope, "
                             "which is only 5 mm away: verify with a sample jack)",
            "kerf": "3.0 mm ASSUMPTION (parts.json)",
            "power_zone": "centred across the width, against the back wall; the back wall moves "
                          f"back as far as the 15 mm pass needs (max_back_extra {c.params.max_back_extra:g} mm)",
            "max_back_extra": "60 mm: assumption, upper bound on extra case depth (default zone needs ~55)",
            "standoff_d": "2.5 mm M3 pilot in wood: assumption",
            "rail_axis_offset": "not used: Amendment 2, all rails are aluminium bars",
            "m3_cols_x": "from panels/sh101-panel-3u/panel.json rail_holes (unique x, sorted); bar left end = first_hole_x - 7.62; ALL three bars use the 3U columns: ASSUMPTION for the 1U bar until the 1U panel spec",
            "bars": "plan Global Constraints table; M4 on the bar section centre line",
            "screws": "regular layout: 12 mm from cheek corners, pitch <= 120 mm, dia 4.0, csk 8",
            "cheek_L_R": "same contour; the second cheek is the mirror image",
        },
    }
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(doc, indent=2, ensure_ascii=False))
    return doc


if __name__ == "__main__":
    case = build(Params())
    doc = write_geometry(case)
    print(json.dumps(doc["dimensions_mm"], indent=2))
