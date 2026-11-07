"""NOTE: build() (Tiptop Z-rails) is not used since Dopolnenie 2 of the case spec; build_bar() makes the three aluminium
bars.  Shared helpers (boolean_diff, cylinders, world_bvh, clearance, pair checks) are in use.

Tiptop Z-rails (3U and Intellijel 1U rows) for the SH-101 Blender assembly; imported by add_panel.py.

Profile: zrail_profile.json (from the community DXF, see dxf_to_zrail_profile.py), 104HP length 528.3 mm (Tiptop data
sheet).  A rail is built in the scene frame (metres): along +x, the profile's v axis = scene z (flange outer face v = +5
rests on the panel's underside), the profile's u axis = scene y.  The threaded strip is a separate steel object in the
pocket (pocket u -11.5 .. -3.9, v -2 .. +2) with an M3 tapped hole (visual diameter 2.5) every 5.08 mm.

Orientation: sgn = the scene-y direction of the rail body (foot and M4 slot side, u > axis; 18.4 mm from the axis to the
foot end, the lip end is 5.4 mm the other way).  The 3U-bottom and 1U-top rails must have their lips towards the shared
row boundary (the axes are only 10.825 mm apart, so 2 x 5.4 mm of lip fits and nothing else does), so their bodies point
into their rows; the outer rails (3U top, 1U bottom) are the same profile, same orientation as the rail of their row.
"""
import math

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

MM = 0.001
RAIL_LEN = 528.3          # Tiptop 104HP
PITCH = 5.08
LIP_TO_AXIS = 5.4         # tapped-hole axis to the lip end (-14.3): a rail's lip end reaches the row boundary, so that
                          # the lips of the 3U-bottom and 1U-top rails meet at the rows' shared edge (see rails.md 2a)
AXIS_U = -14.3 + LIP_TO_AXIS   # = -8.9, inside the strip pocket (-11.5 .. -3.9) and its T-groove (-9.41 .. -6.96)
HOLE_D_RAIL = 3.2         # clearance in the flange for M3
HOLE_D_STRIP = 2.5        # M3 tap drill (visual)
STRIP_U = (-11.35, -4.05)  # assumed strip cross-section: 7.3 x 3.8 mm in the 7.6 x 4.0 pocket (not printed anywhere)
STRIP_V = (-1.9, 1.9)
N_HOLES = 104
FIRST_HOLE = PITCH / 2    # first hole 2.54 mm from the rail end (inferred, rails.md)
SCREW_L = 8.0             # M3 x 8 pan head, under-head length
COLOURS = {"silver": ((0.72, 0.73, 0.75), 1.0, 0.45), "black": ((0.02, 0.02, 0.022), 0.7, 0.5)}


def material(name, rgb, metallic, rough):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Roughness"].default_value = rough
    m.diffuse_color = (*rgb, 1)
    return m


def cylinders(points, r, z0, z1, segs=32):
    """One bmesh with a vertical cylinder (radius r, z0..z1, metres) at every (x, y) of points."""
    bm = bmesh.new()
    for (x, y) in points:
        g = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r, radius2=r,
                                  depth=z1 - z0)
        bmesh.ops.translate(bm, vec=(x, y, (z0 + z1) / 2), verts=[v for v in g["verts"]])
    return bm


def boolean_diff(obj, cutter_bm, name):
    me = bpy.data.meshes.new(name + " cutter")
    cutter_bm.to_mesh(me)
    cutter_bm.free()
    cu = bpy.data.objects.new(name + " cutter", me)
    bpy.context.scene.collection.objects.link(cu)
    mod = obj.modifiers.new("cut", "BOOLEAN")
    mod.operation, mod.solver, mod.object = "DIFFERENCE", "EXACT", cu
    dg = bpy.context.evaluated_depsgraph_get()
    new = bpy.data.meshes.new_from_object(obj.evaluated_get(dg))
    obj.modifiers.remove(mod)
    old = obj.data
    obj.data = new
    bpy.data.meshes.remove(old)
    bpy.data.objects.remove(cu)
    bpy.data.meshes.remove(me)


def extrude_profile(name, outline, x0, y_axis, sgn, z_ref, length, mat, col):
    """outline: [(u, v)]; scene y = y_axis + sgn * (u - AXIS_U), z = z_ref + (v - 5); extruded along +x by length."""
    bm = bmesh.new()
    vs = [bm.verts.new((x0, y_axis + sgn * (u - AXIS_U) * MM, z_ref + (v - 5.0) * MM)) for u, v in outline]
    f = bm.faces.new(vs)
    r = bmesh.ops.extrude_face_region(bm, geom=[f])
    moved = [e for e in r["geom"] if isinstance(e, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=(length, 0, 0), verts=moved)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    o = bpy.data.objects.new(name, me)
    col.objects.link(o)
    return o


def strip_box(name, x0, y_axis, sgn, z_ref, length, mat, col):
    ou = [(STRIP_U[0], STRIP_V[0]), (STRIP_U[1], STRIP_V[0]), (STRIP_U[1], STRIP_V[1]), (STRIP_U[0], STRIP_V[1])]
    return extrude_profile(name, [(u, v + 5.0) for u, v in ou][::1], x0, y_axis, sgn, z_ref, length, mat, col)


def build(col, prof, rows, z_ref, x0, y_of_k, colour="silver", with_holes=True):
    """rows: [(label, ky_axis, sgn)] with sgn +1 for a row's top rail (body towards +scene y), -1 for the bottom rail.
    x0: scene x (metres) of the rail's left end.  y_of_k: KiCad y (mm) -> scene y (metres).  Returns the list of rail
    dicts {label, rail, strip, y_axis, holes_x, sgn}."""
    rgb, met, rough = COLOURS[colour]
    alu = material(f"Z-rail anodised matt ({colour})", rgb, met, rough)
    steel = material("Z-rail M3 strip (plated mild steel)", (0.62, 0.63, 0.65), 1.0, 0.42)
    out = []
    holes_x = [x0 + (FIRST_HOLE + k * PITCH) * MM for k in range(N_HOLES)]
    for label, ky, sgn in rows:
        ya = y_of_k(ky)
        rail = extrude_profile(f"Z-rail {label}", prof["outline"], x0, ya, sgn, z_ref, RAIL_LEN * MM, alu, col)
        strip = strip_box(f"Z-rail {label} | M3 strip", x0 + 0.2 * MM, ya, sgn, z_ref, (RAIL_LEN - 0.4) * MM, steel, col)
        if with_holes:
            pts = [(hx, ya) for hx in holes_x]
            boolean_diff(rail, cylinders(pts, HOLE_D_RAIL / 2 * MM, z_ref - 3.5 * MM + 0.0, z_ref + 1 * MM, 24),
                         rail.name)
            boolean_diff(strip, cylinders(pts, HOLE_D_STRIP / 2 * MM, z_ref - 8 * MM, z_ref + 1 * MM, 16), strip.name)
        for o in (rail, strip):
            for p in o.data.polygons:
                p.use_smooth = False
            o["illustrative"] = False
            o["source"] = "Tiptop Z-rail: zrail_profile.json (community DXF), data sheet p.1"
        out.append({"label": label, "rail": rail, "strip": strip, "y_axis": ya, "holes_x": holes_x, "sgn": sgn})
    return out


BAR_W, BAR_T = 20.0, 8.0     # middle aluminium bar 20 x 8 mm (spec, Dopolnenie 1)
BAR_M3_D, BAR_M3_DEPTH = 2.5, 6.0      # blind M3 holes from the panel face (visual tap drill)
BAR_M4_D, BAR_M4_DEPTH, BAR_M4_BELOW = 3.3, 12.0, 4.0   # axial M4 holes from both ends, axis 4 mm below the top face


def x_cylinders(points, r, x0, x1, segs=24):
    """One bmesh with a cylinder along x (radius r, x0..x1, metres) at every (y, z) of points."""
    bm = bmesh.new()
    for (y, z) in points:
        g = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r, radius2=r, depth=x1 - x0)
        vs = list(g["verts"])
        bmesh.ops.rotate(bm, cent=(0, 0, 0), matrix=__import__("mathutils").Matrix.Rotation(math.pi / 2, 3, "Y"),
                         verts=vs)
        bmesh.ops.translate(bm, vec=((x0 + x1) / 2, y, z), verts=vs)
    return bm


def build_bar(col, name, z_ref, x0, y_center, width_mm, y_axes, holes_x, colour="silver"):
    """Aluminium bar width_mm x 8 x RAIL_LEN mm, centred on y_center (scene metres), top face at z_ref (panel underside).
    Blind M3 holes (6 mm) from the top face at (holes_x, y_axes) - the 1U bars use the 3U panel's columns (assumption
    until the 1U panel spec); M4 axial holes (12 mm) from both ends on the bar's centre line, 4 mm below the top face.
    Returns a rail dict with strip None, y_axis = first M3 axis, y_axes = all."""
    rgb, met, rough = COLOURS[colour]
    alu = material(f"Z-rail anodised matt ({colour})", rgb, met, rough)
    L = RAIL_LEN * MM
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(L, width_mm * MM, BAR_T * MM), verts=bm.verts)
    bmesh.ops.translate(bm, vec=(x0 + L / 2, y_center, z_ref - BAR_T * MM / 2), verts=bm.verts)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(alu)
    bar = bpy.data.objects.new(name, me)
    col.objects.link(bar)
    pts = [(hx, ya) for ya in y_axes for hx in holes_x]
    boolean_diff(bar, cylinders(pts, BAR_M3_D / 2 * MM, z_ref - BAR_M3_DEPTH * MM, z_ref + 1 * MM, 24), bar.name)
    zc = z_ref - BAR_M4_BELOW * MM
    d = BAR_M4_DEPTH * MM
    boolean_diff(bar, x_cylinders([(y_center, zc)], BAR_M4_D / 2 * MM, x0 - 1 * MM, x0 + d, 24), bar.name)
    boolean_diff(bar, x_cylinders([(y_center, zc)], BAR_M4_D / 2 * MM, x0 + L - d, x0 + L + 1 * MM, 24), bar.name)
    for p in bar.data.polygons:
        p.use_smooth = False
    bar["illustrative"] = False
    bar["source"] = "plywood case spec, Dopolnenie 2: aluminium bar"
    return {"label": name, "rail": bar, "strip": None, "y_axis": y_axes[0], "y_axes": list(y_axes),
            "holes_x": list(holes_x), "sgn": 0}


# ---------------------------------------------------------------------------------------------------- clearance

def world_bvh(obj, dg):
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    me.calc_loop_triangles()
    mw = obj.matrix_world
    vs = [mw @ v.co for v in me.vertices]
    tris = [tuple(t.vertices) for t in me.loop_triangles]
    ev.to_mesh_clear()
    return BVHTree.FromPolygons(vs, tris), vs


def bbox_gap(a, b):
    """Gap between two world AABBs (a, b: (min, max)); 0 when they overlap."""
    return math.sqrt(sum(max(a[0][i] - b[1][i], b[0][i] - a[1][i], 0.0) ** 2 for i in range(3)))


def obj_bbox(o):
    pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return [min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)]


def clearance(rails, groups, reach=0.015):
    """For each rail (rail + strip as one body) the nearest target object: [(label, name, clearance_mm, overlaps)].
    Distances come from both directions (rail sample points -> target surface, target vertices -> rail surface) plus
    triangle overlap; objects farther than `reach` (metres) by bounding box are not examined."""
    dg = bpy.context.evaluated_depsgraph_get()
    targets = [(g, t) for g, ts in groups.items() for t in ts]
    bboxes = {t: obj_bbox(t) for _, t in targets}
    rows = []
    for r in rails:
        bodies = [world_bvh(o, dg) for o in (r["rail"], r["strip"]) if o is not None]
        bb = obj_bbox(r["rail"])
        samples = []
        for _, vs in bodies:
            for v in vs:
                for k in range(0, int(RAIL_LEN // 4) + 1):
                    samples.append(Vector((bb[0][0] + k * 4 * MM, v.y, v.z)))
        samples += [v for _, vs in bodies for v in vs]
        best = {}
        overl = []
        for g, t in targets:
            if bbox_gap(bb, bboxes[t]) > reach:
                continue
            tb, tvs = world_bvh(t, dg)
            d = 1e9
            for rb, _ in bodies:
                if rb.overlap(tb):
                    overl.append(t.name)
                    d = 0.0
                    break
            if d > 0:
                for s in samples:
                    loc = tb.find_nearest(s)
                    if loc[0] is not None:
                        d = min(d, (s - loc[0]).length)
                for v in tvs:
                    if bb[0][0] - reach <= v.x <= bb[1][0] + reach and bb[0][1] - reach <= v.y <= bb[1][1] + reach:
                        for rb, _ in bodies:
                            loc = rb.find_nearest(v)
                            if loc[0] is not None:
                                d = min(d, (v - loc[0]).length)
            if d < best.get(g, (1e9, None))[0]:
                best[g] = (d, t.name)
        rows.append((r["label"], {g: (v[1], v[0] / MM) for g, v in best.items()}, overl))
    return rows


def rail_pair_overlap(rails):
    dg = bpy.context.evaluated_depsgraph_get()
    trees = {r["label"]: [world_bvh(o, dg)[0] for o in (r["rail"],)][0] for r in rails}
    out = []
    labels = list(trees)
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            n = len(trees[labels[i]].overlap(trees[labels[j]]))
            if n:
                out.append((labels[i], labels[j], n))
    return out


def rail_pair_clearance(rails):
    """Minimum distance (mm) and overlapping triangle pairs between each two rails (rail + strip bodies)."""
    dg = bpy.context.evaluated_depsgraph_get()
    data = {}
    for r in rails:
        bv = [world_bvh(o, dg) for o in (r["rail"], r["strip"]) if o is not None]
        pts = []
        for _, vs in bv:
            for v in vs:
                for k in range(0, int(RAIL_LEN // 4) + 1):
                    pts.append(Vector((r["rail"].bound_box[0][0] + k * 4 * MM, v.y, v.z)))
        data[r["label"]] = (bv, pts)
    out = []
    labels = list(data)
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            (ba, pa), (bb, pb) = data[labels[i]], data[labels[j]]
            n = sum(len(x[0].overlap(y[0])) for x in ba for y in bb)
            d = 1e9
            for pts, bodies in ((pa, bb), (pb, ba)):
                for p in pts:
                    for tree, _ in bodies:
                        loc = tree.find_nearest(p)
                        if loc[0] is not None:
                            d = min(d, (p - loc[0]).length)
            out.append((labels[i], labels[j], d / MM, n))
    return out
