"""WA-SSTII hex standoffs, board screws and washers for the SH-101 board stack (H1-H7, SO1-SO8).

The standoff is a steel hex spacer with a through M3 thread: 5.5 mm across flats, length L (12 mm for H1-H7 between
the synth and control boards, 10 mm for SO1-SO8 under the panel), a 2.46 mm through bore (M3 minor diameter) and
0.3 mm x 45 deg chamfers on the hex at both ends.  The model is built with bpy/bmesh in scene units (metres), like
add_panel.py: every millimetre value is multiplied by MM = 0.001.

The same module adds the BOM hardware: ISO 7380 M3 x 6 black button heads on the panel face at SO1-SO8, APM Hexseal
RM3X6MM 2701 stainless pan heads on the board sides (SO1-SO8 under the control board, H1-H7 on both boards) and the
Essentra MFW030A nylon washers under the H screws.  Positions come from the standoff axes and the measured board
faces (mesh bounds near each hole), so every head is flush and coaxial.

Used from add_panel.py right after the SO standoffs are made:

    import standoffs
    ...
    standoffs.replace_standoff_meshes()
    standoffs.add_board_hardware()

and as a standalone close-up renderer on the saved panel-assembly file:

    /Applications/Blender.app/Contents/MacOS/Blender -b mechanical/blender/SH-101-panel-assembly.blend \\
        --python mechanical/blender/standoffs.py -- --closeup mechanical/blender/standoffs-closeup.png
    /Applications/Blender.app/Contents/MacOS/Blender -b mechanical/blender/SH-101-panel-assembly.blend \\
        --python mechanical/blender/standoffs.py -- --panel-closeup mechanical/blender/panel-screw-closeup.png

Object names, parents, transforms, materials and collections of the standoffs are never changed; only the mesh data
is replaced.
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


# ------------------------------------------------------------------------------------------------ screws and washers

HW_COLL = SCENE + " | Standoffs, screws, rails (illustrative)"
CTL_COLL = SCENE + " | ControlBoard (working board, KiCad GLB)"
PNL_COLL = SCENE + " | Front panel (KiCad GLB, caps and knobs)"
SYN_COLL = "SynthBoard"
PANEL_SO_RE = re.compile(r"^07 \| M3 pan head SO([1-8])$")
NEW_HW_RE = re.compile(r"^07 \| M3 (?:pan head (?:SO[1-8] board|H[1-7] (?:synth|control))|nylon washer H[1-7] (?:synth|control))$")

BUTTON_R_MM = 2.85              # ISO 7380 M3: head dia 5.7
BUTTON_TOP_MM = 1.65            # head height
BUTTON_CYL_MM = 1.0             # cylindrical part before the dome
HEX_AF_MM = 2.0                 # hex socket across flats
HEX_DEPTH_MM = 1.0              # ~1.0 deep
PAN_R_MM = 2.8                  # RM3X6MM 2701: head dia 5.6
PAN_TOP_MM = 2.4                # head height
PAN_CYL_MM = 1.6
WASHER_OD_MM = 7.0              # Essentra MFW030A
WASHER_ID_MM = 3.2
WASHER_T_MM = 0.5


def _apex_for(r0, z0, r1, z1):
    """Sphere through (r0, z0) and (r1, z1) on the axis: returns the apex z (r=0) of that cap."""
    c = (r0 * r0 - r1 * r1 + z0 * z0 - z1 * z1) / (2.0 * (z0 - z1))
    return c + math.hypot(r0, z0 - c)


def _material(name, rgb, metallic=0.0, rough=0.4):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    if b is None:
        raise SystemExit(f"material {name!r}: no Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Roughness"].default_value = rough
    m.diffuse_color = (*rgb, 1)
    return m


def _revolve(profile, segs=64):
    """Closed solid of revolution about Z; profile is [(r, z)] from bottom to top, r=0 at both ends."""
    bm = bmesh.new()
    angles = [2.0 * math.pi * i / segs for i in range(segs)]
    rings = []
    for r, zz in profile:
        if r < 1e-9:
            rings.append(("v", bm.verts.new((0.0, 0.0, zz))))
        else:
            rings.append(("r", [bm.verts.new((r * math.cos(a), r * math.sin(a), zz)) for a in angles]))
    for (ta, a), (tb, b) in zip(rings, rings[1:]):
        if ta == "r" and tb == "r":
            for i in range(segs):
                j = (i + 1) % segs
                bm.faces.new((a[i], a[j], b[j], b[i]))
        elif ta == "v" and tb == "r":
            for i in range(segs):
                j = (i + 1) % segs
                bm.faces.new((a, b[i], b[j]))
        elif ta == "r" and tb == "v":
            for i in range(segs):
                j = (i + 1) % segs
                bm.faces.new((a[i], a[j], b))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def _dome(r_base, z_base, z_top, steps=12):
    """Spherical cap from (r_base, z_base) to the apex (0, z_top)."""
    d = z_top - z_base
    rho = (r_base * r_base + d * d) / (2.0 * d)
    c = z_top - rho
    phi0 = math.asin(min(1.0, r_base / rho))
    return [(rho * math.sin(phi0 * (1.0 - i / steps)), c + rho * math.cos(phi0 * (1.0 - i / steps)))
            for i in range(steps + 1)]


def _box_cutter(dx, dy, dz, cz):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(dx, dy, dz), verts=bm.verts)
    bmesh.ops.translate(bm, vec=(0.0, 0.0, cz), verts=bm.verts)
    return bm


def _boolean_difference(me, cutters):
    """Apply the cutter bmeshes (mm) to `me` (mm) with exact booleans; returns a new mesh."""
    col = bpy.data.collections.new("_tmp screw boolean")
    bpy.context.scene.collection.children.link(col)
    ob = bpy.data.objects.new("_tmp screw head", me)
    col.objects.link(ob)
    cutter_objs = []
    for k, cbm in enumerate(cutters):
        cme = bpy.data.meshes.new(f"_tmp cutter {k}")
        cbm.to_mesh(cme)
        cbm.free()
        co = bpy.data.objects.new(f"_tmp cutter {k}", cme)
        col.objects.link(co)
        cutter_objs.append(co)
        mod = ob.modifiers.new(f"cut {k}", "BOOLEAN")
        mod.operation = "DIFFERENCE"
        mod.solver = "EXACT"
        mod.object = co
    bpy.context.view_layer.update()
    ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    res = bpy.data.meshes.new_from_object(ev)
    for co in cutter_objs:
        cme = co.data
        bpy.data.objects.remove(co, do_unlink=True)
        bpy.data.meshes.remove(cme)
    bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.meshes.remove(me)
    bpy.data.collections.remove(col)
    if not res.polygons:
        raise SystemExit("screw boolean produced an empty mesh")
    res.name = "screw head cut"
    return res


def _shade_head(me):
    """Smooth the turned/domed surfaces, keep the bearing face, hex socket and cross recess crisp."""
    for p in me.polygons:
        c, n = p.center, p.normal
        in_socket = math.hypot(c.x, c.y) < 1.35 * MM and c.z > 0.5
        in_cross = ((abs(c.y) < 0.55 and abs(c.x) < 2.3 and c.z > 1.3)
                    or (abs(c.x) < 0.55 and abs(c.y) < 2.3 and c.z > 1.3))
        p.use_smooth = not (abs(n.z) > 0.7 or in_socket or in_cross)


def build_button_head_mesh(base_offset_mm=0.0):
    """ISO 7380 M3 x 6 button head: dia 5.7, height 1.65, hex socket 2.0 AF ~1.0 deep, dome top; base on z=0."""
    profile = [(0.0, 0.0), (BUTTON_R_MM, 0.0), (BUTTON_R_MM, BUTTON_CYL_MM)]
    apex = _apex_for(BUTTON_R_MM, BUTTON_CYL_MM, HEX_AF_MM / 2.0, BUTTON_TOP_MM)
    profile += _dome(BUTTON_R_MM, BUTTON_CYL_MM, apex)[1:]
    bm = _revolve(profile)
    me = bpy.data.meshes.new("07 | M3 ISO 7380 button head")
    bm.to_mesh(me)
    bm.free()
    cb = bmesh.new()
    r_hex = 1.0 / math.cos(math.pi / 6.0)          # 2.0 AF -> circumradius 1.1547
    bmesh.ops.create_cone(cb, cap_ends=True, cap_tris=False, segments=6,
                           radius1=r_hex, radius2=r_hex, depth=HEX_DEPTH_MM + 0.4)
    bmesh.ops.translate(cb, vec=(0.0, 0.0, BUTTON_TOP_MM - HEX_DEPTH_MM + (HEX_DEPTH_MM + 0.4) / 2.0),
                        verts=cb.verts)
    me = _boolean_difference(me, [cb])
    _shade_head(me)
    me.materials.clear()
    for p in me.polygons:
        p.material_index = 0
    me.transform(Matrix.Scale(MM, 4))
    if base_offset_mm:
        me.transform(Matrix.Translation((0.0, 0.0, base_offset_mm * MM)))
    me.update()
    return me


def build_pan_head_mesh():
    """APM Hexseal RM3X6MM 2701 / DIN 7985 pan head: dia 5.6, height 2.4, Phillips cross recess; base on z=0."""
    profile = [(0.0, 0.0), (PAN_R_MM, 0.0), (PAN_R_MM, PAN_CYL_MM)]
    apex = _apex_for(PAN_R_MM, PAN_CYL_MM, math.hypot(0.5, 0.5), PAN_TOP_MM)
    profile += _dome(PAN_R_MM, PAN_CYL_MM, apex)[1:]
    bm = _revolve(profile)
    me = bpy.data.meshes.new("07 | M3 pan head APM RM3X6MM 2701")
    bm.to_mesh(me)
    bm.free()
    z0 = PAN_TOP_MM - 1.05                       # recess bottom
    zc = z0 + 1.2 / 2.0
    cutters = [_box_cutter(4.4, 1.0, 1.2, zc), _box_cutter(1.0, 4.4, 1.2, zc)]
    me = _boolean_difference(me, cutters)
    _shade_head(me)
    me.materials.clear()
    for p in me.polygons:
        p.material_index = 0
    me.transform(Matrix.Scale(MM, 4))
    me.update()
    return me


def build_washer_mesh():
    """Essentra MFW030A nylon flat washer 3.2 x 7.0 x 0.5, centred on z=0."""
    segs = 48
    angles = [2.0 * math.pi * i / segs for i in range(segs)]
    ro, ri = WASHER_OD_MM / 2.0, WASHER_ID_MM / 2.0
    bm = bmesh.new()
    ob = [bm.verts.new((ro * math.cos(a), ro * math.sin(a), -WASHER_T_MM / 2.0)) for a in angles]
    ot = [bm.verts.new((ro * math.cos(a), ro * math.sin(a), WASHER_T_MM / 2.0)) for a in angles]
    ib = [bm.verts.new((ri * math.cos(a), ri * math.sin(a), -WASHER_T_MM / 2.0)) for a in angles]
    it = [bm.verts.new((ri * math.cos(a), ri * math.sin(a), WASHER_T_MM / 2.0)) for a in angles]
    for i in range(segs):
        j = (i + 1) % segs
        bm.faces.new((ob[i], ob[j], ot[j], ot[i]))     # outer wall
        bm.faces.new((ib[i], it[i], it[j], ib[j]))     # inner wall
        bm.faces.new((ot[i], ot[j], it[j], it[i]))     # top annulus
        bm.faces.new((ob[i], ib[i], ib[j], ob[j]))     # bottom annulus
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:
        f.smooth = abs(f.normal.z) < 0.5
    me = bpy.data.meshes.new("07 | M3 nylon washer MFW030A")
    bm.to_mesh(me)
    bm.free()
    me.transform(Matrix.Scale(MM, 4))
    me.update()
    return me


def _board_face_data(coll):
    """The PCB core mesh of a board collection and its board-wide flat layers (mask, silk, pads)."""
    core = _largest_mesh(coll)
    if core is None:
        raise SystemExit(f"board collection {coll.name!r}: no mesh")
    lo, hi = _bbox_world(core)
    planar = []
    for o in coll.all_objects:
        if o.type != "MESH" or o is core:
            continue
        blo, bhi = _bbox_world(o)
        d = bhi - blo
        if d.z <= 0.02 * MM and d.x > 20 * MM and d.y > 20 * MM:
            zc = (blo.z + bhi.z) / 2.0
            if lo.z - 0.2 * MM <= zc <= hi.z + 0.2 * MM:
                planar.append(o)
    return core, planar


def _faces_at(core, planar, x, y):
    """(bottom, top) z of the board surface near the hole: core vertices near the axis plus flat board layers."""
    rmax = 4.5 * MM

    def near_zs(o):
        mw = o.matrix_world
        out = []
        for v in o.data.vertices:
            w = mw @ v.co
            if (w.x - x) ** 2 + (w.y - y) ** 2 <= rmax * rmax:
                out.append(w.z)
        return out

    lo, hi = _bbox_world(core)
    cz = near_zs(core)
    bottom, top = (min(cz), max(cz)) if cz else (lo.z, hi.z)
    for o in planar:
        blo, bhi = _bbox_world(o)
        # a board-wide flat layer covers the hole area even when its coarse mesh has no vertex there
        if (blo.x - 0.1 * MM <= x <= bhi.x + 0.1 * MM
                and blo.y - 0.1 * MM <= y <= bhi.y + 0.1 * MM):
            zc = (blo.z + bhi.z) / 2.0
            bottom, top = min(bottom, zc), max(top, zc)
    return bottom, top


def _add_obj(name, me, col, location, rot_x=0.0):
    o = bpy.data.objects.new(name, me)
    o.location = Vector(location)
    if rot_x:
        o.rotation_euler = (rot_x, 0.0, 0.0)
    col.objects.link(o)
    o["illustrative"] = True
    return o


def add_board_hardware():
    """Panel-face ISO 7380 screws, board-side pan heads and H washers; prints the flush/coaxial check table."""
    bpy.context.view_layer.update()
    scene = bpy.context.scene
    hw = bpy.data.collections.get(HW_COLL)
    if hw is None:
        raise SystemExit(f"collection {HW_COLL!r} missing")
    syn_coll, ctl_coll, pnl_coll = (bpy.data.collections.get(n) for n in (SYN_COLL, CTL_COLL, PNL_COLL))
    for c in (syn_coll, ctl_coll, pnl_coll):
        if c is None:
            raise SystemExit(f"board collection {c!r} missing")
    spacers = bpy.data.collections.get("Spacers")
    hs = {}
    for o in (spacers.all_objects if spacers else scene.objects):
        if o.type != "MESH":
            continue
        m = H_RE.match(o.name)
        if m:
            hs[int(m.group(1))] = o
    sos = {}
    for o in hw.objects:
        m = SO_RE.match(o.name)
        if m:
            sos[int(m.group(1))] = o
    if len(hs) != 7 or len(sos) != 8:
        raise SystemExit(f"standoffs missing: {len(hs)} H, {len(sos)} SO")

    # idempotent re-run on an already processed scene
    for o in list(hw.objects):
        if o.type == "MESH" and NEW_HW_RE.match(o.name):
            me = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if me.users == 0:
                bpy.data.meshes.remove(me)

    syn_faces = _board_face_data(syn_coll)
    ctl_faces = _board_face_data(ctl_coll)
    pnl_faces = _board_face_data(pnl_coll)
    h_face, s_face = {}, {}
    for i in sorted(hs):
        p = _bbox_world(hs[i])
        c = (p[0] + p[1]) / 2.0
        h_face[i] = (_faces_at(*syn_faces, c.x, c.y)[0], _faces_at(*ctl_faces, c.x, c.y)[1])
    for i in sorted(sos):
        p = _bbox_world(sos[i])
        c = (p[0] + p[1]) / 2.0
        s_face[i] = (_faces_at(*ctl_faces, c.x, c.y)[0], _faces_at(*pnl_faces, c.x, c.y)[1])
    print("board faces at the standoff axes (mm):", flush=True)
    for i in sorted(hs):
        p = _bbox_world(hs[i])
        c = (p[0] + p[1]) / 2.0
        sb, ct = h_face[i]
        print(f"  H{i}: synth bottom {sb / MM:+.3f}, control top {ct / MM:+.3f}", flush=True)
    for i in sorted(sos):
        p = _bbox_world(sos[i])
        c = (p[0] + p[1]) / 2.0
        cb, pt = s_face[i]
        print(f"  SO{i}: control bottom {cb / MM:+.3f}, panel face {pt / MM:+.3f}", flush=True)

    black = _material("07 | black ISO 7380 button head (illustrative)", (0.012, 0.012, 0.014), 0.65, 0.28)
    steel = _material("07 | steel (illustrative)", (0.62, 0.63, 0.65), 1.0, 0.28)
    nylon = _material("07 | nylon washer natural (illustrative)", (0.86, 0.84, 0.74), 0.0, 0.50)

    # 1. panel face: replace the pan head mesh of the existing SO1-SO8 objects, keeping names and transforms
    button_base = build_button_head_mesh()
    button_base.materials.append(black)
    replaced = 0
    for o in sorted(hw.objects, key=lambda x: x.name):
        m = PANEL_SO_RE.match(o.name)
        if not m:
            continue
        i = int(m.group(1))
        c = _bbox_world(sos[i])
        c = (c[0] + c[1]) / 2.0
        face = s_face[i][1]
        offset_mm = (face - o.location.z) / MM
        me = button_base.copy()
        if abs(offset_mm) > 1e-9:
            me.transform(Matrix.Translation((0.0, 0.0, offset_mm * MM)))
        me.name = o.data.name
        old = o.data
        o.data = me
        if old.users == 0:
            bpy.data.meshes.remove(old)
        replaced += 1
    if replaced != 8:
        raise SystemExit(f"panel face: replaced {replaced} of 8 SO heads")
    if button_base.users == 0:
        bpy.data.meshes.remove(button_base)

    # 2. board-side pan heads, 3. washers
    pan = build_pan_head_mesh()
    pan.materials.append(steel)
    washer = build_washer_mesh()
    washer.materials.append(nylon)
    made = []
    for i in sorted(hs):
        hp = _bbox_world(hs[i])
        hc = (hp[0] + hp[1]) / 2.0
        sb = h_face[i][0]
        ct = h_face[i][1]
        made.append(_add_obj(f"07 | M3 nylon washer H{i} synth", washer, hw, (hc.x, hc.y, sb - WASHER_T_MM * MM / 2.0)))
        made.append(_add_obj(f"07 | M3 pan head H{i} synth", pan, hw, (hc.x, hc.y, sb - WASHER_T_MM * MM),
                             rot_x=math.pi))
        made.append(_add_obj(f"07 | M3 nylon washer H{i} control", washer, hw, (hc.x, hc.y, ct + WASHER_T_MM * MM / 2.0)))
        made.append(_add_obj(f"07 | M3 pan head H{i} control", pan, hw, (hc.x, hc.y, ct + WASHER_T_MM * MM)))
    for i in sorted(sos):
        sp = _bbox_world(sos[i])
        sc = (sp[0] + sp[1]) / 2.0
        cb = s_face[i][0]
        made.append(_add_obj(f"07 | M3 pan head SO{i} board", pan, hw, (sc.x, sc.y, cb), rot_x=math.pi))

    bpy.context.view_layer.update()

    # check table: bearing face on the board/washer and axis against the standoff
    def bbox(o):
        return _bbox_world(o)

    def axis_gap(o, stand):
        c = bbox(stand)
        c = (c[0] + c[1]) / 2.0
        return math.hypot(o.location.x - c.x, o.location.y - c.y) / MM

    rows = []
    for i in sorted(hs):
        hp = bbox(hs[i])
        hc = (hp[0] + hp[1]) / 2.0
        sb = h_face[i][0]
        ct = h_face[i][1]
        ws = bpy.data.objects[f"07 | M3 nylon washer H{i} synth"]
        wc = bpy.data.objects[f"07 | M3 nylon washer H{i} control"]
        ss = bpy.data.objects[f"07 | M3 pan head H{i} synth"]
        sc = bpy.data.objects[f"07 | M3 pan head H{i} control"]
        slo, shi = bbox(ss)
        clo, chi = bbox(sc)
        wlo, whi = bbox(ws)
        vlo, vhi = bbox(wc)
        rows.append((ss.name, f"H{i}", axis_gap(ss, hs[i]), sb, abs(whi.z - sb) / MM, abs(shi.z - wlo.z) / MM))
        rows.append((sc.name, f"H{i}", axis_gap(sc, hs[i]), ct, abs(vlo.z - ct) / MM, abs(clo.z - vhi.z) / MM))
        rows.append((ws.name, f"H{i}", axis_gap(ws, hs[i]), sb, abs(whi.z - sb) / MM, None))
        rows.append((wc.name, f"H{i}", axis_gap(wc, hs[i]), ct, abs(vlo.z - ct) / MM, None))
    for i in sorted(sos):
        sp = bbox(sos[i])
        sc = (sp[0] + sp[1]) / 2.0
        cb = s_face[i][0]
        pt = s_face[i][1]
        b = bpy.data.objects[f"07 | M3 pan head SO{i} board"]
        p = bpy.data.objects[f"07 | M3 pan head SO{i}"]
        blo, bhi = bbox(b)
        plo, phi = bbox(p)
        rows.append((b.name, f"SO{i}", axis_gap(b, sos[i]), cb, abs(bhi.z - cb) / MM, None))
        rows.append((p.name, f"SO{i}", axis_gap(p, sos[i]), pt, abs(plo.z - pt) / MM, None))

    print("screw / washer check (mm): axis = distance to standoff axis; board gap = contact face to board; "
          "head gap = head to washer", flush=True)
    print(f"  {'object':44s} {'standoff':8s} {'axis':>6s} {'face z':>9s} {'board gap':>9s} {'head gap':>8s}", flush=True)
    for name, stand, axis, face, board_gap, head_gap in rows:
        hg = "-" if head_gap is None else f"{head_gap:.3f}"
        print(f"  {name:44s} {stand:8s} {axis:6.3f} {face / MM:9.3f} {board_gap:9.3f} {hg:>8s}", flush=True)
    bad = [r[0] for r in rows if r[2] > 0.01 or r[4] > 0.01 or (r[5] is not None and r[5] > 0.01)]
    if bad:
        raise SystemExit("screw/washer checks failed: " + ", ".join(bad))
    print(f"hardware: 8 panel button heads, {len(hs)} H synth + {len(hs)} H control + {len(sos)} SO board pan heads, "
          f"{2 * len(hs)} nylon washers; all flush (<= 0.01 mm) and coaxial (<= 0.01 mm)", flush=True)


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


def _section_mesh(o, co_world, no_world):
    """Cut one mesh at a world-space vertical plane and keep the half opposite the camera (fill the cut)."""
    if o.type != "MESH":
        return
    me = o.data
    if me.users > 1:
        o.data = me.copy()
        me = o.data
    bm = bmesh.new()
    bm.from_mesh(me)
    if not bm.verts:
        bm.free()
        return
    mw = o.matrix_world
    co_l = mw.inverted() @ co_world
    no_l = (mw.to_3x3().transposed() @ no_world).normalized()
    bmesh.ops.bisect_plane(bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces), dist=1e-9,
                           plane_co=co_l, plane_no=no_l)
    bm.verts.ensure_lookup_table()
    near = [v for v in bm.verts if (v.co - co_l).dot(no_l) > 1e-7]
    if near:
        bmesh.ops.delete(bm, geom=near, context="VERTS")
    if not bm.verts:
        bm.to_mesh(me)
        bm.free()
        o.hide_render = True
        return
    boundary = [e for e in bm.edges if len(e.link_faces) == 1]
    if boundary:
        bmesh.ops.holes_fill(bm, edges=boundary, sides=0)
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    me.update()


def _render_common(scene, out, samples, res):
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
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
    scene.render.resolution_x, scene.render.resolution_y = res
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 100
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    out = Path(out).expanduser()
    if not out.is_absolute():
        out = Path.cwd() / out
    out.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(out)
    bpy.ops.render.render(write_still=True, scene=scene.name)
    print(f"close-up: wrote {out} ({out.stat().st_size / 1e6:.2f} MB)", flush=True)


def _closeup_world(scene, strength=0.45):
    world = bpy.data.worlds.get("Standoff close-up | world") or bpy.data.worlds.new("Standoff close-up | world")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (0.025, 0.030, 0.038, 1)
    bg.inputs[1].default_value = strength


def _area_lights(scene, target, specs):
    for name, off, energy, size, colour in specs:
        ld = bpy.data.lights.new("Standoff close-up | " + name, "AREA")
        ld.energy, ld.size, ld.color = energy, size, colour
        lo = bpy.data.objects.new("Standoff close-up | " + name, ld)
        scene.collection.objects.link(lo)
        lo.location = target + off
        _look_at(lo, target)


def render_closeup(path):
    """Section through one H pair and one SO pair: boards with their components and materials, in situ."""
    scene = bpy.data.scenes.get(SCENE) or bpy.context.scene
    for w in bpy.context.window_manager.windows:
        w.scene = scene
    bpy.context.view_layer.update()
    h, s = _pair(scene)
    hi = int(H_RE.match(h.name).group(1))
    si = int(SO_RE.match(s.name).group(1))
    wanted = [h.name, s.name,
              f"07 | M3 pan head H{hi} synth", f"07 | M3 nylon washer H{hi} synth",
              f"07 | M3 pan head H{hi} control", f"07 | M3 nylon washer H{hi} control",
              f"07 | M3 pan head SO{si} board", f"07 | M3 pan head SO{si}"]
    missing = [n for n in wanted if bpy.data.objects.get(n) is None]
    if missing:
        raise SystemExit("close-up: hardware not found " + ", ".join(missing))
    boards = [bpy.data.collections.get(n) for n in (SYN_COLL, CTL_COLL, PNL_COLL)]
    board_names = {o.name for c in boards for o in c.all_objects if o.type == "MESH"}
    keep = set(board_names) | set(wanted)
    for o in scene.objects:
        if o.type == "MESH":
            o.hide_render = o.name not in keep
        elif o.type == "LIGHT":
            o.hide_render = True
    print(f"close-up: {h.name} + {s.name}; boards with components; cutaway through both axes", flush=True)

    hp, sp = _bbox_world(h), _bbox_world(s)
    hc, sc = (hp[0] + hp[1]) / 2.0, (sp[0] + sp[1]) / 2.0
    d = Vector((sc.x - hc.x, sc.y - hc.y, 0.0))
    if d.length < 1e-6:
        d = Vector((1.0, 0.0, 0.0))
    d.normalize()
    no = Vector((d.y, -d.x, 0.0)).normalized()
    mid = Vector(((hc.x + sc.x) / 2.0, (hc.y + sc.y) / 2.0, 0.0))
    co = mid + no * (0.01 * MM)
    # only the local cutaway: components outside the camera's neighbourhood are hidden; boards crossing the plane are cut
    def side_range(o):
        vals = [(o.matrix_world @ Vector(c) - co).dot(no) for c in o.bound_box]
        return min(vals), max(vals)

    for o in scene.objects:
        if o.type != "MESH" or o.hide_render or o.name not in board_names:
            continue
        lo, hi_ = _bbox_world(o)
        if (hi_.x < mid.x - 35 * MM or lo.x > mid.x + 35 * MM
                or hi_.y < mid.y - 35 * MM or lo.y > mid.y + 35 * MM):
            o.hide_render = True
    for o in scene.objects:
        if o.type != "MESH" or o.hide_render or o.name not in board_names:
            continue
        dmin, dmax = side_range(o)
        if dmin > 0.0:
            o.hide_render = True
        elif dmax < 0.0:
            pass
        else:
            _section_mesh(o, co, no)
    bpy.context.view_layer.update()

    sel = [bpy.data.objects[n] for n in wanted]
    zs = []
    for o in sel:
        lo, hi_ = _bbox_world(o)
        zs += [lo.z, hi_.z]
    zmin, zmax = min(zs), max(zs)
    target = Vector((mid.x, mid.y, (zmin + zmax) / 2.0))
    cd = bpy.data.cameras.new("Standoff close-up | camera")
    cd.lens, cd.clip_start, cd.clip_end = 85.0, 0.001, 2.0
    cd.sensor_fit, cd.sensor_width = "HORIZONTAL", 36.0
    cam = bpy.data.objects.new("Standoff close-up | camera", cd)
    scene.collection.objects.link(cam)
    dist = 0.118
    elev = math.radians(15.0)
    cam.location = target + no * (dist * math.cos(elev)) + Vector((0.0, 0.0, dist * math.sin(elev)))
    _look_at(cam, target)
    scene.camera = cam

    _closeup_world(scene, 0.65)
    _area_lights(scene, target, (
        ("key", no * 0.090 + d * 0.035 + Vector((0.0, 0.0, 0.055)), 0.22, 0.060, (1.0, 0.97, 0.93)),
        ("fill", no * 0.100 - d * 0.045 - Vector((0.0, 0.0, 0.010)), 0.09, 0.080, (0.88, 0.93, 1.0)),
        ("rim", no * 0.030 + d * 0.060 + Vector((0.0, 0.0, 0.070)), 0.10, 0.050, (1.0, 0.97, 0.92))))
    bpy.context.view_layer.update()
    print(f"close-up: framing z {zmin / MM:.3f}..{zmax / MM:.3f} mm, camera {cam.location[:]}, -> {path}", flush=True)
    _render_common(scene, path, 24, (1400, 1050))


def render_panel_closeup(path):
    """Macro view of the panel face around one ISO 7380 black screw, with the panel's own components/materials."""
    scene = bpy.data.scenes.get(SCENE) or bpy.context.scene
    for w in bpy.context.window_manager.windows:
        w.scene = scene
    bpy.context.view_layer.update()
    so = bpy.data.objects.get("07 | M3 pan head SO5")
    if so is None:
        raise SystemExit("panel close-up: 07 | M3 pan head SO5 not found")
    pnl = bpy.data.collections.get(PNL_COLL)
    keep = {o.name for o in pnl.all_objects if o.type == "MESH"} | {so.name}
    for o in scene.objects:
        if o.type == "MESH":
            o.hide_render = o.name not in keep
        elif o.type == "LIGHT":
            o.hide_render = True
    target = Vector((so.location.x, so.location.y, so.location.z))
    cd = bpy.data.cameras.new("Panel screw close-up | camera")
    cd.lens, cd.clip_start, cd.clip_end = 85.0, 0.001, 2.0
    cam = bpy.data.objects.new("Panel screw close-up | camera", cd)
    scene.collection.objects.link(cam)
    cam.location = target + Vector((0.030, 0.038, 0.040))
    _look_at(cam, target, up=(0, 1, 0))
    scene.camera = cam
    _closeup_world(scene, 0.35)
    _area_lights(scene, target, (
        ("key", Vector((0.045, 0.030, 0.060)), 0.14, 0.050, (1.0, 0.97, 0.93)),
        ("fill", Vector((-0.040, 0.020, 0.045)), 0.06, 0.060, (0.88, 0.93, 1.0)),
        ("rim", Vector((0.010, -0.055, 0.035)), 0.07, 0.040, (1.0, 0.97, 0.92))))
    bpy.context.view_layer.update()
    print(f"panel close-up: {so.name} at {tuple(round(v / MM, 3) for v in target)} mm -> {path}", flush=True)
    _render_common(scene, path, 24, (1400, 1050))


def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--closeup" in a:
        i = a.index("--closeup")
        if i + 1 >= len(a):
            raise SystemExit("usage: -- --closeup OUT.png")
        render_closeup(a[i + 1])
    elif "--panel-closeup" in a:
        i = a.index("--panel-closeup")
        if i + 1 >= len(a):
            raise SystemExit("usage: -- --panel-closeup OUT.png")
        render_panel_closeup(a[i + 1])
    else:
        replace_standoff_meshes()


if __name__ == "__main__":
    main()
