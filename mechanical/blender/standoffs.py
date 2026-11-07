"""WA-SSTII hex standoff geometry for the SH-101 board stack (H1-H7, SO1-SO8).

The standoff is a steel hex spacer with a through M3 thread: 5.5 mm across flats, length L (12 mm for H1-H7 between
the synth and control boards, 10 mm for SO1-SO8 under the panel), a 2.46 mm through bore (M3 minor diameter) and
0.3 mm x 45 deg chamfers on the hex at both ends.  The model is built with bpy/bmesh in scene units (metres), like
add_panel.py: every millimetre value is multiplied by MM = 0.001.

Used from add_panel.py right after the SO standoffs are made:

    import standoffs
    ...
    standoffs.replace_standoff_meshes()

and as a standalone close-up renderer on the saved panel-assembly file:

    /Applications/Blender.app/Contents/MacOS/Blender -b mechanical/blender/SH-101-panel-assembly.blend \\
        --python mechanical/blender/standoffs.py -- --closeup mechanical/blender/standoffs-closeup.png

Object names, parents, transforms, materials and collections are never changed; only the mesh data is replaced.
"""
import math
import re
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

MM = 0.001
AF_MM = 5.5                     # hex across flats (datasheet: SW 5.5)
CHAMFER_MM = 0.3                # 0.3 x 45 deg at both ends
BORE_D_MM = 2.46                # M3 minor diameter
SEGS = 24                       # 15 deg steps; corners at 30 + 60k deg, flats facing +/-X
SCENE = "07 | Front panel 3U"
H_RE = re.compile(r"^H([1-7]) - M3 spacer")
SO_RE = re.compile(r"^07 \| standoff SO([1-8]) - ")


def _hex_radius(theta, inradius):
    """Distance from the axis to a regular hex boundary; flats have normals at 0, 60, 120 deg ..."""
    delta = ((theta + math.pi / 6) % (math.pi / 3)) - math.pi / 6
    return inradius / math.cos(delta)


def build_standoff_mesh(length_mm, centre_mm=(0.0, 0.0, 0.0), name="WA-SSTII standoff"):
    """Return a new mesh object (mesh datablock): hex prism, through bore, chamfered ends, flat hex faces.

    The axis is +Z, the mesh is centred on centre_mm (all coordinates in mm) and the hex flats face +/-X, which
    reproduces the orientation of the old SO prism (5.5 mm in X, 6.351 mm across corners in Y).
    """
    half = length_mm / 2.0
    z = (-half, -half + CHAMFER_MM, half - CHAMFER_MM, half)
    inradius = AF_MM / 2.0
    inner = BORE_D_MM / 2.0
    angles = [2.0 * math.pi * i / SEGS for i in range(SEGS)]

    bm = bmesh.new()
    outer = []
    for zz, ins in zip(z, (inradius - CHAMFER_MM, inradius, inradius, inradius - CHAMFER_MM)):
        ring = []
        for a in angles:
            r = _hex_radius(a, ins)
            ring.append(bm.verts.new((r * math.cos(a), r * math.sin(a), zz)))
        outer.append(ring)
    inner_rings = []
    for zz in z:
        inner_rings.append([bm.verts.new((inner * math.cos(a), inner * math.sin(a), zz)) for a in angles])

    for k in range(3):
        for i in range(SEGS):
            j = (i + 1) % SEGS
            bm.faces.new((outer[k][i], outer[k][j], outer[k + 1][j], outer[k + 1][i]))
    bore = []
    for k in range(3):
        for i in range(SEGS):
            j = (i + 1) % SEGS
            bore.append(bm.faces.new((inner_rings[k][i], inner_rings[k + 1][i],
                                      inner_rings[k + 1][j], inner_rings[k][j])))
    for i in range(SEGS):
        j = (i + 1) % SEGS
        bm.faces.new((outer[0][i], inner_rings[0][i], inner_rings[0][j], outer[0][j]))
        bm.faces.new((outer[3][i], outer[3][j], inner_rings[3][j], inner_rings[3][i]))
    for f in bm.faces:
        f.smooth = False
    for f in bore:
        f.smooth = True
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bmesh.ops.scale(bm, vec=(MM, MM, MM), verts=bm.verts)
    bmesh.ops.translate(bm, vec=Vector(centre_mm) * MM, verts=bm.verts)

    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.update()
    return me


def _mesh_bbox(me):
    xs = [v.co.x for v in me.vertices]
    ys = [v.co.y for v in me.vertices]
    zs = [v.co.z for v in me.vertices]
    lo = Vector((min(xs), min(ys), min(zs)))
    hi = Vector((max(xs), max(ys), max(zs)))
    return lo, hi


def _fmt_mm(v):
    return f"{v / MM:+.3f}"


def _replace_group(old_me, length_mm, label):
    lo, hi = _mesh_bbox(old_me)
    centre = (lo + hi) / 2.0
    new_me = build_standoff_mesh(length_mm, (centre.x / MM, centre.y / MM, centre.z / MM),
                                 name=old_me.name)
    for mat in old_me.materials:
        new_me.materials.append(mat)
    old_name = old_me.name
    objs = [o for o in bpy.data.objects if o.type == "MESH" and o.data == old_me]
    for o in objs:
        o.data = new_me
    if old_me.users == 0:
        bpy.data.meshes.remove(old_me)
        new_me.name = old_name
    nlo, nhi = _mesh_bbox(new_me)
    ncentre = (nlo + nhi) / 2.0
    od = hi - lo
    nd = nhi - nlo
    dc = ncentre - centre
    print(f"standoff {label}: {len(objs)} object(s) {', '.join(o.name for o in objs)}", flush=True)
    print(f"  envelope mm: {od.x / MM:.3f} x {od.y / MM:.3f} x {od.z / MM:.3f} -> "
          f"{nd.x / MM:.3f} x {nd.y / MM:.3f} x {nd.z / MM:.3f} "
          f"(delta {_fmt_mm(nd.x - od.x)} x {_fmt_mm(nd.y - od.y)} x {_fmt_mm(nd.z - od.z)})", flush=True)
    print(f"  centre shift mm: {_fmt_mm(dc.x)} x {_fmt_mm(dc.y)} x {_fmt_mm(dc.z)}; "
          f"length {length_mm:g} mm, bore {BORE_D_MM:g} mm, hex {AF_MM:g} AF", flush=True)


def replace_standoff_meshes():
    """Replace the mesh data of every H1-H7 and SO1-SO8 object; names, parents, transforms, materials stay."""
    groups = {}
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if H_RE.match(o.name):
            key, length = ("H", o.data), 12.0
        elif SO_RE.match(o.name):
            key, length = ("SO", o.data), 10.0
        else:
            continue
        groups.setdefault((key[0], key[1].name), (key[1], length))
    for (kind, _mesh_name), (old_me, length) in sorted(groups.items()):
        names = [o.name for o in bpy.data.objects if o.type == "MESH" and o.data == old_me]
        m = (H_RE if kind == "H" else SO_RE).match(names[0])
        label = ("H" if kind == "H" else "SO") + m.group(1)
        _replace_group(old_me, length, label)
    print(f"standoffs: replaced {sum(1 for o in bpy.data.objects if o.type == 'MESH' and H_RE.match(o.name))} "
          f"H objects and {sum(1 for o in bpy.data.objects if o.type == 'MESH' and SO_RE.match(o.name))} SO objects",
          flush=True)


def _look_at(obj, target, up=(0, 0, 1)):
    f = (Vector(target) - obj.location).normalized()
    r = f.cross(Vector(up)).normalized()
    u = r.cross(f)
    obj.rotation_euler = Matrix((r, u, -f)).transposed().to_euler()


def _bbox_world(o):
    pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def _pair(scene):
    hs = [o for o in scene.objects if o.type == "MESH" and H_RE.match(o.name)]
    sos = [o for o in scene.objects if o.type == "MESH" and SO_RE.match(o.name)]
    if not hs or not sos:
        raise SystemExit("close-up: H and SO objects not found in scene " + scene.name)
    def centre(o):
        lo, hi = _bbox_world(o)
        return (lo + hi) / 2.0
    h, s = min(((h, s) for h in hs for s in sos),
               key=lambda p: (centre(p[0]).xy - centre(p[1]).xy).length)
    return h, s


def _largest_mesh(coll):
    best, best_vol = None, -1.0
    for o in coll.all_objects:
        if o.type != "MESH":
            continue
        lo, hi = _bbox_world(o)
        d = hi - lo
        vol = d.x * d.y * d.z
        if vol > best_vol:
            best, best_vol = o, vol
    return best


def _context_boards():
    """The bare PCB / panel plates of the three stack levels, without components, caps or knobs."""
    out = []
    for name in ("SynthBoard", SCENE + " | ControlBoard (working board, KiCad GLB)",
                 SCENE + " | Front panel (KiCad GLB, caps and knobs)"):
        coll = bpy.data.collections.get(name)
        if coll:
            o = _largest_mesh(coll)
            if o:
                out.append(o)
    return out


def render_closeup(path):
    """Render one H spacer between the boards and one SO standoff under the panel, from just outside the stack."""
    scene = bpy.data.scenes.get(SCENE) or bpy.context.scene
    for w in bpy.context.window_manager.windows:
        w.scene = scene
    bpy.context.view_layer.update()
    h, s = _pair(scene)
    boards = _context_boards()
    keep = {h.name, s.name} | {o.name for o in boards}
    for o in scene.objects:
        if o.type == "MESH":
            o.hide_render = o.name not in keep
        elif o.type == "LIGHT":
            o.hide_render = True
    h.hide_render = s.hide_render = False
    for o in boards:
        o.hide_render = False
    print(f"close-up: {h.name} + {s.name}; context " + ", ".join(o.name for o in boards), flush=True)

    hlo, hhi = _bbox_world(h)
    slo, shi = _bbox_world(s)
    hc, sc = (hlo + hhi) / 2.0, (slo + shi) / 2.0
    target = Vector(((hc.x + sc.x) / 2.0, (hc.y + sc.y) / 2.0, (hlo.z + shi.z) / 2.0))
    # camera just outside the stack, in the board gap plane; 34 deg yaw shows two hex faces and separates H from SO
    cam_z = (hhi.z + slo.z) / 2.0
    cam_y = max(target.y + 0.080, max(hhi.y, shi.y) + 0.030)
    cd = bpy.data.cameras.new("Standoff close-up | camera")
    cd.lens, cd.clip_start, cd.clip_end = 70.0, 0.001, 20.0
    cam = bpy.data.objects.new("Standoff close-up | camera", cd)
    scene.collection.objects.link(cam)
    cam.location = Vector((target.x + 0.120, cam_y, cam_z))
    _look_at(cam, target)
    scene.camera = cam

    world = scene.world or bpy.data.worlds.new("Standoff close-up | world")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (0.025, 0.030, 0.038, 1)
    bg.inputs[1].default_value = 0.45

    for name, off, energy, size, colour in (
            ("key", (-0.070, 0.070, 0.010), 0.55, 0.060, (1.0, 0.97, 0.93)),
            ("fill", (0.070, 0.060, -0.006), 0.25, 0.070, (0.88, 0.93, 1.0)),
            ("rim", (0.020, -0.120, 0.010), 0.25, 0.080, (1.0, 0.97, 0.92))):
        ld = bpy.data.lights.new("Standoff close-up | " + name, "AREA")
        ld.energy, ld.size, ld.color = energy, size, colour
        lo = bpy.data.objects.new("Standoff close-up | " + name, ld)
        scene.collection.objects.link(lo)
        lo.location = target + Vector(off)
        _look_at(lo, target)
    bpy.context.view_layer.update()

    scene.render.engine = "CYCLES"
    scene.cycles.samples = 64
    scene.cycles.use_denoising = True
    scene.cycles.adaptive_threshold = 0.015
    scene.cycles.max_bounces = 8
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "METAL"
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == "METAL"
        scene.cycles.device = "GPU"
    except Exception as e:                                   # noqa: BLE001
        print("Metal unavailable, CPU:", e, flush=True)
        scene.cycles.device = "CPU"
    scene.render.resolution_x, scene.render.resolution_y = 1600, 1200
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 100
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    out = Path(path).expanduser()
    if not out.is_absolute():
        out = Path.cwd() / out
    out.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(out)
    print(f"close-up: {h.name} + {s.name} -> {out}", flush=True)
    bpy.ops.render.render(write_still=True, scene=scene.name)
    print(f"close-up: wrote {out} ({out.stat().st_size / 1e6:.2f} MB)", flush=True)


def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--closeup" in a:
        i = a.index("--closeup")
        if i + 1 >= len(a):
            raise SystemExit("usage: -- --closeup OUT.png")
        render_closeup(a[i + 1])
    else:
        replace_standoff_meshes()


if __name__ == "__main__":
    main()
