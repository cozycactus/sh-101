"""STEP models of the slider caps and knobs in panels/knobs.json, built from the manufacturers' drawings (no
manufacturer STEP was found: Davies Molding and Kilo International publish drawings only), then read back from disk,
measured and rendered next to the drawings.

Frames (all mm, +z up):
  * caps: origin on the slot axis at the cap's lowest point (1300-F: the boss bottom; 1300-A: the base); the cap length
    (= the slider travel direction) along y. Place at (lever x, lever y, lever_top - insert_depth).
  * knobs: origin on the bore axis at the knob underside; the white line points to +y; the set screw is on +x.
    Place at (shaft x, shaft y, panel face + knob_seat).

usage: <python with cadquery/OCP> panels/tools/knob_models.py DRAWINGS_DIR [OUT_IMG_DIR]
  DRAWINGS_DIR holds the drawing images (d1300-F.png, d1300-A.png, kilo-oej.png); writes
  lib/3dmodels/sh101_made/knobs/*.step, panels/knob_models.json and OUT_IMG_DIR/<name>.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "lib" / "3dmodels" / "sh101_made" / "knobs"
MEASURE_JSON = ROOT / "panels" / "knob_models.json"
CQLIB = ROOT / "mechanical" / "models3d" / "scripts"          # shared OCCT helpers (read_step, write_step, render)
BLACK, WHITE = (0.06, 0.06, 0.06), (0.95, 0.95, 0.95)

KNOBS = json.loads((ROOT / "panels" / "knobs.json").read_text())


def entry(key):
    """knobs.json entry of a model built here: the Davies caps are the printed caps' 'fallback' since panel Task 7
    (the printed caps themselves: panels/tools/printed_caps.py)."""
    e = KNOBS[key]
    return e.get("fallback", e)


# --------------------------------------------------------------------------------------------- builders
def _c(cq, wp):
    """OCC shape of a workplane result, always as a compound (keeps the XCAF colour on read-back)."""
    return cq.Compound.makeCompound([s for s in wp.vals()]).wrapped


def cap_1300f(cq):
    """Davies 1300-F: 16 x 10, body 8 tall on a 3 mm boss split across the middle (11 overall), molded slot 3.8 x 1.6,
    8 deep from the boss bottom, white line across the top at mid-length. Not dimensioned (traced from the 2:1 side and
    bottom views): end walls 0.9 wide x 3.0 tall, roof 2.7 above the base out to +-4.8, concave flanks up to a
    3.2-wide top with a 1.0 x 0.8 notch, boss 5.8 x 3.6 with a 0.8 split; the hollow underside is not modelled."""
    L, W, HB, BOSS = 16.0, 10.0, 8.0, 3.0
    prof = (cq.Workplane("YZ").moveTo(-L / 2, 0).lineTo(-L / 2, 3.0).lineTo(-7.1, 3.0).lineTo(-7.1, 2.7)
            .lineTo(-4.8, 2.7)
            .spline([(-3.2, 3.4), (-2.2, 5.0), (-1.6, HB)], includeCurrent=True)
            .lineTo(-0.5, HB).lineTo(-0.5, HB - 0.8).lineTo(0.5, HB - 0.8).lineTo(0.5, HB).lineTo(1.6, HB)
            .spline([(2.2, 5.0), (3.2, 3.4), (4.8, 2.7)], includeCurrent=True)
            .lineTo(7.1, 2.7).lineTo(7.1, 3.0).lineTo(L / 2, 3.0).lineTo(L / 2, 0).close().extrude(W / 2, both=True))
    body = prof.translate((0, 0, BOSS))
    boss = (cq.Workplane("XY").box(3.6, 5.8, BOSS, centered=(True, True, False))
            .cut(cq.Workplane("XY").box(3.6, 0.8, BOSS, centered=(True, True, False))))
    body = body.union(boss)
    slot = cq.Workplane("XY").box(1.6, 3.8, 8.0, centered=(True, True, False))
    body = body.cut(slot)
    line = cq.Workplane("XY").box(W, 1.0, 0.8, centered=(True, True, False)).translate((0, 0, BOSS + HB - 0.8))
    return [("body", _c(cq, body), BLACK), ("line", _c(cq, line), WHITE)]


def cap_1300a(cq):
    """Davies 1300-A: tapered block 11 wide at the base, 4 at the top, 10 tall, 14 long; shaft approx. 6 x 2.2, 9 deep;
    white line along the top and down both end faces (drawing: 'on top & sides')."""
    L, B, T, H = 14.0, 11.0, 4.0, 10.0
    body = (cq.Workplane("XZ").polyline([(-B / 2, 0), (B / 2, 0), (T / 2, H), (-T / 2, H)]).close()
            .extrude(L / 2, both=True))
    gw, gd = 1.0, 0.5
    top_g = cq.Workplane("XY").box(gw, L, gd, centered=(True, True, False)).translate((0, 0, H - gd))
    end_g = [cq.Workplane("XY").box(gw, gd, H, centered=(True, False, False)).translate((0, s * (L / 2) - (gd if s > 0 else 0), 0))
             for s in (1, -1)]
    groove = top_g.union(end_g[0]).union(end_g[1])
    body = body.cut(groove)
    slot = cq.Workplane("XY").box(2.2, 6.0, 9.0, centered=(True, True, False))
    body = body.cut(slot)
    line = groove.intersect(cq.Workplane("XZ").polyline([(-B / 2, 0), (B / 2, 0), (T / 2, H), (-T / 2, H)]).close()
                            .extrude(L / 2, both=True))
    return [("body", _c(cq, body), BLACK), ("line", _c(cq, line), WHITE)]


def knob_oej50(cq, bore):
    """Kilo OEJL-50: dia .500 x .625, bore `bore` .510 deep, counterbore .375 x .157, 6-32 set screw .285 above the
    underside, white line on top. Not dimensioned (assumed from the drawing): the plain base ring dia 11.9 x 2.0 under
    the diamond-knurled body (knurl not modelled), 0.4 top chamfer, line 0.8 wide x 0.3 deep."""
    D, H = 12.7, 15.88
    ring_d, ring_h = 11.9, 2.0
    body = (cq.Workplane("XY").circle(D / 2).extrude(H - ring_h).translate((0, 0, ring_h))
            .faces(">Z").edges().chamfer(0.4))
    body = body.union(cq.Workplane("XY").circle(ring_d / 2).extrude(ring_h))
    body = body.cut(cq.Workplane("XY").circle(bore / 2).extrude(12.95))
    body = body.cut(cq.Workplane("XY").circle(9.53 / 2).extrude(3.99))
    screw = cq.Workplane("YZ").circle(3.5 / 2).extrude(D).translate((0, 0, 7.24))
    body = body.cut(screw)
    groove = cq.Workplane("XY").box(0.8, 5.8 - 1.2, 0.3, centered=(True, False, False)).translate((0, 1.2, H - 0.3))
    body = body.cut(groove)
    return [("body", _c(cq, body), BLACK), ("line", _c(cq, groove), WHITE)]


MODELS = {
    "Davies_1300-F": ("slider_cap", cap_1300f),
    "Davies_1300-A": ("slider_cap_ptl", cap_1300a),
    "Kilo_OEJL-50-4-6": ("knob_rotary", lambda cq: knob_oej50(cq, KNOBS["knob_rotary"]["bore"])),
    "Kilo_OEJL-50-4-7": ("knob_tune", lambda cq: knob_oej50(cq, KNOBS["knob_tune"]["bore"])),
}


# --------------------------------------------------------------------------------------------- measuring
def _inside(solid, p):
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN
    from OCP.gp import gp_Pnt
    c = BRepClass3d_SolidClassifier(solid, gp_Pnt(*p), 1e-6)
    return c.State() == TopAbs_IN


def _first_in(solid, p0, d, stop, step=0.005):
    """Distance from p0 along d to the first point inside the material (None if none before `stop`)."""
    t = 0.0
    while t <= stop:
        if _inside(solid, (p0[0] + d[0] * t, p0[1] + d[1] * t, p0[2] + d[2] * t)):
            return round(t, 3)
        t += step
    return None


def measure(name, step_path, cqlib):
    parts = cqlib.read_step(step_path)
    body = [p["solid"] for p in parts if p["color"] and max(p["color"]) < 0.5][0]
    whites = [p["solid"] for p in parts if p["color"] and min(p["color"]) > 0.5]
    x0, y0, z0, x1, y1, z1 = cqlib.bbox(body)
    m = {"length_y": round(y1 - y0, 3), "width_x": round(x1 - x0, 3), "height": round(z1 - z0, 3), "z_min": round(z0, 3)}
    if name.startswith("Davies"):
        m["slot_depth"] = _first_in(body, (0, 0, 0.002), (0, 0, 1), 12)
        m["slot_len"] = round(2 * _first_in(body, (0, 0, 1.0), (0, 1, 0), 5), 3)
        m["slot_w"] = round(2 * _first_in(body, (0, 1.2, 1.0), (1, 0, 0), 3), 3)
        if name.endswith("1300-F"):
            m["boss_h"] = _first_in(body, (4.5, 7.5, 0.002), (0, 0, 1), 6)
        else:
            m["top_w"] = round(2 * (5.0 - _first_in(body, (5.0, 2.0, 9.99), (-1, 0, 0), 5)), 3)
    else:
        m["dia"] = m["width_x"]
        m["bore_depth"] = _first_in(body, (0, 0, 0.002), (0, 0, 1), 16)
        m["bore"] = round(2 * _first_in(body, (0, 0, 8.0), (0, -1, 0), 4), 3)
        m["cb_d"] = round(2 * _first_in(body, (0, 0, 1.0), (0, -1, 0), 6), 3)
        m["cb_depth"] = _first_in(body, (0, -4.0, 0.002), (0, 0, 1), 6)
        r = 4.5
        zs = [z / 100 for z in range(400, 1100)]
        holes = [z for z in zs if not _inside(body, (r, 0, z))]
        m["setscrew_h"] = round((min(holes) + max(holes)) / 2, 3) if holes else None
        m["setscrew_d"] = round(max(holes) - min(holes) + 0.01, 3) if holes else None
    if whites:
        wx0, wy0, wz0, wx1, wy1, wz1 = cqlib.bbox(whites[0])
        m["line_bbox"] = [round(v, 3) for v in (wx0, wy0, wz0, wx1, wy1, wz1)]
    return m


EXPECT = {   # datasheet value per measured key (None = not in the drawing)
    "Davies_1300-F": {"length_y": 16.0, "width_x": 10.0, "height": 11.0, "slot_depth": 8.0, "slot_len": 3.8, "slot_w": 1.6,
                      "boss_h": 3.0},
    "Davies_1300-A": {"length_y": 14.0, "width_x": 11.0, "height": 10.0, "slot_depth": 9.0, "slot_len": 6.0,
                      "slot_w": 2.2, "top_w": 4.0},
    "Kilo_OEJL-50-4-6": {"dia": 12.7, "height": 15.88, "bore_depth": 12.954, "bore": 3.175, "cb_d": 9.525, "cb_depth": 3.988,
                         "setscrew_h": 7.239},
    "Kilo_OEJL-50-4-7": {"dia": 12.7, "height": 15.88, "bore_depth": 12.954, "bore": 6.033, "cb_d": 9.525, "cb_depth": 3.988,
                         "setscrew_h": 7.239},
}


# --------------------------------------------------------------------------------------------- rendering
def render(name, step_path, drawing_png, out_png, table, render_mod):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image
    T, C, _ = render_mod.load_tris(step_path, lin=0.02)
    views = ["top (from +z)", "front (from -y)", "side (from +x)", "bottom (from -z)"]
    fig = plt.figure(figsize=(20, 9.5))
    ax0 = fig.add_axes([0.0, 0.30, 0.42, 0.68])
    ax0.imshow(Image.open(drawing_png))
    ax0.set_axis_off()
    ax0.set_title("drawing (manufacturer)", fontsize=10)
    for i, vn in enumerate(views):
        ax = fig.add_axes([0.45 + (i % 2) * 0.28, 0.52 - (i // 2) * 0.47, 0.25, 0.40])
        render_mod.draw_view(ax, T, C, render_mod.VIEWS[vn], title="STEP read back - " + vn)
    axt = fig.add_axes([0.01, 0.01, 0.42, 0.26])
    axt.set_axis_off()
    rows = [[k, "-" if e is None else f"{e:.3f}", f"{v:.3f}", "-" if e is None else f"{v - e:+.3f}"] for k, e, v in table]
    tb = axt.table(cellText=rows, colLabels=["feature", "drawing", "STEP", "diff"], loc="upper left", cellLoc="right")
    tb.auto_set_font_size(False)
    tb.set_fontsize(9)
    fig.suptitle(f"{name} - drawing vs STEP model (read back from disk)", fontsize=12, y=0.995)
    fig.savefig(out_png, dpi=90)
    plt.close(fig)


def main():
    import cadquery as cq
    sys.path.insert(0, str(CQLIB))
    import cqlib
    import render as render_mod
    drawings = Path(sys.argv[1])
    img_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "mechanical" / "roland-copper" / "work" / "models3d" / "knobs"
    OUT.mkdir(parents=True, exist_ok=True)
    img_dir.mkdir(parents=True, exist_ok=True)
    report = {"generated_by": "panels/tools/knob_models.py", "frames": __doc__.split("Frames")[1].split("usage")[0].strip(),
              "models": {}}
    for name, (key, build) in MODELS.items():
        path = OUT / f"{name}.step"
        cqlib.write_step(build(cq), path, product=entry(key)["mpn"])
        m = measure(name, path, cqlib)
        exp = EXPECT[name]
        table = [(k, exp.get(k), m[k]) for k in exp]
        worst = max(abs(v - e) for _, e, v in table if e is not None)
        report["models"][name] = {"knobs_json_key": key, "mpn": entry(key)["mpn"], "step": str(path.relative_to(ROOT)),
                                  "bytes": path.stat().st_size, "measured": m,
                                  "table": [{"feature": k, "drawing": e, "step": v,
                                             "diff": None if e is None else round(v - e, 3)} for k, e, v in table],
                                  "max_abs_diff": round(worst, 3), "drawing": entry(key)["drawing"]}
        dpng = drawings / {"Davies_1300-F": "d1300-F.png", "Davies_1300-A": "d1300-A.png"}.get(name, "kilo-oej.png")
        render(name, path, dpng, img_dir / f"{name}.png", table, render_mod)
        print(f"{name}: {path.stat().st_size} B, max |diff| {worst:.3f}  {m}")
    MEASURE_JSON.write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
