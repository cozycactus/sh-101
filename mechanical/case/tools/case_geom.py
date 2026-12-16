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


SPEC_INNER_W = 528.72   # spec invariants, +-0.2 each
SPEC_TILT = 20.0
SPEC_TOL = 0.2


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
    power_zone_mode: str = "raise"   # "raise": compact, y0 goes up; "tail": back wall moves back
    zone_gap: float = 5.0            # min distance zone -> 3U envelope
    max_y0_extra: float = 40.0       # ASSUMPTION: cap on the extra height the zone may cost
    # bars (Amendment 2)
    bar_t: float = 8.0
    bar_len: float = 528.3
    bar_w_outer: float = 12.0
    bar_w_mid: float = 20.0
    m4_axis_depth: float = 4.0       # M4 axis below the top (panel-side) face
    m4_thread_len: float = 4.0       # M4 full thread in the bar end (M16 screw: 12 ply + 4)
    m4_drill_len: float = 5.0        # M4 tap drill depth (M16 ruling): thread 4 + 1
    m4_cone: float = 1.0             # drill-point cone allowance
    m4_drill_r: float = 1.65         # M4 tap drill 3.3
    m3_drill_r: float = 1.25         # M3 tap drill 2.5
    m3_thread_len: float = 6.0       # M3 hole depth used in the wall check (from the top face)
    m3_wall_min: float = 1.0         # min metal between an M3 hole and the M4 bore
    m3_end_untapped: int = 1         # outer bars: this many end columns per end are not tapped
    # which axes the workshop taps (M17): only the 3U axes; 1U axes tapped at home later
    m3_tap: tuple = ((False,), (False, True), (True,))
    m4_edge_min: float = 5.0
    m3_first_hole: float = 7.62      # first panel column from the bar's left end
    m3_end_min: float = 2.5          # last M3 column to the bar end
    # 1U-row panels from left to right, each (left edge from the 3U panel's left edge, M3 hole offsets from
    # that edge). Order fixed: [0] is the I/O panel, [1] the SW tile, [2] the blank panel (cable_geometry.py and
    # the Blender scripts read the edges from geometry.json by this index). User decision 16 Dec 2026: I/O moved from 49HP to 0.
    #  - I/O 55HP (spec 2026-11-08-power-and-bender-1u-design.md, panels/sh101-panel-io/panel.json): edge 0,
    #    holes 10.06, 139.53, 269.00 (279.06 mm panel)
    #  - SW tile 28HP (spec 2026-11-08-panel-1u-and-tile-design.md): edge 55HP = 279.40, holes 7.5, 134.5
    #  - blank 21HP (panels/sh101-panel-blank/panel.json): edge 83HP = 421.64, holes 10.06, 96.28. With the usual
    #    7.5 at the right end the hole would break into the M4 end bore of the 1U-bottom bar (wall -1.10)
    panels_1u: tuple = ((0.0, 10.06, 139.53, 269.0), (279.4, 7.5, 134.5), (421.64, 10.06, 96.28))
    m3_hole_wall_min: float = 2.0    # min metal between M3 holes, and between an M3 hole and a bar edge
    m3_axes: tuple = ((5.4,), (39.05, 49.875), (172.375,))
    # rows (s from the lower edge of the 1U row)
    row_1u: float = 44.45
    row_3u: float = 133.35
    panel_1u: tuple = (2.4, 42.05)
    panel_3u: tuple = (46.875, 175.375)
    # holes
    m4_hole_d: float = 5.5           # M15: clearance, pan head + washer, no countersink
    screw_hole_d: float = 4.5        # M4 finding: clearance for the 4 mm wood screw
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
    jack_nut_depth: float = None     # None -> thread_len - jack_remaining (9.0 - 3.0 = 6.0)
    jack_nut_margin: float = 2.0     # nut radius = flange_d/2 + margin
    jack_y_above_floor: float = 25.0 # jack axis height above the floor top (zone band)


@dataclass
class Case:
    params: Params
    inner_w: float
    outer_w: float
    y0: float
    floor_top: float
    y0_extra: float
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


def _bar_problems(bars, p) -> list[str]:
    out = []
    top = p.row_1u + p.row_3u
    bounds = [(0.0, p.row_1u), (0.0, top), (p.row_1u, top)]
    for b, (lo, hi) in zip(bars, bounds):
        if b["s0"] < lo - 1e-9 or b["s1"] > hi + 1e-9:
            out.append(f"bar {b['name']} s {b['s0']:.2f}..{b['s1']:.2f} leaves its row {lo}..{hi}")
        for a in b["m3_axes"]:
            if not (b["s0"] < a < b["s1"]):
                out.append(f"bar {b['name']} does not cover its M3 axis s={a}")
    for a, b in zip(bars, bars[1:]):
        if a["s1"] > b["s0"] + 1e-9:
            out.append(f"bar {a['name']} intersects bar {b['name']}")
    out += _wall_problems(bars, p)
    out += _hole_spacing_problems(bars, p)
    return out


def _planned_holes(b) -> list:
    """(axis s, column x, machined by the workshop) for every M3 hole of the bar, the home-tapped
    1U-axis holes included."""
    out = []
    for a, cols, tap in zip(b["m3_axes"], b["m3_axis_cols_x"], b["m3_tap"]):
        for col in cols:
            out.append((a, col, bool(tap and col in b["m3_tap_cols_x"])))
    return out


def _wall_problems(bars, p) -> list[str]:
    """Metal wall between each tapped M3 hole and the M4 end bore (C1 / M16). The home-tapped 1U
    holes are checked as well (they will exist, only the tapping is done later).
    M3: vertical cylinder r=m3_drill_r, d 0..m3_thread_len. M4: bore along x from the end,
    r=m4_drill_r, up to m4_drill_len + m4_cone, axis at d=m4_axis_depth."""
    out = []
    reach = p.m4_drill_len + p.m4_cone
    for b in bars:
        dd = max(0.0, b["m4_d"] - p.m3_thread_len)
        for a, col, _ in _planned_holes(b):
            if a in b["m3_tap_axes"] and col not in b["m3_tap_cols_x"]:
                continue                          # deliberately untapped end column of a tapped axis
            for end, x in (("left", col), ("right", b["len"] - col)):
                dist = math.hypot(max(x - reach, 0.0), a - b["m4_s"], dd)
                wall = dist - p.m3_drill_r - p.m4_drill_r
                if wall < p.m3_wall_min - 1e-9:
                    out.append(f"bar {b['name']}: M3 hole at x={col:.2f}, s={a} leaves {wall:.2f} mm "
                               f"of metal to the {end} M4 bore (< {p.m3_wall_min:g})")
    return out


def _hole_spacing_problems(bars, p) -> list[str]:
    """Metal wall >= m3_hole_wall_min between M3 holes of one bar and between a hole and the bar edge
    (all planned holes, home-tapped ones included; untapped end columns of a tapped axis are skipped)."""
    out = []
    for b in bars:
        holes = [(a, col) for a, col, _ in _planned_holes(b)
                 if not (a in b["m3_tap_axes"] and col not in b["m3_tap_cols_x"])]
        for a, col in holes:
            edge = min(a - b["s0"], b["s1"] - a) - p.m3_drill_r
            if edge < p.m3_hole_wall_min - 1e-9:
                out.append(f"bar {b['name']}: M3 hole at x={col:.2f}, s={a} leaves {edge:.2f} mm to the bar edge")
        for i, (a1, c1) in enumerate(holes):
            for a2, c2 in holes[i + 1:]:
                wall = math.hypot(a1 - a2, c1 - c2) - 2 * p.m3_drill_r
                if wall < p.m3_hole_wall_min - 1e-9:
                    out.append(f"bar {b['name']}: M3 holes ({c1:.2f}, {a1}) and ({c2:.2f}, {a2}) leave "
                               f"{wall:.2f} mm of metal")
    return out


def _bars(p, th):
    top = p.row_1u + p.row_3u                 # 177.8
    mid_c = p.row_1u
    if p.bar_t > p.rail_depth:
        raise CaseError(f"bar thicker than rail_depth ({p.bar_t:g} > {p.rail_depth:g})")
    cols = panel_cols()
    m3_cols = [round(x - cols[0] + p.m3_first_hole, 3) for x in cols]
    if m3_cols[-1] >= p.bar_len - p.m3_end_min:
        raise CaseError("bar M3 column too close to the bar end")
    spec = [("1U-bottom", 0.0, p.bar_w_outer, p.m3_axes[0]),
            ("mid", mid_c - p.bar_w_mid / 2, mid_c + p.bar_w_mid / 2, p.m3_axes[1]),
            ("3U-top", top - p.bar_w_outer, top, p.m3_axes[2])]
    # 1U panel columns: panel edge -> bar x. The 3U panel's first hole sits e = first_hole - outline_left
    # from the panel edge, the bar's left end is m3_first_hole before that hole.
    outline_left = json.loads(PANEL_JSON.read_text())["outline"][0]
    e = cols[0] - outline_left
    edge_x = p.m3_first_hole - e                 # bar x of the 3U panel's left edge
    cols_1u = sorted(round(edge_x + left + h, 3) for left, *holes in p.panels_1u for h in holes)
    bars = []
    for (name, s0, s1, axes), tap in zip(spec, p.m3_tap):
        outer = name != "mid"
        k = p.m3_end_untapped if outer else 0
        tcols = m3_cols[k:len(m3_cols) - k]
        axis_cols = [list(cols_1u) if a < p.row_1u else list(m3_cols) for a in axes]
        bars.append({"name": name, "s0": s0, "s1": s1, "d0": 0.0, "d1": p.bar_t,
                     "len": p.bar_len, "m3_axes": list(axes), "m3_tap": list(tap),
                     "m3_axis_cols_x": axis_cols,
                     "m3_tap_axes": [a for a, t_ in zip(axes, tap) if t_],
                     "m3_untapped_axes": [a for a, t_ in zip(axes, tap) if not t_],
                     "m4_s": (s0 + s1) / 2, "m4_d": p.m4_axis_depth,
                     "m4_thread_len": p.m4_thread_len, "m4_drill_len": p.m4_drill_len,
                     "m3_cols_x": list(m3_cols), "m3_tap_cols_x": list(tcols),
                     "m3_skipped_cols_x": [x for x in m3_cols if x not in tcols]})
    bad = _bar_problems(bars, p)
    if bad:
        raise CaseError("; ".join(bad))
    return bars


def _line_y(x, y0, th, panel_t):
    xf, yf = -panel_t * math.sin(th), y0 + panel_t * math.cos(th)
    return yf + (x - xf) * math.tan(th)


def _underside_y(env3u, x, th):
    """y of the (extended) 3U envelope underside line at abscissa x."""
    xa, ya = env3u[3]
    return ya + (x - xa) * math.tan(th)


def _zone_ok(p, th, env, ft, back_inner):
    zw, zd, zh = p.power_zone
    box = sg.box(back_inner - zd, ft, back_inner, ft + zh)
    if box.distance(sg.Polygon(env["3U"])) < p.zone_gap - 1e-9:
        return False
    if box.intersection(sg.Polygon(env["1U"])).area > 1e-9:
        return False
    return _underside_y(env["3U"], back_inner, th) - (ft + zh) >= p.cable_pass - 1e-9


def build(p: Params) -> Case:
    """Build the case. Side effect: each bar dict gets `m4_cheek` (x, y) and `m3_cheek`
    (list of (x, y)) in the cheek plane."""
    th = math.radians(p.tilt_deg)
    t = p.ply_t
    floor_top = t
    bars = _bars(p, th)
    zw, zd, zh = p.power_zone
    if p.inner_w - zw < 2 * p.cable_pass:
        raise CaseError(f"power zone {zw:g} wide leaves no lateral wire channels in {p.inner_w:g}")
    if p.power_zone_mode not in ("raise", "tail"):
        raise CaseError(f"unknown power_zone_mode {p.power_zone_mode!r}")

    # height rule: smallest y0 putting every envelope `clearance` above the floor top
    env0, env_d = _env(p, 0.0, th)
    y0_base = floor_top + p.clearance - min(y for q in env0.values() for _, y in q)
    env, _ = _env(p, y0_base, th)
    # plank rear face: clearance from the 1U envelope AND from the 1U-bottom bar, whose
    # most forward point is (s=0, d=0) -> x = 0 (M13); the stricter rule wins
    bar_front_x = min(_xy(s_, d_, 0.0, th)[0] for s_ in (0.0,) for d_ in (0.0, p.bar_t))
    plank_inner = min(bar_front_x, min(x for x, _ in env["1U"])) - p.clearance
    x_front = plank_inner - t
    back_inner = max(x for q in env.values() for x, _ in q) + p.clearance

    y0_extra = 0.0
    if p.power_zone_mode == "raise":
        step = 0.05
        for k in range(int(round(p.max_y0_extra / step)) + 1):
            env, _ = _env(p, y0_base + k * step, th)
            if _zone_ok(p, th, env, floor_top, back_inner):
                y0_extra = round(k * step, 2)
                break
        else:
            raise CaseError(f"power zone {zw:g}x{zd:g}x{zh:g} does not fit: needs more than "
                            f"{p.max_y0_extra:g} mm extra height (gap {p.zone_gap:g}, pass {p.cable_pass:g})")
        y0 = y0_base + y0_extra
        env, _ = _env(p, y0, th)
    else:
        y0 = y0_base
        for _ in range(5000):
            if _zone_ok(p, th, env, floor_top, back_inner):
                break
            back_inner += 0.1
        else:
            raise CaseError(f"power zone {zw:g}x{zd:g}x{zh:g} does not fit in tail mode")
    back_inner = math.ceil(back_inner * 1000) / 1000
    x_back = back_inner + t

    # cheek contour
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
                  "holes": [(u, v, p.standoff_d) for u, v in zhs], "mode": p.power_zone_mode,
                  "note": "centred across the width; rear face against the back wall"}

    # DC jack in the back wall: axis inside the zone height band, nut volume kept clear
    back_h = y_top_back - floor_top
    mx = p.jack["max_panel_t"]
    if not (2.0 - 1e-9 <= p.jack_remaining <= mx + 1e-9):
        raise CaseError(f"jack counterbore leaves {p.jack_remaining:g} mm wall; need 2.0..{mx:g}")
    nut_depth = p.jack_nut_depth if p.jack_nut_depth is not None else \
        p.jack["thread_len"] - p.jack_remaining
    r_nut = p.jack["flange_d"] / 2 + p.jack_nut_margin
    jy_abs = max(t + p.jack_y_above_floor, floor_top + r_nut)
    if jy_abs > floor_top + zh - p.jack["flange_d"] / 2 + 1e-9:
        raise CaseError("jack axis does not fit inside the power zone height band")
    nut = sg.box(back_inner - nut_depth, jy_abs - r_nut, back_inner, jy_abs + r_nut)
    for k, q in env.items():
        if nut.distance(sg.Polygon(q)) < p.clearance - 1e-9:
            raise CaseError(f"jack nut volume closer than {p.clearance:g} mm to envelope {k}")
    # M8: the jack sits beside the power zone, not in its footprint. Back-wall part x grows
    # to the right when the wall is viewed from outside (assumption); the jack is placed on
    # that side, `clearance` beyond the zone's width span.
    jx = p.inner_w / 2 + zw / 2 + r_nut + p.clearance
    if jx < p.jack_corner_min or p.inner_w - jx < p.jack_corner_min:
        raise CaseError(f"jack x={jx:.1f} closer than {p.jack_corner_min:g} mm to a cheek inner face")
    jy = jy_abs - floor_top
    cb_depth = t - p.jack_remaining
    hole_d = p.jack["hole_d"] + p.jack_clear
    dc_jack = {"x": jx, "y": jy, "y_abs": jy_abs, "hole_d": hole_d, "cb_d": p.jack_cb_d,
               "cb_depth": cb_depth, "remaining": t - cb_depth, "max_panel_t": mx,
               "side": "inside", "nut_depth": nut_depth, "nut_r": r_nut,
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
             floor_top=floor_top, y0_extra=y0_extra, plank_inner=plank_inner,
             back_inner=back_inner, front_h=y_front, back_h=y_top_back, depth=floor_len,
             cheek=cheek, top_edge=top_edge, cheek_holes=holes, parts=parts, bars=bars,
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
    th = math.radians(p.tilt_deg)
    out: list[str] = []
    tol = 1e-6
    if abs(c.inner_w - p.inner_w) > tol or abs(c.inner_w - SPEC_INNER_W) > SPEC_TOL:
        out.append(f"inner width {c.inner_w:.2f} not {SPEC_INNER_W} +-{SPEC_TOL}")
    if abs(c.outer_w - c.inner_w - 2 * p.ply_t) > tol:
        out.append("outer width != inner + 2*ply_t")
    ang = top_edge_angle(c)
    if abs(ang - p.tilt_deg) > SPEC_TOL or abs(ang - SPEC_TILT) > SPEC_TOL:
        out.append(f"cheek top edge angle {ang:.2f} deg not {SPEC_TILT:g} +-{SPEC_TOL}")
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
    bar_front = min(_xy(0.0, d_, 0.0, th)[0] for d_ in (0.0, p.bar_t))
    if bar_front - c.plank_inner < p.clearance - tol:
        out.append(f"front plank rear face {bar_front - c.plank_inner:.2f} mm from the 1U-bottom bar "
                   f"(< {p.clearance:g})")
    out += _bar_problems(c.bars, p)
    poly = sg.Polygon(c.cheek)
    for x, y, d, k in c.cheek_holes:
        if k == "rail_m4" and poly.exterior.distance(sg.Point(x, y)) < p.m4_edge_min - tol:
            out.append(f"M4 hole at ({x:.1f},{y:.1f}) closer than {p.m4_edge_min:g} mm to the edge")
    hs = c.cheek_holes
    for i, a in enumerate(hs):
        for b in hs[i + 1:]:
            if math.hypot(a[0] - b[0], a[1] - b[1]) < 2 * max(a[2], b[2]) - tol:
                out.append(f"cheek holes ({a[0]:.1f},{a[1]:.1f}) and ({b[0]:.1f},{b[1]:.1f}) too close")
    z = c.power_zone
    box = sg.box(z["x0"], c.floor_top, z["x1"], c.floor_top + z["h"])
    p3 = sg.Polygon(c.env["3U"])
    if box.intersection(p3).area > tol or box.distance(p3) < p.zone_gap - tol:
        out.append(f"power zone closer than {p.zone_gap:g} mm to the 3U envelope")
    if box.intersection(sg.Polygon(c.env["1U"])).area > tol:
        out.append("power zone intersects the 1U envelope")
    vg = _underside_y(c.env["3U"], z["x1"], th) - (c.floor_top + z["h"])
    if vg < p.cable_pass - tol:
        out.append(f"power zone vertical pass {vg:.2f} mm < {p.cable_pass:g}")
    if p.inner_w - z["w"] < 2 * p.cable_pass - tol:
        out.append("power zone leaves no lateral wire channels")
    if z["x1"] > c.back_inner + tol or z["x0"] < c.plank_inner:
        out.append("power zone outside the box")
    j = c.dc_jack
    if not (2.0 - tol <= j["remaining"] <= j["max_panel_t"] + tol):
        out.append(f"jack wall {j['remaining']:.2f} mm outside 2.0..{j['max_panel_t']}")
    back = next(q for q in c.parts if q["name"] == "back")
    if not (p.jack_corner_min <= j["x"] <= back["w"] - p.jack_corner_min
            and p.jack_corner_min <= j["y"] <= back["h"] - p.jack_corner_min):
        out.append("jack closer than 15 mm to the back-wall corners")
    zone_hi = (c.inner_w + z["w"]) / 2
    if j["x"] - j["nut_r"] - zone_hi < p.clearance - tol:
        out.append(f"jack nut closer than {p.clearance:g} mm to the power zone width span")
    nut = sg.box(c.back_inner - j["nut_depth"], j["y_abs"] - j["nut_r"], c.back_inner,
                 j["y_abs"] + j["nut_r"])
    for k, q in c.env.items():
        if nut.distance(sg.Polygon(q)) < p.clearance - tol:
            out.append(f"jack nut volume closer than {p.clearance:g} mm to envelope {k}")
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


def _dims(c):
    return {"cheek_front_height": round(c.front_h, 3), "cheek_back_height": round(c.back_h, 3),
            "cheek_depth": round(c.depth, 3), "outer_width": round(c.outer_w, 3),
            "inner_width": c.inner_w, "y0_panel_plane_at_s0": round(c.y0, 3),
            "y0_extra": c.y0_extra, "plank_inner_x": round(c.plank_inner, 3),
            "back_inner_x": round(c.back_inner, 3),
            "top_edge_angle_deg": round(top_edge_angle(c), 4)}


def write_geometry(c: Case, path=OUT_JSON):
    from dataclasses import replace
    pj = json.loads(PARTS_JSON.read_text())
    pl = pj["plywood"]
    pk = pack_sheet(sheet_parts(c), pl["sheet_w"], pl["sheet_h"], pl["kerf"])
    prm = asdict(c.params)
    prm["jack"] = {k: c.params.jack[k] for k in
                   ("mpn", "hole_d", "max_panel_t", "flange_d", "thread", "thread_len")}
    other = "tail" if c.params.power_zone_mode == "raise" else "raise"
    alt = build(replace(c.params, power_zone_mode=other))
    doc = {
        "date": "2026-11-07",
        "dimensions_mm": _dims(c),
        "variants": {
            c.params.power_zone_mode: dict(_dims(c), default=True),
            other: dict(_dims(alt), note="ALTERNATIVE: " + (
                "back wall moves back, no extra height" if other == "tail"
                else "compact case, y0 raised")),
        },
        "params": prm,
        "bars": c.bars,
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
            "jack_position": "ruling M8: beside the power zone, to the right looking at the back wall from outside (part x grows rightwards: assumption), nut >= clearance from the zone width span; axis 25 mm above the floor top, inside "
                             "the zone height band (below zone top minus flange radius). The nut "
                             "volume (flange_d/2+2 radius, thread_len - wall = 6 mm deep from "
                             "the inner face) is checked to stay >= clearance from the 3U "
                             "envelope. In raise mode the envelope rear face is 5 mm in front of "
                             "the back wall, so this check is real; in tail mode it is far.",
            "power_zone": "ruling M7: default mode 'raise' keeps the case compact: zone against "
                          "the back wall, back wall 5 mm behind the 3U envelope, y0 raised by "
                          f"y0_extra={c.y0_extra} mm until zone-to-envelope gap >= zone_gap 5 mm "
                          "and the vertical gap at the zone rear-top corner >= cable_pass 15 mm. "
                          "'tail' (see variants) is the alternative with the back wall moved back.",
            "max_y0_extra": "40 mm: ASSUMPTION, cap on extra height the zone may cost",
            "standoff_d": "2.5 mm M3 pilot in wood: assumption",
            "m3_cols_x": "the 3U panel columns, from panels/sh101-panel-3u/panel.json rail_holes (unique "
                         "x, sorted); bar left end = first_hole_x - 7.62. Kept on every bar as the 3U grid "
                         "(Blender tap_lookup indexes the panel columns by it); it is NOT the column list "
                         "of the 1U axes, use m3_axis_cols_x for that",
            "m3_axis_cols_x": "per bar, parallel to m3_axes: the M3 columns (x from the bar's left end) "
                              "of each axis. 3U axes = the 3U grid; 1U axes (s < row_1u) = the M3 holes of "
                              "the 1U-row panels (params panels_1u: left edge from the 3U panel edge + hole "
                              "offsets; bar x = 0.12 + edge + offset). I/O 55HP (spec "
                              "2026-11-08-power-and-bender-1u-design.md, panels/sh101-panel-io/panel.json): "
                              "edge 0, holes 10.06, 139.53, 269.00 -> 10.18, 139.65, 269.12. SW tile 28HP "
                              "(spec 2026-11-08-panel-1u-and-tile-design.md): edge 279.40, holes 7.5, 134.5 "
                              "-> 287.02, 414.02. Blank 21HP (panels/sh101-panel-blank/panel.json): edge "
                              "421.64, holes 10.06, 96.28 -> 431.82, 518.04. All tapped at home",
            "rail_axis_offset": "not used: Amendment 2, all rails are aluminium bars",
            "bars": "plan Global Constraints table; M4 on the bar section centre line",
            "m4_end_thread": "ruling M16: M4 tapped 4 mm full (m4_thread_len), tap drill 5 mm deep "
                             "(m4_drill_len) + 1 mm cone, axis 4 mm below the top face; screws M4 x 16 "
                             "(12 mm ply + 4 mm thread) for ALL bars",
            "m3_tap_policy": "rulings M16/M17: the workshop taps M3 only on the 3U axes (mid s=49.875, "
                             "3U-top s=172.375); the 1U axes (mid s=39.05, 1U-bottom s=5.4) are NOT "
                             "machined (tapped at home after the 1U panel spec); the first and last "
                             "column of the outer bars are left untapped (m3_end_untapped=1) because "
                             "the M4 end bore passes within 0.6 mm of them; wall check >= 1.0 mm for "
                             "every tapped hole (M3 r 1.25, M4 r 1.65)",
            "cheek_holes": "ruling M15: bar-end M4 holes dia 5.5 clearance, NO countersink (pan head + "
                           "washer; screw the panel to the bars first, then tighten the M4s); wood-screw "
                           "holes dia 4.5 clearance with 8.0 countersink",
            "order_sizes": "ruling M18: floor/back/plank are ordered inner_w + 1.0 mm and trimmed to a dry "
                           "fit with the bars screwed in; cheek blanks are the bounding box + 3 mm both "
                           "ways (outline and slope cut at home from the template). geometry.json parts "
                           "stay nominal",
            "screws": "regular layout: 12 mm from cheek corners, pitch <= 120, dia 4.0, csk 8",
            "cheek_L_R": "same contour; the second cheek is the mirror image",
            "kerf": "3.0 mm ASSUMPTION (parts.json)",
        },
    }
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(doc, indent=2, ensure_ascii=False))
    return doc


if __name__ == "__main__":
    case = build(Params())
    doc = write_geometry(case)
    print(json.dumps({"dimensions_mm": doc["dimensions_mm"], "variants": doc["variants"]}, indent=2))
