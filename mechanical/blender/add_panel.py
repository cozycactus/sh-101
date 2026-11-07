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
4. Illustrative hardware: 8 hex standoffs 5.5 AF x 10 at panels/standoffs.json, M3 pan heads (ISO 7045, dk 5.6, k 2.4)
   on the face at every standoff and rail hole, and two 3U rails behind the panel's 10 mm rail strips.
5. Camera front 3/4 (module up = the panel's top edge) with the studio lights; renders mechanical/blender/SH-101-panel-assembly.png and saves
   mechanical/blender/SH-101-panel-assembly.blend (large: not in git).
"""
import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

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
OUT_BLEND = HERE / "SH-101-panel-assembly.blend"
SCENE = "07 | Front panel 3U"

MM = 0.001
X0, Y0 = 301.09, 204.875             # KiCad mm -> scene: ((x - X0) mm, (Y0 - y) mm); H1-H7 fit, see the docstring
CONTROL_Z = 12.05                     # control board core bottom (scene 01: control_PCB001 z 12.05 .. 13.56)
BOARD_T = 1.6                         # control board thickness (KiCad places top-side models at the core bottom + 1.6)
STANDOFF_H = STACK["standoff"]["h"]   # 10.0: control board top -> panel underside
PANEL_T = STACK["panel_t"]            # 1.6 (JLCPCB aluminium)
PANEL_Z = CONTROL_Z + BOARD_T + STANDOFF_H        # panel core bottom (KiCad GLB z = 0 of the panel)
FACE_Z = PANEL_Z + PANEL_T


def kxy(x, y):
    return ((x - X0) * MM, (Y0 - y) * MM)


def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opt = {"work": None, "samples": 128, "percent": 100, "render": True}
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


def export_glb(pcb, out, extra=()):
    cmd = [KICAD_CLI, "pcb", "export", "glb", "-D", f"KICAD9_3DMODEL_DIR={MODELS}", "-D",
           f"KICAD10_3DMODEL_DIR={MODELS}", "-f", "--include-silkscreen", "--include-soldermask", *extra,
           "-o", str(out), str(pcb)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"kicad-cli glb {pcb.name}: {r.returncode}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    print(f"exported {out.name} ({out.stat().st_size / 1e6:.1f} MB)", flush=True)


def import_glb(path, collection, root_name, location):
    """Import a GLB into `collection` under an Empty at `location` (mesh transforms kept relative to it)."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    new = [o for o in bpy.data.objects if o not in before]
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
    heads = [(h["x"], h["y"], h["ref"]) for h in PANEL_JSON["standoff_holes"] + PANEL_JSON["rail_holes"]]
    for x, y, ref in heads:
        bx, by = kxy(x, y)
        mesh_obj(f"07 | M3 pan head {ref}", pan_head(), screw, col, (bx, by, FACE_Z * MM), smooth=True)
    x0, y0, x1, y1 = PANEL_JSON["outline"]
    (ax0, ay_top), (ax1, ay_bot) = kxy(x0, y0), kxy(x1, y1)
    length = (ax1 - ax0) + 0.06
    for name, yc in (("top", ay_top - 4.0 * MM), ("bottom", ay_bot + 4.0 * MM)):
        mesh_obj(f"07 | 3U rail {name} (illustrative profile 11 x 8 mm)", box(length, 11.0 * MM, 8.0 * MM), alu, col,
                 ((ax0 + ax1) / 2, yc, (PANEL_Z - 4.0) * MM))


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
    _, ctl = import_glb(control_glb, ctl_col, SCENE + " | ControlBoard placement", (-X0 * MM, Y0 * MM, CONTROL_Z * MM))
    _, pnl = import_glb(panel_glb, pnl_col, SCENE + " | Front panel placement", (-X0 * MM, Y0 * MM, PANEL_Z * MM))
    tune_panel_materials(pnl)
    hardware(hw_col)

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
        scene.render.filepath = str(OUT_PNG)
        bpy.ops.render.render(write_still=True, scene=scene.name)
        print(f"rendered {OUT_PNG.name} in {time.monotonic() - started:.0f} s", flush=True)


main()
