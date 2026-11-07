"""3D-printed slider caps (front-panel plan Task 7, spec Amendment 2, Rulings P9-P12): one outside for all 16 caps,
two bores - the Bourns PTA3043 DP metal blade (RV10-RV21, RV24) and the Bourns PTL30 lever with its LED (RV22, RV23,
RV25) - printed at JLC3DP in MJF PA11, black; the white line is a groove filled with paint by hand.

Outside (P11): the Davies 1300-F envelope, 16 along the travel x 10 across x 11 tall, with the 1300-F's low side wings
and end lips, but a full centre ridge OUTSIDE["ridge_l"] = 9.2 long along the travel from the cap bottom to the top
(the 1300-F's thin fin cannot hold either lever with JLC's MJF walls at the 1.0 mm gap: Task 7 step 1), concave
fillets from the wings into the ridge, rounded top edges and the line groove across the travel at mid-length.

Bore (P10, P11): the lever tip bottoms in the bore, so the bore depth = the insert depth = lever top - panel face -
GAP (gap 1.0 above the face for both levers, tops level).  Across the travel (the lever thickness) the bore is as wide
as the 1.2 mm walls of the 6.2 mm lower ridge allow (3.8; depth : width <= 3 : 1, JLC's hole guideline), and crush ribs
on both faces reach onto the lever: crest gap = lever thickness - interference (FITS: nominal, tight and loose test
pieces).  Along the travel the bore is the lever width at that depth + the lever tolerance + 2 x 0.3 (MJF), so it never
binds along the travel; the stop is the bore end.  PTL30: the ribs press beside the LED pocket of the lever head.
Test pieces are marked by engraved dots on the wing underside (facing the panel): tight 1, loose 2, production none.

Frame (as knob_models.py caps): origin on the bore axis at the cap's lowest point, the cap length (= the travel) along
y, across along x, z up; place at (lever x, lever y, panel face + GAP).

The design numbers (design(), lever_width(), bore_length(), jlc_rules()) are plain Python, used by the tests;
main() needs CadQuery/OCP (the session's cqvenv, see mechanical/models3d/README.md):

usage: <python with cadquery/OCP> panels/tools/printed_caps.py [OUT_IMG_DIR] [--image-only]
  writes lib/3dmodels/sh101_made/knobs/SH101_cap_{PTA,PTL30}.step (black body + white line, production fit),
  panels/caps-3dp/SH101_cap_<kind>[_tight|_loose].stl (black body, empty groove: the files to order),
  panels/caps-3dp/printed_caps.json (design + every model read back from disk and measured) and
  OUT_IMG_DIR/printed_caps.png (default mechanical/roland-copper/work/models3d/knobs/).
"""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_STEP = ROOT / "lib" / "3dmodels" / "sh101_made" / "knobs"
CAPS = ROOT / "panels" / "caps-3dp"
MEASURE_JSON = CAPS / "printed_caps.json"
README = CAPS / "README.md"
CQLIB = ROOT / "mechanical" / "models3d" / "scripts"
PARTS = json.loads((ROOT / "panels" / "parts.json").read_text())
BLACK, WHITE, GREY = (0.06, 0.06, 0.06), (0.95, 0.95, 0.95), (0.62, 0.64, 0.68)

FACE = 11.6         # panel face above the control board: 10.0 standoffs + JLCPCB aluminium 1.6 (panels/stack.json)
GAP = 1.0           # cap underside above the face at the nominal lever height (Ruling P10)
MJF_TOL = 0.3       # JLC3DP MJF +-0.3 mm (README step 1)
WALL = 1.2          # JLC3DP MJF wall for a ~10 mm part (README step 1)
KINDS = ("PTA", "PTL30")
FITS = ("nominal", "tight", "loose")

OUTSIDE = {
    "L": 16.0, "W": 10.0, "H": 11.0,        # 1300-F envelope: along the travel (y), across (x), height (z)
    "base_z": 3.0,                          # wings' underside (1300-F: body on a 3 mm boss)
    "ridge_l": 9.2,                         # full centre ridge along the travel (P11: >= 9.1), cap bottom to the top
    "boss_w": 6.2,                          # lower ridge across the travel, z 0 .. base_z (bore 3.8 + 2 x 1.2)
    "wing_roof": 5.7, "lip_z": 6.0, "lip_from": 7.1,     # 1300-F wing roof 2.7 above the base, 0.3 end lips
    "flank_r": 1.2,                         # concave fillet wing -> ridge (the 1300-F's concave flank, shortened)
    "top_r": 0.4,                           # top edges rounded (above 10.6: the ridge stays 9.2 up to there)
    "groove_w": 1.0, "groove_d": 0.8, "groove_len": 8.8,  # line groove across the travel, closed ends (paint stays in)
}

# lever data: panels/parts.json (datasheets) - width along the travel tapers from tip_w at the tip to w at taper_len
LEVERS = {
    "PTA": {"mpn": "PTA3043-2015DPB104", "cap_mpn": "SH101-CAP-PTA", "tol": 0.0},
    "PTL30": {"mpn": "PTL30-15O0-105A2", "cap_mpn": "SH101-CAP-PTL30", "tol": 0.1,
              "notch_half": 2.5,          # 5.0 wide at 5.5-6.5 below the tip (parts.json lever_head)
              "pocket_half": 1.38},       # LED light guide 2.76 wide inside the head: no rib on it
}
BORE_W_X = round(OUTSIDE["boss_w"] - 2 * WALL, 6)                  # 3.8: as wide as the 1.2 mm walls allow
RIBS = {"PTA": {"y": (-0.9, 0.9), "w": 1.0, "z0": 0.5},    # two ribs per face on the blade (tip 3.0), 0.8 apart
        "PTL30": {"y": (-2.0, 2.0), "w": 1.0, "z0": 0.5}}  # beside the LED pocket, inside the 5.0 notch
INTERFERENCE = {"nominal": 0.15, "tight": 0.30, "loose": 0.0}   # lever thickness - rib crest gap (mm, total)
MARK = {"d": 1.0, "depth": 0.8, "y": -6.4, "xs": {"nominal": (), "tight": (0.0,), "loose": (-1.5, 1.5)}}
QTY = {"PTA": {"nominal": 14, "tight": 1, "loose": 1},     # 13 RV10-RV21, RV24 + 1 spare; test pieces
       "PTL30": {"nominal": 4, "tight": 1, "loose": 1}}    # 3 RV22, RV23, RV25 + 1 spare; test pieces


def lever(kind):
    e = PARTS[LEVERS[kind]["mpn"]]
    lv = dict(LEVERS[kind], t=e["lever_t"], w=e["lever_w"], tip_w=e["lever_tip_w"], taper_len=e["lever_taper_len"],
              top=e["lever_top"])
    return lv


def lever_width(kind, d):
    """Lever width along the travel d mm below its tip (datasheet taper; the PTL30 notch is narrower and ignored)."""
    lv = lever(kind)
    return lv["tip_w"] + (lv["w"] - lv["tip_w"]) * min(max(d, 0.0), lv["taper_len"]) / lv["taper_len"]


def insert_depth(kind):
    return round(lever(kind)["top"] - FACE - GAP, 6)


def bore_length(kind, z):
    """Bore length along the travel at height z above the cap bottom: lever width there + lever tolerance + 2 x MJF."""
    lv = lever(kind)
    return lever_width(kind, insert_depth(kind) - z) + lv["tol"] + 2 * MJF_TOL


def stl_name(kind, fit="nominal"):
    return f"SH101_cap_{kind}.stl" if fit == "nominal" else f"SH101_cap_{kind}_{fit}.stl"


def design(kind, fit="nominal"):
    lv = lever(kind)
    o = copy.deepcopy(OUTSIDE)
    D = insert_depth(kind)
    rb = RIBS[kind]
    crest = round(lv["t"] - INTERFERENCE[fit], 6)
    prot = round((BORE_W_X - crest) / 2, 6)
    zb = sorted({0.0, D} | ({round(D - lv["taper_len"], 6)} if 0 < D - lv["taper_len"] < D else set()))
    len_max = max(bore_length(kind, z) for z in zb)
    walls = {
        "min_y": round((o["ridge_l"] - len_max) / 2, 6),                  # ridge end walls (cap bottom .. top)
        "min_x": round(min(o["boss_w"], o["W"]) / 2 - BORE_W_X / 2, 6),   # lower ridge side walls (z < base_z)
        "roof": round(o["H"] - D, 6),
        "roof_under_groove": round(o["H"] - o["groove_d"] - D, 6),
        "wing": round(o["wing_roof"] - o["base_z"], 6),
        "wing_under_mark": round(o["wing_roof"] - o["base_z"] - MARK["depth"], 6),
    }
    return {
        "kind": kind, "fit": fit, "cap_mpn": lv["cap_mpn"], "lever": lv, "face": FACE, "gap": GAP,
        "insert_depth": D, "outside": o,
        "bore": {"depth": D, "w_x": BORE_W_X, "len_mouth": round(bore_length(kind, 0.0), 6),
                 "len_top": round(bore_length(kind, D), 6), "z_breaks": zb,
                 "depth_ratio": round(D / BORE_W_X, 3)},
        "ribs": {"y": list(rb["y"]), "w": rb["w"], "z0": rb["z0"], "interference": INTERFERENCE[fit],
                 "crest_gap": crest, "protrusion": prot},
        "walls": walls,
        "mark": {"dots": len(MARK["xs"][fit]), "xs": list(MARK["xs"][fit]), "d": MARK["d"], "depth": MARK["depth"],
                 "y": MARK["y"], "z": o["base_z"]},
        "top_above_board": round(FACE + GAP + o["H"], 6),
    }


def jlc_rules(path=README):
    """The JLC3DP MJF numbers of panels/caps-3dp/README.md (step 1 table, MJF column)."""
    t = Path(path).read_text()

    def num(pattern):
        m = re.search(pattern, t)
        if not m:
            raise ValueError(f"{path}: no match for {pattern}")
        return float(m.group(1))

    return {"wall": num(r"\| Wall thickness, part of about 10 × 10 mm \| \*\*([\d.]+) mm\*\*"),
            "thinnest": num(r"Thinnest part ≥ ([\d.]+)mm"),
            "detail": num(r"\| Engraved / embossed detail[^|]*\| ≥ ([\d.]+) mm deep and [\d.]+ mm wide"),
            "tol": num(r"\| Tolerance \| ±([\d.]+) mm within 100 mm"),
            "depth_ratio": num(r"\| Hole depth for a diameter \|[^|]*\(([\d.]+) : 1\)")}


# --------------------------------------------------------------------------------------------- CadQuery model
def _c(cq, shapes):
    return cq.Compound.makeCompound(list(shapes)).wrapped


def build(cq, d):
    """[("body", OCC shape, BLACK), ("line", OCC shape, WHITE)] of design d (frame: module docstring)."""
    o, b, r = d["outside"], d["bore"], d["ribs"]
    L, W, H, R = o["L"], o["W"], o["H"], o["ridge_l"] / 2
    fr = o["flank_r"]
    k = 0.7071067811865476
    # side profile in the YZ plane (y along the travel), extruded across x
    prof = (cq.Workplane("YZ").moveTo(-L / 2, o["base_z"]).lineTo(-L / 2, o["lip_z"]).lineTo(-o["lip_from"], o["lip_z"])
            .lineTo(-o["lip_from"], o["wing_roof"]).lineTo(-R - fr, o["wing_roof"])
            .threePointArc((-R - fr + fr * k, o["wing_roof"] + fr - fr * k), (-R, o["wing_roof"] + fr))
            .lineTo(-R, H).lineTo(R, H).lineTo(R, o["wing_roof"] + fr)
            .threePointArc((R + fr - fr * k, o["wing_roof"] + fr - fr * k), (R + fr, o["wing_roof"]))
            .lineTo(o["lip_from"], o["wing_roof"]).lineTo(o["lip_from"], o["lip_z"]).lineTo(L / 2, o["lip_z"])
            .lineTo(L / 2, o["base_z"]).close().extrude(W / 2, both=True))
    body = prof.faces(">Z").edges().fillet(o["top_r"])
    body = body.union(cq.Workplane("XY").box(o["boss_w"], o["ridge_l"], o["base_z"] + 0.5, centered=(True, True, False)))
    groove = (cq.Workplane("XY").box(o["groove_len"], o["groove_w"], o["groove_d"], centered=(True, True, False))
              .translate((0, 0, H - o["groove_d"])))
    body = body.cut(groove)
    # bore: lever width profile along y (+ tolerances), extruded across x
    zs = b["z_breaks"]
    pts = [(-bore_length(d["kind"], z) / 2, z) for z in zs] + [(bore_length(d["kind"], z) / 2, z) for z in reversed(zs)]
    pts = [(pts[0][0], -0.5)] + pts + [(pts[-1][0], -0.5)]          # through the bottom face
    bore = cq.Workplane("YZ").polyline(pts).close().extrude(b["w_x"] / 2, both=True)
    body = body.cut(bore)
    # crush ribs on both faces across the lever thickness, 45 deg lead-in at the bottom
    half, p, z0, top = b["w_x"] / 2, r["protrusion"], r["z0"], b["depth"]
    for sx in (-1, 1):
        for yc in r["y"]:
            poly = [(sx * (half + 0.05), z0), (sx * half, z0), (sx * (half - p), z0 + p), (sx * (half - p), top),
                    (sx * (half + 0.05), top)]
            rib = (cq.Workplane("XZ", origin=(0, yc + r["w"] / 2, 0)).polyline(poly).close().extrude(r["w"]))
            body = body.union(rib)
    for x in d["mark"]["xs"]:                                       # test-piece dots on the wing underside
        dot = (cq.Workplane("XY").circle(d["mark"]["d"] / 2).extrude(d["mark"]["depth"])
               .translate((x, d["mark"]["y"], o["base_z"])))
        body = body.cut(dot)
    line = groove.translate((0, 0, 0))
    return [("body", _c(cq, body.vals()), BLACK), ("line", _c(cq, line.vals()), WHITE)]


# --------------------------------------------------------------------------------------------- measuring
def _classifier(solid):
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN
    from OCP.gp import gp_Pnt

    def inside(p):
        c = BRepClass3d_SolidClassifier(solid, gp_Pnt(*p), 1e-7)
        return c.State() == TopAbs_IN
    return inside


def _transitions(inside, p0, d, stop, step=0.02):
    """Distances along p0 + t d (0 <= t <= stop) where the state (in / out of the material) changes, to 1e-4."""
    def st(t):
        return inside((p0[0] + d[0] * t, p0[1] + d[1] * t, p0[2] + d[2] * t))
    out, t, s = [], 0.0, st(0.0)
    while t < stop:
        t2 = min(t + step, stop)
        s2 = st(t2)
        if s2 != s:
            a, b = t, t2
            while b - a > 1e-4:
                m = (a + b) / 2
                if st(m) == s:
                    a = m
                else:
                    b = m
            out.append(round((a + b) / 2, 3))
            s = s2
        t = t2
    return out


def _slab_extent(cq, shape, axis, at, z, w=0.2):
    """Extent along y of shape cut by a thin slab at x = at (axis 'x'), height z."""
    sl = cq.Workplane().add(cq.Shape.cast(shape)).intersect(
        cq.Workplane("XY").box(w, 30, 0.01, centered=(True, True, False)).translate((at, 0, z)))
    try:
        bb = sl.val().BoundingBox()
    except Exception:
        return 0.0
    return round(bb.ymax - bb.ymin, 3)


def measure(cq, cqlib, step_path, d):
    parts = cqlib.read_step(step_path)
    body = [p["solid"] for p in parts if p["color"] and max(p["color"]) < 0.5][0]
    line = [p["solid"] for p in parts if p["color"] and min(p["color"]) > 0.5][0]
    inside = _classifier(body)
    x0, y0, z0, x1, y1, z1 = cqlib.bbox(body)
    D = d["bore"]["depth"]
    m = {"length_y": round(y1 - y0, 3), "width_x": round(x1 - x0, 3), "height": round(z1 - z0, 3), "z_min": round(z0, 3)}
    m["line_bbox"] = [round(v, 3) for v in cqlib.bbox(line)]
    m["ridge_len_at_10_6"] = _slab_extent(cq, body, "x", 3.0, 10.6)
    m["outside_profile"] = [[z, _slab_extent(cq, body, "x", 3.0, z)] for z in (0.5, 2.5, 3.5, 5.0, 6.2, 7.5, 9.0, 10.6)]
    tr = _transitions(inside, (3.0, 6.4, 0.0), (0, 0, 1), 12.0)
    m["wing_top"] = tr[-1] if tr else None
    m["bore_depth"] = round(_transitions(inside, (0, 0, 0.002), (0, 0, 1), 12.0)[0] + 0.002, 3)
    zc = D / 2
    m["bore_w_x"] = round(sum(_transitions(inside, (0, 0, zc), (s, 0, 0), 6.0)[0] for s in (1, -1)), 3)
    yc = d["ribs"]["y"][1]
    m["rib_crest_gap"] = round(sum(_transitions(inside, (0, yc, zc), (s, 0, 0), 6.0)[0] for s in (1, -1)), 3)
    m["bore_len_y"] = []
    for z in (0.3, round(D / 2, 3), round(D - 0.3, 3)):
        m["bore_len_y"].append([z, round(sum(_transitions(inside, (0, 0, z), (0, s, 0), 9.0)[0] for s in (1, -1)), 3)])
    walls_y, walls_x = [], []
    for i in range(1, 40):
        z = D * i / 40
        for s in (1, -1):
            t = _transitions(inside, (0, 0, z), (0, s, 0), 9.0)
            if len(t) >= 2:
                walls_y.append((round(t[1] - t[0], 3), round(z, 2)))
            t = _transitions(inside, (0, 0, z), (s, 0, 0), 6.0)
            if len(t) >= 2:
                walls_x.append((round(t[1] - t[0], 3), round(z, 2)))
    m["min_wall_y"], m["min_wall_y_at_z"] = min(walls_y)
    m["min_wall_x"], m["min_wall_x_at_z"] = min(walls_x)
    t = _transitions(inside, (0, 0, 0.002), (0, 0, 1), 12.0)
    m["roof_under_groove"] = round(t[1] - t[0], 3)
    t = _transitions(inside, (0, 1.0, 0.002), (0, 0, 1), 12.0)
    m["roof"] = round(t[1] - t[0], 3)
    m["volume_mm3"] = round(cqlib.volume(body), 1)
    return m


def stl_facts(path):
    import struct
    data = Path(path).read_bytes()
    n = struct.unpack("<I", data[80:84])[0]
    import numpy as np
    a = np.frombuffer(data[84:84 + 50 * n], dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]))
    v = a["v"].reshape(-1, 3)
    return {"triangles": int(n), "bytes": len(data),
            "bbox": [round(float(x), 3) for x in (*v.min(axis=0), *v.max(axis=0))]}


# --------------------------------------------------------------------------------------------- image
def _lever_solid(cq, kind, D):
    """The lever above the cap bottom (frame of the cap), from the datasheet: width profile along y, thickness in x."""
    lv = lever(kind)
    zs = sorted({-1.5, D - lv["taper_len"] if D - lv["taper_len"] > -1.5 else -1.5, D})
    pts = [(-lever_width(kind, D - z) / 2, z) for z in zs] + [(lever_width(kind, D - z) / 2, z) for z in reversed(zs)]
    s = cq.Workplane("YZ").polyline(pts).close().extrude(lv["t"] / 2, both=True)
    if kind == "PTL30":                                   # notch 5.5-6.5 below the tip, 0.5 deep each side
        for sy in (-1, 1):
            s = s.cut(cq.Workplane("XY").box(4, 0.5, 1.0).translate((0, sy * (lv["w"] / 2 - 0.25), D - 6.0)))
    return s


def _section_paths(cq, shape, plane):
    """Matplotlib Path list of the section of shape by the plane x = 0 ('YZ') or y = yc ('XZ', y)."""
    import numpy as np
    from matplotlib.path import Path as MPath
    if plane[0] == "YZ":
        wp = cq.Workplane("YZ")
        to2 = lambda v: (v.y, v.z)                                            # noqa: E731
    else:
        wp = cq.Workplane("XZ", origin=(0, plane[1], 0))
        to2 = lambda v: (v.x, v.z)                                            # noqa: E731
    sec = wp.add(cq.Shape.cast(shape)).section()
    out = []
    for f in sec.faces().vals():
        verts, codes = [], []
        for w in [f.outerWire()] + f.innerWires():
            ts = np.linspace(0, 1, 1200)
            pts = [to2(w.positionAt(t)) for t in ts]
            verts += pts + [pts[0]]
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(pts) - 1) + [MPath.CLOSEPOLY]
        out.append(MPath(verts, codes))
    return out


def image(cq, cqlib, render_mod, designs, meas, out_png):
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import PathPatch
    fig = plt.figure(figsize=(21, 13.5))
    w = np.array([0.62, -0.62, 0.48])
    w = w / np.linalg.norm(w)                                   # toward the viewer: front-right, from above
    h = np.cross([0.0, 0.0, 1.0], w)
    h = h / np.linalg.norm(h)
    iso = (h, np.cross(w, h), w)
    w2 = np.array([0.55, -0.55, -0.63])
    w2 = w2 / np.linalg.norm(w2)                                # from below, front-right
    h2 = np.cross([0.0, 0.0, 1.0], w2)
    h2 = h2 / np.linalg.norm(h2)
    below = (h2, np.cross(w2, h2), w2)
    for row, kind in enumerate(KINDS):
        d = designs[kind]
        parts = build(cq, d)
        body, line = parts[0][1], parts[1][1]
        lev = _lever_solid(cq, kind, d["bore"]["depth"]).val().wrapped
        T, C = [], []
        for shp, col in ((body, (0.30, 0.30, 0.32)), (line, WHITE)):    # body lightened so the shape reads
            tr = cqlib.mesh(shp, lin=0.01)
            T.append(np.array(tr))
            C.append(np.tile(np.array(col), (len(tr), 1)))
        T, C = np.concatenate(T), np.concatenate(C)
        for i, (vw, ttl) in enumerate(((iso, f"{d['cap_mpn']}, from above (line painted white)"),
                                       (below, "from below: bore, crush ribs"))):
            ax = fig.add_axes([0.01, 0.745 - row * 0.49 - i * 0.215, 0.2, 0.19])
            render_mod.draw_view(ax, T, C, vw, title=ttl, grid=False)
            ax.title.set_fontsize(8)
            ax.set_axis_off()
        for col, (plane, ttl, xl) in enumerate(((("YZ",), "section along the travel (x = 0)", "along the travel y (mm)"),
                                                (("XZ", d["ribs"]["y"][1]), f"section across the travel at the ribs "
                                                 f"(y = {d['ribs']['y'][1]:+.1f})", "across x (mm)"))):
            ax = fig.add_axes([0.235 + col * 0.225, 0.53 - row * 0.49, 0.21, 0.40])
            for pth in _section_paths(cq, lev, plane):
                ax.add_patch(PathPatch(pth, fc=GREY, ec="#555", lw=0.6, zorder=1))
            for pth in _section_paths(cq, body, plane):
                ax.add_patch(PathPatch(pth, fc="#2b2b2b", ec="k", lw=0.6, zorder=2, alpha=0.92))
            for pth in _section_paths(cq, line, plane):
                ax.add_patch(PathPatch(pth, fc="white", ec="#999", lw=0.5, zorder=3))
            ax.axhspan(-1.0 - 1.6, -1.0, color="#b9c4cf", zorder=0)            # the panel (1.6), cap 1.0 above it
            ax.annotate("panel face", (-7.8, -0.85), fontsize=7, color="#555")
            ax.set_xlim(-8.6, 8.6)
            ax.set_ylim(-3.0, 12.0)
            ax.set_aspect("equal")
            ax.grid(alpha=0.25)
            ax.set_title(f"{kind}: {ttl}\nlever (grey, datasheet) seated on the bore end", fontsize=9)
            ax.set_xlabel(xl, fontsize=8)
            ax.tick_params(labelsize=7)
        lv, b, r, w, m = d["lever"], d["bore"], d["ribs"], d["walls"], meas[kind]["measured"]
        rows = [
            ["lever thickness (across)", f"{lv['t']:.2f}" + (f" +-{lv['tol']:.2f}" if lv["tol"] else ""), f"bore {b['w_x']:.2f} (meas {m['bore_w_x']:.2f})",
             f"+{b['w_x'] - lv['t'] - lv['tol']:.2f} clear"],
            ["rib crest gap (prod. / tight / loose)", f"{lv['t']:.2f}",
             " / ".join(f"{designs[kind + '/' + f]['ribs']['crest_gap']:.2f}" for f in FITS),
             "interf. " + " / ".join(f"{INTERFERENCE[f]:.2f}" for f in FITS)],
            ["rib protrusion x width", "", f"{r['protrusion']:.2f} x {r['w']:.1f}", f"meas gap {m['rib_crest_gap']:.2f}"],
            ["width along travel: mouth / tip", f"{lever_width(kind, b['depth']):.2f} / {lv['tip_w']:.2f}",
             f"{b['len_mouth']:.2f} / {b['len_top']:.2f}", f"+{b['len_mouth'] - lever_width(kind, b['depth']):.2f} clear"],
            ["lever above the face; bore depth", f"{lv['top'] - FACE:.1f}", f"{b['depth']:.2f} (meas {m['bore_depth']:.2f})",
             f"gap {lv['top'] - FACE - b['depth']:.2f}"],
            ["depth : narrow width (JLC 3 : 1)", "", f"{b['depth_ratio']:.2f} : 1", "ok" if b["depth_ratio"] <= 3 else "OVER"],
            ["min wall along / across (1.2)", "", f"{w['min_y']:.2f} / {w['min_x']:.2f}",
             f"meas {m['min_wall_y']:.2f} / {m['min_wall_x']:.2f}"],
            ["roof / under groove (1.2 / 0.8)", "", f"{w['roof']:.2f} / {w['roof_under_groove']:.2f}",
             f"meas {m['roof']:.2f} / {m['roof_under_groove']:.2f}"],
        ]
        axt = fig.add_axes([0.685, 0.53 - row * 0.49, 0.305, 0.42])
        axt.set_axis_off()
        tb = axt.table(cellText=rows, colLabels=["", "lever (datasheet)", "cap bore", "result"], loc="center",
                       cellLoc="left", colWidths=[0.34, 0.16, 0.28, 0.22])
        tb.auto_set_font_size(False)
        tb.set_fontsize(8)
        tb.scale(1, 1.9)
        axt.set_title(f"{kind}: {lv['mpn']} - lever vs bore (mm)", fontsize=9)
    fig.suptitle("SH-101 printed slider caps (JLC3DP MJF PA11 black): one outside 16 x 10 x 11, full centre ridge 9.2, "
                 "line across; bores for the PTA3043 DP blade and the PTL30 lever, crush ribs", fontsize=12)
    fig.savefig(out_png, dpi=100)
    plt.close(fig)


# --------------------------------------------------------------------------------------------- main
def main():
    import cadquery as cq
    sys.path.insert(0, str(CQLIB))
    import cqlib
    import render as render_mod
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    img_dir = Path(args[0]) if args else ROOT / "mechanical" / "roland-copper" / "work" / "models3d" / "knobs"
    if "--image-only" in sys.argv:                          # redraw printed_caps.png from printed_caps.json
        report = json.loads(MEASURE_JSON.read_text())
        designs = {f"{k}/{f}": design(k, f) for k in KINDS for f in FITS}
        designs.update({k: design(k) for k in KINDS})
        image(cq, cqlib, render_mod, designs, report["models"], img_dir / "printed_caps.png")
        return
    img_dir.mkdir(parents=True, exist_ok=True)
    CAPS.mkdir(parents=True, exist_ok=True)
    report = {"generated_by": "panels/tools/printed_caps.py", "frame": __doc__.split("Frame")[1].split("The design")[0]
              .strip(), "jlc_rules": jlc_rules(), "models": {}, "stl": {}}
    designs = {}
    for kind in KINDS:
        for fit in FITS:
            d = design(kind, fit)
            designs[f"{kind}/{fit}"] = d
            parts = build(cq, d)
            stl = CAPS / stl_name(kind, fit)
            cq.Shape.cast(parts[0][1]).exportStl(str(stl), tolerance=0.005, angularTolerance=0.1, ascii=False)
            report["stl"][stl.name] = dict(stl_facts(stl), kind=kind, fit=fit, qty=QTY[kind][fit],
                                           marks=d["mark"]["dots"])
            if fit == "nominal":
                designs[kind] = d
                path = OUT_STEP / f"SH101_cap_{kind}.step"
                cqlib.write_step(parts, path, product=d["cap_mpn"])
                m = measure(cq, cqlib, path, d)
                report["models"][kind] = {"step": str(path.relative_to(ROOT)), "bytes": path.stat().st_size,
                                          "design": d, "measured": m}
                print(f"{kind}: {path.stat().st_size} B  {m}")
            print(f"  {stl.name}: {report['stl'][stl.name]}")
    MEASURE_JSON.write_text(json.dumps(report, indent=1) + "\n")
    image(cq, cqlib, render_mod, designs, report["models"], img_dir / "printed_caps.png")


if __name__ == "__main__":
    main()
