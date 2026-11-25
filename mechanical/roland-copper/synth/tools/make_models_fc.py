"""FreeCAD side of tools/make_models.py (run by `freecadcmd`; paths in env MM_SPEC / MM_RESULT).

For every part of the spec: build the solids (model frame: x, y up, z up from the top surface of the board), export a STEP, inject the colours
into the STEP text (the console export loses them), write the file, re-import it and check solid names / bounding boxes / lead sections.
Result JSON: {"parts": [{profile, ref, file, sha256, bytes, solids: [{name, rgb, bbox}], lead_sections: {pin name: [x, y]}}]} or {"error": ...}."""
import hashlib
import json
import math
import os
import sys
import traceback

import FreeCAD
import Import
import Part
from FreeCAD import Base

sys.path.insert(0, os.environ["MM_TOOLS"])
import make_models as mm  # noqa: E402

V = Base.Vector
Z_BOTTOM = mm.Z_BOTTOM
SECTION_Z = -1.0          # inside the board: every lead has its outline here


def cyl(r, h, x, y, z, d=(0, 0, 1)):
    return Part.makeCylinder(r, h, V(x, y, z), V(*d))


def place(shape, ox, oy, ang_deg):
    """rotate about z and move, BAKED into the geometry (a shape Location would be exported as an assembly placement)"""
    m = Base.Matrix()
    m.rotateZ(math.radians(ang_deg))
    m.move(V(ox, oy, 0))
    return shape.transformShape(m, True)       # copy=True bakes the transform into the geometry


def one_solid(sh, label):
    sh = sh.removeSplitter() if hasattr(sh, "removeSplitter") else sh
    if len(sh.Solids) != 1:
        raise RuntimeError(f"{label}: {len(sh.Solids)} solids instead of 1")
    return sh.Solids[0]


# ---------------------------------------------------------------------------------------------------------------- the parts
def build_pt10(part):
    P = part["params"]
    pins = {p["name"]: (p["x"], p["y"]) for p in part["pins"]}
    a, b, c = (part["pins"][i] for i in (0, 1, 2))          # lead 1, wiper 2, lead 3
    A, B, C = (a["x"], a["y"]), (b["x"], b["y"]), (c["x"], c["y"])
    M = ((A[0] + C[0]) / 2, (A[1] + C[1]) / 2)
    ux, uy = B[0] - M[0], B[1] - M[1]
    d = math.hypot(ux, uy)                                   # row -> wiper (5.05 / 10.1)
    ux, uy = ux / d, uy / d
    ang = math.degrees(math.atan2(uy, ux))                   # local x = towards the wiper, local y = along the row (y up frame, right handed)
    r = P["disc_d"] / 2
    z0, h = P["disc_z0"], P["disc_h"]
    disc = cyl(r, h, d / 2, 0, z0)
    block = Part.makeBox(d / 2 + P["block_back"], P["block_w"], P["block_h"], V(-P["block_back"], -P["block_w"] / 2, z0))
    body = one_solid(disc.fuse(block), "body")
    rotor = cyl(P["rotor_d"] / 2, P["rotor_top"] - (z0 + h - 0.4), d / 2, 0, z0 + h - 0.4)
    slot = Part.makeBox(0.9, P["rotor_d"] + 0.4, 1.0, V(d / 2 - 0.45, -(P["rotor_d"] + 0.4) / 2, z0 + h))
    rotor = one_solid(rotor.cut(slot), "rotor")
    body, rotor = place(body, M[0], M[1], ang), place(rotor, M[0], M[1], ang)
    out = [("body", body), ("rotor", rotor)]
    for p in part["pins"]:
        out.append((f"pin_{p['name']}", cyl(P["lead_d"] / 2, P["lead_top"] - Z_BOTTOM, p["x"], p["y"], Z_BOTTOM)))
    return out


def build_slide(part):
    P = part["params"]
    src = FreeCAD.newDocument("base")
    Import.insert(P["base_step"], src.Name)
    by = {o.Label: o.Shape.copy() for o in src.Objects if hasattr(o, "Shape") and not o.Shape.isNull() and o.Shape.Solids}
    for need in ("housing", "slider_plate", "actuator"):
        if need not in by:
            raise RuntimeError(f"base model has no solid {need}: {sorted(by)}")
    out = [("housing", by["housing"])]
    for name in ("slider_plate", "actuator"):       # throw to the ON end of the DPDT footprint (pads 3, 6 = footprint -y = model +y)
        sh = by[name]
        out.append((name, place(sh, 0, P["throw"], 0)))
    for p in part["pins"]:
        out.append((f"terminal_{p['name']}", Part.makeBox(P["lead_t"], P["lead_w"], P["lead_top"] - P["lead_bottom"],
                                                          V(p["x"] - P["lead_t"] / 2, p["y"] - P["lead_w"] / 2, P["lead_bottom"]))))
    FreeCAD.closeDocument(src.Name)
    return out


def build_lying(part):
    P = part["params"]
    a, b = part["pins"][0], part["pins"][1]
    ax, ay = b["x"] - a["x"], b["y"] - a["y"]
    s = math.hypot(ax, ay)
    ang = math.degrees(math.atan2(ay, ax))
    # local frame: x along the lead line, origin at the lead midpoint, can towards local sy * (0, 1)
    tx, ty = part["params"]["toward"]
    c, sn = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    sy = 1.0 if (-sn * tx + c * ty) >= 0 else -1.0           # local y axis in model coordinates is (-sin, cos)
    R, L, z = P["can_d"] / 2, P["can_l"], P["axis_z"]
    y0 = P["can_start"]

    def along(y_from, length, r):
        return Part.makeCylinder(r, length, V(0, sy * y_from, z), V(0, sy, 0))
    seal = along(y0, P["seal_l"], R - 0.15)
    sleeve = along(y0 + P["seal_l"], L - P["seal_l"] - P["cap_l"], R)
    cap = along(y0 + L - P["cap_l"], P["cap_l"], R - 0.35)
    shapes = [("seal", seal), ("sleeve", sleeve), ("cap", cap)]
    for k, sx in ((0, -s / 2), (1, s / 2)):
        r = P["lead_d"] / 2
        vert = Part.makeCylinder(r, P["lead_top"] - Z_BOTTOM, V(sx, 0, Z_BOTTOM))
        horiz = Part.makeCylinder(r, y0 + 0.4, V(sx, 0, z), V(0, sy, 0))
        ball = Part.makeSphere(r, V(sx, 0, z))
        lead = one_solid(vert.fuse(horiz).fuse(ball), f"lead_{k}")
        shapes.append((f"lead_{k + 1}", lead))
    mid = ((a["x"] + b["x"]) / 2, (a["y"] + b["y"]) / 2)
    return [(lab, place(sh, mid[0], mid[1], ang)) for lab, sh in shapes]


BUILDERS = {"piher_pt10": build_pt10, "slide_switch_dpdt": build_slide, "radial_lying": build_lying}


def colours_for(part, labels):
    kind, C = part["kind"], part["colours"]
    out = {}
    if kind == "slide_switch_dpdt":                              # colours of the source model by solid name (housing, slider_plate, actuator, terminal)
        src = mm.step_report(open(part["params"]["base_step"]).read())
        rgb = {n: src["styled"][bid] for n, bid in src["solids"].items()}
        for lab in labels:
            out[lab] = rgb["terminal_1" if lab.startswith("terminal_") else lab]
    elif kind == "piher_pt10":
        for lab in labels:
            out[lab] = C["pin"] if lab.startswith("pin_") else C[lab]
    else:
        for lab in labels:
            out[lab] = C["lead"] if lab.startswith("lead_") else C[lab]
    return out


def lead_sections(doc, labels_prefix, expected):
    """centre of the outline of every lead at z = SECTION_Z: {name: [x, y]}"""
    res = {}
    for o in doc.Objects:
        if not (hasattr(o, "Shape") and not o.Shape.isNull() and o.Shape.Solids):
            continue
        name = o.Label
        if not name.startswith(labels_prefix):
            continue
        ws = o.Shape.slice(V(0, 0, 1), SECTION_Z)
        if not ws:
            continue
        bb = ws[0].BoundBox
        for w in ws[1:]:
            bb.add(w.BoundBox)
        res[name] = [round((bb.XMin + bb.XMax) / 2, 4), round((bb.YMin + bb.YMax) / 2, 4)]
    return res


def process(part, outdir, step_date):
    labels_shapes = BUILDERS[part["kind"]](part)
    doc = FreeCAD.newDocument("m")
    objs = []
    for lab, sh in labels_shapes:
        o = doc.addObject("Part::Feature", lab)
        o.Label = lab
        o.Shape = sh
        objs.append(o)
    doc.recompute()
    raw = os.path.join(outdir, part["file"][:-5] + ".raw.step")
    Import.export(objs, raw)
    txt = open(raw).read()
    os.remove(raw)
    txt = mm.fix_header(mm.inject_colours(txt, colours_for(part, [l for l, _ in labels_shapes])))
    final = os.path.join(outdir, part["file"])
    open(final, "w").write(txt)
    FreeCAD.closeDocument(doc.Name)
    # ---- re-import check
    rep = mm.step_report(txt)
    if len(rep["solids"]) != len(labels_shapes) or rep["styled_items"] != len(labels_shapes) or len(rep["styled"]) != len(labels_shapes):
        raise RuntimeError(f"{part['ref']}: STEP has {len(rep['solids'])} solids, {rep['styled_items']} styled items, expected {len(labels_shapes)}")
    chk = FreeCAD.newDocument("chk")
    Import.insert(final, chk.Name)
    got = {}
    for o in chk.Objects:
        if hasattr(o, "Shape") and not o.Shape.isNull() and o.Shape.Solids and o.Label in dict(labels_shapes):
            got[o.Label] = o.Shape.BoundBox
    solids = []
    for lab, sh in labels_shapes:
        if lab not in got:
            raise RuntimeError(f"{part['ref']}: solid {lab} not found after re-import ({sorted(got)})")
        e, g = sh.BoundBox, got[lab]
        d = max(abs(e.XMin - g.XMin), abs(e.XMax - g.XMax), abs(e.YMin - g.YMin), abs(e.YMax - g.YMax), abs(e.ZMin - g.ZMin), abs(e.ZMax - g.ZMax))
        if d > 1e-3:
            raise RuntimeError(f"{part['ref']}: bbox of {lab} changed by {d:.4f} after the STEP round trip")
        rgb = rep["styled"][rep["solids"][lab]]
        solids.append({"name": lab, "rgb": [round(v, 4) for v in rgb],
                       "bbox": [round(v, 4) for v in (g.XMin, g.XMax, g.YMin, g.YMax, g.ZMin, g.ZMax)]})
    secs = lead_sections(chk, ("pin_", "terminal_", "lead_"), None)
    FreeCAD.closeDocument(chk.Name)
    lead_sec = {}
    for p in part["pins"]:
        for key in (f"pin_{p['name']}", f"terminal_{p['name']}"):
            if key in secs:
                lead_sec[p["name"]] = secs[key]
    if part["kind"] == "radial_lying":
        lead_sec = {p["name"]: secs[f"lead_{i + 1}"] for i, p in enumerate(part["pins"])}
    for p in part["pins"]:
        sx, sy = lead_sec[p["name"]]
        if math.hypot(sx - p["x"], sy - p["y"]) > 0.02:
            raise RuntimeError(f"{part['ref']}: lead {p['name']} section ({sx}, {sy}) is not at ({p['x']}, {p['y']})")
    data = open(final, "rb").read()
    return {"profile": part["profile"], "ref": part["ref"], "file": part["file"], "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "solids": solids, "lead_sections": lead_sec}


def main():
    spec = json.load(open(os.environ["MM_SPEC"]))
    res = {"parts": []}
    try:
        for part in spec["parts"]:
            res["parts"].append(process(part, spec["outdir"], spec["step_date"]))
            print("built", part["ref"], part["file"], flush=True)
    except Exception:
        res = {"error": traceback.format_exc()}
    json.dump(res, open(os.environ["MM_RESULT"], "w"), indent=1)


main()
