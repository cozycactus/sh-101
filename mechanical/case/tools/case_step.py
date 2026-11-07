"""STEP of the plywood parts of the sloped 4U case (Task 3). Aluminium bars are NOT included.

Run (cadquery is not in the project venv, so go through uv):
    uv run --offline --with cadquery python mechanical/case/tools/case_step.py [geometry.json] [out.step]

Reads out/geometry.json (written by case_geom.py; shapely is not available in the uv env).
Frame: the cheek plane of case_geom (x to the right, y up), z across the case.
  cheek A (outer face toward +z): z in [inner_w, inner_w + t]
  cheek B (mirror image):         z in [-t, 0]
  floor/back/plank span z in [0, inner_w]. Back wall part x grows to the right seen from
  outside (looking along -x, right = -z): part x = inner_w - z.
"""
from __future__ import annotations

import json
import math
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", category=FutureWarning)
import cadquery as cq  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "out"


def _cyl(x, y, z, r, h, dz):
    return cq.Solid.makeCylinder(r, h, cq.Vector(x, y, z), cq.Vector(0, 0, dz))


def build(doc):
    p = doc["params"]
    t = p["ply_t"]
    W = p["inner_w"]
    cheek = [tuple(q) for q in doc["cheek"]]
    x_front = cheek[0][0]
    x_back = cheek[1][0]
    dm = doc["dimensions_mm"]
    back_inner = dm["back_inner_x"]
    plank_inner = dm["plank_inner_x"]
    csk_screw = p["screw_csk_d"]

    def make_cheek(z0, outer_sign):
        """z0: lower z of the plate; outer_sign +1 -> outer face at z0+t, -1 -> outer face at z0."""
        body = cq.Workplane("XY").workplane(offset=z0).polyline(cheek).close().extrude(t).val()
        zo = z0 + t if outer_sign > 0 else z0
        cutters = []
        for x, y, d, kind in doc["cheek_holes"]:
            cutters.append(_cyl(x, y, z0 - 1, d / 2, t + 2, 1))
            if kind == "rail_m4":                  # M15: clearance hole, no countersink
                continue
            csk = csk_screw
            h = (csk - d) / 2                      # 90 deg countersink
            cutters.append(cq.Solid.makeCone(csk / 2 + 0.0, d / 2, h, cq.Vector(x, y, zo),
                                             cq.Vector(0, 0, -outer_sign)))
        for k in cutters:
            body = body.cut(k)
        return body

    cheek_a = make_cheek(W, +1)
    cheek_b = make_cheek(-t, -1)

    floor = cq.Workplane("XY").box(x_back - x_front, t, W, centered=False) \
        .translate((x_front, 0, 0)).val()
    for u, v, sd in doc["power_zone"]["holes"]:
        floor = floor.cut(cq.Solid.makeCylinder(sd / 2, 8.0, cq.Vector(x_front + u, t, v),
                                                cq.Vector(0, -1, 0)))

    back_h = doc["parts"][1]["h"]
    back = cq.Workplane("XY").box(t, back_h, W, centered=False).translate((back_inner, t, 0)).val()
    j = doc["dc_jack"]
    zj = W - j["x"]
    yj = t + j["y"]
    back = back.cut(cq.Solid.makeCylinder(j["hole_d"] / 2, t + 2, cq.Vector(back_inner - 1, yj, zj),
                                          cq.Vector(1, 0, 0)))
    back = back.cut(cq.Solid.makeCylinder(j["cb_d"] / 2, j["cb_depth"] + 1, cq.Vector(back_inner - 1, yj, zj),
                                          cq.Vector(1, 0, 0)))

    y_front = cheek[4][1]
    y_in = t + doc["parts"][2]["h"]
    plank = cq.Workplane("XY").polyline([(x_front, t), (plank_inner, t), (plank_inner, y_in),
                                         (x_front, y_front)]).close().extrude(W).val()

    parts = [("cheek_A", cheek_a), ("cheek_B", cheek_b), ("floor", floor), ("back_wall", back),
             ("front_plank", plank)]
    return parts


def main(argv):
    gj = Path(argv[1]) if len(argv) > 1 else OUT / "geometry.json"
    out = Path(argv[2]) if len(argv) > 2 else OUT / "case.step"
    doc = json.loads(gj.read_text())
    need = ["params", "cheek", "cheek_holes", "parts", "dc_jack", "power_zone", "dimensions_mm"]
    missing = [k for k in need if k not in doc]
    if missing:
        sys.exit(f"{gj}: missing keys {missing}; regenerate with case_geom.py")
    print("geometry.json date:", doc.get("date"), "mode:", doc["power_zone"].get("mode"))
    parts = build(doc)
    assy = cq.Assembly(name="sh101_case")
    for name, shp in parts:
        assy.add(cq.Workplane("XY").add(shp), name=name)
    out.parent.mkdir(parents=True, exist_ok=True)
    assy.save(str(out))
    for name, shp in parts:
        bb = shp.BoundingBox()
        print(f"{name}: volume {shp.Volume():.1f} mm3, bbox x {bb.xmin:.2f}..{bb.xmax:.2f} "
              f"y {bb.ymin:.2f}..{bb.ymax:.2f} z {bb.zmin:.2f}..{bb.zmax:.2f}")
    print("wrote", out)


if __name__ == "__main__":
    main(sys.argv)
