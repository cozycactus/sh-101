"""Add the 1U button-tile row to the SH-101 Blender panel assembly (plan 2026-11-08, Task 6).

Run it on mechanical/blender/SH-101-panel-assembly.blend; it adds the 1U tile, its 28HP panel, the
four 7 mm standoffs and their screws, the two Würth right-angle synth headers and the two Mini-PV
cables to scene '07 | Front panel 3U', then saves a NEW file (ruling S2; the input is not touched):

  /Applications/Blender.app/Contents/MacOS/Blender -b mechanical/blender/SH-101-panel-assembly.blend \\
      --python mechanical/blender/add_panel_1u.py -- [--work DIR] [--samples N] [--percent P] [--no-render]

1. kicad-cli exports GLB meshes of the 1U panel (panels/sh101-panel-1u) and of the tile board
   (sh101-sw-1u) into --work (default: a temporary directory).  The KiCad files are only read.
2. Coordinates follow add_panel.py and the 1U spec:
   - the tile frame (panel.json / tile PCB) is placed at scene x = x_tile - 83.84, y = 44.285 - y_tile
     (s = 134.025 - y_tile; 55HP: panel left edge = 3U left + 279.40 mm, params.panels_1u[1] of
     mechanical/case/out/geometry.json; J2.1 tile x 132.47 is x_control 349.72, 172.72 mm to the right of
     synth J8.1, because the I/O panel took the left end of the row on 16 Dec 2026);
   - the 1U panel rear face lies in the 3U panel plane (z = 23.65 mm), face 25.25 mm;
   - the tile PCB front is 7.0 mm behind that face (16.65 mm), back 15.05 mm;
   - synth PCB coordinates map to scene with x = x_synth - 272.99, y = y_synth - 188.73 (synth board
     top z = -0.05); J7 pads 49..56 at y 178.66 and J8 pads 1..8 at y 182.3 (pcbnew reading).
   The two old vertical J7/J8 headers of the synth are left in scenes 01-06; scene 07 gets a filtered
   copy of the SynthBoard collection without them, and the new Würth 61300811021 right-angle headers.
3. Cables: two 1x8 Mini-PV leads, housing 20.17 x 2.55 x 13.85 mm, plugged on the straight tile
   headers (61300811121) and on the right-angle synth headers; eight 0.8 mm wires per cable. Each wire
   leaves the tile housing backward, runs sideways 29.65 mm behind the panel rear in its own lane between the
   1U boards (s <= 34.45) and the synth housings (s >= 64.5), then rises to the synth housing, wire k to pin k.
   The drawn length is the basis of the cut length in mechanical/power/tools/cable_geometry.py (TILE_DRAWN).
4. Checks (SystemExit and exit code 1 on a failure):
   - panel/board placement (55HP, panel plane, 7.0 mm PCB setback, s extents);
   - every cable end within 0.05 mm of its connector-derived point;
   - J2 <-> J8 and J1 <-> J7, pins in order, all wires with the same sideways offset, no two wires touching;
   - no tile object except the panel (which rests on the bars) intersects a rail;
   - cable surface >= 1.0 mm from the control board;
   - the cut length of cable_geometry.tile_cables() is at least 30 mm longer than the drawn wire.
5. Renders mechanical/blender/SH-101-panel-1u.png (front 3/4 of the 1U panel) and
   SH-101-panel-1u-cable-section.png (the two cables from the rear, with both panels, the control and
   synth boards and the rails hidden).  Saves mechanical/blender/SH-101-panel-1u-assembly.blend (large, not committed).
"""
import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "mechanical" / "power" / "tools"))

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

import cable_geometry as cg
import standoffs

CASE = json.loads((ROOT / "mechanical" / "case" / "out" / "geometry.json").read_text())
PANEL3 = json.loads((ROOT / "panels" / "sh101-panel-3u" / "panel.json").read_text())
PANEL1 = json.loads((ROOT / "panels" / "sh101-panel-1u" / "panel.json").read_text())
PARTS1 = json.loads((ROOT / "panels" / "parts_1u.json").read_text())
PANEL1_PCB = ROOT / "panels" / "sh101-panel-1u" / "sh101-panel-1u.kicad_pcb"
TILE_PCB = ROOT / "sh101-sw-1u" / "sh101-sw-1u.kicad_pcb"
SYNTH_PCB = ROOT / "sh-101.kicad_pcb"
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
MODELS = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels"
OUT_PNG = HERE / "SH-101-panel-1u.png"
OUT_SECTION = HERE / "SH-101-panel-1u-cable-section.png"
OUT_BLEND = HERE / "SH-101-panel-1u-assembly.blend"
SCENE = "07 | Front panel 3U"

MM = 0.001
X0, Y0 = 301.09, 204.875                  # KiCad control frame -> scene (add_panel.py)
YS0 = Y0 - 294.615                        # scene Y of s = 0 (the 1U row's lower edge, add_case.py)
CONTROL_Z = 12.05                         # control board core bottom (scene 01)
BOARD_T = 1.6                             # control board thickness
PANEL_Z = CONTROL_Z + BOARD_T + 10.0      # 23.65: panel rear face (3U panel underside, add_panel.py)
FACE_Z = PANEL_Z + 1.6                    # 25.25: 1U panel face
PANEL3_LEFT = PANEL3["outline"][0]        # 36.9 (control frame)
TILE_EDGE = CASE["params"]["panels_1u"][1][0]   # 279.40: 55HP, the tile follows the I/O panel
PANEL1_LEFT = PANEL3_LEFT + TILE_EDGE     # 316.30 (control frame)
TILE_X0 = PANEL1["outline"][0]            # 99.05: tile/panel frame origin
TILE_DX = PANEL1_LEFT - TILE_X0           # 217.25: tile x -> control x
TILE_ROOT_X = (TILE_DX - X0) * MM         # -0.08384 m: tile x 0 in the scene
S0 = 134.025                              # s = S0 - y_tile
TILE_ROOT_Y = (YS0 + S0) * MM             # 0.044285 m: tile y 0 in the scene
PCB_FRONT = PANEL_Z - 7.0                 # 16.65: tile PCB front (component side, toward the panel)
PCB_BACK = PCB_FRONT - BOARD_T            # 15.05: tile PCB back
TILE_ROOT_Z = PCB_BACK * MM               # GLB z = 0 is the PCB core bottom

# Synth J7/J8 (pcbnew reading of sh-101.kicad_pcb, 2026-11-08, read only):
# J7 pads 49..56, J8 pads 1..8, pitch 2.54, pads run +x; x_control = x_synth + 28.1.
SYNTH_DX = 28.1
SYNTH_Y_OFF = 188.73                      # y_scene = y_synth - 188.73 (synth board top z = -0.05)
SYNTH_TOP_Z = -0.05
SYNTH_PIN_Z = SYNTH_TOP_Z + 1.27          # right-angle pin axis, 1.27 mm above the synth board
J7_PAD1 = (210.417199, 178.660235)        # pad "49"
J8_PAD1 = (148.9, 182.3)                  # pad "1"
TILE_PADS = {"J1": (193.97, 103.9), "J2": (132.47, 103.9)}
PIN_PITCH = 2.54
PINS = 8

HOUSING_W = PARTS1["65039-029LF"]["length"]        # 20.17, along the pin row x
HOUSING_T = PARTS1["65039-029LF"]["thickness"]     # 2.55, across the row
HOUSING_D = PARTS1["65039-029LF"]["height"]        # 13.85, along the mating axis
TILE_BODY_H = PARTS1["61300811121"]["body_h"]      # 2.54
WIRE_D = 0.8
WIRE_R = WIRE_D / 2
CABLE_R = 3.0                                      # mm: corner radius of the sideways run
CABLE_RUN_Z = PANEL_Z - 29.65                       # -6.0: depth of the sideways run
CABLE_LANE_S = {"J2": 37.5, "J1": 45.5}             # s of wire 1 of each cable in the sideways run
CABLE_LANE_PITCH = 0.9
CABLE_DX = TILE_EDGE + 33.42 - 140.10               # 172.72: tile J2.1 right of synth J8.1
SYNTH_HOUSING_Z = SYNTH_TOP_Z + HOUSING_T / 2       # bottom on the synth board (1.225)
TILE_MODEL_TOP = PCB_BACK + 1.51                    # the tile GLB's PCB core top (solder mask at 1.56)
TILE_HOUSING_FRONT = PCB_BACK - TILE_BODY_H         # 12.51, against the straight-header body
TILE_HOUSING_EXIT = TILE_HOUSING_FRONT - HOUSING_D  # -1.34
SYNTH_BODY_FRONT = -1.27                            # relative to the pad y: body face toward the 1U row
SYNTH_HOUSING_EXIT = SYNTH_BODY_FRONT - HOUSING_D   # -15.12 relative to the pad y
TILE_Y = TILE_ROOT_Y / MM - 103.9                   # -59.615: tile J1/J2 row, scene y

CABLES = (("J2 -> J8", "J2", J8_PAD1, "J8"), ("J1 -> J7", "J1", J7_PAD1, "J7"))
WIRE_COLOURS = ((0.62, 0.05, 0.04), (0.80, 0.28, 0.03), (0.78, 0.62, 0.06), (0.10, 0.45, 0.10),
                (0.05, 0.38, 0.55), (0.10, 0.18, 0.55), (0.40, 0.12, 0.45), (0.30, 0.30, 0.32))

COLL_TILE = "07 | 1U tile board (KiCad GLB)"
COLL_PANEL = "07 | 1U panel (KiCad GLB, caps)"
COLL_HW = "07 | 1U hardware (illustrative)"
COLL_CABLE = "07 | 1U cables (illustrative)"
COLL_RIG = "07 | 1U camera and lights"
COLL_SYNTH = "07 | 1U SynthBoard (right-angle J7/J8)"
PREFIX = "07 | 1U "


def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opt = {"work": None, "samples": 96, "percent": 100, "render": True}
    i = 0
    while i < len(a):
        if a[i] == "--work":
            opt["work"] = Path(a[i + 1]); i += 1
        elif a[i] == "--samples":
            opt["samples"] = int(a[i + 1]); i += 1
        elif a[i] == "--percent":
            opt["percent"] = int(a[i + 1]); i += 1
        elif a[i] == "--no-render":
            opt["render"] = False
        i += 1
    return opt


def export_glb(pcb, out):
    cmd = [KICAD_CLI, "pcb", "export", "glb", "-D", f"KICAD9_3DMODEL_DIR={MODELS}", "-D",
           f"KICAD10_3DMODEL_DIR={MODELS}", "-f", "--include-silkscreen", "--include-soldermask",
           "-o", str(out), str(pcb)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"kicad-cli glb {pcb.name}: {r.returncode}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    print(f"exported {out.name} ({out.stat().st_size / 1e6:.1f} MB)", flush=True)


def import_raw(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    return [o for o in bpy.data.objects if o not in before]


def import_glb(path, collection, root_name, location, new=None):
    """Import a GLB into `collection` under an Empty at `location` (transforms kept relative to it)."""
    if new is None:
        new = import_raw(path)
    root = bpy.data.objects.new(root_name, None)
    root.empty_display_size = 0.015
    root.location = location
    collection.objects.link(root)
    for o in new:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        collection.objects.link(o)
        if o.parent is None:
            o.parent = root
            o.matrix_parent_inverse = Matrix.Identity(4)
        o["source"] = str(path.name)
        o["sh101_1u"] = True
    root["source"] = str(path.name)
    root["sh101_1u"] = True
    print(f"imported {path.name}: {len(new)} objects", flush=True)
    return root, new


def material(name, rgb, metallic=0.0, rough=0.4):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Roughness"].default_value = rough
    m.diffuse_color = (*rgb, 1)
    return m


def mesh_obj(name, bm, mat, collection, location=(0, 0, 0), smooth=False):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    me.materials.append(mat)
    o = bpy.data.objects.new(name, me)
    o.location = location
    collection.objects.link(o)
    o["sh101_1u"] = True
    o["illustrative"] = True
    return o


def box(x0, x1, y0, y1, z0, z1):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(x1 - x0, y1 - y0, z1 - z0), verts=bm.verts)
    bmesh.ops.translate(bm, vec=((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), verts=bm.verts)
    return bm


def prism(r, h, segs):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r, radius2=r, depth=h)
    return bm


def head_obj(name, me, collection, location, rot_x=0.0):
    """Screw head from a shared mesh of standoffs.py (real ISO 7380 / APM pan-head shapes)."""
    o = bpy.data.objects.new(name, me)
    o.location = location
    o.rotation_euler[0] = rot_x
    collection.objects.link(o)
    o["sh101_1u"] = True
    o["illustrative"] = True
    return o


def tune_panel_materials(objs):
    """Black top mask, bare aluminium core/back, matte white silk (same treatment as add_panel.py)."""
    alu = material("1U | panel aluminium core", (0.80, 0.81, 0.82), metallic=1.0, rough=0.35)
    for o in objs:
        if o.type != "MESH":
            continue
        for i, m in enumerate(o.data.materials):
            if not m or not m.use_nodes:
                continue
            b = m.node_tree.nodes.get("Principled BSDF")
            if not b:
                continue
            c = b.inputs["Base Color"].default_value
            lum = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
            alpha = b.inputs["Alpha"].default_value
            if alpha < 0.99 and lum < 0.05:
                b.inputs["Alpha"].default_value = 1.0
                b.inputs["Base Color"].default_value = (0.008, 0.008, 0.01, 1)
                b.inputs["Roughness"].default_value = 0.50
                b.inputs["Specular IOR Level"].default_value = 0.25
                b.inputs["Coat Weight"].default_value = 0.05
                b.inputs["Coat Roughness"].default_value = 0.45
            elif alpha < 0.99 or (b.inputs["Metallic"].default_value < 0.5 and 0.6 < lum < 0.9):
                o.data.materials[i] = alu
            elif lum > 0.85 and b.inputs["Metallic"].default_value < 0.5:
                b.inputs["Roughness"].default_value = 0.65
            if lum < 0.05:                                     # black mask / black caps: keep the specular low
                b.inputs["Roughness"].default_value = 0.50
                b.inputs["Specular IOR Level"].default_value = 0.25
                b.inputs["Coat Weight"].default_value = 0.05


def ancestor_names(o):
    out = []
    while o is not None:
        out.append(o.name)
        o = o.parent
    return out


def world_bbox(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    return [min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)]


def tile_xy(x, y):
    return ((x + TILE_DX - X0) * MM, (YS0 + S0 - y) * MM)


def synth_xy(x, y):
    return ((x + SYNTH_DX - X0) * MM, (y - SYNTH_Y_OFF) * MM)


# ------------------------------------------------------------------------------------------------ cleanup

def cleanup():
    """Remove objects created by an earlier run (custom property) and their collections."""
    for o in [o for o in bpy.data.objects if o.get("sh101_1u")]:
        bpy.data.objects.remove(o, do_unlink=True)
    for c in [c for c in bpy.data.collections if c.name.startswith(PREFIX)]:
        bpy.data.collections.remove(c)


# ------------------------------------------------------------------------------------------------ synth placement

def old_synth_headers():
    """The two old vertical 1x08 headers at synth J7/J8 (to be replaced in scene 07 only)."""
    out = []
    synth = bpy.data.collections.get("SynthBoard")
    if synth is None:
        raise SystemExit("collection 'SynthBoard' missing: run on SH-101-panel-assembly.blend")
    targets = [synth_xy(J7_PAD1[0] + 3.5 * PIN_PITCH, J7_PAD1[1]),
               synth_xy(J8_PAD1[0] + 3.5 * PIN_PITCH, J8_PAD1[1])]
    for o in synth.all_objects:
        if o.type != "MESH" or not o.name.startswith("PinHeader_1x08_P2.54mm_Vertical"):
            continue
        b = world_bbox([o])
        cx, cy = (b[0][0] + b[1][0]) / 2, (b[0][1] + b[1][1]) / 2
        if any(math.hypot(cx - tx, cy - ty) < 0.001 for tx, ty in targets) and b[1][2] > 5 * MM:
            out.append(o)
    return out


def scene_synth(scene, old):
    """Scene 07 gets a filtered link of SynthBoard without the old vertical J7/J8 headers."""
    synth = bpy.data.collections["SynthBoard"]
    col = bpy.data.collections.get(COLL_SYNTH)
    if col is None:
        col = bpy.data.collections.new(COLL_SYNTH)
    if col.name not in scene.collection.children:
        scene.collection.children.link(col)
    linked = {o.name for o in col.objects}
    for o in synth.all_objects:
        if o in old or o.name in linked:
            continue
        col.objects.link(o)
        linked.add(o.name)
    if synth.name in scene.collection.children:
        scene.collection.children.unlink(synth)
    print(f"scene 07 SynthBoard: {len(col.objects)} objects (old vertical J7/J8 headers left in scenes 01-06: "
          f"{[o.name for o in old]})", flush=True)
    return col


# ------------------------------------------------------------------------------------------------ meshes

class Body:
    """World-space triangles and a BVH of one evaluated object (meshes and bevel curves)."""

    def __init__(self, obj, name=None):
        self.obj = obj
        self.name = name or obj.name
        self._loaded = False
        self._bvh = None
        self._samples = None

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
        self.v = co @ M[:3, :3].T + M[:3, 3]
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

    def samples(self, step=1.0):
        self.load()
        if self._samples is None:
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
    """Surface distance in scene units (metres), 0 when the surfaces intersect, limit when farther than limit."""
    A.load(), B.load()
    if bb_gap(A.bb, B.bb) >= limit:
        return limit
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


def combined_bvh(objs):
    verts, tris, off = [], [], 0
    for o in objs:
        A = Body(o).load()
        verts.append(A.v)
        tris.append(A.t + off)
        off += len(A.v)
    return BVHTree.FromPolygons([tuple(p) for p in np.concatenate(verts).tolist()],
                                np.concatenate(tris).tolist())


def min_to_bvh(pts, bvh):
    best = 1e9
    for p in pts:
        loc = bvh.find_nearest(Vector(tuple(p)))
        if loc[0] is not None:
            best = min(best, (Vector(tuple(p)) - loc[0]).length)
    return best


# ------------------------------------------------------------------------------------------------ hardware / cables

def hardware(tile_col, hw_col):
    steel = material("1U | steel (illustrative)", (0.62, 0.63, 0.65), metallic=1.0, rough=0.28)
    black = material("1U | black oxide screw (illustrative)", (0.02, 0.02, 0.022), metallic=0.55, rough=0.48)
    button = standoffs.build_button_head_mesh()         # ISO 7380: dome and 2.0 AF hex socket
    button.materials.append(black)
    pan = standoffs.build_pan_head_mesh()               # APM RM3X*MM 2701: stainless pan head, Phillips recess
    pan.materials.append(steel)
    plastic = material("1U | black plastic (illustrative)", (0.012, 0.012, 0.014), rough=0.55)
    plastic.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.25
    gold = material("1U | gold pin (illustrative)", (0.85, 0.66, 0.30), metallic=1.0, rough=0.22)

    # four 7 mm F/F standoffs between the panel rear face and the PCB front, and their two screws
    for h in PANEL1["standoff_holes"]:
        x, y = tile_xy(h["x"], h["y"])
        zc = (PANEL_Z + PCB_FRONT) / 2
        mesh_obj(f"07 | 1U standoff {h['ref']} - Wurth 970070321 7 mm", prism(5.5 / math.sqrt(3) * MM, 7.0 * MM, 6),
                 steel, hw_col, (x, y, zc * MM), smooth=False)
        head_obj(f"07 | 1U M3 x 5 button head {h['ref']}", button, hw_col, (x, y, FACE_Z * MM))
        mesh_obj(f"07 | 1U M3 x 5 shaft {h['ref']}", prism(1.5 * MM, 5.0 * MM, 24), black, hw_col,
                 (x, y, (FACE_Z - 2.5) * MM))
        head_obj(f"07 | 1U M3 x 4 pan head {h['ref']}", pan, hw_col, (x, y, PCB_BACK * MM), rot_x=math.pi)
        mesh_obj(f"07 | 1U M3 x 4 shaft {h['ref']}", prism(1.5 * MM, 4.0 * MM, 24), steel, hw_col,
                 (x, y, (PCB_BACK + 2.0) * MM))

    # panel-to-rail screws: heads only - the 1U bar axes are not machined in the case files yet (case geometry.json)
    for h in PANEL1["rail_holes"]:
        x, y = tile_xy(h["x"], h["y"])
        head_obj(f"07 | 1U M3 x 6 button head {h['ref']}", button, hw_col, (x, y, FACE_Z * MM))

    # the 3U rail screws are black ISO 7380 M3 x 6 too (user decision 2026-11-08); changed in this file only
    for o in bpy.data.objects:
        if o.type == "MESH" and o.name.startswith("07 | M3 pan head RAIL"):
            o.data = button

    # the tile GLB's LED model is 15 mm tall (long-lead generic model); replace it with the 5 x 2 x 7 lens of the spec
    red = material("1U | LED lens (illustrative)", (0.55, 0.015, 0.008), rough=0.18)
    red.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (0.55, 0.01, 0.005, 1)
    red.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 0.35
    for op in PANEL1["openings"]:
        if op.get("kind") != "led":
            continue
        x, y = tile_xy(op["cx"], op["cy"])
        b = box(x - 2.5 * MM, x + 2.5 * MM, y - 1.0 * MM, y + 1.0 * MM,
                TILE_MODEL_TOP * MM, (TILE_MODEL_TOP + 7.0) * MM)
        mesh_obj(f"07 | 1U LED {op['ref']} lens 5 x 2 x 7", b, red, tile_col)

    # Würth 61300811021 right-angle headers on the synth, pins toward the 1U row (-y)
    for ref, (px, py) in (("J7", J7_PAD1), ("J8", J8_PAD1)):
        x0, y0 = synth_xy(px, py)
        cx = x0 + (PINS - 1) * PIN_PITCH * MM / 2
        body_len = PARTS1["61300811121"]["body_len"]                     # 20.32 (same WR-PHD body family)
        body = box(cx - body_len * MM / 2, cx + body_len * MM / 2,
                   y0 - 1.27 * MM, y0 + 1.27 * MM,
                   SYNTH_TOP_Z * MM, (SYNTH_TOP_Z + 2.54) * MM)
        mesh_obj(f"07 | 1U {ref} right-angle header 61300811021", body, plastic, hw_col)
        for k in range(PINS):
            xk = x0 + k * PIN_PITCH * MM
            pin = box(xk - 0.32 * MM, xk + 0.32 * MM,
                      y0 - (1.27 + 6.0) * MM, y0 - 1.27 * MM,
                      (SYNTH_PIN_Z - 0.32) * MM, (SYNTH_PIN_Z + 0.32) * MM)
            mesh_obj(f"07 | 1U {ref} pin {k + 1}", pin, gold, hw_col)


def cable_curve(name, p0, p1, lane_y, mat, col):
    """One wire p0 -> p1 (metres): backward out of the tile housing, up to its lane, left along the lane at
    CABLE_RUN_Z, up into the synth housing. Cubic Bezier quarter turns of radius CABLE_R at both corners."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.resolution_u = 32
    cu.bevel_depth = WIRE_R * MM
    cu.bevel_resolution = 4
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(5)
    r, z, q = CABLE_R * MM, CABLE_RUN_Z * MM, 0.5523 * CABLE_R * MM
    up, left, back = Vector((0, 1, 0)), Vector((-1, 0, 0)), Vector((0, 0, -1))
    # point, incoming direction and handle, outgoing direction and handle
    knots = [(p0, back, q, back, 0.5523 * (p0.z - z)),
             (Vector((p0.x, lane_y - r, z)), up, 0.5523 * (lane_y - r - p0.y), up, q),
             (Vector((p0.x - r, lane_y, z)), left, q, left, q),
             (Vector((p1.x + r, lane_y, z)), left, q, left, q),
             (Vector((p1.x, lane_y + r, z)), up, q, up, 0.5 * (p1.y - lane_y - r)),
             (p1, up, 0.5 * (p1.y - lane_y - r), up, q)]
    for b, (co, d0, l0, d1, l1) in zip(sp.bezier_points, knots):
        b.co = co
        b.handle_left_type = b.handle_right_type = "FREE"
        b.handle_left = co - d0 * l0
        b.handle_right = co + d1 * l1
    cu.materials.append(mat)
    o = bpy.data.objects.new(name, cu)
    col.objects.link(o)
    o["sh101_1u"] = True
    o["illustrative"] = True
    return o


def cable_geometry():
    """Expected wire endpoints (scene m) and housing centres from the PCB pads and the housing dimensions."""
    out = []
    for label, tile_ref, synth_pad1, synth_ref in CABLES:
        tx, ty = TILE_PADS[tile_ref]
        sx, sy = synth_pad1
        wires = []
        for k in range(PINS):
            x0 = (tx - X0 + TILE_DX + k * PIN_PITCH) * MM
            x1 = (sx - X0 + SYNTH_DX + k * PIN_PITCH) * MM
            p0 = Vector((x0, TILE_Y * MM, TILE_HOUSING_EXIT * MM))
            p1 = Vector((x1, (sy - SYNTH_Y_OFF + SYNTH_HOUSING_EXIT) * MM, SYNTH_HOUSING_Z * MM))
            wires.append((p0, p1, (YS0 + CABLE_LANE_S[tile_ref] + k * CABLE_LANE_PITCH) * MM))
        tile_c = Vector(((tx + (PINS - 1) * PIN_PITCH / 2 - X0 + TILE_DX) * MM, TILE_Y * MM,
                         ((TILE_HOUSING_FRONT + TILE_HOUSING_EXIT) / 2) * MM))
        synth_c = Vector(((sx + (PINS - 1) * PIN_PITCH / 2 - X0 + SYNTH_DX) * MM,
                          (sy - SYNTH_Y_OFF + SYNTH_BODY_FRONT - HOUSING_D / 2) * MM, SYNTH_HOUSING_Z * MM))
        out.append({"label": label, "tile": tile_ref, "synth": synth_ref, "wires": wires,
                    "tile_c": tile_c, "synth_c": synth_c, "tile_y": ty, "synth_y": sy})
    return out


def cables(cable_col):
    plastic = material("1U | Mini-PV housing (illustrative)", (0.012, 0.012, 0.014), rough=0.55)
    plastic.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.25
    created = []
    for spec in cable_geometry():
        t = spec["tile_c"]
        s = spec["synth_c"]
        created.append(mesh_obj(f"07 | 1U {spec['tile']} Mini-PV housing (tile end)", box(
            t.x - HOUSING_W * MM / 2, t.x + HOUSING_W * MM / 2, t.y - HOUSING_T * MM / 2, t.y + HOUSING_T * MM / 2,
            t.z - HOUSING_D * MM / 2, t.z + HOUSING_D * MM / 2), plastic, cable_col))
        created.append(mesh_obj(f"07 | 1U {spec['synth']} Mini-PV housing (synth end)", box(
            s.x - HOUSING_W * MM / 2, s.x + HOUSING_W * MM / 2, s.y - HOUSING_D * MM / 2, s.y + HOUSING_D * MM / 2,
            s.z - HOUSING_T * MM / 2, s.z + HOUSING_T * MM / 2), plastic, cable_col))
        for k, (p0, p1, lane_y) in enumerate(spec["wires"]):
            mat = material(f"1U | wire {k + 1}", WIRE_COLOURS[k], rough=0.45)
            o = cable_curve(f"07 | 1U {spec['tile']}-{spec['synth']} wire {k + 1}", p0, p1, lane_y, mat, cable_col)
            created.append(o)
    print(f"cables: 4 housings, {sum(len(s['wires']) for s in cable_geometry())} Bezier wires", flush=True)
    return created


# ------------------------------------------------------------------------------------------------ checks

def table(headers, rows):
    widths = [len(h) for h in headers]
    for r in rows:
        widths = [max(w, len(str(c))) for w, c in zip(widths, r)]
    print("  " + "  ".join(str(h).ljust(w) for h, w in zip(headers, widths)))
    for r in rows:
        print("  " + "  ".join(str(c).ljust(w) for c, w in zip(r, widths)))


def check_placement(tile_objs, panel_objs):
    bad = []
    rows = []
    x3 = (PANEL3["outline"][0] - X0) * MM
    x1 = TILE_ROOT_X + PANEL1["outline"][0] * MM
    d = (x1 - x3) / MM
    rows.append(("panel left edge = 3U left + 55HP", f"{d:.3f}", "279.400"))
    if abs(d - 55 * 5.08) > 0.001:
        bad.append(f"1U panel left edge offset {d:.3f} != 279.40")
    jx = TILE_PADS["J2"][0] + TILE_DX
    rows.append(("J2.1 tile x 132.47 -> x_control", f"{jx:.3f}", "349.720"))
    if abs(jx - 349.72) > 0.001:
        bad.append(f"J2.1 x_control {jx:.3f} != 349.72")
    rows.append(("J2.1 from panel left (spec 33.42)", f"{TILE_PADS['J2'][0] - TILE_X0:.3f}", "33.420"))
    s_top = S0 - PANEL1["outline"][1]
    s_bot = S0 - PANEL1["outline"][3]
    rows.append(("panel s range (spec 2.4 .. 42.05)", f"{s_bot:.3f} .. {s_top:.3f}", "2.400 .. 42.050"))
    if abs(s_top - 42.05) > 0.001 or abs(s_bot - 2.4) > 0.001:
        bad.append(f"1U panel s range {s_bot:.3f}..{s_top:.3f} != 2.4..42.05")
    tile_top = S0 - 100.0
    tile_bot = S0 - 121.6
    rows.append(("PCB s range (0.425 to each bar)", f"{tile_bot:.3f} .. {tile_top:.3f}", "12.425 .. 34.025"))
    if abs(tile_top - 34.025) > 0.001 or abs(tile_bot - 12.425) > 0.001:
        bad.append(f"tile PCB s range {tile_bot:.3f}..{tile_top:.3f} != 12.425..34.025")
    # measured panel and board planes (GLB meshes; the caps are separate parts)
    pan = [o for o in panel_objs if o.type == "MESH" and not any(n.startswith("CAP_") for n in ancestor_names(o))]
    core = [o for o in panel_objs if o.type == "MESH" and o.data.name == "sh101-panel-1u_PCB"]
    _, p1 = world_bbox(pan)
    p0, _ = world_bbox(core)
    board = [o for o in tile_objs if o.type == "MESH" and "sh101-sw-1u_PCB" in o.data.name]
    _, b1 = world_bbox(board)
    rows.append(("1U panel rear / face z (mm)", f"{p0[2] / MM:.2f} / {p1[2] / MM:.2f}", f"{PANEL_Z:.2f} / {FACE_Z:.2f}"))
    if abs(p0[2] / MM - PANEL_Z) > 0.06 or abs(p1[2] / MM - FACE_Z) > 0.06:
        bad.append(f"1U panel z {p0[2] / MM:.3f}..{p1[2] / MM:.3f} != {PANEL_Z}..{FACE_Z}")
    rows.append(("PCB front setback from panel rear", f"{(PANEL_Z - b1[2] / MM):.3f}", "7.000 +-0.10"))
    if abs((PANEL_Z - b1[2] / MM) - 7.0) > 0.10:
        bad.append(f"PCB front setback {PANEL_Z - b1[2] / MM:.3f} != 7.0")
    print("placement checks (mm):")
    table(("check", "measured", "expected"), rows)
    if bad:
        raise SystemExit("placement checks failed:\n  " + "\n  ".join(bad))
    return rows


def check_caps(panel_objs):
    """The seven B32 caps come from the 1U panel GLB; centres and top height against panel.json."""
    caps = [o for o in panel_objs if o.type == "MESH" and any(n.startswith("CAP_") for n in ancestor_names(o))]
    rows, bad = [], []
    for c in PANEL1["caps"]:
        x, y = tile_xy(c["x"], c["y"])
        hit = []
        for o in caps:
            b = world_bbox([o])
            cx, cy = (b[0][0] + b[1][0]) / 2, (b[0][1] + b[1][1]) / 2
            if math.hypot(cx - x, cy - y) < 0.0005:
                hit.append((o, b))
        if not hit:
            bad.append(f"{c['ref']}: cap not found at ({c['x']}, {c['y']})")
            continue
        o, b = hit[0]
        rows.append((c["ref"], f"{(b[0][0] + b[1][0]) / 2 / MM:.3f}, {(b[0][1] + b[1][1]) / 2 / MM:.3f}",
                     f"{b[1][2] / MM - FACE_Z:.3f}", "1.4 +-0.05"))
        if abs(b[1][2] / MM - (FACE_Z + 1.4)) > 0.05:
            bad.append(f"{c['ref']}: top {b[1][2] / MM:.3f} != {FACE_Z + 1.4:.3f}")
    print(f"caps: {len(caps)} meshes with CAP_ parents, {len(rows)} matched")
    print("  ref        centre scene x,y (mm)   top above face (mm)  expected")
    for r in rows:
        print(f"  {r[0]:8s}  {r[1]:>24s}  {r[2]:>18s}  {r[3]}")
    if len(rows) != len(PANEL1["caps"]):
        bad.append(f"matched {len(rows)} caps, expected {len(PANEL1['caps'])}")
    if bad:
        raise SystemExit("cap checks failed:\n  " + "\n  ".join(bad))


def check_cable_ends():
    """Curve endpoints against the connector-derived points; housing centres and pin order."""
    specs = cable_geometry()
    rows, bad = [], []
    for spec in specs:
        max_err = 0.0
        for k, (p0, p1, _) in enumerate(spec["wires"]):
            o = bpy.data.objects.get(f"07 | 1U {spec['tile']}-{spec['synth']} wire {k + 1}")
            if o is None or o.type != "CURVE":
                bad.append(f"{spec['label']} wire {k + 1}: missing")
                continue
            b0, *_, b1 = o.data.splines[0].bezier_points
            e0 = (Vector(b0.co) - p0).length / MM
            e1 = (Vector(b1.co) - p1).length / MM
            max_err = max(max_err, e0, e1)
        rows.append((spec["label"], spec["tile"], spec["synth"], f"{max_err:.6f}", "0.050"))
        if max_err > 0.05:
            bad.append(f"{spec['label']}: wire end error {max_err:.4f} mm > 0.05")
        # housings: measured bbox centre against the computed centre
        for kind, c in (("tile", spec["tile_c"]), ("synth", spec["synth_c"])):
            o = bpy.data.objects.get(f"07 | 1U {spec['tile'] if kind == 'tile' else spec['synth']} "
                                     f"Mini-PV housing ({kind} end)")
            if o is None:
                bad.append(f"{spec['label']} {kind} housing missing")
                continue
            b = world_bbox([o])
            cen = Vector(((b[0][0] + b[1][0]) / 2, (b[0][1] + b[1][1]) / 2, (b[0][2] + b[1][2]) / 2))
            e = (cen - c).length / MM
            if e > 0.05:
                bad.append(f"{spec['label']} {kind} housing centre off {e:.3f} mm")
    print("cable ends vs connectors (mm):")
    table(("cable", "tile", "synth", "max wire end error", "limit"), rows)
    if bad:
        raise SystemExit("cable end checks failed:\n  " + "\n  ".join(bad))
    return specs


def centre_line(obj, n=48):
    """Points (mm) along a wire's Bezier centre line."""
    pts = []
    bp = obj.data.splines[0].bezier_points
    for a, b in zip(bp, bp[1:]):
        for i in range(n):
            t = i / n
            pts.append((a.co * (1 - t) ** 3 + a.handle_right * 3 * t * (1 - t) ** 2
                        + b.handle_left * 3 * t * t * (1 - t) + b.co * t ** 3) / MM)
    return pts + [bp[-1].co / MM]


def check_wires(specs):
    """Drawn lengths, and the closest approach of any two of the 16 wires."""
    lines = [(f"{s['tile']}-{s['synth']} wire {k + 1}",
              centre_line(bpy.data.objects[f"07 | 1U {s['tile']}-{s['synth']} wire {k + 1}"]))
             for s in specs for k in range(PINS)]
    cut = {c["from_ref"]: c for c in cg.tile_cables()}
    for s in specs:
        ls = [sum((b - a).length for a, b in zip(p, p[1:])) for n, p in lines if n.startswith(s["tile"] + "-")]
        c = cut[s["tile"]]
        print(f"cable {s['label']} ({c['name']}): drawn wire {min(ls):.1f} .. {max(ls):.1f} mm between the housing "
              f"rear ends, cut length {c['length_mm']} mm")
        if c["length_mm"] < max(ls) + 30 or abs(max(ls) - cg.TILE_DRAWN[c["name"]]) > 0.5:
            raise SystemExit(f"{c['name']}: drawn {max(ls):.1f} mm does not match cable_geometry.TILE_DRAWN or the "
                             f"cut length {c['length_mm']} mm")
    fine = {}
    for n, p in lines:                                   # 0.5 mm steps along the long straight too
        q = [a.lerp(b, i / m) for a, b in zip(p, p[1:]) for m in [max(1, math.ceil((b - a).length / 0.5))]
             for i in range(m)] + [p[-1]]
        fine[n] = np.array([tuple(v) for v in q])
    best = (1e9, "")
    names = list(fine)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            d = min(float(np.sqrt(((fine[b] - v) ** 2).sum(1)).min()) for v in fine[a])
            best = min(best, (d - WIRE_D, f"{a} / {b}"))
    print(f"closest two wires: {best[0]:.3f} mm surface to surface ({best[1]}), required >= 0")
    if best[0] < 0:
        raise SystemExit(f"wires touch: {best[1]} {best[0]:.3f} mm")


def check_crossing(specs):
    rows, bad = [], []
    for spec in specs:
        xs0 = [w[0].x / MM for w in spec["wires"]]
        xs1 = [w[1].x / MM for w in spec["wires"]]
        dx = max(abs(a - b - CABLE_DX) for a, b in zip(xs0, xs1))
        mono = all(xs0[i + 1] > xs0[i] for i in range(PINS - 1)) and all(xs1[i + 1] > xs1[i] for i in range(PINS - 1))
        rows.append((spec["label"], f"{xs0[0]:.3f}..{xs0[-1]:.3f}", f"{xs1[0]:.3f}..{xs1[-1]:.3f}",
                     f"{dx:.4f}", "yes" if mono else "NO"))
        if dx > 0.05 or not mono:
            bad.append(f"{spec['label']}: pin order / sideways offset failed (max dx {dx:.4f}, monotonic {mono})")
    # ranges must not interleave (J2/J8 on the left, J1/J7 on the right)
    a, b = specs[0]["wires"], specs[1]["wires"]
    if max(w[0].x for w in a) >= min(w[0].x for w in b):
        bad.append("cable x ranges overlap: J2/J8 and J1/J7 are crossed")
    print(f"pin order (x in scene mm; dx = |tile - synth - {CABLE_DX:.2f}|):")
    table(("cable", "tile pin x", "synth pin x", "max dx", "pin order"), rows)
    if bad:
        raise SystemExit("cable crossing checks failed:\n  " + "\n  ".join(bad))


def check_bars(tile_objs, panel_objs):
    bars = [bpy.data.objects.get(n) for n in ("Bar 1U bottom 12x8", "Mid bar 20x8", "Bar 3U top 12x8")]
    bars = [b for b in bars if b is not None]
    if len(bars) != 3:
        raise SystemExit("three rail bars missing from scene 07")
    bar_b = [Body(b) for b in bars]
    # tile objects: the board, caps, standoffs, screws, headers, housings and wires; only the panel rests on the bars
    objs = [o for o in tile_objs if o.type == "MESH"]
    skip = {o for o in panel_objs if o.type == "MESH"
            and not any(n.startswith("CAP_") for n in ancestor_names(o))}
    rows, bad, worst = [], [], 1e9
    for o in objs:
        if o in skip:
            continue
        B = Body(o)
        for bar, bar_name in zip(bar_b, ("1U bottom", "mid", "3U top")):
            if bb_gap(B.load().bb, bar.load().bb) > 2.0 * MM:
                continue
            d = pair_dist(B, bar, 2.0 * MM) / MM
            if d < worst:
                worst = d
            if d < 2.0:
                rows.append((o.name.replace("07 | 1U ", ""), bar_name, f"{d:.3f}", "> 0"))
            if d <= 0.0:
                bad.append(f"{o.name} intersects bar {bar_name}")
    # the panel is at the bar top face by design; report the core rear face (caps are separate parts)
    core = [o for o in panel_objs if o.type == "MESH" and o.data.name == "sh101-panel-1u_PCB"]
    p0, _ = world_bbox(core)
    print(f"tile panel core rear face z = {p0[2] / MM:.3f} mm, bar top z = 23.650 (rests on the bars by design)")
    print(f"tile objects within 2 mm of a bar (worst {worst:.3f} mm; panel excluded, it rests on the bars):")
    table(("object", "bar", "distance", "required"), rows)
    if bad:
        raise SystemExit("bar intersection checks failed:\n  " + "\n  ".join(bad))
    return rows


def check_control_clearance(cable_objs):
    ctl = bpy.data.collections.get(SCENE + " | ControlBoard (working board, KiCad GLB)")
    if ctl is None:
        raise SystemExit("control board collection missing")
    meshes = [o for o in ctl.all_objects if o.type == "MESH"]
    bvh = combined_bvh(meshes)
    best, who = 1e9, None
    for o in cable_objs:
        B = Body(o).load()
        d = min_to_bvh(B.samples(0.5), bvh) / MM - WIRE_R
        if d < best:
            best, who = d, o.name
    print(f"cable clearance to the control board: {best:.3f} mm (surface, {who}), required >= 1.000")
    if best < 1.0:
        raise SystemExit(f"cable clearance to the control board {best:.3f} mm < 1.0")


def check_headers():
    """Right-angle header pins on the synth and the straight tile headers in the tile GLB."""
    rows, bad = [], []
    for ref, (px, py) in (("J7", J7_PAD1), ("J8", J8_PAD1)):
        x0, y0 = synth_xy(px, py)
        body = bpy.data.objects.get(f"07 | 1U {ref} right-angle header 61300811021")
        if body is None:
            bad.append(f"{ref} right-angle header missing")
            continue
        b = world_bbox([body])
        rows.append((f"{ref} body", f"x {(b[0][0] - x0) / MM:+.2f}..{(b[1][0] - x0) / MM:+.2f}, "
                                    f"z {(b[0][2] / MM):.2f}..{(b[1][2] / MM):.2f}",
                     "body -1.27..19.05, z -0.05..2.49"))
        if abs(b[0][2] / MM - SYNTH_TOP_Z) > 0.05 or abs(b[1][2] / MM - (SYNTH_TOP_Z + 2.54)) > 0.05:
            bad.append(f"{ref} body z {b[0][2] / MM:.2f}..{b[1][2] / MM:.2f}")
        pin = bpy.data.objects.get(f"07 | 1U {ref} pin 1")
        if pin is None:
            bad.append(f"{ref} pin 1 missing")
        else:
            pb = world_bbox([pin])
            ytip = pb[0][1] / MM
            ypad = (py - SYNTH_Y_OFF)
            rows.append((f"{ref} pin 1 tip", f"y {ytip:.2f} (pad y {ypad:.2f}), z {(pb[0][2] + pb[1][2]) / 2 / MM:.3f}",
                         "tip 7.27 mm toward the 1U row, z 1.22"))
            if ytip > ypad - 6.9 or abs((pb[0][2] + pb[1][2]) / 2 / MM - SYNTH_PIN_Z) > 0.05:
                bad.append(f"{ref} pin 1 geometry wrong: tip y {ytip:.2f}, z {(pb[0][2] + pb[1][2]) / 2 / MM:.3f}")
    # tile straight headers from the tile GLB (identified by the GLB data name and the pad row)
    for ref, (tx, _) in TILE_PADS.items():
        exp_x = (tx + (PINS - 1) * PIN_PITCH / 2 + TILE_DX - X0) * MM
        found = None
        for o in bpy.data.objects:
            if o.type != "MESH" or not o.data.name.startswith("PinHeader_1x08"):
                continue
            b = world_bbox([o])
            cx, cy = (b[0][0] + b[1][0]) / 2, (b[0][1] + b[1][1]) / 2
            if abs(cx - exp_x) < 0.1 * MM and abs(cy - TILE_Y * MM) < 0.1 * MM:
                found = o
                break
        if found is None:
            bad.append(f"tile header {ref} not found")
            continue
        b = world_bbox([found])
        cx = (b[0][0] + b[1][0]) / 2
        rows.append((f"tile {ref} header", f"x centre {cx / MM:.3f} (pads {exp_x / MM:.3f}), z {b[0][2] / MM:.2f}..{b[1][2] / MM:.2f}",
                     "x centre = pads centre"))
        if abs(cx - exp_x) > 0.05:
            bad.append(f"tile {ref} header centre {cx / MM:.3f} != {exp_x / MM:.3f}")
    print("headers (mm):")
    table(("header", "measured", "expected"), rows)
    if bad:
        raise SystemExit("header checks failed:\n  " + "\n  ".join(bad))


# ------------------------------------------------------------------------------------------------ camera / render

def look_at(obj, target, up):
    f = (Vector(target) - obj.location).normalized()
    r = f.cross(Vector(up)).normalized()
    u = r.cross(f)
    obj.rotation_euler = Matrix((r, u, -f)).transposed().to_euler()


def add_camera(scene, col, name, loc, target, lens, ortho=None, up=(0, 1, 0)):
    cd = bpy.data.cameras.new(name)
    cd.lens, cd.clip_start, cd.clip_end = lens, 0.002, 50
    if ortho:
        cd.type, cd.ortho_scale = "ORTHO", ortho
    co = bpy.data.objects.new(name, cd)
    col.objects.link(co)
    co["sh101_1u"] = True
    co.location = Vector(loc)
    look_at(co, target, up)
    return co


def add_light(scene, col, name, loc, target, energy, size, color=(1, 1, 1)):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy, ld.size, ld.color = energy, size, color
    lo = bpy.data.objects.new(name, ld)
    col.objects.link(lo)
    lo["sh101_1u"] = True
    lo.location = Vector(loc)
    lo.rotation_euler = (Vector(target) - lo.location).to_track_quat("-Z", "Y").to_euler()
    return lo


def render_to(scene, path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True, scene=scene.name)
    print(f"rendered {path.name} {path.stat().st_size / 1e6:.2f} MB", flush=True)
    if path.stat().st_size > 5e6:
        raise SystemExit(f"{path.name} is larger than 5 MB")


def setup_render(scene, rig_col, samples, percent):
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.adaptive_threshold = 0.02
    scene.cycles.max_bounces = 8
    scene.cycles.device = "GPU"
    scene.render.resolution_x, scene.render.resolution_y = 2400, 1500
    scene.render.resolution_percentage = percent
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 100
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    try:
        prefs.compute_device_type = "METAL"
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == "METAL"
    except Exception as e:                                   # noqa: BLE001
        print("Metal unavailable, CPU:", e, flush=True)
        scene.cycles.device = "CPU"

    # panel centre (scene m)
    (px0, py0), (px1, py1) = tile_xy(PANEL1["outline"][0], PANEL1["outline"][1]), tile_xy(
        PANEL1["outline"][2], PANEL1["outline"][3])
    centre = Vector(((px0 + px1) / 2, (py0 + py1) / 2, FACE_Z * MM))
    cam = add_camera(scene, rig_col, "07 | 1U front 3/4 camera", centre + Vector((0.115, -0.075, 0.30)),
                     centre + Vector((0.0, 0.0, -0.006)), 55, up=(0, 1, 0))
    scene.camera = cam
    # the shared studio softboxes light the 1U panel too; the cables get their own light, off for the front render
    cable_light = add_light(scene, rig_col, "07 | 1U cable light", (0.100, 0.150, -0.450),
                            (0.002, -0.040, 0.000), 18.0, 0.50, (1.0, 0.96, 0.90))
    cable_light.hide_render = True
    # both cables from the rear and slightly below: the tile is on the left, the synth headers on the right
    cable_cam = add_camera(scene, rig_col, "07 | 1U cable camera", (0.008, -0.200, -0.400),
                           (0.008, -0.048, 0.000), 50, ortho=0.300, up=(0, 1, 0))
    return cam, cable_cam, cable_light


def render(scene, cam, cable_cam, cable_light):
    scene.camera = cam
    render_to(scene, OUT_PNG)
    # cable view: hide both panels, the control board, the bars, the synth board and the studio backdrop (it stands
    # behind the panels); keep the tile board rear, the housings and the right-angle headers
    lc = scene.view_layers[0].layer_collection.children
    hide = (SCENE + " | Front panel (KiCad GLB, caps and knobs)",
            SCENE + " | ControlBoard (working board, KiCad GLB)",
            SCENE + " | Standoffs, screws, rails (illustrative)",
            COLL_PANEL, COLL_SYNTH, "Spacers", "Studio | softboxes and backdrop")
    for n in hide:
        if n in lc:
            lc[n].exclude = True
    cable_light.hide_render = False
    scene.camera = cable_cam
    scene.render.resolution_x, scene.render.resolution_y = 2400, 1500
    render_to(scene, OUT_SECTION)
    cable_light.hide_render = True
    for n in hide:
        if n in lc:
            lc[n].exclude = False


# ------------------------------------------------------------------------------------------------ main

def main():
    opt = args()
    started = time.monotonic()
    scene = bpy.data.scenes.get(SCENE)
    if scene is None:
        raise SystemExit(f"scene {SCENE!r} missing: run on SH-101-panel-assembly.blend")
    for w in bpy.context.window_manager.windows:
        w.scene = scene

    work = opt["work"] or Path(tempfile.mkdtemp(prefix="sh101-panel-1u-glb-"))
    work.mkdir(parents=True, exist_ok=True)
    tile_glb, panel_glb = work / "tile-1u.glb", work / "panel-1u.glb"
    if not tile_glb.exists():
        export_glb(TILE_PCB, tile_glb)
    if not panel_glb.exists():
        export_glb(PANEL1_PCB, panel_glb)

    cleanup()
    old = old_synth_headers()
    scene_synth(scene, old)

    cols = {}
    for name in (COLL_TILE, COLL_PANEL, COLL_HW, COLL_CABLE, COLL_RIG):
        c = bpy.data.collections.new(name)
        scene.collection.children.link(c)
        cols[name] = c

    # tile board GLB (caps removed: the panel GLB carries the seven caps)
    tile_new = import_raw(tile_glb)
    caps = [o for o in tile_new if o.type == "MESH" and "b32-1310" in o.data.name]
    for o in caps:
        tile_new.remove(o)
        bpy.data.objects.remove(o, do_unlink=True)
    old_leds = [o for o in tile_new if o.type == "MESH" and o.data.name.startswith("LED_Rectangular")]
    for o in old_leds:
        tile_new.remove(o)
        bpy.data.objects.remove(o, do_unlink=True)
    import_glb(tile_glb, cols[COLL_TILE], "07 | 1U tile board placement",
               (TILE_ROOT_X, TILE_ROOT_Y, TILE_ROOT_Z), new=tile_new)
    print(f"tile GLB caps left to the panel GLB: removed {len(caps)} duplicate cap meshes; "
          f"replaced {len(old_leds)} long-lead LED models", flush=True)

    panel_new = import_raw(panel_glb)
    import_glb(panel_glb, cols[COLL_PANEL], "07 | 1U panel placement",
               (TILE_ROOT_X, TILE_ROOT_Y, PANEL_Z * MM), new=panel_new)
    tune_panel_materials(panel_new)
    bpy.context.view_layer.update()

    hardware(cols[COLL_TILE], cols[COLL_HW])
    cables(cols[COLL_CABLE])
    bpy.context.view_layer.update()

    tile_objs = list(cols[COLL_TILE].all_objects) + list(cols[COLL_PANEL].all_objects) + \
        list(cols[COLL_HW].all_objects) + list(cols[COLL_CABLE].all_objects)
    panel_objs = list(cols[COLL_PANEL].all_objects)
    cable_objs = list(cols[COLL_CABLE].all_objects)

    check_placement(tile_objs, panel_objs)
    check_caps(panel_objs)
    specs = check_cable_ends()
    check_crossing(specs)
    check_wires(specs)
    check_bars(tile_objs, panel_objs)
    check_control_clearance(cable_objs)
    check_headers()

    cam, cable_cam, cable_light = setup_render(scene, cols[COLL_RIG], opt["samples"], opt["percent"])
    scene["description"] = ("1U button tile (28HP, left edge at 55HP) on the 3U panel assembly: tile PCB 7 mm behind the panel, "
                            "panel JLCPCB aluminium 1.6 mm; Würth 61300811021 right-angle synth headers, "
                            "two Mini-PV cables (8 x 0.8 mm) from the straight tile headers to J7/J8. "
                            "Standoffs, screws, headers and cables are illustrative.")
    scene["sources"] = json.dumps({"tile": str(TILE_PCB.relative_to(ROOT)),
                                   "panel_1u": str(PANEL1_PCB.relative_to(ROOT)),
                                   "synth": f"scene 01 SynthBoard; J7/J8 pads from {SYNTH_PCB.relative_to(ROOT)} (pcbnew, read only)",
                                   "panel_json": "panels/sh101-panel-1u/panel.json",
                                   "parts": "panels/parts_1u.json"})
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT_BLEND), compress=True, copy=True)
    print(f"saved {OUT_BLEND.name} in {time.monotonic() - started:.0f} s", flush=True)
    if opt["render"]:
        render(scene, cam, cable_cam, cable_light)
        print(f"rendered in {time.monotonic() - started:.0f} s", flush=True)


main()
