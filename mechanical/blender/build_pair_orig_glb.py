"""Build and render the current folded SH-101 GLBs in Blender 5.2.

Run prep_pair_glb_ribbons.py first, then launch Blender in the background
with --python pointing at this file. Pass -- --preview to render only the
800x450 lighting check, or -- --cycles to start with the CPU fallback.
"""

import argparse
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import tessellate_polygon

HERE = Path(__file__).resolve().parent
SYNTH = HERE.parent / "roland-copper" / "synth"
WORK = SYNTH / "work" / "view-3d-2026-11-29"
OUTPUT = "SH-101-orig-pair3d"
SIDES = ("control", "synth")
ROW_EXCLUSION = 1.5
TAB_WIDTH, TAB_THICKNESS, TAB_PROTRUSION = 1.27, 0.12, 1.0
EPS = 1e-4


def input_data():
    paths = [WORK / name for name in ("synth.glb", "control.glb", "pair-coords.json")]
    paths.append(SYNTH / "data" / "pair-fold.json")
    digests = {}
    for path in paths:
        with path.open("rb") as stream:
            digests[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    prep = json.loads((WORK / "pair3d-ribbons.json").read_text())
    if prep["input_sha256"] != digests:
        raise ValueError("Prepared ribbons are stale. Rerun prep_pair_glb_ribbons.py.")
    return prep, json.loads((WORK / "pair-coords.json").read_text())


def collection(scene, name):
    group = bpy.data.collections.new(name)
    scene.collection.children.link(group)
    return group


def mesh_object(group, name, vertices, faces, material):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    group.objects.link(obj)
    mesh.materials.append(material)
    return obj


def world_vertices(obj, mesh):
    coordinates = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", coordinates)
    matrix = np.array(obj.matrix_world, dtype=np.float64)
    return coordinates.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]


def triangles(mesh):
    mesh.calc_loop_triangles()
    indices = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", indices)
    return indices.reshape(-1, 3)


def bounds(vertices):
    return np.array((vertices.min(axis=0), vertices.max(axis=0)))


def object_bounds(obj):
    corners = np.array([tuple(point) for point in obj.bound_box])
    matrix = np.array(obj.matrix_world, dtype=np.float64)
    return bounds(corners @ matrix[:3, :3].T + matrix[:3, 3])


def place_board(scene, side, k, gap):
    group = collection(scene, side)
    existing = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(WORK / f"{side}.glb"))
    imported = sorted(set(bpy.data.objects) - existing, key=lambda item: item.name)
    meshes = [obj for obj in imported if obj.type == "MESH"]
    bodies = [obj for obj in meshes if obj.data.name.endswith("_PCB")]
    if len(bodies) != 1:
        raise ValueError(f"{side}: expected a single _PCB mesh data block, found {len(bodies)}")
    body, = bodies
    bpy.context.view_layer.update()
    raw = bounds(world_vertices(body, body.data))[:, 2]
    # The glTF importer gives metres, or scene millimetres when scale_length = 0.001 is set before the import
    # (Blender 5.2): pick the factor from the measured 1.51 mm body.
    factor = 1000.0 if raw[1] < 0.01 else 1.0
    original = raw * factor
    if not np.allclose(original, (0, 1.51), atol=EPS, rtol=0):
        raise ValueError(f"{side}: unexpected imported board z-range (mm) {original.tolist()}")

    root = bpy.data.objects.new(f"{side} • fold placement", None)
    root.empty_display_size = 3
    group.objects.link(root)
    for obj in imported:
        group.objects.link(obj)
        for previous in tuple(obj.users_collection):
            if previous != group:
                previous.objects.unlink(obj)
        if obj.parent is None:
            source_matrix = obj.matrix_world.copy()
            obj.parent = root
            obj.matrix_basis = source_matrix

    # Positive scale on all axes. The synth's 180° X rotation reverses Y and Z.
    root.scale = (factor,) * 3
    if side == "synth":
        root.rotation_euler.x = math.pi
        root.location.y = -k
    bpy.context.view_layer.update()
    anchor_index = 0 if side == "control" else 1
    z_range = bounds(world_vertices(body, body.data))[:, 2]
    root.location.z += (gap if side == "control" else 0) - z_range[anchor_index]
    bpy.context.view_layer.update()

    body_xyz = world_vertices(body, body.data)
    body_bounds = bounds(body_xyz)
    expected = (gap, gap + 1.51) if side == "control" else (-1.51, 0)
    if not np.allclose(body_bounds[:, 2], expected, atol=EPS, rtol=0):
        raise ValueError(f"{side}: placed body outside expected z-range: {body_bounds[:, 2]}")
    return {
        "meshes": meshes, "body": body, "native_z": original.tolist(),
        "body_xyz": body_xyz, "body_triangles": triangles(body.data), "body_bounds": body_bounds,
        "root": root,
    }


def material(name, color, metallic, roughness):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1)
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["Roughness"].default_value = roughness
    return mat


def strip_stations(row, span, mean_y):
    return np.array([(span[0], row[0][1] - mean_y),
                     *((x, y - mean_y) for x, y in row),
                     (span[-1], row[-1][1] - mean_y)])


def fade(distance, limit):
    fraction = np.clip(1 - distance / limit, 0, 1)
    return fraction * fraction * (3 - 2 * fraction)


def build_ribbons(scene, prep, boards):
    group = collection(scene, "ribbons")
    film = material("A9AAT polyester", (0.84, 0.82, 0.73), 0.0, 0.46)
    tin = material("A9AAT tinned tabs", (0.72, 0.74, 0.77), 0.82, 0.28)
    strips, tabs, lengths = {}, {}, {}
    for record in prep["ribbons"]:
        label = record["group"]
        path = np.array(record["path_yz_mm"])
        lengths_yz = np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))))
        rows, spans = record["pad_xy_fold_mm"], record["strip_x_span_mm"]
        yc, ys = record["y_control_mm"], record["y_synth_fold_mm"]
        ctl = strip_stations(rows["control"], spans["control"], yc)
        syn = strip_stations(rows["synth"], spans["synth"], ys)
        width = len(ctl)
        vertices = []
        for (y, z), distance in zip(path, lengths_yz):
            blend = distance / lengths_yz[-1]
            xs = (1 - blend) * ctl[:, 0] + blend * syn[:, 0]
            # Ease the small pad-row variation away over each outer bend.
            extent = prep["r_b_mm"] * math.pi / 2
            ys_local = y + fade(distance, extent) * ctl[:, 1]
            ys_local += fade(lengths_yz[-1] - distance, extent) * syn[:, 1]
            vertices.extend(zip(xs, -ys_local, np.full(width, z)))
        faces = []
        for start in range(0, len(vertices) - width, width):
            for i in range(start, start + width - 1):
                faces.append((i, i + 1, i + 1 + width, i + width))
        strip = mesh_object(group, f"Ribbon {label}", vertices, faces, film)
        for face in strip.data.polygons:
            face.use_smooth = True
        solid = strip.modifiers.new("0.178 mm polyester laminate", "SOLIDIFY")
        solid.thickness = prep["strip_thickness_mm"]
        solid.offset = 0
        strips[label] = strip

        for side, path_end in (("control", path[0, 1]), ("synth", path[-1, 1])):
            # Continue each contact through its measured PCB body into the copper-side gap.
            if side == "control":
                bottom, top = boards[side]["body_bounds"][0, 2] - TAB_PROTRUSION, path_end + 0.18
            else:
                bottom, top = path_end - 0.18, boards[side]["body_bounds"][1, 2] + TAB_PROTRUSION
            tabs[label, side] = [
                tab(group, f"{label} {side} {pad}", x, -y, bottom, top, tin)
                for pad, (x, y) in zip(record["pads"], rows[side])
            ]
        x_control, x_synth = (mean(record["conductor_x_mm"][side]) for side in SIDES)
        center_x = x_control + lengths_yz / lengths_yz[-1] * (x_synth - x_control)
        reference = np.column_stack((center_x, path))
        lengths[label] = float(np.linalg.norm(np.diff(reference, axis=0), axis=1).sum())
    bpy.context.view_layer.update()
    return strips, tabs, lengths


def tab(group, name, x, y, bottom, top, tin):
    a, b = TAB_WIDTH / 2, TAB_THICKNESS / 2
    vertices = [(x + dx, y + dy, z) for z in (bottom, top)
                for dx, dy in ((-a, -b), (a, -b), (a, b), (-a, b))]
    faces = [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5),
             (2, 3, 7, 6), (3, 0, 4, 7)]
    return mesh_object(group, f"Tin tab {name}", vertices, faces, tin)


def hole_check(coords, k):
    control = {name: xy for name, xy in coords["boards"]["control"].items() if name.startswith("CMH")}
    synth = {name: xy for name, xy in coords["boards"]["synth"].items() if name.startswith("MH")}
    if (len(synth), len(control)) != (7, 18):
        raise ValueError("Expected seven synth and eighteen control mounting holes.")
    result = []
    for name, (x, y) in sorted(synth.items(), key=lambda item: int(item[0][2:])):
        folded = (x, k - y)
        nearest = min(control, key=lambda hole: math.dist(folded, control[hole]))
        result.append({"synth": name, "xy_fold_mm": folded, "nearest_control": nearest,
                       "control_xy_mm": control[nearest], "distance_mm": math.dist(folded, control[nearest])})
    return result


def signed_area(polygon):
    return sum(a[0] * b[1] - a[1] * b[0]
               for a, b in zip(polygon, (*polygon[1:], polygon[0]))) / 2


def outer_outline(board):
    # Join the planar triangles with their projected XY coordinates. The GLB
    # may duplicate vertices at seams. Discard the inner drill-hole boundaries.
    xyz, indices = board["body_xyz"], board["body_triangles"]
    planar = np.all(np.abs(xyz[indices, 2] - board["body_bounds"][1, 2]) < EPS, axis=1)
    edges = Counter()
    for triangle in np.round(xyz[indices[planar], :2], 5):
        points = [tuple(point) for point in triangle]
        if len(set(points)) == 3:
            edges.update(tuple(sorted((a, b))) for a, b in zip(points, points[1:] + points[:1]))
    neighbors = defaultdict(set)
    for (a, b), count in edges.items():
        if count == 1:
            neighbors[a].add(b)
            neighbors[b].add(a)
    if not neighbors or any(len(points) != 2 for points in neighbors.values()):
        raise ValueError(f"{board['body'].data.name}: cannot trace closed PCB outline from the planar face")
    visited, loops = set(), []
    for first in sorted(neighbors):
        if first in visited:
            continue
        path = [first]
        previous, current = first, min(neighbors[first])
        while current != first:
            path.append(current)
            previous, current = current, next(iter(neighbors[current] - {previous}))
        visited.update(path)
        loops.append(path)
    return max(loops, key=lambda polygon: abs(signed_area(polygon)))


def clip(poly, signed_distance):
    """Clip 2D or 3D vertices to the nonnegative side of one plane."""
    if not len(poly):
        return []
    result = []
    previous = poly[-1]
    before = signed_distance(previous)
    for current in poly:
        after = signed_distance(current)
        if (before < 0) != (after < 0):
            result.append(previous + before / (before - after) * (current - previous))
        if after >= 0:
            result.append(current)
        previous, before = current, after
    return result


def clip_xy(poly, boundary):
    for a, b in zip(boundary, (*boundary[1:], boundary[0])):
        dx, dy = b - a
        poly = clip(poly, lambda p: dx * (p[1] - a[1]) - dy * (p[0] - a[0]))
        if not poly:
            break
    return poly


def footprint_cells(boards):
    by_side = []
    for side in SIDES:
        loop = [Vector((*p, 0)) for p in outer_outline(boards[side])]
        pieces = []
        for triangle in tessellate_polygon([loop]):
            points = np.array([(loop[i].x, loop[i].y) for i in triangle])   # tessellate_polygon gives indices
            pieces.append(points if signed_area(points) > 0 else points[::-1])
        by_side.append(pieces)
    cells = []
    for first in by_side[0]:
        first_bounds = bounds(first)
        for second in by_side[1]:
            second_bounds = bounds(second)
            if np.any(first_bounds[0] > second_bounds[1]) or np.any(second_bounds[0] > first_bounds[1]):
                continue
            intersection = clip_xy(first, second)
            if len(intersection) >= 3 and signed_area(intersection) > 1e-8:
                cells.append(np.array(intersection))
    if not cells:
        raise ValueError("The two imported PCB outlines have no XY overlap.")
    return cells


def gap_extreme(objects, object_boxes, cells, direction):
    cell_boxes = np.array([bounds(cell) for cell in cells])
    xy_bounds = bounds(np.concatenate(cells))
    best, witness = -math.inf, None
    anchor = 1 if direction > 0 else 0
    ordered = sorted(objects, key=lambda obj: direction * object_boxes[obj][anchor, 2], reverse=True)
    for obj in ordered:
        box = object_boxes[obj]
        if direction * box[anchor, 2] <= best:
            break
        if np.any(box[0, :2] > xy_bounds[1]) or np.any(box[1, :2] < xy_bounds[0]):
            continue
        xyz = world_vertices(obj, obj.data)
        tri = xyz[triangles(obj.data)]
        minima, maxima = tri.min(axis=1), tri.max(axis=1)
        scores = direction * (maxima if direction > 0 else minima)[:, 2]
        candidates = np.flatnonzero((scores > best) &
                                    np.all(minima[:, :2] <= xy_bounds[1], axis=1) &
                                    np.all(maxima[:, :2] >= xy_bounds[0], axis=1))
        for i in candidates[np.argsort(-scores[candidates])]:
            if scores[i] <= best:
                break
            nearby = np.flatnonzero(np.all(cell_boxes[:, 0] <= maxima[i, :2], axis=1) &
                                   np.all(cell_boxes[:, 1] >= minima[i, :2], axis=1))
            for index in nearby:
                for point in clip_xy(tri[i], cells[index]):
                    score = direction * point[2]
                    if score > best:
                        best = score
                        witness = {"object": obj.name, "mesh": obj.data.name, "xyz_blender_mm": point.tolist()}
                if best >= scores[i]:
                    break
    if witness is None:
        raise ValueError("No PCB geometry intersected the common XY footprint.")
    return witness


def gap_check(boards, boxes):
    cells = footprint_cells(boards)
    upper = gap_extreme(boards["synth"]["meshes"], boxes, cells, 1)
    lower = gap_extreme(boards["control"]["meshes"], boxes, cells, -1)
    highest, lowest = upper["xyz_blender_mm"][2], lower["xyz_blender_mm"][2]
    clearance = lowest - highest
    result = {
        "region": "Intersection of the two imported PCB outer outlines projected onto XY; holes filled.",
        "geometry": "Both imported GLBs, including their PCB bodies, models, and surface layers.",
        "overlap_area_mm2": sum(signed_area(cell) for cell in cells),
        "overlap_bounds_blender_xy_mm": bounds(np.concatenate(cells)).tolist(),
        "highest_synth_z_mm": highest, "lowest_control_z_mm": lowest, "global_clearance_mm": clearance,
        "synth_witness": upper, "control_witness": lower,
    }
    if clearance < 0:
        pairwise = []
        for synth in boards["synth"]["meshes"]:
            sb = boxes[synth]
            if sb[1, 2] < lowest:
                continue
            for control in boards["control"]["meshes"]:
                cb = boxes[control]
                if cb[0, 2] > sb[1, 2]:
                    continue
                low, high = np.maximum(sb[0], cb[0]), np.minimum(sb[1], cb[1])
                if np.all(low <= high):
                    pairwise.append({"synth": synth.name, "control": control.name,
                                     "overlap_blender_xyz_mm": [low.tolist(), high.tolist()]})
        result["pairwise_bbox_pairs"] = pairwise
    return result


def tree(xyz, indices):
    return BVHTree.FromPolygons(xyz.tolist(), indices.tolist(), all_triangles=True)


def strip_outside_row(xyz, indices, row_min, row_max):
    retained = []
    for tri in xyz[indices]:
        for plane, sense in ((row_min, -1), (row_max, 1)):
            polygon = clip(tri, lambda p: sense * (p[1] - plane))
            for i in range(1, len(polygon) - 1):
                retained.extend((polygon[0], polygon[i], polygon[i + 1]))
    if retained:
        xyz = np.array(retained)
        return tree(xyz, np.arange(len(xyz)).reshape(-1, 3))
    return None


def ribbon_checks(prep, boards, strips, tabs, lengths):
    bodies = {side: tree(boards[side]["body_xyz"], boards[side]["body_triangles"]) for side in SIDES}
    result = []
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for record in prep["ribbons"]:
        label = record["group"]
        evaluated = strips[label].evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            xyz, indices = world_vertices(evaluated, mesh), triangles(mesh)
        finally:
            evaluated.to_mesh_clear()
        full = tree(xyz, indices)
        sides = {}
        for side in SIDES:
            pad_y = [-y for _, y in record["pad_xy_fold_mm"][side]]
            row_min, row_max = min(pad_y) - ROW_EXCLUSION, max(pad_y) + ROW_EXCLUSION
            outside = strip_outside_row(xyz, indices, row_min, row_max)
            pairs = outside.overlap(bodies[side]) if outside else []
            tab_hits = [
                obj.name for obj in tabs[label, side]
                if tree(world_vertices(obj, obj.data), triangles(obj.data)).overlap(bodies[side])
            ]
            sides[side] = {
                "row_exclusion_blender_y_mm": [row_min, row_max],
                "raw_strip_triangle_pairs": len(full.overlap(bodies[side])),
                "outside_row_triangle_pairs": len(pairs), "tabs_intersecting_pcb": tab_hits,
            }
        entry = {key: value for key, value in record.items() if key != "path_yz_mm"}
        entry.update({"drawn_3d_reference_length_mm": lengths[label], "pcb_bvh_overlap": sides})
        result.append(entry)
    return result


def configure_studio(scene, center):
    world = bpy.data.worlds.new("Neutral studio")
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (0.21, 0.23, 0.27, 1)
    background.inputs["Strength"].default_value = 0.45
    scene.world = world
    group = collection(scene, "studio")
    for name, offset, power, size in (
        ("Control key", (-120, 100, 210), 250000, 285),
        ("Control fill", (160, -185, 135), 135000, 250),
        ("Synth key", (95, 75, -205), 230000, 275),
        ("Synth fill", (-145, -140, -140), 115000, 230),
        ("Spine softbox", (0, -200, 14), 90000, 265),
        ("End fill", (-360, -35, 35), 65000, 170),
    ):
        lamp = bpy.data.lights.new(name, "AREA")
        lamp.energy, lamp.size = power, size
        obj = bpy.data.objects.new(name, lamp)
        group.objects.link(obj)
        obj.location = center + Vector(offset)
        obj.rotation_euler = (center - obj.location).to_track_quat("-Z", "Y").to_euler()
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = 1.3          # the test frame was too dark (controller, 29.11)
    scene.render.film_transparent = False
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"


def box_corners(box):
    return [Vector((x, y, z)) for x in box[:, 0] for y in box[:, 1] for z in box[:, 2]]


def camera(group, name, target, direction, up, corners, resolution, lens=None, margin=1.09):
    """Frame the supplied bounds in a fixed view direction."""
    target = Vector(target)
    back = Vector(direction).normalized()
    right = Vector(up).cross(back).normalized()
    vertical = back.cross(right)
    rotation = Matrix((right, vertical, back)).transposed()
    projected = np.array([tuple(rotation.transposed() @ (point - target)) for point in corners])
    aspect = resolution[0] / resolution[1]
    extent_x = float(np.abs(projected[:, 0]).max())
    extent_y = float(np.abs(projected[:, 1]).max())
    data = bpy.data.cameras.new(name)
    data.clip_start, data.clip_end = 0.15, 5000
    data.sensor_fit = "HORIZONTAL"
    if lens:
        data.lens = lens
        half_fov_x = data.sensor_width / (2 * lens)
        distance = max(z + margin * max(abs(x), abs(y) * aspect) / half_fov_x
                       for x, y, z in projected)
    else:
        data.type = "ORTHO"
        data.ortho_scale = 2 * margin * max(extent_x, aspect * extent_y)
        distance = float(projected[:, 2].max()) + 180
    obj = bpy.data.objects.new(name, data)
    group.objects.link(obj)
    obj.location = target + float(distance) * back      # numpy float * Vector would give an ndarray
    obj.rotation_euler = rotation.to_euler()
    return obj


def setup_cameras(scene, boxes, strips, prep):
    group = collection(scene, "cameras")
    overall = bounds(np.concatenate(list(boxes.values())))
    center = Vector(overall.mean(axis=0))
    corners = [corner for box in boxes.values() for corner in box_corners(box)]
    shots = {}
    for name, direction, up, resolution, lens in (
        ("top", (0, 0, 1), (0, 1, 0), (3600, 1200), None),
        ("assembled", (-0.49, -1.0, 0.58), (0, 0, 1), (2600, 1460), 48),
        ("bottom", (0, 0, -1), (0, -1, 0), (3600, 1200), None),
        ("end", (-1, 0, 0), (0, 0, 1), (1900, 1200), None),
    ):
        shots[name] = (camera(group, name, center, direction, up, corners, resolution, lens), resolution)
    by_group = {record["group"]: record for record in prep["ribbons"]}
    closeups = {}
    for label in ("1-12", "83-92"):
        record = by_group[label]
        x0 = min(span[0] for span in record["strip_x_span_mm"].values())
        x1 = max(span[1] for span in record["strip_x_span_mm"].values())
        outer = object_bounds(strips[label])[0, 1]
        closeups[label] = {}
        for side, sign in (("control", 1), ("synth", -1)):
            yy = [-y for _, y in record["pad_xy_fold_mm"][side]]
            zz = prep["g_mm"] + prep["path_board_t_mm"] if sign > 0 else -prep["path_board_t_mm"]
            detail_box = np.array(((x0 - 2, outer - 1, zz - 2), (x1 + 2, max(yy) + 7, zz + 2)))
            target = detail_box.mean(axis=0)
            resolution = (1450, 1060)
            cam = camera(group, f"loop-{label}-{side}", target, (0.02, 0.26, sign),
                         (0, sign, 0), box_corners(detail_box), resolution, margin=1.12)
            closeups[label][side] = cam, resolution
    scene.camera = shots["assembled"][0]
    return center, shots, closeups


def render(scene, cam, res, path):
    scene.camera = cam
    scene.render.resolution_x, scene.render.resolution_y = res
    scene.render.filepath = str(path)
    if "FINISHED" not in bpy.ops.render.render(write_still=True) or not path.is_file():
        raise RuntimeError(f"Render did not produce {path}")


def use_cycles(scene):
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 12
    scene.cycles.use_denoising = True


def preview(scene, assembled, force_cycles):
    if force_cycles:
        use_cycles(scene)
    else:
        scene.render.engine = "BLENDER_EEVEE"
    path = WORK / "pair3d-preview.png"
    path.unlink(missing_ok=True)
    try:
        render(scene, assembled, (800, 450), path)
    except RuntimeError:
        if force_cycles:
            raise
        print("EEVEE preview failed. Retrying with Cycles CPU.", flush=True)
        use_cycles(scene)
        render(scene, assembled, (800, 450), path)
    return path


def save_closeup(scene, label, shots):
    # Two exterior views show each pad row without hiding or cutting board geometry.
    views = []
    for side in SIDES:
        path = WORK / f"pair3d-loop-{label}-{side}.png"
        render(scene, *shots[side], path)
        img = bpy.data.images.load(str(path), check_existing=False)
        try:
            width, height = img.size
            pixels = np.empty(width * height * 4, dtype=np.float32)
            img.pixels.foreach_get(pixels)
            views.append(pixels.reshape(height, width, 4))
        finally:
            bpy.data.images.remove(img)
    divider = np.empty((height, 12, 4), dtype=np.float32)
    divider[:] = views[0][0, 0]
    pixels = np.concatenate((views[0], divider, views[1]), axis=1)
    result = bpy.data.images.new(f"Loop {label}", width=pixels.shape[1], height=height, alpha=False)
    try:
        result.colorspace_settings.name = "sRGB"
        result.pixels.foreach_set(pixels.ravel())
        result.file_format = "PNG"
        result.filepath_raw = str(HERE / f"{OUTPUT}-loop-{label}.png")
        result.save()
    finally:
        bpy.data.images.remove(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="render one 800x450 preview and exit")
    parser.add_argument("--cycles", action="store_true", help="render with Cycles CPU")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])

    prep, coords = input_data()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 0.001
    scene.unit_settings.length_unit = "MILLIMETERS"
    k, gap = prep["K_mm"], prep["g_mm"]
    boards = {side: place_board(scene, side, k, gap) for side in SIDES}
    strips, tabs, lengths = build_ribbons(scene, prep, boards)
    objects = [obj for side in SIDES for obj in boards[side]["meshes"]]
    boxes = {obj: object_bounds(obj) for obj in objects}
    shot_boxes = boxes | {obj: object_bounds(obj) for obj in strips.values()}
    center, shots, closeups = setup_cameras(scene, shot_boxes, strips, prep)
    configure_studio(scene, center)
    preview_path = preview(scene, shots["assembled"][0], args.cycles)
    print(f"Preview saved with {scene.render.engine}: {preview_path}", flush=True)
    if args.preview:
        return

    numbers = {
        "blender_version": bpy.app.version_string,
        "render_engine": scene.render.engine,
        "K_mm": k, "g_mm": gap,
        "frame": "Blender X = fold x, Blender Y = -fold y, all scene lengths in mm.",
        "input_sha256": prep["input_sha256"], "source_boards": coords["source"],
        "boards": {
            side: {
                "body_mesh": board["body"].data.name, "mesh_objects": len(board["meshes"]),
                "native_body_z_range_mm": board["native_z"],
                "placed_body_z_range_mm": board["body_bounds"][:, 2].tolist(),
                "placed_body_blender_xyz_bounds_mm": board["body_bounds"].tolist(),
                "imported_metres_to_scene_mm_matrix": [list(row) for row in board["root"].matrix_world],
            } for side, board in boards.items()
        },
        "synth_holes_after_fold": hole_check(coords, k),
        "gap_clearance": gap_check(boards, boxes),
        "row_exclusion_mm": ROW_EXCLUSION,
        "ribbon_check": "Evaluated solidified strips against imported PCB body triangles. Count outside each native pad-row Y range expanded by 1.5 mm. Individual tinned tabs also tested unmasked.",
        "ribbons": ribbon_checks(prep, boards, strips, tabs, lengths),
    }
    numbers_path = HERE / f"{OUTPUT}-numbers.json"
    numbers_path.write_text(json.dumps(numbers, indent=2) + "\n")
    scene.camera, (scene.render.resolution_x, scene.render.resolution_y) = shots["assembled"]
    scene.render.filepath = f"//{OUTPUT}-assembled.png"
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.region_3d.view_perspective = "CAMERA"
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(HERE / f"{OUTPUT}.blend"), compress=True)

    for name, (cam, res) in shots.items():
        render(scene, cam, res, HERE / f"{OUTPUT}-{name}.png")
    for label, cameras in closeups.items():
        save_closeup(scene, label, cameras)
    print(f"Proof: {numbers_path}", flush=True)


if __name__ == "__main__":
    main()
