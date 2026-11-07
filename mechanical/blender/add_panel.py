"""Add the 3U front panel to the SH-101 Blender studio (front-panel plan, Task 6).

Run it on the existing studio file; it adds scene '07 | Front panel 3U' and saves a NEW .blend (the eight-connector
file is not overwritten, the other scripts here are untouched):

  /Applications/Blender.app/Contents/MacOS/Blender -b mechanical/blender/SH-101-eight-connectors.blend \\
      --python mechanical/blender/add_panel.py -- [--work DIR] [--samples N] [--percent P] [--no-render]

1. kicad-cli exports GLB meshes into --work (default: a temporary directory; the KiCad files are only read):
   the working control board sh101-control/sh-101_control_board.kicad_pcb and the panel
   panels/sh101-panel-3u/sh101-panel-3u.kicad_pcb with its slider-cap and knob models.
2. Scene 07 links the scene-01 collections 'SynthBoard' (manufactured synth Rev-A from the FreeCAD assembly),
   'Spacers' (illustrative 12 mm synth-control spacers) and the studio backdrop and lights - all unchanged.
3. The KiCad meshes go into the scene-01 frame (metres): KiCad (x, y) mm -> ((x - 301.09) / 1000, (204.875 - y) / 1000),
   the transform that puts the control board's H1-H7 on the synth's H1-H7 spacers (mesh-manifest.json; all seven holes
   agree), as the old control board of scene 01 sits.  The control board's core bottom is at z = 12.05 mm as in
   scene 01 (12 mm between the facing solder-mask surfaces); the panel's underside is STANDOFF_H = 10.0 mm above the
   control board's top (Wurth 970100321 standoffs, panels/stack.json), its face 11.6 mm above it (JLCPCB aluminium
   1.6 mm, panels/fab.md).
4. Slider settings (PATCH, a typical SH-101 bass sound): the board's slider models have their levers at the pin-1 end
   ("0") and the panel's caps sit at mid-travel; each slider's lever (PTA: the homemade model's lever solid; PTL30: the
   loose parts of the Bourns model that rise above the body - lever and LED light guide) is split off and moved, and
   its cap with it, to the setting's point on the 0-10 scale (panel.json graphics.slider_scale_ends, the scale the
   silkscreen prints).  The script checks every lever against its cap and slot and prints the table.
5. Illustrative hardware: 8 hex standoffs 5.5 AF x 10 at panels/standoffs.json, M3 pan heads (ISO 7045, dk 5.6, k 2.4)
   on the face at every standoff and rail hole, M3 x 6 shafts at the rail holes.
   Rails (z_rails.py, not illustrative): three aluminium bars of 528.3 mm (104HP), 8 mm deep, top face on the panel's
   underside: "Bar 3U top 12x8", "Mid bar 20x8" (on the 3U/1U row boundary), "Bar 1U bottom 12x8" (case spec, Amendment 2),
   each with blind M3 holes (6 mm) in the panel's hole columns (the 1U bars use the same columns: an assumption until the
   1U panel spec) and an axial M4 end bore (dia 3.3, 5 mm drill) in each end; M3 holes only where the workshop taps them (case geometry.json: mid bar s = 49.875, 3U-top s = 172.375 without the two end columns; the 1U axes stay solid).  The script measures the bars back from their meshes and stops
   (SystemExit) unless every one of the 12 panel rail holes has a bar hole within 0.05 mm (depth 6 +-0.05), the 1U-row
   holes sit on the spec axes, the bar edges / thickness / top face / M4 holes match the spec, no bar touches the boards,
   standoffs, spacers or synth board, the clearance is >= 0.5 mm and the bars do not touch each other; it prints the
   tables.  Option --rails black for black bars;
   --allow-conflicts prints failed checks and renders anyway.
6. Camera front 3/4 (module up = the panel's top edge) with the studio lights; renders mechanical/blender/SH-101-panel-assembly.png and saves
   mechanical/blender/SH-101-panel-assembly.blend (large: not in git); also SH-101-rails-end.png (the 3U-top bar end in section: panel on the bar, M3 screw in its blind hole, board behind) and SH-101-rails-4U.png (the three bars from behind).
"""
import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE_ = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE_))

import bmesh
import bpy
from mathutils import Matrix, Vector

import z_rails
import standoffs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CONTROL_PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
PANEL_DIR = ROOT / "panels" / "sh101-panel-3u"
PANEL_PCB = PANEL_DIR / "sh101-panel-3u.kicad_pcb"
STACK = json.loads((ROOT / "panels" / "stack.json").read_text())
STANDOFFS = json.loads((ROOT / "panels" / "standoffs.json").read_text())
PANEL_JSON = json.loads((PANEL_DIR / "panel.json").read_text())
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
MODELS = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels"
OUT_PNG = HERE / "SH-101-panel-assembly.png"
OUT_END = HERE / "SH-101-rails-end.png"
OUT_4U = HERE / "SH-101-rails-4U.png"
OUT_BLEND = HERE / "SH-101-panel-assembly.blend"
PROFILE = json.loads((HERE / "zrail_profile.json").read_text())
CASE_GEOM = json.loads((ROOT / "mechanical" / "case" / "out" / "geometry.json").read_text())   # which bar holes the workshop taps
SCENE = "07 | Front panel 3U"

MM = 0.001
X0, Y0 = 301.09, 204.875             # KiCad mm -> scene: ((x - X0) mm, (Y0 - y) mm); H1-H7 fit, see the docstring
CONTROL_Z = 12.05                     # control board core bottom (scene 01: control_PCB001 z 12.05 .. 13.56)
BOARD_T = 1.6                         # control board thickness (KiCad places top-side models at the core bottom + 1.6)
SCREW_L = 6.0          # M3 x 6 (BOM): 4.4 mm into the bar below the 1.6 mm panel; the blind hole is 6 mm
STANDOFF_H = STACK["standoff"]["h"]   # 10.0: control board top -> panel underside
PANEL_T = STACK["panel_t"]            # 1.6 (JLCPCB aluminium)
PANEL_Z = CONTROL_Z + BOARD_T + STANDOFF_H        # panel core bottom (KiCad GLB z = 0 of the panel)
FACE_Z = PANEL_Z + PANEL_T

# Slider settings, 0-10 on the panel scale (0 = the pin-1 end): a typical SH-101 bass - saw + sub-oscillator, low cutoff
# with some resonance and envelope, short decay, no modulation.
PATCH = {
    "RV10": 3,    # MODULATOR RATE
    "RV11": 0,    # VCO MOD
    "RV12": 2,    # VCO PULSE WIDTH
    "RV13": 0,    # SOURCE MIXER square
    "RV14": 9,    # SOURCE MIXER saw
    "RV15": 6,    # SOURCE MIXER SUB OSC
    "RV16": 0,    # SOURCE MIXER NOISE
    "RV17": 3,    # VCF FREQ
    "RV18": 4,    # VCF RES
    "RV19": 6,    # VCF ENV
    "RV20": 0,    # VCF MOD
    "RV21": 5,    # VCF KYBD
    "RV22": 0,    # ENV A
    "RV23": 4,    # ENV D
    "RV24": 3,    # ENV S
    "RV25": 2,    # ENV R
}
SCALE_ENDS = PANEL_JSON["graphics"]["slider_scale_ends"]   # {ref: {"0": [x, y], "10": [x, y]}} KiCad mm, cap centre
LEVER_ABOVE = 12.0          # GLB z (mm above the board core bottom) a lever part rises above; slider bodies end < 9


def tap_lookup():
    """{(round(KiCad y, 3), column index): tapped?} from the case geometry.json bars (m3_axes + m3_tap, m3_tap_cols_x)."""
    out = {}
    for b in CASE_GEOM["bars"]:
        cols = {round(c, 3) for c in b["m3_tap_cols_x"]}
        for s_ax, tap in zip(b["m3_axes"], b["m3_tap"]):
            for i, c in enumerate(b["m3_cols_x"]):
                out[(round(294.615 - s_ax, 3), i)] = bool(tap and round(c, 3) in cols)
    return out


def untapped_rail_refs():
    """Refs of the panel rail holes whose bar hole is not tapped (no screw there)."""
    tl = tap_lookup()
    hx = sorted({h["x"] for h in PANEL_JSON["rail_holes"]})
    return {h["ref"] for h in PANEL_JSON["rail_holes"] if not tl[(round(h["y"], 3), hx.index(h["x"]))]}


def kxy(x, y):
    return ((x - X0) * MM, (Y0 - y) * MM)


def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opt = {"work": None, "samples": 128, "percent": 100, "render": True, "rails": "silver", "allow": False}
    i = 0
    while i < len(a):
        if a[i] == "--work":
            opt["work"] = Path(a[i + 1]); i += 1
        elif a[i] == "--samples":
            opt["samples"] = int(a[i + 1]); i += 1
        elif a[i] == "--percent":
            opt["percent"] = int(a[i + 1]); i += 1
        elif a[i] == "--rails":
            opt["rails"] = a[i + 1]; i += 1
        elif a[i] == "--allow-conflicts":
            opt["allow"] = True
        elif a[i] == "--no-render":
            opt["render"] = False
        i += 1
    return opt


def export_glb(pcb, out, extra=()):
    cmd = [KICAD_CLI, "pcb", "export", "glb", "-D", f"KICAD9_3DMODEL_DIR={MODELS}", "-D",
           f"KICAD10_3DMODEL_DIR={MODELS}", "-f", "--include-silkscreen", "--include-soldermask", *extra,
           "-o", str(out), str(pcb)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"kicad-cli glb {pcb.name}: {r.returncode}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    print(f"exported {out.name} ({out.stat().st_size / 1e6:.1f} MB)", flush=True)


def base(name):
    return name.rsplit(".", 1)[0] if name[-4:-3] == "." and name[-3:].isdigit() else name


def descendants(o):
    out = []
    for c in o.children:
        out += [c] + descendants(c)
    return out


def world_bbox(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    return [min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)]


def split_high_parts(obj, z_min_top):
    """Loose parts of obj's mesh whose world top is above z_min_top -> a new object (same parent and transform);
    returns it, or obj itself when every part qualifies, or None when none does."""
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    root = list(range(len(bm.verts)))

    def find(i):
        while root[i] != i:
            root[i] = root[root[i]]
            i = root[i]
        return i
    for e in bm.edges:
        a, b = find(e.verts[0].index), find(e.verts[1].index)
        if a != b:
            root[a] = b
    mw = obj.matrix_world
    top = {}
    for v in bm.verts:
        r = find(v.index)
        top[r] = max(top.get(r, -1e9), (mw @ v.co).z)
    high = {r for r, z in top.items() if z > z_min_top}
    bm.free()
    if not high:
        return None
    if len(high) == len(top):
        return obj
    lever = obj.copy()
    lever.data = obj.data.copy()
    lever.name = obj.name + " | lever"
    for c in obj.users_collection:
        c.objects.link(lever)
    for o, keep_high in ((lever, True), (obj, False)):
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.verts.ensure_lookup_table()
        drop = [v for v in bm.verts if (find(v.index) in high) != keep_high]
        bmesh.ops.delete(bm, geom=drop, context="VERTS")
        bm.to_mesh(o.data)
        bm.free()
    return lever


def set_patch(ctl_new, pnl_new):
    """Move each slider's lever (control-board GLB) and its cap (panel GLB) to the PATCH setting; GLB frame (metres,
    KiCad y negated), right after import.  Returns the lever objects split off (new objects) and the check table."""
    bpy.context.view_layer.update()
    created = []
    by = {base(o.name): o for o in ctl_new}
    caps = {base(o.name): o for o in pnl_new}
    rows = []
    for ref, v in PATCH.items():
        node, cap = by.get(ref), caps.get(f"CAP_{ref}")
        if node is None or cap is None:
            raise SystemExit(f"{ref}: no GLB node {ref!r} / CAP_{ref}")
        p0, p10 = (Vector(SCALE_ENDS[ref][k]) for k in ("0", "10"))
        u = (p10 - p0).normalized()
        mid = (p0 + p10) / 2
        target = p0 + (p10 - p0) * (v / 10.0)                      # KiCad mm, cap / lever centre at the setting
        levers = [x for x in (split_high_parts(m, LEVER_ABOVE * MM) for m in descendants(node) if m.type == "MESH")
                  if x is not None]
        if not levers:
            raise SystemExit(f"{ref}: no lever part above {LEVER_ABOVE} mm")
        created += [lv for lv in levers if lv.name.endswith(" | lever")]
        bpy.context.view_layer.update()
        (x0, y0, _), (x1, y1, _) = world_bbox(levers)
        lever_at = Vector(((x0 + x1) / 2 / MM, -(y0 + y1) / 2 / MM))   # KiCad mm
        d_lever = target - lever_at
        d_lever = u * d_lever.dot(u)                                # along the travel only
        d_cap = target - mid
        for o, d in [(lv, d_lever) for lv in levers] + [(cap, d_cap)]:
            o.matrix_world = Matrix.Translation((d.x * MM, -d.y * MM, 0.0)) @ o.matrix_world
        bpy.context.view_layer.update()
        (x0, y0, _), (x1, y1, _) = world_bbox(levers)
        lever_now = Vector(((x0 + x1) / 2 / MM, -(y0 + y1) / 2 / MM))
        (cx0, cy0, _), (cx1, cy1, _) = world_bbox([m for m in descendants(cap) if m.type == "MESH"])
        cap_now = Vector(((cx0 + cx1) / 2 / MM, -(cy0 + cy1) / 2 / MM))
        off = (lever_now - mid).dot(u)
        rows.append((ref, v, round((lever_now - cap_now).length, 3), round(off, 2), len(levers)))
        across = abs((lever_now - mid).x * u.y - (lever_now - mid).y * u.x)
        if (lever_now - cap_now).length > 0.3 or abs(off) > 15.0 + 0.05 or across > 0.3:
            raise SystemExit(f"{ref}: lever {tuple(lever_now)} not in its cap {tuple(cap_now)} / slot (off {off:.2f})")
    print("slider  setting  lever-to-cap mm  lever from mid-travel mm  lever parts")
    for r in rows:
        print(f"{r[0]:6s}  {r[1]:7d}  {r[2]:15.3f}  {r[3]:+24.2f}  {r[4]}", flush=True)
    return created, rows


def import_raw(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    return [o for o in bpy.data.objects if o not in before]


def import_glb(path, collection, root_name, location, new=None):
    """Import a GLB (or take the objects `new` already imported) into `collection` under an Empty at `location` (mesh
    transforms kept relative to it)."""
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
    o["illustrative"] = True
    return o


def prism(r, h, segs):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r, radius2=r, depth=h)
    return bm


def box(dx, dy, dz):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(dx, dy, dz), verts=bm.verts)
    return bm


def pan_head():
    """ISO 7045 M3 pan head: dk 5.6, k 2.4, rounded top, cross recess left out."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=40, radius1=2.8 * MM, radius2=2.5 * MM,
                          depth=2.4 * MM)
    bmesh.ops.translate(bm, vec=(0, 0, 1.2 * MM), verts=bm.verts)
    return bm


def hardware(col):
    steel = material("07 | steel (illustrative)", (0.62, 0.63, 0.65), metallic=1.0, rough=0.28)
    screw = material("07 | black oxide screw (illustrative)", (0.05, 0.05, 0.055), metallic=0.8, rough=0.35)
    alu = material("07 | anodised rail (illustrative)", (0.72, 0.73, 0.75), metallic=1.0, rough=0.4)
    top = (CONTROL_Z + BOARD_T) * MM
    for s in STANDOFFS:
        x, y = kxy(s["x"], s["y"])
        mesh_obj(f"07 | standoff {s['id']} - Wurth 970100321 10 mm", prism(5.5 / math.sqrt(3) * MM, STANDOFF_H * MM, 6),
                 steel, col, (x, y, top + STANDOFF_H * MM / 2))
    skip = untapped_rail_refs()          # case fix B: no screw where the bar is not tapped
    heads = [(h["x"], h["y"], h["ref"]) for h in PANEL_JSON["standoff_holes"] + PANEL_JSON["rail_holes"] if h["ref"] not in skip]
    for x, y, ref in heads:
        bx, by = kxy(x, y)
        mesh_obj(f"07 | M3 pan head {ref}", pan_head(), screw, col, (bx, by, FACE_Z * MM), smooth=True)
    for h in PANEL_JSON["rail_holes"]:
        if h["ref"] in skip:
            continue                                          # M3 x 6 shaft from under the head into the bar's blind hole
        bx, by = kxy(h["x"], h["y"])
        o = mesh_obj(f"07 | M3 x 6 shaft {h['ref']}", prism(1.5 * MM, SCREW_L * MM, 24), screw, col,
                     (bx, by, FACE_Z * MM - SCREW_L * MM / 2))


def tune_panel_materials(objs):
    """KiCad's GLB draws the solder mask 83 % opaque over a light-grey core, which reads as grey.  On the aluminium
    panel: top mask (black) opaque satin, bottom mask (KiCad's green; the aluminium back has none) and the core
    -> bare aluminium, silkscreen matte white; cap / knob colours (from their STEP) stay."""
    alu = material("07 | panel aluminium core", (0.80, 0.81, 0.82), metallic=1.0, rough=0.35)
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
            if alpha < 0.99 and lum < 0.05:                         # top solder mask, black
                b.inputs["Alpha"].default_value = 1.0
                b.inputs["Base Color"].default_value = (0.018, 0.018, 0.02, 1)
                b.inputs["Roughness"].default_value = 0.42
                b.inputs["Coat Weight"].default_value = 0.15
                b.inputs["Coat Roughness"].default_value = 0.35
            elif alpha < 0.99 or (b.inputs["Metallic"].default_value < 0.5 and 0.6 < lum < 0.9):
                o.data.materials[i] = alu                           # bottom mask / core -> bare aluminium
            elif lum > 0.85 and b.inputs["Metallic"].default_value < 0.5:   # silkscreen
                b.inputs["Roughness"].default_value = 0.65


def look_at(obj, target, up):
    """Point the camera (-Z) at target with its +Y as close to `up` as possible."""
    f = (Vector(target) - obj.location).normalized()
    r = f.cross(Vector(up)).normalized()
    u = r.cross(f)
    obj.rotation_euler = Matrix((r, u, -f)).transposed().to_euler()


def lights(scene, target):
    """Scene-07 softboxes (the shared studio lights of scenes 01-06 are left as they are): key from the upper left
    front, fill from the right, rim from behind the right end along the stack."""
    col = bpy.data.collections.new(SCENE + " | softboxes")
    scene.collection.children.link(col)
    for name, off, power, size, color in (
            ("key", (-0.32, 0.42, 0.62), 14.0, 0.55, (1.0, 0.95, 0.89)),
            ("fill", (0.62, -0.18, 0.42), 4.0, 0.6, (0.88, 0.93, 1.0)),
            ("rim", (0.5, 0.32, -0.28), 8.0, 0.35, (1.0, 0.97, 0.92))):
        ld = bpy.data.lights.new(f"{SCENE} | {name}", "AREA")
        ld.energy, ld.size, ld.color = power, size, color
        lo = bpy.data.objects.new(f"{SCENE} | {name}", ld)
        col.objects.link(lo)
        lo.location = target + Vector(off)
        lo.rotation_euler = (target - lo.location).to_track_quat("-Z", "Y").to_euler()


def setup(scene, samples, percent):
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.adaptive_threshold = 0.015
    scene.cycles.max_bounces = 8
    scene.cycles.device = "GPU"
    scene.render.resolution_x = 3200
    scene.render.resolution_y = 1800
    scene.render.resolution_percentage = percent
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.length_unit = "MILLIMETERS"
    scene.world = bpy.data.worlds.new(scene.name + " | studio ambient")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (0.16, 0.19, 0.23, 1)
    bg.inputs[1].default_value = 0.35
    prefs = bpy.context.preferences.addons["cycles"].preferences
    try:
        prefs.compute_device_type = "METAL"
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == "METAL"
    except Exception as e:                                   # noqa: BLE001
        print("Metal unavailable, CPU:", e, flush=True)
        scene.cycles.device = "CPU"


ROW3_H, ROW3_AXES = 133.35, 122.5          # rails.md 2b
ROW1_H, ROW1_AXES = 44.45, 33.65
MIN_CLEAR = 0.5                            # mm


# Case spec Amendment 2: the three bars, KiCad y (mm).  Edges and M3 axes are the spec's numbers.
BARS_SPEC = [("Bar 3U top 12x8", 116.815, 128.815, [122.24]),
             ("Mid bar 20x8", 240.165, 260.165, [244.74, 255.565]),     # 3U bottom axis, 1U top axis
             ("Bar 1U bottom 12x8", 282.615, 294.615, [289.215])]
SPEC_TOL = 0.01                            # mm: bar edges, panel axes vs the spec numbers
HOLE_TOL = 0.05                            # mm: measured M3 hole centre vs panel hole / spec axis, depth


def make_rails(col, colour):
    """Three aluminium bars (BARS_SPEC), top face on the panel underside, 8 mm deep.  Order: 3U top first (the
    end-section render uses rails[0]).  The panel's rail-hole rows must equal the spec's 3U axes."""
    ys = sorted({h["y"] for h in PANEL_JSON["rail_holes"]})
    top3, bot3 = ys[0], ys[-1]
    for got, want in ((top3, BARS_SPEC[0][3][0]), (bot3, BARS_SPEC[1][3][0])):
        if abs(got - want) > SPEC_TOL:
            raise SystemExit(f"panel rail-hole row y {got} differs from the spec axis {want}")
    hx = sorted({h["x"] for h in PANEL_JSON["rail_holes"]})
    x0 = (hx[0] - z_rails.FIRST_HOLE - z_rails.PITCH - X0) * MM        # bar ends = the former Z-rail ends (first M3 column is hole 1)
    hxs = [(h - X0) * MM for h in hx]       # panel hole columns (scene m); the 1U bars use the same: assumption until the 1U panel spec
    f = lambda ky: (Y0 - ky) * MM
    rails = []
    tl = tap_lookup()
    for name, ya, yb, axes in BARS_SPEC:
        grid = [(hxs[i], f(a), tl[(round(a, 3), i)]) for a in axes for i in range(len(hxs))]
        r = z_rails.build_bar(col, name, PANEL_Z * MM, x0, f((ya + yb) / 2), abs(yb - ya), [f(a) for a in axes], hxs, colour,
                              m3_points=[(x, y) for x, y, tp in grid if tp])
        r["spec"] = (ya, yb, axes)
        r["y_mid"] = f((ya + yb) / 2)         # the M4 axis (bar centre line)
        r["grid"] = grid                      # every nominal M3 position (x, y, tapped?) of this bar
        rails.append(r)
    print(f"bars: {colour}, {z_rails.RAIL_LEN} mm, x {x0 / MM:.2f} .. {x0 / MM + z_rails.RAIL_LEN:.2f} (scene mm); "
          + ", ".join(f"{n} y {a:.3f}..{b:.3f} axes " + "/".join(f"{v:.3f}" for v in axes) for n, a, b, axes in BARS_SPEC),
          flush=True)
    return rails


def measure_rails(rails, bad):
    """Measure every bar from its evaluated mesh and compare with the spec / the panel holes; failures go to `bad`."""
    zt = PANEL_Z * MM
    def panel_hole(kx, ky):
        return next((h for h in PANEL_JSON["rail_holes"] if abs(h["x"] - kx) < 0.5 and abs(h["y"] - ky) < 0.5), None)
    seen, solid_panel = set(), []
    print("bar measurements (from the meshes):")
    for r in rails:
        ya, yb, axes = r["spec"]
        pts = [(gx, gy) for gx, gy, _ in r["grid"]]
        tapped = [tp for _, _, tp in r["grid"]]
        m = z_rails.measure_bar(r["rail"], zt, pts, (Y0 - (ya + yb) / 2) * MM)
        x0_, x1_, y0_, y1_, z0_, z1_ = m["edges"]
        e_lo, e_hi = Y0 - y1_ / MM, Y0 - y0_ / MM            # scene y up = KiCad y down
        print(f"  {r['label']}: y {e_lo:.3f}..{e_hi:.3f} (spec {ya}..{yb}), length {(x1_ - x0_) / MM:.2f}, "
              f"top z - panel underside {(z1_ - zt) / MM:+.4f}, thickness {(z1_ - z0_) / MM:.3f}")
        for what, got, want, tol in (("lower edge y", e_lo, ya, SPEC_TOL), ("upper edge y", e_hi, yb, SPEC_TOL),
                                     ("length", (x1_ - x0_) / MM, z_rails.RAIL_LEN, SPEC_TOL),
                                     ("top face vs panel underside", (z1_ - zt) / MM, 0.0, SPEC_TOL),
                                     ("thickness", (z1_ - z0_) / MM, z_rails.BAR_T, SPEC_TOL)):
            if abs(got - want) > tol:
                bad.append(f"{r['label']} {what}: {got:.4f}, expected {want:.4f}")
        worst, n, solid = 0.0, 0, 0
        for (hx, hy), got, tp in zip(pts, m["m3"], tapped):
            kx, ky = hx / MM + X0, Y0 - hy / MM
            ph = panel_hole(kx, ky)
            if not tp:                                          # workshop does not tap here: must be solid metal
                if got is not None:
                    bad.append(f"{r['label']}: hole found at the untapped position x {kx:.2f} y {ky:.3f}")
                else:
                    solid += 1
                    if ph:
                        solid_panel.append(ph["ref"])
                continue
            if ph and got is not None:
                seen.add(ph["ref"])
            where = ph["ref"] if ph else f"spec axis y {ky:.3f}"
            if got is None:
                bad.append(f"{r['label']} M3 hole at x {kx:.2f} y {ky:.3f} ({where}): not found in the mesh")
                continue
            # a panel hole is compared at its own KiCad position; a spec-axis hole at the nominal point
            ex, ey = (ph["x"], ph["y"]) if ph else (kx, ky)
            d = math.hypot(got[0] / MM + X0 - ex, Y0 - got[1] / MM - ey)
            worst, n = max(worst, d), n + 1
            if d > HOLE_TOL or abs(got[3] - z_rails.BAR_M3_DEPTH) > HOLE_TOL or abs(got[2] - z_rails.BAR_M3_D) > 0.1:
                bad.append(f"{r['label']} M3 hole {where}: centre off {d:.3f} mm, depth {got[3]:.3f}, dia {got[2]:.3f}")
        n_panel = sum(1 for (hx, hy), tp in zip(pts, tapped) if tp and panel_hole(hx / MM + X0, Y0 - hy / MM))
        print(f"    M3 holes measured {n} ({n_panel} are panel holes; {solid} untapped positions verified solid), worst centre error {worst:.4f} mm, "
              f"depth {sorted({round(g[3], 3) for g in m['m3'] if g})}, dia {sorted({round(g[2], 3) for g in m['m3'] if g})}")
        yc = (ya + yb) / 2
        for end, y, z, dy, dz, depth in m["m4"]:
            if y is None:
                bad.append(f"{r['label']} M4 hole at end {end}: not found in the mesh")
                continue
            ky, below = Y0 - y / MM, (zt - z) / MM
            print(f"    M4 {end}: y {ky:.3f} (centre {yc:.3f}), {below:.3f} mm below the top face, dia {dy:.3f}/{dz:.3f}, "
                  f"bore depth {depth:.3f}")
            if (abs(ky - yc) > HOLE_TOL or abs(below - z_rails.BAR_M4_BELOW) > HOLE_TOL
                    or abs(depth - z_rails.BAR_M4_DEPTH) > HOLE_TOL):
                bad.append(f"{r['label']} M4 hole {end}: y {ky:.3f}, {below:.3f} below top, depth {depth:.3f}")
    skip = untapped_rail_refs()
    missing = [h["ref"] for h in PANEL_JSON["rail_holes"] if h["ref"] not in seen and h["ref"] not in skip]
    print(f"  panel rail holes with a measured bar hole: {len(seen)} of {len(PANEL_JSON['rail_holes'])}; "
          f"verified solid (not tapped): {sorted(solid_panel)}")
    if set(solid_panel) != skip:
        bad.append(f"untapped panel positions verified solid {sorted(solid_panel)} differ from the plan {sorted(skip)}")
    if missing:
        bad.append(f"panel rail holes without a bar hole in the mesh: {missing}")


def check_rails(rails, groups, allow=False):
    """Mesh measurements of the bars and the clearances; SystemExit when a check fails."""
    bad = []
    measure_rails(rails, bad)
    rows = z_rails.clearance(rails, groups)
    print(f"rail clearance to each object group (mm; nearest object; '-' = nothing within 15 mm):")
    for label, per, overl in rows:
        for g in groups:
            name, d = per.get(g, (None, None))
            print(f"  {label:10s} {g:22s} " + (f"{d:8.3f}  {name}" if name else "       -"))
            if d is not None and d < MIN_CLEAR:
                bad.append(f"{label} - {g}: {name} {d:.3f} mm")
        if overl:
            bad.append(f"{label} intersects {overl[:3]}")
    pairs = z_rails.rail_pair_clearance(rails)
    print("rail-to-rail (mm, triangle overlaps):")
    for a, b, d, n in pairs:
        if n or d < 0.0:
            bad.append(f"rails {a} / {b} intersect ({n} triangle pairs)")
        if d < 15.0 or n:
            print(f"  {a:10s} / {b:10s}  {d:8.3f}  {n}")
    if bad and allow:
        print("RAIL CHECKS FAILED (continuing because of --allow-conflicts):\n  " + "\n  ".join(bad), flush=True)
    elif bad:
        raise SystemExit("rail checks failed (use --allow-conflicts to render anyway):\n  " + "\n  ".join(bad))
    return rows, pairs


def render_to(scene, path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True, scene=scene.name)
    print(f"rendered {path.name} {path.stat().st_size / 1e6:.2f} MB", flush=True)


def cut_box(x0, x1, y0, y1, z0, z1):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(x1 - x0, y1 - y0, z1 - z0), verts=bm.verts)
    bmesh.ops.translate(bm, vec=((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), verts=bm.verts)
    return bm


def end_section(scene, rails, hw_col):
    """Copies of the 3U top bar's end and the first screw shaft, cut along the screw axis over 15 mm
    (the first 2 mm keep the full profile): returns (collection, originals to hide while it is shown)."""
    r = rails[0]
    cut = bpy.data.collections.new(SCENE + " | rail end section (copies)")
    scene.collection.children.link(cut)
    ox = r["rail"].data.vertices[0].co.x
    ox = min(v.co.x for v in r["rail"].data.vertices)
    hx = r["holes_x"][1]
    hide = [r["rail"]]                   # the end M3 position is not tapped (case fix B): no shaft at the M4 bore
    for o in hide:
        c = o.copy()
        c.data = o.data.copy()
        c.name = o.name + " | section"
        cut.objects.link(c)
        z_rails.boolean_diff(c, cut_box(ox + 2 * MM, ox + 17 * MM, r["y_mid"], r["y_mid"] + 0.03,
                                        PANEL_Z * MM - 0.02, PANEL_Z * MM + 0.001), "section")
    return cut, hide, ox, hx


def add_camera(scene, name, loc, target, lens, up=(0, 0, 1)):
    cd = bpy.data.cameras.new(SCENE + " | " + name)
    cd.lens, cd.clip_start, cd.clip_end = lens, 0.002, 50
    co = bpy.data.objects.new(SCENE + " | " + name, cd)
    scene.collection.objects.link(co)
    co.location = Vector(loc)
    look_at(co, target, up)
    return co



def main():
    opt = args()
    started = time.monotonic()
    work = opt["work"] or Path(tempfile.mkdtemp(prefix="sh101-panel-glb-"))
    work.mkdir(parents=True, exist_ok=True)
    control_glb, panel_glb = work / "control.glb", work / "panel.glb"
    if not control_glb.exists():
        export_glb(CONTROL_PCB, control_glb, ("--include-pads", "--include-tracks"))
    if not panel_glb.exists():
        export_glb(PANEL_PCB, panel_glb)

    old = bpy.data.scenes.get(SCENE)
    if old:
        bpy.data.scenes.remove(old)
    scene = bpy.data.scenes.new(SCENE)
    setup(scene, opt["samples"], opt["percent"])
    for w in bpy.context.window_manager.windows:
        w.scene = scene                                   # booleans of the rails are evaluated in this scene
    for name in ("SynthBoard", "Spacers", "Studio | softboxes and backdrop"):
        c = bpy.data.collections.get(name)
        if c is None:
            raise SystemExit(f"collection {name!r} missing: run on SH-101-eight-connectors.blend")
        scene.collection.children.link(c)
    ctl_col = bpy.data.collections.new(SCENE + " | ControlBoard (working board, KiCad GLB)")
    pnl_col = bpy.data.collections.new(SCENE + " | Front panel (KiCad GLB, caps and knobs)")
    hw_col = bpy.data.collections.new(SCENE + " | Standoffs, screws, rails (illustrative)")
    for c in (ctl_col, pnl_col, hw_col):
        scene.collection.children.link(c)
    ctl_new, pnl_new = import_raw(control_glb), import_raw(panel_glb)
    created, _ = set_patch(ctl_new, pnl_new)
    ctl_new += created
    _, ctl = import_glb(control_glb, ctl_col, SCENE + " | ControlBoard placement", (-X0 * MM, Y0 * MM, CONTROL_Z * MM),
                        new=ctl_new)
    _, pnl = import_glb(panel_glb, pnl_col, SCENE + " | Front panel placement", (-X0 * MM, Y0 * MM, PANEL_Z * MM),
                        new=pnl_new)
    tune_panel_materials(pnl)
    hardware(hw_col)
    standoffs.replace_standoff_meshes()
    standoffs.add_board_hardware()
    rails = make_rails(hw_col, opt["rails"])
    groups = {"control board": [o for o in ctl_col.all_objects if o.type == "MESH"],
              "synth board": [o for o in bpy.data.collections["SynthBoard"].all_objects if o.type == "MESH"],
              "spacers": [o for o in bpy.data.collections["Spacers"].all_objects if o.type == "MESH"],
              "standoffs": [o for o in hw_col.objects if o.name.startswith("07 | standoff")]}
    clear_rows, rail_pairs = check_rails(rails, groups, opt["allow"])

    # camera: front 3/4 as a module is seen in a case - the panel's top edge (+y) is "up", the face (+z) is the front:
    # turned YAW about the module's vertical (+y) towards its right end (+x), PITCH from above its top edge, so the
    # right end shows the stack in profile (panel, standoffs, control board, synth); the studio floor is the backdrop
    ox0, oy0, ox1, oy1 = PANEL_JSON["outline"]
    (px0, py0), (px1, py1) = kxy(ox0, oy0), kxy(ox1, oy1)
    target = Vector(((px0 + px1) / 2 + 0.06, (py0 + py1) / 2, FACE_Z * MM - 0.01))
    yaw, pitch, dist = math.radians(54), math.radians(10), 0.74
    cam_data = bpy.data.cameras.new(SCENE + " | camera")
    cam_data.lens = 50
    cam_data.clip_start = 0.005
    cam_data.clip_end = 50
    cam = bpy.data.objects.new(SCENE + " | camera", cam_data)
    scene.collection.objects.link(cam)
    cam.location = target + dist * Vector((math.sin(yaw) * math.cos(pitch), math.sin(pitch),
                                           math.cos(yaw) * math.cos(pitch)))
    look_at(cam, target, (0, 1, 0))
    lights(scene, target)
    scene.camera = cam
    scene["description"] = ("Front panel 3U on the working control board (10 mm standoffs) over the synth Rev-A; "
                            "panel JLCPCB aluminium 1.6 mm, face 11.6 mm above the control board. Standoffs, screws "
                            "and rails are illustrative.")
    scene["sources"] = json.dumps({"control_board": str(CONTROL_PCB.relative_to(ROOT)),
                                   "panel": str(PANEL_PCB.relative_to(ROOT)), "synth": "scene 01 SynthBoard",
                                   "stack": "panels/stack.json", "standoffs": "panels/standoffs.json"})
    for w in bpy.context.window_manager.windows:
        w.scene = scene
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT_BLEND), compress=True, copy=True)
    print(f"saved {OUT_BLEND.name} in {time.monotonic() - started:.0f} s", flush=True)
    if opt["render"]:
        scene.render.image_settings.compression = 100
        render_to(scene, OUT_PNG)
        # rails from behind / at an angle: boards hidden so that the three bars show
        lc = scene.view_layers[0].layer_collection.children      # (hide_render is animated in the studio file)
        gone = [pnl_col.name, ctl_col.name, "SynthBoard", "Spacers", "Studio | softboxes and backdrop"]
        for n in gone:
            lc[n].exclude = True                         # the camera is behind and below the stack
        ys = [r["y_axis"] for r in rails]
        tgt = Vector((0.0, (min(ys) + max(ys)) / 2 - 0.01, PANEL_Z * MM - 0.005))
        cam2 = add_camera(scene, "rails 4U camera", Vector((-0.66, tgt.y - 0.10, PANEL_Z * MM - 0.14)), Vector((-0.20, tgt.y + 0.005, PANEL_Z * MM - 0.005)), 45, up=(0, 0, 1))
        ld = bpy.data.lights.new(SCENE + " | rails back light", "AREA")
        ld.energy, ld.size = 10.0, 0.6
        lo = bpy.data.objects.new(SCENE + " | rails back light", ld)
        scene.collection.objects.link(lo)
        lo.location = Vector((-0.45, tgt.y - 0.25, PANEL_Z * MM - 0.25))
        lo.rotation_euler = (Vector((-0.1, tgt.y, PANEL_Z * MM - 0.005)) - lo.location).to_track_quat("-Z", "Y").to_euler()
        scene.camera = cam2
        scene.render.resolution_x, scene.render.resolution_y = 2400, 1350
        render_to(scene, OUT_4U)
        for n in gone:
            lc[n].exclude = False
        lo.hide_render = True
        cut, hide, ox, hx = end_section(scene, rails, hw_col)
        for o in hide:
            o.hide_render = True
        ya = rails[0]["y_mid"]
        cam3 = add_camera(scene, "rails end camera", (ox - 0.032, ya + 0.058, PANEL_Z * MM - 0.0015),
                          (ox + 0.0085, ya, PANEL_Z * MM - 0.0042), 58, up=(0, 0, 1))
        ld3 = bpy.data.lights.new(SCENE + " | rail end light", "AREA")
        ld3.energy, ld3.size, ld3.color = 3.5, 0.12, (1.0, 0.97, 0.93)
        lo3 = bpy.data.objects.new(SCENE + " | rail end light", ld3)
        scene.collection.objects.link(lo3)
        lo3.location = Vector((ox - 0.06, ya + 0.10, PANEL_Z * MM + 0.03))
        lo3.rotation_euler = (Vector((ox + 0.008, ya, PANEL_Z * MM - 0.004)) - lo3.location).to_track_quat("-Z", "Y").to_euler()
        scene.camera = cam3
        scene.render.resolution_x, scene.render.resolution_y = 2400, 1600
        render_to(scene, OUT_END)
        print(f"rendered in {time.monotonic() - started:.0f} s", flush=True)


main()
