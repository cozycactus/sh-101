"""Aluminium bars for the SH-101 Blender assembly (case spec, Dopolnenie 2); imported by add_panel.py.

build_bar() makes one bar: RAIL_LEN = 528.3 mm (104HP) along +x, top face on the panel's underside plane (z_ref), 8 mm
deep, blind M3 holes (visual dia 2.5, 6 mm) from the top face at the panel's hole columns, and an axial M4 hole (dia 3.3,
5 mm) in each end on the bar's centre line, 4 mm below the top face.  Since case fix B only the holes in `m3_points` (the tapped ones) are cut.  measure_bar() measures all of that back from the
evaluated mesh (rays), so the checks do not depend on how the bar was built.  Also shared: boolean_diff, cylinders,
world_bvh, clearance, rail_pair_clearance (objects with strip None are handled).

build() and the Tiptop Z-rail code (profile, strip, extrude_profile, ...) are NOT USED since Dopolnenie 2; kept for
reference only (profile: zrail_profile.json from the community DXF; sgn = body direction, lip 5.4 mm from the axis).
"""
import math

import bmesh
import bpy
from mathutils import Matrix, Vector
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
    """NOT USED since Dopolnenie 2 (Tiptop Z-rails replaced by build_bar).
    rows: [(label, ky_axis, sgn)] with sgn +1 for a row's top rail (body towards +scene y), -1 for the bottom rail.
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


BAR_T = 8.0                 # bar thickness (all three bars are 8 mm deep)
BAR_M3_D, BAR_M3_DEPTH = 2.5, 6.0      # blind M3 holes from the panel face (visual tap drill)
BAR_M4_D, BAR_M4_DEPTH, BAR_M4_BELOW = 3.3, 5.0, 4.0    # axial M4 end bores (tap drill 3.3, 5.0 deep = 4 thread + cone), axis 4 mm below the top face


def x_cylinders(points, r, x0, x1, segs=24):
    """One bmesh with a cylinder along x (radius r, x0..x1, metres) at every (y, z) of points."""
    bm = bmesh.new()
    for (y, z) in points:
        g = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r, radius2=r, depth=x1 - x0)
        vs = list(g["verts"])
        bmesh.ops.rotate(bm, cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, "Y"),
                         verts=vs)
        bmesh.ops.translate(bm, vec=((x0 + x1) / 2, y, z), verts=vs)
    return bm


def build_bar(col, name, z_ref, x0, y_center, width_mm, y_axes, holes_x, colour="silver", m3_points=None):
    """Aluminium bar width_mm x 8 x RAIL_LEN mm, centred on y_center (scene metres), top face at z_ref (panel underside).
    Blind M3 holes (6 mm) from the top face at (holes_x, y_axes) - the 1U bars use the 3U panel's columns (assumption
    until the 1U panel spec); M4 axial holes (12 mm) from both ends on the bar's centre line, 4 mm below the top face.
    Returns a rail dict with strip None, y_axis = first M3 axis, y_axes = all."""
    rgb, met, rough = COLOURS[colour]
    alu = material(f"Aluminium bar anodised matt ({colour})", rgb, met, rough)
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
    pts = [(hx, ya) for ya in y_axes for hx in holes_x] if m3_points is None else list(m3_points)   # m3_points: only the tapped ones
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


def _inside_chord(probe, a0, step, span, bisect=24):
    """Scan a (metres) in [a0-span, a0+span]; probe(a) -> True when inside the hole.  Returns (centre, width) of the
    inside interval around a0 (edges bisected), or None when a0 is not inside."""
    if not probe(a0):
        for k in range(1, int(span / step) + 1):
            for sgn in (1, -1):
                if probe(a0 + sgn * k * step):
                    a0 += sgn * k * step
                    break
            else:
                continue
            break
        else:
            return None
    edges = []
    for sgn in (1, -1):
        lo, hi = a0, a0 + sgn * span          # lo inside, hi outside (span chosen larger than the hole)
        for _ in range(bisect):
            m = (lo + hi) / 2
            if probe(m):
                lo = m
            else:
                hi = m
        edges.append((lo + hi) / 2)
    return (edges[0] + edges[1]) / 2, abs(edges[0] - edges[1])


def measure_hole(tree, origin, direction, ia, ib, a0, b0, thresh, span=2.0 * MM, step=0.1 * MM):
    """Hole seen by rays: a ray with `direction` from `origin` (a Vector; components ia, ib replaced by the scanned
    coordinates a, b) is 'inside' when its hit is farther than `thresh`.  Returns (a_centre, b_centre, width_a, width_b,
    depth_at_centre) with depth = hit distance - the origin's lead, all metres, or None when no hole is found."""
    def hit(a, b):
        o = Vector(origin)
        o[ia], o[ib] = a, b
        h = tree.ray_cast(o, direction)
        return h[3] if h[0] is not None else None
    def inside_a(b):
        return lambda a: (hit(a, b) or 0.0) > thresh
    def inside_b(a):
        return lambda b: (hit(a, b) or 0.0) > thresh
    a, b = a0, b0
    wa = wb = None
    for _ in range(3):
        r = _inside_chord(inside_a(b), a, step, span)
        if r is None:
            return None
        a, wa = r
        r = _inside_chord(inside_b(a), b, step, span)
        if r is None:
            return None
        b, wb = r
    return a, b, wa, wb, hit(a, b)


def measure_bar(bar, z_top, m3_points, m4_y_centre):
    """Measure a bar object from its evaluated mesh.  m3_points: [(x, y)] nominal M3 hole centres (scene metres).
    Returns {"edges": (x0, x1, y0, y1, z0, z1) metres, "m3": [(x, y, d_mm, depth_mm)] measured, "m4": [(end, y, z,
    d_y_mm, d_z_mm, depth_mm)] for the two ends (nominal y = m4_y_centre, z = z_top - BAR_M4_BELOW)}."""
    dg = bpy.context.evaluated_depsgraph_get()
    tree, vs = world_bvh(bar, dg)
    ex = (min(v.x for v in vs), max(v.x for v in vs), min(v.y for v in vs), max(v.y for v in vs),
          min(v.z for v in vs), max(v.z for v in vs))
    lead = 1.0 * MM
    m3 = []
    for (hx, hy) in m3_points:
        r = measure_hole(tree, (0, 0, z_top + lead), Vector((0, 0, -1)), 0, 1, hx, hy, thresh=lead + 3 * MM)
        m3.append(None if r is None else (r[0], r[1], (r[2] + r[3]) / 2 / MM, (r[4] - lead) / MM))
    m4 = []
    zc = z_top - BAR_M4_BELOW * MM
    for end, (xo, dx) in (("x0", (ex[0] - lead, 1.0)), ("x1", (ex[1] + lead, -1.0))):
        r = measure_hole(tree, (xo, 0, 0), Vector((dx, 0, 0)), 1, 2, m4_y_centre, zc, thresh=lead + 0.5 * BAR_M4_DEPTH * MM)
        m4.append((end, None, None, None, None, None) if r is None else
                  (end, r[0], r[1], r[2] / MM, r[3] / MM, (r[4] - lead) / MM))
    return {"edges": ex, "m3": m3, "m4": m4}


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
