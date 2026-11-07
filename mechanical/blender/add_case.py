"""Plywood case in the SH-101 Blender assembly (case plan Task 4): build, check clearances, render.

Run it on the panel-assembly file (scene '07 | Front panel 3U' with boards, spacers, standoffs, panel, caps, knobs and the
three aluminium bars); it adds scene '08 | Plywood case' (the 07 collections are linked, nothing in them is changed):

  /Applications/Blender.app/Contents/MacOS/Blender -b mechanical/blender/SH-101-panel-assembly.blend \\
      --python mechanical/blender/add_case.py -- [--no-render] [--samples N] [--percent P] [--allow-violations] [--save]

1. The case parts come from mechanical/case/out/geometry.json (Task 2; case_geom.py needs shapely, so only the JSON is read):
   two cheeks (contour, M4 rail holes dia 4.5, screw holes dia 4.0, 90-degree countersinks on the outside), floor, back
   wall (jack hole 13 + inner counterbore 22 x 9), front plank (top bevelled 20 deg).  Illustrative: DC jack (flange,
   barrel, nut volume, adapter plug), power zone box (translucent), the empty 1U row as a translucent 35 mm deep envelope,
   countersunk screw heads.  Meshes are built in the case frame (x_c towards the back, y_c up, z_c = scene X, y_c = 0 the
   underside of floor and cheeks) and placed in the assembly frame by the transform T:
       s = x_c cos t + (y_c - y0) sin t ,  d = x_c sin t - (y_c - y0) cos t   (t = 20 deg, y0 = y0_panel_plane_at_s0)
       scene Y = Ys0 + s ,  scene Z = PANEL_Z - d ,  scene X = z_c       (Ys0 = Y0 - 294.615: the 1U row's lower edge)
   so every bar axis of the scene falls on a case hole axis.  Nothing in the assembly is moved; for the renders the
   camera, lights and the table are placed in the case frame (the case floor is horizontal on the table).
2. Checks (SystemExit with the table when one fails; --allow-violations still prints/writes the table and renders):
   axis match (bar M4 bores measured from the bar meshes vs the cheek holes measured from the cheek meshes, <= 0.05 mm;
   cheek hole positions = geometry.json m4_cheek), tilt (panel plane vs floor 20 deg +- 0.2, floor top horizontal after the
   render rotation), clearance >= 5 mm between every case part and boards / spacers / standoffs / bars / panel / caps /
   knobs / 1U envelope (explicit exemptions below), power zone and jack nut volume >= 4.9 mm.  The nearest-pair table is
   printed and written to mechanical/case/out/clearance.md.
3. Renders (Cycles, plywood = light birch): SH-101-case-front.png, SH-101-case-section.png (cut at z_c = -55, looking from
   the right side), SH-101-case-rear.png.
"""
import json
import math
import sys
import time
from pathlib import Path

HERE_ = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE_))

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

import z_rails

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GEOM = json.loads((ROOT / "mechanical" / "case" / "out" / "geometry.json").read_text())
OUT_MD = ROOT / "mechanical" / "case" / "out" / "clearance.md"
OUT_FRONT, OUT_SECTION, OUT_REAR = (HERE / f"SH-101-case-{n}.png" for n in ("front", "section", "rear"))
OUT_BLEND = HERE / "SH-101-case.blend"
SCENE07 = "07 | Front panel 3U"
SCENE = "08 | Plywood case"

MM = 0.001
Y0 = 204.875                                 # KiCad mm -> scene (add_panel.py)
PANEL_Z = 12.05 + 1.6 + 10.0                 # 23.65 mm: panel underside (add_panel.py: control core + board + standoff)
YS0 = Y0 - 294.615                           # scene Y of the 1U row's lower edge (s = 0)
TILT = math.radians(GEOM["params"]["tilt_deg"])
CT, ST = math.cos(TILT), math.sin(TILT)
DIM = GEOM["dimensions_mm"]
PRM = GEOM["params"]
Y0P = DIM["y0_panel_plane_at_s0"]
PLY = PRM["ply_t"]
CLEAR = PRM["clearance"]                     # 5.0
ZONE_CLEAR = 4.9
REACH = 30.0                                 # mm: farther pairs are reported as '> 30'
INSET = 0.02                                 # mm: floor/back/plank end faces stop 0.02 mm short of the cheeks (no coplanar z-fighting)
CUT_ZC = -55.0                               # section plane (case z_c, mm)

# case plane (x_c, y_c, z_c) mm -> scene mm and back
T_M = Matrix(((0, 0, 1, 0),
              (CT, ST, 0, (YS0 - Y0P * ST) * MM),
              (-ST, CT, 0, (PANEL_Z - Y0P * CT) * MM),
              (0, 0, 0, 1)))                 # case metres -> scene metres


def to_case(p):
    """Scene mm (N, 3) -> case mm (N, 3)."""
    p = np.asarray(p, dtype=float)
    s, d = p[..., 1] - YS0, PANEL_Z - p[..., 2]
    return np.stack([s * CT + d * ST, Y0P + s * ST - d * CT, p[..., 0]], axis=-1)


def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opt = {"samples": 96, "percent": 100, "render": True, "allow": False, "save": False}
    i = 0
    while i < len(a):
        if a[i] == "--samples":
            opt["samples"] = int(a[i + 1]); i += 1
        elif a[i] == "--percent":
            opt["percent"] = int(a[i + 1]); i += 1
        elif a[i] == "--no-render":
            opt["render"] = False
        elif a[i] == "--allow-violations":
            opt["allow"] = True
        elif a[i] == "--save":
            opt["save"] = True
        i += 1
    return opt


# ------------------------------------------------------------------------------------------------ materials, meshes

def pbr(name, rgb, metallic=0.0, rough=0.5, alpha=1.0):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Roughness"].default_value = rough
    b.inputs["Alpha"].default_value = alpha
    m.diffuse_color = (*rgb, alpha)
    return m


def birch():
    """Light birch plywood: pale yellow-brown, soft noise in colour, slight bump."""
    m = bpy.data.materials.get("Case | birch plywood") or bpy.data.materials.new("Case | birch plywood")
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Roughness"].default_value = 0.55
    b.inputs["Base Color"].default_value = (0.80, 0.66, 0.46, 1)
    m.diffuse_color = (0.80, 0.66, 0.46, 1)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1.0, 1.0, 1.0)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 90.0
    noise.inputs["Detail"].default_value = 6.0
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.68, 0.48, 0.26, 1)
    ramp.color_ramp.elements[1].color = (0.84, 0.66, 0.42, 1)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.12
    bump.inputs["Distance"].default_value = 0.0005
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], b.inputs["Base Color"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    # open (clipped) sections show their back faces: draw them in a darker "cut" colour
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    cutc = nt.nodes.new("ShaderNodeBsdfDiffuse")
    cutc.inputs["Color"].default_value = (0.55, 0.30, 0.10, 1)
    mix = nt.nodes.new("ShaderNodeMixShader")
    out = nt.nodes.get("Material Output")
    nt.links.new(b.outputs["BSDF"], mix.inputs[1])
    nt.links.new(cutc.outputs["BSDF"], mix.inputs[2])
    nt.links.new(geo.outputs["Backfacing"], mix.inputs["Fac"])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return m


def prism_bm(poly, z0, z1):
    """Extrude the convex polygon poly [(x, y) mm] from z0 to z1 mm: bmesh in metres."""
    bm = bmesh.new()
    lo = [bm.verts.new((x * MM, y * MM, z0 * MM)) for x, y in poly]
    hi = [bm.verts.new((x * MM, y * MM, z1 * MM)) for x, y in poly]
    n = len(poly)
    bm.faces.new(lo[::-1])
    bm.faces.new(hi)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((lo[i], lo[j], hi[j], hi[i]))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    return bm


def box_bm(x0, x1, y0, y1, z0, z1):
    return prism_bm([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z0, z1)


def new_obj(name, bm, mat, col, matrix=None, smooth=False):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if mat is not None:
        me.materials.append(mat)
    for p in me.polygons:
        p.use_smooth = smooth
    o = bpy.data.objects.new(name, me)
    col.objects.link(o)
    if matrix is not None:
        o.matrix_world = matrix
    return o


def cone_z(bm, x, y, zc, depth, r_lo, r_hi, segs=32):
    """Frustum along z centred at (x, y, zc): radius r_lo at the lower end, r_hi at the upper end (all mm -> metres)."""
    g = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r_lo * MM, radius2=r_hi * MM,
                              depth=depth * MM)
    bmesh.ops.translate(bm, vec=(x * MM, y * MM, zc * MM), verts=list(g["verts"]))


def cyl_x(x0, x1, y, z, r, segs=48):
    return z_rails.x_cylinders([(y * MM, z * MM)], r * MM, x0 * MM, x1 * MM, segs)


# ------------------------------------------------------------------------------------------------ case geometry

class Case:
    """Case objects and the numbers the checks need."""


def build_case(scene, bars_bb):
    """Build the case parts in the case frame (metres), then place them with T.  bars_bb: (zc_min, zc_max) of the bars."""
    case = Case()
    col = bpy.data.collections.new(SCENE + " | Plywood case")
    scene.collection.children.link(col)
    ill = bpy.data.collections.new(SCENE + " | Case illustrative (jack, power zone, 1U envelope, screws)")
    scene.collection.children.link(ill)
    case.col, case.ill = col, ill
    ply = birch()
    steel = pbr("Case | steel (illustrative)", (0.45, 0.46, 0.48), metallic=1.0, rough=0.32)
    black = pbr("Case | black plastic (illustrative)", (0.02, 0.02, 0.022), rough=0.45)
    brass = pbr("Case | nickel jack (illustrative)", (0.7, 0.7, 0.72), metallic=1.0, rough=0.3)
    zone_m = pbr("Case | power zone (translucent)", (0.95, 0.45, 0.10), rough=0.4, alpha=0.5)
    env_m = pbr("Case | 1U envelope (translucent)", (0.25, 0.55, 0.95), rough=0.4, alpha=0.30)

    gap = (DIM["inner_width"] - PRM["bar_len"]) / 2                    # 0.21: cheek inner face beyond the bar end
    zl_in, zr_in = bars_bb[0] - gap, bars_bb[1] + gap                 # inner faces of the cheeks
    zl_out, zr_out = zl_in - PLY, zr_in + PLY
    case.z_in, case.z_out = (zl_in, zr_in), (zl_out, zr_out)
    case.zmid = (zl_in + zr_in) / 2
    contour = GEOM["cheek"]
    holes = GEOM["cheek_holes"]
    r_csk = PRM["screw_csk_d"] / 2

    case.parts = {}
    for side, (za, zb, zout, sgn) in (("L", (zl_out, zl_in, zl_out, 1)), ("R", (zr_in, zr_out, zr_out, -1))):
        o = new_obj(f"Case | cheek {side}", prism_bm(contour, za, zb), ply, col)
        cut = bmesh.new()
        for (hx, hy, hd, kind) in holes:
            r = hd / 2
            cone_z(cut, hx, hy, (za + zb) / 2, PLY + 2.0, r, r)                      # through hole
            if kind != "screw":
                continue                                                              # bar-end M4 holes: plain, no countersink
            depth = r_csk - r + 0.5                                                   # 90-degree countersink, outside
            zface = zout - sgn * 0.5                                                  # start 0.5 mm outside the face
            zc = zface + sgn * depth / 2
            r_face = r_csk + 0.5
            if sgn > 0:
                cone_z(cut, hx, hy, zc, depth, r_face, r)       # lower end = outer face (L)
            else:
                cone_z(cut, hx, hy, zc, depth, r, r_face)       # upper end = outer face (R)
        z_rails.boolean_diff(o, cut, o.name)
        case.parts[f"cheek {side}"] = o

    # floor, back wall, plank: between the cheeks
    cheek_x0, cheek_x1 = contour[0][0], contour[1][0]
    floor = new_obj("Case | floor", box_bm(cheek_x0, cheek_x1, 0.0, PLY, zl_in + INSET, zr_in - INSET), ply, col)
    case.parts["floor"] = floor
    bx0, bx1 = DIM["back_inner_x"], cheek_x1
    back = new_obj("Case | back wall", box_bm(bx0, bx1, PLY, contour[2][1], zl_in + INSET, zr_in - INSET), ply, col)
    jack = GEOM["dc_jack"]
    jy = PLY + jack["y"]
    jz = zr_in - jack["x"]                                                           # from the player's right inner face
    cut = z_rails.x_cylinders([(jy * MM, jz * MM)], jack["hole_d"] / 2 * MM, (bx0 - 1) * MM, (bx1 + 1) * MM, 64)
    z_rails.boolean_diff(back, cut, back.name)
    cut = z_rails.x_cylinders([(jy * MM, jz * MM)], jack["cb_d"] / 2 * MM, (bx0 - 1) * MM, (bx0 + jack["cb_depth"]) * MM, 64)
    z_rails.boolean_diff(back, cut, back.name)
    case.parts["back wall"] = back
    px0, px1 = cheek_x0, DIM["plank_inner_x"]
    ytop = lambda x: contour[4][1] + (x - contour[4][0]) * math.tan(TILT)           # the cheeks' bevelled top edge
    plank = new_obj("Case | front plank", prism_bm([(px0, PLY), (px1, PLY), (px1, ytop(px1)), (px0, ytop(px0))], zl_in + INSET, zr_in - INSET),
                    ply, col)
    case.parts["front plank"] = plank
    case.jack = (jy, jz)

    # illustrative: jack, power zone, 1U envelope, screw heads
    case.jack_objs = []
    flange = new_obj("Case | DC jack flange (illustrative)", cyl_x(bx1, bx1 + 2.0, jy, jz, PRM["jack"]["flange_d"] / 2), brass, ill)
    barrel = new_obj("Case | DC jack barrel (illustrative)", cyl_x(bx1 - PRM["jack"]["thread_len"], bx1, jy, jz, 6.35), brass, ill)
    nut_r, nut_d = jack["nut_r"], jack["nut_depth"]
    nut = new_obj("Case | DC jack nut volume (illustrative)", cyl_x(bx0, bx0 + nut_d, jy, jz, nut_r), brass, ill)
    nut.hide_render = True                                   # check volume only (r 10 x 6 from the inner face)
    hexn = new_obj("Case | DC jack hex nut AF17 x 3 (illustrative)", z_rails.x_cylinders([(jy * MM, jz * MM)], 17.0 / (2 * math.cos(math.pi / 6)) * MM, (bx1 - 6.0) * MM, (bx1 - 3.0) * MM, 6), brass, ill)
    rear = new_obj("Case | DC jack rear body d10 x 10 (illustrative)", cyl_x(bx1 - 16.0, bx1 - 6.0, jy, jz, 5.0), black, ill)
    case.nut, case.rear = nut, rear
    case.jack_objs = [flange, barrel, nut, hexn, rear]
    pz = GEOM["power_zone"]
    zhalf = pz["w"] / 2
    zone = new_obj("Case | power zone 120x80x35 (illustrative)",
                   box_bm(pz["x0"], pz["x1"], PLY, PLY + PRM["power_zone"][2], case.zmid - zhalf, case.zmid + zhalf), zone_m, ill)
    case.zone = zone
    # 1U envelope: a box in the panel frame (s 2.4 .. 42.05, d 0 .. 35 + panel_t as case_geom._env, width 528.32 about the bars' centre)
    s0, s1 = PRM["panel_1u"]
    dd0, dd1 = 0.0, PRM["depth_1u"] + PRM["panel_t"]          # as case_geom._env: d 0 .. 35 + panel_t
    zc0, zc1 = case.zmid - 528.32 / 2, case.zmid + 528.32 / 2
    c8 = []
    for (s, d) in ((s0, dd0), (s1, dd0), (s1, dd1), (s0, dd1)):
        c8.append((s * CT + d * ST, Y0P + s * ST - d * CT))
    case.env = new_obj("Case | 1U envelope 35 mm (illustrative)", prism_bm(c8, zc0, zc1), env_m, ill)
    case.env_ext = (zc0, zc1)
    # countersunk screw heads (cone, flush with the outer face)
    for side, (zout, sgn) in (("L", (zl_out, 1)), ("R", (zr_out, -1))):
        bm = bmesh.new()
        bm4 = bmesh.new()
        for (hx, hy, hd, kind) in holes:
            if kind != "screw":                                                   # M4 pan head 7 x 2.8 on a washer 8 x 0.8
                cone_z(bm4, hx, hy, zout + sgn * 0.4, 0.8, 4.0, 4.0)
                cone_z(bm4, hx, hy, zout + sgn * 2.2, 2.8, 3.5, 3.5)
                continue
            h = r_csk - hd / 2
            zc = zout + sgn * h / 2
            if sgn > 0:
                cone_z(bm, hx, hy, zc, h, r_csk, hd / 2)
            else:
                cone_z(bm, hx, hy, zc, h, hd / 2, r_csk)
        case.heads = new_obj(f"Case | screw heads {side} (illustrative)", bm, steel, ill)
        new_obj(f"Case | M4 pan heads {side} (illustrative)", bm4, steel, ill)
    for o in list(col.objects) + list(ill.objects):
        o.matrix_world = T_M
        o["illustrative"] = o.name.endswith("(illustrative)")
    return case


# ------------------------------------------------------------------------------------------------ bodies / distances

class Body:
    def __init__(self, name, group, obj):
        self.name, self.group, self.obj = name, group, obj
        w = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
        c = to_case(np.array([[p.x, p.y, p.z] for p in w]) * 1000.0)
        self.bb = (c.min(0), c.max(0))
        self._loaded = False
        self._bvh = None

    def load(self):
        if self._loaded:
            return self
        dg = bpy.context.evaluated_depsgraph_get()
        ev = self.obj.evaluated_get(dg)
        me = ev.to_mesh()
        me.calc_loop_triangles()
        n = len(me.vertices)
        co = np.empty(n * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        M = np.array(self.obj.matrix_world)
        self.v = to_case((co @ M[:3, :3].T + M[:3, 3]) * 1000.0)            # case mm
        tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", tri)
        self.t = tri.reshape(-1, 3)
        ed = np.empty(len(me.edges) * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", ed)
        self.e = ed.reshape(-1, 2)
        ev.to_mesh_clear()
        self.bb = (self.v.min(0), self.v.max(0))
        self._loaded = True
        return self

    def bvh(self):
        self.load()
        if self._bvh is None:
            self._bvh = BVHTree.FromPolygons([tuple(p) for p in self.v.tolist()], self.t.tolist())
        return self._bvh

    def samples(self, step=2.0):
        """Vertices plus points along every edge longer than `step` mm (so that edge-edge minima are found)."""
        self.load()
        if getattr(self, "_samples", None) is None:
            pts = [self.v]
            a, b = self.v[self.e[:, 0]], self.v[self.e[:, 1]]
            ln = np.linalg.norm(b - a, axis=1)
            for k in np.nonzero(ln > step)[0]:
                m = int(ln[k] / step)
                f = (np.arange(1, m) / m)[:, None]
                pts.append(a[k] + f * (b[k] - a[k]))
            self._samples = np.concatenate(pts)
        return self._samples


def bb_gap(a, b):
    return float(np.sqrt((np.maximum(np.maximum(a[0] - b[1], b[0] - a[1]), 0.0) ** 2).sum()))


def lb_points(p, bb):
    return np.sqrt((np.maximum(np.maximum(bb[0] - p, p - bb[1]), 0.0) ** 2).sum(1))


def pair_dist(A, B, limit):
    """Distance (mm) between the surfaces of A and B, 0 when they intersect or one contains the other (boxes);
    limit when farther than `limit`.  Vertex/edge samples of both bodies against the other body's surface."""
    A.load(), B.load()
    if bb_gap(A.bb, B.bb) >= limit:
        return limit
    for X, Y in ((A, B), (B, A)):
        contains = getattr(X, "contains", None)
        if contains is not None and contains(Y.v):
            return 0.0
    if A.bvh().overlap(B.bvh()):
        return 0.0
    best = limit
    for X, Y in ((A, B), (B, A)):
        pts = X.samples()
        lb = lb_points(pts, Y.bb)
        for i in np.argsort(lb):
            if lb[i] >= best:
                break
            loc = Y.bvh().find_nearest(Vector(pts[i].tolist()))
            if loc[0] is not None:
                best = min(best, (Vector(pts[i].tolist()) - loc[0]).length)
    return best


def nearest_in_group(P, group, limit=REACH):
    """(distance, object name) of the nearest body of `group` to P; (limit, None) when none within `limit`."""
    best, who = limit, None
    cand = sorted(((bb_gap(P.bb, O.bb), k) for k, O in enumerate(group)), key=lambda t: t[0])
    for g, k in cand:
        if g >= best:
            break
        d = pair_dist(P, group[k], best)
        if d < best:
            best, who = d, group[k].name
    return best, who


# ------------------------------------------------------------------------------------------------ scene analysis

def anc_names(o):
    out = []
    while o is not None:
        out.append(o.name)
        o = o.parent
    return out


def collect_groups(case):
    ctl = bpy.data.collections[SCENE07 + " | ControlBoard (working board, KiCad GLB)"]
    pnl = bpy.data.collections[SCENE07 + " | Front panel (KiCad GLB, caps and knobs)"]
    hw = bpy.data.collections[SCENE07 + " | Standoffs, screws, rails (illustrative)"]
    G = {k: [] for k in ("control board", "synth board", "spacers", "standoffs", "bars", "panel", "caps", "knobs", "screws")}
    for o in ctl.all_objects:
        if o.type == "MESH":
            G["control board"].append(Body(o.name, "control board", o))
    for o in bpy.data.collections["SynthBoard"].all_objects:
        if o.type == "MESH":
            G["synth board"].append(Body(o.name, "synth board", o))
    for o in bpy.data.collections["Spacers"].all_objects:
        if o.type == "MESH":
            G["spacers"].append(Body(o.name, "spacers", o))
    for o in hw.all_objects:
        if o.type != "MESH":
            continue
        if o.name.startswith("07 | standoff"):
            G["standoffs"].append(Body(o.name, "standoffs", o))
        elif o.name.startswith("07 | M3"):
            G["screws"].append(Body(o.name, "screws", o))
        else:
            G["bars"].append(Body(o.name, "bars", o))
    for o in pnl.all_objects:
        if o.type != "MESH":
            continue
        names = anc_names(o)
        grp = "caps" if any(n.startswith("CAP_") for n in names) else "knobs" if any(n.startswith("KNOB_") for n in names) else "panel"
        G[grp].append(Body(o.name, grp, o))
    return G


def fmt(d, limit=REACH):
    return f"> {limit:.0f}" if d >= limit - 1e-9 else f"{d:.2f}"


def main():
    opt = args()
    t_start = time.monotonic()
    src = bpy.data.scenes.get(SCENE07)
    if src is None:
        raise SystemExit(f"scene {SCENE07!r} missing: run on SH-101-panel-assembly.blend")
    old = bpy.data.scenes.get(SCENE)
    if old:
        bpy.data.scenes.remove(old)
    scene = bpy.data.scenes.new(SCENE)
    for w in bpy.context.window_manager.windows:
        w.scene = scene                              # the booleans are evaluated in this scene
    for name in ("SynthBoard", "Spacers", SCENE07 + " | ControlBoard (working board, KiCad GLB)",
                 SCENE07 + " | Front panel (KiCad GLB, caps and knobs)",
                 SCENE07 + " | Standoffs, screws, rails (illustrative)"):
        scene.collection.children.link(bpy.data.collections[name])

    # --- frame sanity: the scene's bars must sit where the transform expects them
    bars = {o.name: o for o in bpy.data.collections[SCENE07 + " | Standoffs, screws, rails (illustrative)"].all_objects
            if o.type == "MESH" and (o.name.startswith("Bar ") or o.name.startswith("Mid bar"))}
    names = {"1U-bottom": "Bar 1U bottom 12x8", "mid": "Mid bar 20x8", "3U-top": "Bar 3U top 12x8"}
    bb = {k: [bars[n].matrix_world @ Vector(c) for c in bars[n].bound_box] for k, n in names.items()}
    bx0 = min(p.x for pts in bb.values() for p in pts) / MM
    bx1 = max(p.x for pts in bb.values() for p in pts) / MM
    ymin_1u = min(p.y for p in bb["1U-bottom"]) / MM
    ztop = max(p.z for p in bb["1U-bottom"]) / MM
    assert abs(ymin_1u - YS0) < 0.01 and abs(ztop - PANEL_Z) < 0.01, (ymin_1u, YS0, ztop, PANEL_Z)
    print(f"frame: Ys0 {YS0:.3f}, panel underside {PANEL_Z:.3f}, bars x {bx0:.3f} .. {bx1:.3f} (scene mm)", flush=True)

    case = build_case(scene, (bx0, bx1))
    bpy.context.view_layer.update()
    # round trip of the transform
    p = np.array([[10.0, 40.0, -7.0]])
    q = np.array(T_M @ Vector((p[0] * MM).tolist())) / MM
    assert np.allclose(to_case(q[None, :]), p, atol=1e-6), (to_case(q[None, :]), p)

    failures, lines = [], []
    def rec(ok, text):
        lines.append(("OK  " if ok else "FAIL") + " " + text)
        print(lines[-1], flush=True)
        if not ok:
            failures.append(text)

    # ---- 1. axis match
    dg = bpy.context.evaluated_depsgraph_get()
    axis_rows = []
    for key, bname in names.items():
        bar = bars[bname]
        bg = next(b for b in GEOM["bars"] if b["name"] == key)
        yc_bar = (min(p.y for p in bb[key]) + max(p.y for p in bb[key])) / 2
        m = z_rails.measure_bar(bar, PANEL_Z * MM, [], yc_bar)
        for (end, y, z, dy, dz, depth) in m["m4"]:
            side = "L" if end == "x0" else "R"
            cheek = case.parts[f"cheek {side}"]
            ch = Body(cheek.name, "case", cheek).load()
            nom = np.array(bg["m4_cheek"])
            v = ch.v
            r = np.linalg.norm(v[:, :2] - nom, axis=1)
            hole_d = next(h[2] for h in GEOM["cheek_holes"] if h[3] == "rail_m4" and abs(h[0] - nom[0]) < 1e-6 and abs(h[1] - nom[1]) < 1e-6)
            sel = (np.abs(r - hole_d / 2) < 0.002)
            cen = v[sel][:, :2].mean(0)
            hole_err = float(np.linalg.norm(cen - nom))
            xc, yc = cen
            sc = T_M @ Vector((xc * MM, yc * MM, 0.0))           # cheek hole axis in the scene: (Y, Z) of the point
            off = math.hypot(sc.y - y, sc.z - z) / MM
            axis_rows.append((key, side, off, hole_err, np.count_nonzero(sel)))
            bore_r = dy / 2
            rec(off <= 0.05 and off + bore_r <= hole_d / 2,
                f"M4 bore {bname} {end} (dia {dy:.2f}, depth {depth:.3f}, drill {z_rails.BAR_M4_DEPTH}) lies inside the cheek {side} hole dia {hole_d}: "
                f"offset {off:.4f} mm, bore edge to hole edge {hole_d / 2 - off - bore_r:.3f} mm")
            rec(abs(depth - z_rails.BAR_M4_DEPTH) <= 0.05 and abs(dy - z_rails.BAR_M4_D) <= 0.1, f"M4 bore {bname} {end}: depth {depth:.3f} (5.0 +- 0.05), dia {dy:.3f} (3.3)")
            rec(off <= 0.05 and hole_err <= 0.01,
                f"axis match {bname} {end}: bore axis (Y {y / MM:.3f}, Z {z / MM:.3f}) vs cheek {side} hole axis "
                f"(Y {sc.y / MM:.3f}, Z {sc.z / MM:.3f}): offset {off:.4f} mm (<= 0.05); cheek hole vs geometry.json "
                f"m4_cheek ({nom[0]:.3f}, {nom[1]:.3f}): {hole_err:.4f} mm; bore dia {dy:.2f}/{dz:.2f}")
    # end gap bar end -> cheek inner face
    gaps = [(bx0 - case.z_in[0], "L"), (case.z_in[1] - bx1, "R")]
    rec(all(abs(g - 0.21) < 0.005 for g, _ in gaps), "bar end to cheek inner face: " + ", ".join(f"{s} {g:.3f} mm" for g, s in gaps) + " (0.21 by design)")

    # ---- 2. tilt
    panel_objs = list((o for o in bpy.data.collections[SCENE07 + " | Front panel (KiCad GLB, caps and knobs)"].all_objects
                     if o.type == "MESH" and any(n == "Node_0.001" for n in anc_names(o)) and not any(
                         n.startswith(("CAP_", "KNOB_")) for n in anc_names(o))))
    def top_normal(objs, which):
        """World normal of the largest polygon facing `which` (dot > 0.9) among objs (world area scale ignored: same scale)."""
        best, bn = -1.0, None
        for o in objs:
            ev = o.evaluated_get(dg)
            me = ev.to_mesh()
            M3 = o.matrix_world.to_3x3()
            for pl in me.polygons:
                n = (M3 @ pl.normal).normalized()
                if n.dot(which) > 0.9 and pl.area > best:
                    best, bn = pl.area, n
            ev.to_mesh_clear()
        return bn
    n_floor = top_normal([case.parts["floor"]], T_M.to_3x3() @ Vector((0, 1, 0)))
    n_panel = top_normal(panel_objs, Vector((0, 0, 1)))
    ang = math.degrees(math.acos(max(-1, min(1, abs(n_floor.dot(n_panel))))))
    rec(abs(ang - GEOM["params"]["tilt_deg"]) <= 0.2, f"tilt: panel plane vs floor top face {ang:.3f} deg (20 +- 0.2); panel normal {tuple(round(x, 4) for x in n_panel)}, floor normal {tuple(round(x, 4) for x in n_floor)}")
    R_render = Matrix.Rotation(TILT, 3, "X")                      # render frame: tilt the assembly +20 deg about X
    nz = R_render @ n_floor
    rec(abs(nz.z - 1) < 1e-4, f"floor top face after the render rotation (+20 deg about X): normal {tuple(round(x, 5) for x in nz)} (horizontal)")

    # ---- 3. clearance
    groups = collect_groups(case)
    for g, objs in groups.items():
        print(f"group {g}: {len(objs)} meshes", flush=True)
    parts = {k: Body(o.name, "case", o).load() for k, o in case.parts.items()}
    case_bodies = list(parts.values())
    env = Body(case.env.name, "1U envelope", case.env).load()
    s0e, s1e = PRM["panel_1u"]
    ze0, ze1 = case.env_ext
    def env_contains(v, eps=1e-6):
        s = v[:, 0] * CT + (v[:, 1] - Y0P) * ST
        d = v[:, 0] * ST - (v[:, 1] - Y0P) * CT
        return bool(np.any((s > s0e + eps) & (s < s1e - eps) & (d > eps) & (d < PRM["depth_1u"] + PRM["panel_t"] - eps)
                           & (v[:, 2] > ze0 + eps) & (v[:, 2] < ze1 - eps)))
    env.contains = env_contains
    zone = Body(case.zone.name, "power zone", case.zone).load()
    zlo, zhi = zone.v.min(0), zone.v.max(0)
    zone.contains = lambda v, eps=1e-6: bool(np.any(np.all((v > zlo + eps) & (v < zhi - eps), axis=1)))
    nut = Body(case.nut.name, "jack nut", case.nut).load()
    rear = Body(case.rear.name, "jack rear body", case.rear).load()
    # the envelope is a parallelepiped in case coordinates: containment by its scene-frame box
    check_groups = ["control board", "synth board", "spacers", "standoffs", "bars", "panel", "caps", "knobs"]
    G2 = {k: groups[k] for k in check_groups}
    G2["1U envelope"] = [env]
    cheeks = ("cheek L", "cheek R")

    def req_for(part, grp):
        if part in cheeks and grp == "bars":
            return 0.2, "exempt: bar ends vs cheeks (0.21 mm by design)"
        if part in cheeks and grp in ("panel", "1U envelope"):
            return 0.2, "exempt: panel / envelope edge vs cheek, in-plane gap >= 0.2"
        if part in cheeks and grp in ("caps", "knobs"):
            return 1.0, "exempt (ruling M11): caps and knobs vs cheeks >= 1.0"
        if part in cheeks and grp in ("control board", "synth board", "spacers"):
            return 2.0, "exempt (ruling M14): boards vs cheeks >= 2.0 (523 mm board in 528.72 mm between the 104HP rails)"
        return CLEAR, ""

    rows = []
    t0 = time.monotonic()
    for pname, P in parts.items():
        for grp, objs in G2.items():
            d, who = nearest_in_group(P, objs)
            req, note = req_for(pname, grp)
            rows.append((pname, grp, who, d, req, note))
        print(f"  {pname}: done ({time.monotonic() - t0:.0f} s)", flush=True)
    zrows = []
    zone_groups = dict(G2)
    for grp, objs in zone_groups.items():
        d, who = nearest_in_group(zone, objs)
        req = ZONE_CLEAR if grp in ("control board", "synth board", "spacers", "standoffs", "bars") else 0.0
        zrows.append(("power zone", grp, who, d, req, "" if req else "not intersecting (> 0)"))
    for pname, P in parts.items():
        d, who = nearest_in_group(zone, [P])
        resting = pname in ("floor", "back wall")
        zrows.append(("power zone", "case: " + pname, who, d, 0.0, "exempt: zone rests on floor / against back wall" if resting else "not intersecting (> 0)"))
    nrows = []
    for jb, jn in ((nut, "jack nut volume"), (rear, "jack rear body")):
        for grp, objs in G2.items():
            d, who = nearest_in_group(jb, objs)
            nrows.append((jn, grp, who, d, ZONE_CLEAR if grp != "1U envelope" else 0.0, ""))
        d, who = nearest_in_group(jb, [zone])
        nrows.append((jn, "power zone", who, d, ZONE_CLEAR, "ruling M8: >= clearance from the zone width span"))
    # whole-case sanity: lowest assembly point above the floor top
    low = min(float(o.bb[0][1]) for g in check_groups for o in groups[g])
    print(f"lowest assembly point y_c = {low:.2f} mm (floor top {PLY})", flush=True)

    allrows = rows + zrows + nrows
    def status(r):
        pname, grp, who, d, req, note = r
        if req == 0.0:
            return "OK" if (d > 0.0 or "exempt" in note) else "FAIL"
        return "OK" if d >= req - 0.005 else "FAIL"
    bad = [r for r in allrows if status(r) == "FAIL"]
    out = ["| Part A | Group B | Nearest object | mm | Required mm | Status | Exemption |", "|---|---|---|---:|---:|---|---|"]
    for r in allrows:
        pname, grp, who, d, req, note = r
        out.append(f"| {pname} | {grp} | {(who or '-').replace('|', '/')} | {fmt(d)} | {req:g} | {status(r)} | {note} |")
    print("EXEMPTIONS: bar ends <-> cheeks (0.21 mm by design, required 0.2); panel and 1U envelope <-> cheeks (in-plane gap, "
          "required 0.2); caps and knobs <-> cheeks (ruling M11, required 1.0); boards, spacers <-> cheeks (ruling M14, required 2.0); hardware (M3 pan heads/shafts, case screws, "
          "standoff heads) not checked; power zone <-> floor / back wall (rests on them)", flush=True)
    print("\n".join(out), flush=True)
    for r in bad:
        failures.append(f"clearance {r[0]} <-> {r[1]} ({r[2]}): {r[3]:.2f} mm < {r[4]:g}")

    # ---- report file
    md = ["# Clearance of the plywood case (Task 4)", "",
          "Generated by `mechanical/blender/add_case.py` (Blender, BVH nearest surfaces; vertices and edge samples of both bodies, "
          "edges sampled every 2 mm). Distances in mm; `> 30` means no mesh within 30 mm. Requirement: 5 mm between case parts and "
          "everything in the assembly; 4.9 mm for the power zone, the jack nut volume and the jack rear body.", "",
          "Exemptions: bar ends vs cheeks (0.21 mm by design; required 0.2), panel and 1U envelope vs cheeks (in-plane gap, "
          "required 0.2), caps and knobs vs cheeks (ruling M11: required 1.0), boards / spacers vs cheeks (ruling M14: required 2.0), hardware (M3 pan heads and shafts, countersunk "
          "case screws, standoff heads) not checked, power zone resting on floor / back wall.", ""]
    md += ["## Axis match, tilt", ""] + ["- " + l for l in lines] + ["",
          f"Lowest assembly point y_c = {low:.2f} mm above the underside of the floor (floor top at {PLY} mm).", "",
          "## Nearest pairs", ""] + out + [""]
    if failures:
        md += ["## Violations", ""] + [f"- {f}" for f in failures] + [""]
    OUT_MD.write_text("\n".join(md), encoding="utf-8")
    print(f"wrote {OUT_MD}", flush=True)
    if failures:
        print("VIOLATIONS:\n  " + "\n  ".join(failures), flush=True)
        if not opt["allow"]:
            raise SystemExit("case checks failed (see the table above)")

    if opt["render"]:
        render_all(scene, case, opt)
    if opt["save"]:
        bpy.ops.wm.save_as_mainfile(filepath=str(OUT_BLEND), compress=True, copy=True)
    print(f"done in {time.monotonic() - t_start:.0f} s", flush=True)


# ------------------------------------------------------------------------------------------------ renders

def look_at(obj, target, up):
    f = (Vector(target) - obj.location).normalized()
    r = f.cross(Vector(up)).normalized()
    u = r.cross(f)
    obj.rotation_euler = Matrix((r, u, -f)).transposed().to_euler()


def cs(x, y, z):
    """Case-frame mm point -> scene metres."""
    return T_M @ Vector((x * MM, y * MM, z * MM))


def render_setup(scene, samples, percent):
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.adaptive_threshold = 0.02
    scene.cycles.max_bounces = 6
    scene.cycles.device = "GPU"
    scene.render.resolution_x, scene.render.resolution_y = 2400, 1350
    scene.render.resolution_percentage = percent
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 100
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.length_unit = "MILLIMETERS"
    scene.world = bpy.data.worlds.new(SCENE + " | ambient")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (0.20, 0.22, 0.25, 1)
    bg.inputs[1].default_value = 0.45
    prefs = bpy.context.preferences.addons["cycles"].preferences
    try:
        prefs.compute_device_type = "METAL"
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == "METAL"
    except Exception as e:                                   # noqa: BLE001
        print("Metal unavailable, CPU:", e, flush=True)
        scene.cycles.device = "CPU"


def make_light(scene, col, name, pos_case, target_case, power, size, color=(1, 1, 1)):
    ld = bpy.data.lights.new(f"{SCENE} | {name}", "AREA")
    ld.energy, ld.size, ld.color = power, size * MM, color
    lo = bpy.data.objects.new(f"{SCENE} | {name}", ld)
    col.objects.link(lo)
    lo.location = cs(*pos_case)
    lo.rotation_euler = (cs(*target_case) - lo.location).to_track_quat("-Z", "Y").to_euler()
    return lo


def make_camera(scene, name, pos_case, target_case, lens, ortho=None, clip=(0.01, 20.0)):
    cd = bpy.data.cameras.new(f"{SCENE} | {name}")
    cd.lens, cd.clip_start, cd.clip_end = lens, clip[0], clip[1]
    if ortho:
        cd.type, cd.ortho_scale = "ORTHO", ortho
    co = bpy.data.objects.new(f"{SCENE} | {name}", cd)
    scene.collection.objects.link(co)
    co.location = cs(*pos_case)
    up = T_M.to_3x3() @ Vector((0, 1, 0))
    look_at(co, cs(*target_case), up)
    return co


def render_to(scene, path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True, scene=scene.name)
    print(f"rendered {path.name} {path.stat().st_size / 1e6:.2f} MB", flush=True)
    if path.stat().st_size > 5e6:
        raise SystemExit(f"{path.name} is larger than 5 MB")


def render_all(scene, case, opt):
    render_setup(scene, opt["samples"], opt["percent"])
    rig = bpy.data.collections.new(SCENE + " | table, lights, cameras")
    scene.collection.children.link(rig)
    # table: a big plane just under the case floor (case frame y_c = -0.3 mm)
    tab = pbr("Case | table", (0.52, 0.50, 0.47), rough=0.85)
    bm = box_bm(-2500, 2500, -40.3, -0.3, -2500, 2500)
    new_obj("Case | table", bm, tab, rig, T_M)
    zc = case.zmid
    # lights (case frame, mm): key above-front-left, fill from the right, rim from behind, top
    make_light(scene, rig, "key", (-420, 620, zc - 520), (60, 50, zc), 12, 600, (1.0, 0.95, 0.89))
    make_light(scene, rig, "fill", (-250, 380, zc + 760), (60, 50, zc), 6, 700, (0.88, 0.93, 1.0))
    make_light(scene, rig, "rim", (560, 330, zc - 300), (100, 70, zc), 9, 500, (1.0, 0.97, 0.92))
    make_light(scene, rig, "top", (80, 900, zc), (80, 60, zc), 12, 800, (1, 1, 1))

    # front 3/4 from the player side, above
    cam = make_camera(scene, "front", (-430, 400, zc + 430), (60, 45, zc - 10), 32)
    scene.camera = cam
    render_to(scene, OUT_FRONT)

    # rear: from behind and above, the back wall with the jack
    jy, jz = case.jack
    cam2 = make_camera(scene, "rear", (540, 230, jz + 250), (196, 42, jz - 5), 36)
    scene.camera = cam2
    render_to(scene, OUT_REAR)

    # section: orthographic from the right side (+z_c), everything nearer than the plane z_c = CUT_ZC is clipped away
    dist = 1400.0
    cam3 = make_camera(scene, "section", (100, 60, CUT_ZC + dist), (100, 60, CUT_ZC), 50, ortho=300.0 * MM,
                       clip=((dist) * MM, (dist + 900) * MM))
    scene.camera = cam3
    case.parts["cheek R"].hide_render = True      # near cheek hidden; the clip removes everything else in front of the cut
    for o in scene.objects:                       # clipped geometry must not shade the cut: no shadows in the section
        if o.type == "MESH":
            o.visible_shadow = False
    # the cut plane is z_c = CUT_ZC, seen with the near cheek removed by the clip; extra fill light from the front-right
    render_to(scene, OUT_SECTION)


main()
