"""SH-101 'orig' pair in Blender: control orig (052H398-1) and synth orig (052H398-2) stacked on each other.

The synth board is rotated 180 deg about the horizontal axis (copper sides face each other); the fold constant c is the
mean of (y_control + y_synth) over the 51 ribbon contacts, so the ribbon rows coincide.  Everything comes from the
measured data (page 8 of the service manual, Roland mm): outlines are ESTIMATES (the board edge is not drawn on the scan),
ribbon pad centres are +-0.5 mm, mounting-hole diameters are estimates.

Run (after prep_pair_textures.py):
  /Applications/Blender.app/Contents/MacOS/Blender -b --python mechanical/blender/build_pair_orig.py
Writes SH-101-orig-pair.blend, SH-101-orig-pair-*.png, SH-101-orig-pair-numbers.json next to this file.

Fold mode (Task S-2b; after `python -m sc.fold` in mechanical/roland-copper/synth):
  /Applications/Blender.app/Contents/MacOS/Blender -b --python mechanical/blender/build_pair_orig.py -- --fold
The synth board is folded "like a book" under the control board with the fold sum K and the gap g of
data/pair-fold.json (not the pad-row constant c), the six TE A9AAT ribbons are drawn as flat strips along their loop
round the spine, the shared standoffs of data/pair-standoffs.json go through both boards (new holes, hex standoffs,
ISO 7380 heads).  Writes SH-101-orig-pair-fold.blend, SH-101-orig-pair-fold-*.png and
SH-101-orig-pair-fold-numbers.json; the default outputs above are not touched.
"""
import json
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
SYN = os.path.join(ROOT, "mechanical", "roland-copper", "synth")
TEX = os.path.join(HERE, "pair-textures")
FOLD = "--fold" in (sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
T = 1.6          # board thickness, mm
GAP = 12.0       # distance between facing copper surfaces (as in the existing sandwich; illustrative)
PIN_UP, PIN_DN = 2.5, 2.0   # pin stubs beyond the outer faces


def load(p):
    return json.load(open(os.path.join(SYN, p), encoding="utf-8"))


so = load("data/outline_mm.json")
co = load("data/control/outline_mm.json")
pair = load("data/control/pair_mm.json")
boxes = json.load(open(os.path.join(TEX, "boxes.json")))

# ---------- numbers: fold constant and residuals ----------
cts = pair["contacts"]
ci = [c["ctrl_pad_mm"][1] + c["synth_pad_mm"][1] for c in cts]
C = sum(ci) / len(ci)
res = []
for c, v in zip(cts, ci):
    dx = c["synth_pad_mm"][0] - c["ctrl_pad_mm"][0]
    dy = C - v          # y of the flipped synth pad minus y of the control pad (= C - y_s - y_c)
    res.append((c["roland_no"], dx, dy, math.hypot(dx, dy)))
rad = sorted(r[3] for r in res)
numbers = {
    "fold_constant_c_mm": C,
    "contacts": len(res),
    "dx_mm": {"mean": sum(r[1] for r in res) / len(res), "max_abs": max(abs(r[1]) for r in res)},
    "dy_mm": {"mean": sum(r[2] for r in res) / len(res), "max_abs": max(abs(r[2]) for r in res)},
    "radial_mm": {"median": rad[len(rad) // 2], "p95": rad[int(0.95 * (len(rad) - 1))], "max": rad[-1]},
    "per_contact": [{"no": r[0], "dx": round(r[1], 3), "dy": round(r[2], 3)} for r in res],
}


PF = PS = None
if FOLD:
    PF = load("data/pair-fold.json")
    PS = load("data/pair-standoffs.json")
    numbers = {"mode": "fold (Task S-2b)", "pad_row_constant_c_mm": C, "K_mm": PF["fold"]["K_mm"],
               "g_mm": PF["fold"]["g_mm"]}
    C = PF["fold"]["K_mm"]          # fold sum: synth (x, y) -> (x, K - y)
    GAP = PF["fold"]["g_mm"]
    T = PF["fold"]["board_t_mm"]


def flipped(x, y):
    return x, C - y


def nearest(pt, pts):
    best = (1e9, None)
    for i, q in pts:
        d = math.hypot(pt[0] - q[0], pt[1] - q[1])
        if d < best[0]:
            best = (d, i)
    return best


s_holes = [(h["id"], h["xy_mm"], h.get("d_mm", 3.2)) for h in so["mounting_holes"]]
c_holes = [(h["id"], h["xy_mm"], h.get("d_mm", 3.2)) for h in co["mounting_holes"]]
hole_rows = []
for hid, xy, d in s_holes:
    fx, fy = flipped(*xy)
    dist, cid = nearest((fx, fy), [(i, p) for i, p, _ in c_holes])
    hole_rows.append({"synth": hid, "xy_flipped_mm": [round(fx, 3), round(fy, 3)], "nearest_control": cid, "dist_mm": round(dist, 2)})
numbers["synth_holes_after_flip"] = hole_rows
# fold constant that would make the mounting columns coincide (pairs with equal x within 0.5 mm)
col = []
for hid, xy, d in s_holes:
    for cid, cxy, _ in c_holes:
        if abs(xy[0] - cxy[0]) < 0.5:
            col.append((hid, cid, xy[1] + cxy[1]))
numbers["mount_column_sums"] = [{"synth": a, "control": b, "y_sum_mm": round(s, 2)} for a, b, s in col]
if col:
    numbers["mount_columns_c_mean"] = sum(s for _, _, s in col) / len(col)

# ---------- Blender helpers ----------
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 0.001   # 1 Blender unit = 1 mm


def coll(name):
    c = bpy.data.collections.new(name)
    scene.collection.children.link(c)
    return c


COL_BOARDS, COL_HW, COL_XRAY = coll("boards"), coll("hardware"), coll("xray")


def mat(name, color, metallic=0.0, rough=0.5, emit=None, alpha=1.0, strength=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Roughness"].default_value = rough
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = strength
    if alpha < 1.0:
        b.inputs["Alpha"].default_value = alpha
        m.surface_render_method = "BLENDED"
    return m


M_MASK = mat("soldermask", (0.02, 0.22, 0.06), rough=0.45)
M_COPPER = mat("copper", (0.8, 0.42, 0.18), metallic=1.0, rough=0.3)
M_GOLD = mat("gold", (1.0, 0.72, 0.18), metallic=1.0, rough=0.25)
M_PLASTIC = mat("plastic", (0.03, 0.03, 0.035), rough=0.6)
M_STEEL = mat("steel", (0.7, 0.72, 0.75), metallic=1.0, rough=0.35)


def tex_material(name, path):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    t = nt.nodes.new("ShaderNodeTexImage")
    t.image = bpy.data.images.load(path)
    t.image.colorspace_settings.name = "sRGB"
    nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.6
    return m


def polygon_clean(p):
    out = []
    for x, y in p:
        if not out or abs(out[-1][0] - x) + abs(out[-1][1] - y) > 1e-6:
            out.append((x, y))
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) + abs(out[0][1] - out[-1][1]) < 1e-6:
        out.pop()
    return out


def make_board(name, poly, holes, box, tex_path):
    """Board in its own frame: X = x_mm, Y = -y_mm, Z in [0, T]; component side (scan texture) on top."""
    poly = polygon_clean(poly)
    bm = bmesh.new()
    verts = [bm.verts.new((x, -y, 0.0)) for x, y in poly]
    face = bm.faces.new(verts)
    bm.normal_update()
    if face.normal.z < 0:
        face.normal_flip()
    ret = bmesh.ops.extrude_face_region(bm, geom=[face])
    nv = [e for e in ret["geom"] if isinstance(e, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=(0, 0, T), verts=nv)
    bm.normal_update()
    uv = bm.loops.layers.uv.new("uv")
    x0, x1, ymin, ymax = box["x0"], box["x1"], -box["y1"], -box["y0"]
    for f in bm.faces:
        f.material_index = 1 if f.normal.z > 0.9 else 0
        for lp in f.loops:
            co_ = lp.vert.co
            lp[uv].uv = ((co_.x - x0) / (x1 - x0), (co_.y - ymin) / (ymax - ymin))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    COL_BOARDS.objects.link(ob)
    me.materials.append(M_MASK)
    me.materials.append(tex_material(name + "-scan", tex_path))
    # holes
    bpy.context.view_layer.objects.active = ob
    for hid, xy, d in holes:
        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=d / 2, depth=T + 4, location=(xy[0], -xy[1], T / 2))
        cyl = bpy.context.active_object
        mod = ob.modifiers.new("hole-" + hid, "BOOLEAN")
        mod.operation = "DIFFERENCE"
        mod.solver = "EXACT"
        mod.object = cyl
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.modifier_apply(modifier=mod.name)
        bpy.data.objects.remove(cyl, do_unlink=True)
    return ob


c_holes_b, s_holes_b = list(c_holes), list(s_holes)
if FOLD:
    for st in PS["standoffs"]:
        c_holes_b.append((st["id"], st["control_xy_mm"], st["drill_mm"]))
        s_holes_b.append((st["id"], st["synth_xy_mm"], st["drill_mm"]))
control = make_board("control-orig", co["edge"]["polygon_mm"], c_holes_b, boxes["control"], os.path.join(TEX, "control.png"))
control.location = (0, 0, GAP)
synth = make_board("synth-orig", so["edge"]["polygon_mm"], s_holes_b, boxes["synth"], os.path.join(TEX, "synth.png"))
synth.rotation_euler = (math.pi, 0, 0)
synth.location = (0, -C, 0)   # final Y = y_synth - C; top (copper side after the turn) at z = 0

# ---------- pads, pins, spacers ----------
GROUP_COL = {
    "control_1_12": (0.95, 0.2, 0.2), "control_42_48": (0.95, 0.65, 0.1), "control_57_61": (0.85, 0.9, 0.1),
    "control_62_69": (0.2, 0.8, 0.3), "control_74_82": (0.2, 0.6, 0.95), "control_83_92": (0.7, 0.35, 0.95),
}
M_GROUP = {k: mat("grp-" + k, v, metallic=0.2, rough=0.4, emit=v, strength=1.5) for k, v in GROUP_COL.items()}


def cyl(name, r, z0, z1, xy, material, collection, verts=24):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=z1 - z0, location=(xy[0], xy[1], (z0 + z1) / 2))
    o = bpy.context.active_object
    o.name = name
    for c in o.users_collection:
        c.objects.unlink(o)
    collection.objects.link(o)
    o.data.materials.append(material)
    return o


if not FOLD:
    pins = []
    for c in cts:
        xc, yc = c["ctrl_pad_mm"]
        xs, ys = c["synth_pad_mm"]
        g = c["group"]
        # copper pads on the facing surfaces at their own measured positions
        cyl("padC%d" % c["roland_no"], 0.95, GAP - 0.06, GAP, (xc, -yc), M_COPPER, COL_HW)
        cyl("padS%d" % c["roland_no"], 0.95, 0.0, 0.06, (xs, ys - C), M_COPPER, COL_HW)
        pins.append(cyl("pin%d" % c["roland_no"], 0.4, -PIN_DN - T, GAP + T + PIN_UP, (xc, -yc), M_GROUP[g], COL_HW, verts=12))
    # plastic spacers (like a header body) under each ribbon group
    groups = {}
    for c in cts:
        groups.setdefault(c["group"], []).append(c)
    for g, lst in groups.items():
        xs = [c["ctrl_pad_mm"][0] for c in lst]
        y = -sum(c["ctrl_pad_mm"][1] for c in lst) / len(lst)
        x0, x1 = min(xs) - 1.5, max(xs) + 1.5
        bpy.ops.mesh.primitive_cube_add(location=((x0 + x1) / 2, y, GAP / 2), scale=((x1 - x0) / 2, 1.25, 1.2))
        o = bpy.context.active_object
        o.name = "spacer-" + g
        for cc in o.users_collection:
            cc.objects.unlink(o)
        COL_HW.objects.link(o)
        o.data.materials.append(M_PLASTIC)

    # standoffs where mounting holes coincide after the flip (<= 1.0 mm), markers elsewhere
    M_OK = mat("hole-ok", (0.1, 0.9, 0.2), emit=(0.1, 0.9, 0.2), strength=2.0)
    M_NEAR = mat("hole-near", (1.0, 0.6, 0.1), emit=(1.0, 0.6, 0.1), strength=2.0)
    M_FAR = mat("hole-far", (1.0, 0.15, 0.15), emit=(1.0, 0.15, 0.15), strength=2.0)
    for row in hole_rows:
        fx, fy = row["xy_flipped_mm"]
        d = row["dist_mm"]
        m = M_OK if d <= 1.0 else (M_NEAR if d <= 5.0 else M_FAR)
        if d <= 1.0:
            cyl("standoff-" + row["synth"], 2.5, 0.0, GAP, (fx, -fy), M_STEEL, COL_HW, verts=6)
        # ring marker for the synth hole (seen from above through the stack in the x-ray view)
        bpy.ops.mesh.primitive_torus_add(major_radius=3.2, minor_radius=0.35, location=(fx, -fy, GAP + T + 1.0))
        t = bpy.context.active_object
        t.name = "mark-synth-" + row["synth"]
        for cc in t.users_collection:
            cc.objects.unlink(t)
        COL_XRAY.objects.link(t)
        t.data.materials.append(m)
    for hid, xy, d in c_holes:
        near, sid = nearest(xy, [(r["synth"], (r["xy_flipped_mm"][0], r["xy_flipped_mm"][1])) for r in hole_rows])
        m = M_OK if near <= 1.0 else (M_NEAR if near <= 5.0 else M_FAR)
        bpy.ops.mesh.primitive_torus_add(major_radius=2.0, minor_radius=0.3, location=(xy[0], -xy[1], GAP + T + 1.0))
        t = bpy.context.active_object
        t.name = "mark-control-" + hid
        for cc in t.users_collection:
            cc.objects.unlink(t)
        COL_XRAY.objects.link(t)
        t.data.materials.append(m)



# outlines as emissive tubes (x-ray view)
def outline_curve(name, poly, flipped_, z, color):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = 0.45
    cu.bevel_resolution = 2
    sp = cu.splines.new("POLY")
    pts = polygon_clean(poly)
    sp.points.add(len(pts) - 1)
    for i, (x, y) in enumerate(pts):
        if flipped_:
            y = C - y
        sp.points[i].co = (x, -y, z, 1)
    sp.use_cyclic_u = True
    o = bpy.data.objects.new(name, cu)
    COL_XRAY.objects.link(o)
    cu.materials.append(mat(name + "-m", color, emit=color, strength=3.0))
    return o


outline_curve("ol-control", co["edge"]["polygon_mm"], False, GAP + T + 0.6, (0.2, 0.55, 1.0))
outline_curve("ol-synth", so["edge"]["polygon_mm"], True, GAP + T + 0.6, (1.0, 0.55, 0.15))

# ---------- lights, world, cameras ----------
world = bpy.data.worlds.new("w")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.055, 0.065, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.0
scene.world = world
for name, loc, energy in (("sun", (150, -300, 400), 3.0),):
    ld = bpy.data.lights.new(name, "SUN")
    ld.energy = energy
    lo = bpy.data.objects.new(name, ld)
    lo.rotation_euler = (math.radians(40), math.radians(10), math.radians(25))
    scene.collection.objects.link(lo)
ld = bpy.data.lights.new("fill", "AREA")
ld.energy = 3e5
ld.size = 400
lo = bpy.data.objects.new("fill", ld)
lo.location = (300, -150, 300)
lo.rotation_euler = (math.radians(20), 0, 0)
scene.collection.objects.link(lo)

try:
    scene.render.engine = "BLENDER_EEVEE"
except TypeError:
    scene.render.engine = "BLENDER_WORKBENCH"
scene.render.film_transparent = False
scene.render.image_settings.file_format = "PNG"


def camera(name, loc, target, ortho=None, lens=35):
    cd = bpy.data.cameras.new(name)
    if ortho:
        cd.type = "ORTHO"
        cd.ortho_scale = ortho
    else:
        cd.lens = lens
    cd.clip_end = 5000
    co_ = bpy.data.objects.new(name, cd)
    scene.collection.objects.link(co_)
    co_.location = loc
    d = Vector(target) - Vector(loc)
    co_.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return co_


def vis(boards=True, hw=True, xray=False):
    COL_BOARDS.hide_render = not boards
    COL_HW.hide_render = not hw
    COL_XRAY.hide_render = not xray


def shot(cam, path, w, h):
    scene.camera = cam
    scene.render.resolution_x, scene.render.resolution_y = w, h
    scene.render.filepath = os.path.join(HERE, path)
    bpy.ops.render.render(write_still=True)


def fold_scene():
    """Task S-2b: ribbons round the spine, shared standoffs, cameras for the fold."""
    M_RIB = mat("ribbon", (0.92, 0.92, 0.88), rough=0.55)
    M_TAB = mat("tin", (0.75, 0.75, 0.78), metallic=1.0, rough=0.3)
    M_HEAD = mat("black-screw", (0.02, 0.02, 0.02), metallic=0.6, rough=0.4)
    M_BRASS = mat("brass", (0.85, 0.65, 0.25), metallic=1.0, rough=0.3)
    COL_RIB = coll("ribbons")
    out = {"ribbons": [], "standoffs": []}
    for r in PF["ribbons"]:
        x0, x1 = r["x_span_fold_mm"]
        pts = r["path_yz_nominal_mm"]
        me = bpy.data.meshes.new("ribbon-" + r["group"])
        verts = []
        for y, z in pts:
            verts += [(x0, -y, z), (x1, -y, z)]
        faces = [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(len(pts) - 1)]
        me.from_pydata(verts, [], faces)
        me.update()
        ob = bpy.data.objects.new("ribbon-" + r["group"], me)
        COL_RIB.objects.link(ob)
        me.materials.append(M_RIB)
        sol = ob.modifiers.new("thickness", "SOLIDIFY")
        sol.thickness = 0.178
        sol.offset = 0.0
        # centre line as a curve (the loop itself)
        cu = bpy.data.curves.new("axis-" + r["group"], "CURVE")
        cu.dimensions = "3D"
        sp = cu.splines.new("POLY")
        sp.points.add(len(pts) - 1)
        for i, (y, z) in enumerate(pts):
            sp.points[i].co = ((x0 + x1) / 2, -y, z, 1)
        COL_RIB.objects.link(bpy.data.objects.new("axis-" + r["group"], cu))
        # tinned tabs through both boards at the conductor positions
        yc = pts[0][0]
        ysf = pts[-1][0]
        for side, y, zt, zb in (("control", yc, GAP + T + 0.2, GAP - 1.0), ("synth", ysf, 1.0, -T - 0.2)):
            for i, x in enumerate(r["conductor_x_mm"][side]):
                bpy.ops.mesh.primitive_cube_add(location=(x, -y, (zt + zb) / 2), scale=(1.27 / 2, 0.06, (zt - zb) / 2))
                o = bpy.context.active_object
                o.name = "tab-%s-%s-%d" % (r["group"], side, i)
                for cc in o.users_collection:
                    cc.objects.unlink(o)
                COL_RIB.objects.link(o)
                o.data.materials.append(M_TAB)
        L = 0.0
        for (ya, za), (yb, zb) in zip(pts, pts[1:]):
            L += math.hypot(yb - ya, zb - za)
        out["ribbons"].append({"group": r["group"], "mpn": r["mpn"], "drawn_length_mm": round(L, 2),
                               "nominal_mm": r["length_mm"], "x_span_mm": [x0, x1]})
    for st in PS["standoffs"]:
        x, y = st["control_xy_mm"]
        cyl("standoff-" + st["id"], 5.5 / math.sqrt(3), 0.0, GAP, (x, -y), M_BRASS, COL_HW, verts=6)
        cyl("head-top-" + st["id"], 2.85, GAP + T, GAP + T + 1.65, (x, -y), M_HEAD, COL_HW, verts=32)
        cyl("head-bot-" + st["id"], 2.85, -T - 1.65, -T, (x, -y), M_HEAD, COL_HW, verts=32)
        out["standoffs"].append({"id": st["id"], "x": x, "y_control": y, "y_synth": st["synth_xy_mm"][1],
                                 "y_synth_folded": C - st["synth_xy_mm"][1], "status": st["status"]})
    return out


if FOLD:
    fold_numbers = fold_scene()
    numbers.update(fold_numbers)
    cx = (co["edge"]["bbox_mm"][0] + co["edge"]["bbox_mm"][2]) / 2
    cy_c = -(co["edge"]["bbox_mm"][1] + co["edge"]["bbox_mm"][3]) / 2
    spine = -max(r["y_turn_mm"] for r in PF["ribbons"])
    vis(True, True, False)
    cam_top = camera("fold-top", (cx, cy_c - 15, 700), (cx, cy_c - 15, 0), ortho=560)
    shot(cam_top, "SH-101-orig-pair-fold-top.png", 3600, 1000)
    cam_p = camera("fold-persp", (cx - 160, spine - 300, 190), (cx, cy_c + 5, 2), lens=40)
    shot(cam_p, "SH-101-orig-pair-fold-assembled.png", 2400, 1300)
    # end view along x (orthographic): the stack and all six loops seen from the left end
    ld_e = bpy.data.lights.new("end-sun", "SUN")
    ld_e.energy = 4.0
    lo_e = bpy.data.objects.new("end-sun", ld_e)
    lo_e.rotation_euler = (math.radians(-20), math.radians(-70), 0)
    scene.collection.objects.link(lo_e)
    cam_e = camera("fold-end", (-200, spine + 10, GAP / 2), (600, spine + 10, GAP / 2), ortho=120)
    shot(cam_e, "SH-101-orig-pair-fold-end.png", 2000, 1000)
    for g in ("1-12", "83-92"):
        r = next(rr for rr in PF["ribbons"] if rr["group"] == g)
        gx = sum(r["x_span_fold_mm"]) / 2
        cam_l = camera("fold-loop-" + g, (gx - 70, spine - 75, 45), (gx, spine + 4, GAP / 2), lens=55)
        shot(cam_l, "SH-101-orig-pair-fold-loop-%s.png" % g, 2000, 1200)
    st = PS["standoffs"][0]
    sx, sy = st["control_xy_mm"]
    cam_s = camera("fold-standoff", (sx - 45, -sy - 70, 40), (sx, -sy, GAP / 2), lens=60)
    shot(cam_s, "SH-101-orig-pair-fold-standoff.png", 1800, 1200)
    vis(True, True, True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "SH-101-orig-pair-fold.blend"))
    json.dump(numbers, open(os.path.join(HERE, "SH-101-orig-pair-fold-numbers.json"), "w"), indent=1,
              ensure_ascii=False)
    print("FOLD", json.dumps(numbers, ensure_ascii=False))
else:
    # board centre in Blender coordinates (X, Y = -y_mm)
    cx = (so["edge"]["bbox_mm"][0] + so["edge"]["bbox_mm"][2]) / 2
    cy_c = -(co["edge"]["bbox_mm"][1] + co["edge"]["bbox_mm"][3]) / 2
    zmid = GAP / 2 + 1.0
    ribbon_y = -sum(c["ctrl_pad_mm"][1] for c in cts) / len(cts)

    # 1. top view, boards solid: control (scan, component side) on top
    vis(True, True, False)
    cam_top = camera("top", (cx, cy_c, 700), (cx, cy_c, 0), ortho=560)
    shot(cam_top, "SH-101-orig-pair-top.png", 3600, 800)

    # 2. x-ray top view: outlines, holes, ribbon pins (boards hidden)
    vis(False, True, True)
    shot(cam_top, "SH-101-orig-pair-xray.png", 3600, 800)

    # 3. perspective of the whole stack
    vis(True, True, False)
    cam_p = camera("persp", (cx - 120, cy_c - 330, 260), (cx, cy_c + 5, 4), lens=40)
    shot(cam_p, "SH-101-orig-pair-assembled.png", 2400, 1300)

    # 4. close-up of one ribbon group (1-12): pins between the boards, from the front
    g1 = groups["control_1_12"]
    gx = sum(c["ctrl_pad_mm"][0] for c in g1) / len(g1)
    cam_c = camera("close", (gx - 25, ribbon_y - 55, 30), (gx, ribbon_y, GAP / 2), lens=60)
    shot(cam_c, "SH-101-orig-pair-closeup.png", 2000, 1200)

    # 5. close-up top view of the same group, x-ray (shows the residual between the two pad rows)
    vis(False, True, True)
    cam_cx = camera("close-top", (gx, ribbon_y, 120), (gx, ribbon_y, 0), ortho=45)
    shot(cam_cx, "SH-101-orig-pair-closeup-top.png", 2400, 900)

    vis(True, True, True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "SH-101-orig-pair.blend"))
    json.dump(numbers, open(os.path.join(HERE, "SH-101-orig-pair-numbers.json"), "w"), indent=1, ensure_ascii=False)
    print("NUMBERS", json.dumps({k: v for k, v in numbers.items() if k not in ("per_contact",)}, ensure_ascii=False))
