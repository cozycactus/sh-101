"""Task 5a: frames `orig` / `euro`, keep-outs and draft buses of `euro` (the gate before part placement).

Frames
    roland_mm   Roland millimetres (Task 4, sc.register): the copper is built here once.
    euro_mm     KiCad coordinates of Rev-A (y down).  `euro` = rigid shift of roland_mm, no rotation, no scale:
                    euro = roland + (dx, dy)
    `orig` is the identity frame.

What is checked for a shift (dx, dy) (plan Task 5a, brief task-5a.md):
  (a) the largest sideways shift of a ribbon line, pin of a Rev-A connector against its Roland ribbon pad;
  (b) draft buses for all 51 contacts, connector pin -> Roland ribbon pad, in pin order: a "jog" polyline per line
      (down from the pin, one diagonal, down into the pad), checked with shapely for line-line clearance, pins and
      pads of other lines, copper to the Rev-A edge, the H keep-outs; on B.Cu also against the Roland copper
      (crossings), on F.Cu against the Roland component pads;
  (c) Roland copper inside the H1-H7 keep-outs (hole, standoff, screw head and washer, + 0.3 mm) and under the bodies
      and pins of the six board-to-board connectors;
  (d) the Roland outline (estimate, data/outline_mm.json "edge") inside the Rev-A outline.

The Roland copper here is the scan mask of sc.mask (pilot rule) resampled to roland_mm through the Task 4 warp,
clipped to the Roland board edge.  Inside the ribbon-pad band the ink is not bridged (the drawn cable rectangle and
its ticks would join neighbouring pads) and the pads are added as discs.  Task 7 replaces the mask.
"""
import hashlib
import json
import math
import pathlib

import cv2
import numpy as np
import shapely
import shapely.affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from . import geom, mask

SYNTH = pathlib.Path(__file__).resolve().parents[1]
DATA, WORK = SYNTH / "data", SYNTH / "work"
REVA_JSON = WORK / "reva.json"
PADS_JSON = DATA / "wire_pads_mm.json"
OUTLINE_JSON = DATA / "outline_mm.json"
WARP_JSON = DATA / "roland_warp.json"
HOLES_JSON = WORK / "holes_mm.json"

# six ribbon groups, left to right: synth connector of Rev-A (side B) -> Roland ribbon pad group
GROUPS = (("J15", "control_1_12"), ("J11", "control_42_48"), ("J5", "control_57_61"),
          ("J3", "control_62_69"), ("J2", "control_74_82"), ("J1", "control_83_92"))

# ribbon pads: src_xy / xy_mm is the end of the drawn tick; the drill dot (six ticks, Task 4) is at this offset
PAD_OFFSET_MM = (-0.44, -0.84)
PAD_UNCERT_MM = 0.5          # position uncertainty of a ribbon pad centre (offset measured on 6 of 51, pitch 2.50)
WARP_END_UNCERT_MM = 0.25    # Task 4: far-distance uncertainty of the similarity warp at the board ends

# rules (plan "Общие ограничения")
CLEARANCE = 0.2
EDGE_CLEARANCE = 0.3
WIDTHS = (0.4, 0.5, 0.6, 0.8, 1.0, 1.27, 1.5, 2.0)
TRACK_W = WIDTHS[0]

# H1-H7 mechanics (mechanical/roland-copper/bom.md): NPTH 3.2 (reva.json); Würth 970120321 standoff M3 x 12,
# hex 5.5 AF, on side B (towards control); APM RM3X6MM 2701 pan head M3 x 6 (head 5.6 = ISO 7045 dk max) on side F
# with an Essentra MFW030A nylon washer 3.2 x 7 x 0.5.  Keep-out = the largest of them + 0.3 mm.
HOLE_D = 3.2
STANDOFF_AF = 5.5
SCREW_HEAD_D = 5.6
WASHER_OD = 7.0
KEEPOUT_MARGIN = 0.3

# board-to-board connectors: Rev-A PinHeader 1xN P2.54 (pads 1.7); plastic body 2.54 wide around the pin row
BODY_HALF = 1.27
BODY_MARGIN = CLEARANCE

# Roland component pads on F.Cu (THT, every hole of the scan): size not measured -> assumption
COMPONENT_PAD_D = 1.8

# roland_mm raster of the copper
RES = 0.05
RASTER_ORIGIN = (30.0, 245.0)
RASTER_SHAPE = (2300, 10300)          # rows (y), cols (x): x 30-545, y 245-360 mm

# ribbon band in scan px (around the tick ends) where ink is not bridged
BAND_UP_PX, BAND_DOWN_PX, BAND_SIDE_PX = 16, 2, 15


# ------------------------------------------------------------------------------------------------ small helpers

def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def rel(p):
    try:
        return str(pathlib.Path(p).resolve().relative_to(geom.REPO))
    except ValueError:
        return str(p)


def standoff_corner_d(af=STANDOFF_AF):
    """Across-corners diameter of a hex with the given across-flats size (the standoff may sit at any angle)."""
    return af / math.cos(math.radians(30))


def keepout_radius(hole_d=HOLE_D, standoff_af=STANDOFF_AF, head_d=SCREW_HEAD_D, washer_od=WASHER_OD,
                   margin=KEEPOUT_MARGIN):
    """Radius of the H keep-out and its parts: max(hole, standoff corners, head, washer) / 2 + margin."""
    parts = {"hole": hole_d, "standoff_corners": standoff_corner_d(standoff_af), "screw_head": head_d,
             "washer": washer_od}
    return max(parts.values()) / 2 + margin, parts


def jog(pin, pad, l1, l2):
    """Draft bus line: from the pin straight along y by l1, one diagonal, along y by l2 into the pad."""
    (px, py), (qx, qy) = pin, pad
    s = 1.0 if qy >= py else -1.0
    pts = [(px, py), (px, py + s * l1), (qx, qy - s * l2), (qx, qy)]
    out = [pts[0]]
    for p in pts[1:]:
        if math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 1e-9:
            out.append(p)
    return LineString(out)


def seg_point_dist(a, b, p):
    """Distances (k, m) from points p (m, 2) to segments a-b (k, 2)."""
    a, b, p = np.asarray(a, float), np.asarray(b, float), np.asarray(p, float)
    ab = b - a
    L2 = np.maximum((ab ** 2).sum(1), 1e-18)
    t = np.clip(((p[None, :, :] - a[:, None, :]) * ab[:, None, :]).sum(2) / L2[:, None], 0, 1)
    c = a[:, None, :] + t[..., None] * ab[:, None, :]
    return np.hypot(*(p[None] - c).transpose(2, 0, 1))


def _segs(line):
    c = np.asarray(line.coords)
    return c[:-1], c[1:]


def polyline_dist(l1, l2):
    """Distance between two polylines (0 when they cross)."""
    return float(shapely.distance(l1, l2))


# ------------------------------------------------------------------------------------------------ inputs

def load_inputs():
    reva = json.loads(REVA_JSON.read_text())
    pads = json.loads(PADS_JSON.read_text())
    outline = json.loads(OUTLINE_JSON.read_text())
    holes = json.loads(HOLES_JSON.read_text())
    return {"reva": reva, "pads": pads, "outline": outline, "holes": holes,
            "sha256": {rel(p): sha256(p) for p in (REVA_JSON, PADS_JSON, OUTLINE_JSON, WARP_JSON, HOLES_JSON,
                                                    geom.SCAN, pathlib.Path(__file__))}}


def ribbon_groups(reva, pads_json, offset=PAD_OFFSET_MM):
    """Six groups: Rev-A connector pins (euro_mm) and Roland ribbon pads (roland_mm, centre = tick end + offset)."""
    parts = {p["ref"]: p for p in reva["parts"]}
    conns = {c["ref"]: c for c in reva["connectors"]}
    out = []
    for ref, gname in GROUPS:
        pp = sorted(parts[ref]["pads"], key=lambda q: float(q["num"]))
        rp = sorted([p for p in pads_json["pads"] if p["group"] == gname], key=lambda p: p["roland_no"])
        if len(pp) != len(rp):
            raise ValueError(f"{ref}: {len(pp)} pins against {len(rp)} ribbon pads")
        lines = []
        for q, p in zip(pp, rp):
            if p["reva_pin"] != f"{ref}.{q['num']}":
                raise ValueError(f"order: {p['id']} -> {p['reva_pin']} against {ref}.{q['num']}")
            lines.append({"pin": q["num"], "pin_xy": (q["x"], q["y"]), "pin_size": q["size"], "pin_shape": q["shape"],
                          "net": q["net"], "roland_no": p["roland_no"], "pad_id": p["id"],
                          "tick_xy": tuple(p["xy_mm"]),
                          "pad_xy": (p["xy_mm"][0] + offset[0], p["xy_mm"][1] + offset[1]),
                          "pad_d": float(p["d_mm"]), "control_pin": p["control_pin"]})
        out.append({"ref": ref, "group": gname, "mate": conns[ref]["mate"], "side": conns[ref]["side"],
                    "fpid": conns[ref]["fpid"], "lines": lines})
    return out


def pin_shape(xy, size, shape):
    x, y = xy
    if shape in ("rect", "rectangle", "roundrect"):
        return box(x - size[0] / 2, y - size[1] / 2, x + size[0] / 2, y + size[1] / 2)
    return Point(x, y).buffer(max(size) / 2, 32)


def body_rect(group, margin=0.0):
    xs = [ln["pin_xy"][0] for ln in group["lines"]]
    y = group["lines"][0]["pin_xy"][1]
    h = BODY_HALF + margin
    return (min(xs) - h, y - h, max(xs) + h, y + h)


# ------------------------------------------------------------------------------------------------ copper raster

class CopperRaster:
    """Boolean copper in roland_mm on a regular grid (row = y, col = x)."""

    def __init__(self, arr, res=RES, origin=RASTER_ORIGIN):
        self.arr = np.asarray(arr, bool)
        self.res, self.origin = float(res), (float(origin[0]), float(origin[1]))
        self._dist = None
        self._integral = None

    @property
    def dist(self):
        """Distance (mm) from each cell to the nearest copper cell (0 on copper)."""
        if self._dist is None:
            self._dist = cv2.distanceTransform((~self.arr).astype(np.uint8), cv2.DIST_L2, 5).astype(np.float32) \
                * self.res
        return self._dist

    def ij(self, xy):
        xy = np.asarray(xy, float)
        j = np.round((xy[..., 0] - self.origin[0]) / self.res).astype(int)
        i = np.round((xy[..., 1] - self.origin[1]) / self.res).astype(int)
        return i, j

    def dist_at(self, xy, outside=np.inf):
        i, j = self.ij(xy)
        H, W = self.arr.shape
        ok = (i >= 0) & (i < H) & (j >= 0) & (j < W)
        out = np.full(np.shape(i), outside, float)
        out[ok] = self.dist[i[ok], j[ok]]
        return out

    def count_rect(self, x0, y0, x1, y1):
        """Copper cells in [x0, x1] x [y0, y1] (mm, arrays broadcast)."""
        if self._integral is None:
            self._integral = cv2.integral(self.arr.astype(np.uint8)).astype(np.int64)
        I = self._integral
        H, W = self.arr.shape
        j0 = np.clip(np.floor((np.asarray(x0) - self.origin[0]) / self.res).astype(int), 0, W)
        j1 = np.clip(np.ceil((np.asarray(x1) - self.origin[0]) / self.res).astype(int) + 1, 0, W)
        i0 = np.clip(np.floor((np.asarray(y0) - self.origin[1]) / self.res).astype(int), 0, H)
        i1 = np.clip(np.ceil((np.asarray(y1) - self.origin[1]) / self.res).astype(int) + 1, 0, H)
        return I[i1, j1] - I[i0, j1] - I[i1, j0] + I[i0, j0]

    def crop(self, x0, y0, x1, y1):
        """(sub-array, origin) of a mm box."""
        H, W = self.arr.shape
        j0 = max(int(math.floor((x0 - self.origin[0]) / self.res)), 0)
        j1 = min(int(math.ceil((x1 - self.origin[0]) / self.res)) + 1, W)
        i0 = max(int(math.floor((y0 - self.origin[1]) / self.res)), 0)
        i1 = min(int(math.ceil((y1 - self.origin[1]) / self.res)) + 1, H)
        return self.arr[i0:i1, j0:j1], (self.origin[0] + j0 * self.res, self.origin[1] + i0 * self.res)

    def polygons(self, x0, y0, x1, y1):
        """Shapely geometry (roland_mm) of the copper in a box; cell centres -> buffered by half a cell."""
        sub, (ox, oy) = self.crop(x0, y0, x1, y1)
        return raster_polygons(sub, (ox, oy), self.res)


def raster_polygons(sub, origin, res):
    sub8 = np.ascontiguousarray(sub.astype(np.uint8))
    if not sub8.any():
        return Polygon()
    cs, hier = cv2.findContours(sub8, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    hier = hier[0]
    polys = []
    for k, c in enumerate(cs):
        if hier[k][3] != -1:
            continue
        shell = c[:, 0, :].astype(float) * res + origin
        holes = []
        ch = hier[k][2]
        while ch != -1:
            hc = cs[ch][:, 0, :].astype(float) * res + origin
            if len(hc) >= 3:
                holes.append(hc)
            ch = hier[ch][0]
        if len(shell) >= 3:
            polys.append(Polygon(shell, [h for h in holes]).buffer(0))
        elif len(shell) >= 1:
            polys.append(Point(shell.mean(0)).buffer(res / 2))
    return unary_union(polys).buffer(res / 2, 8)


def similarity_matrix(warp):
    """(A, t): roland_mm = A @ px + t (the Task 4 warp is a similarity)."""
    P = np.array([[0.0, 0.0], [1000.0, 0.0], [0.0, 1000.0]])
    M = warp.apply(P)
    A = np.c_[M[1] - M[0], M[2] - M[0]] / 1000.0
    return A, M[0]


def copper_scan_px(gray, box_px, ribbon_ticks_px):
    """Copper mask (scan px crop of box_px) by sc.mask, without ink bridging in the ribbon band."""
    x0, y0, x1, y1 = box_px
    g = cv2.medianBlur(gray[y0:y1, x0:x1], geom.MEDIAN)
    ink, cu = mask.classes(g)
    cu = cv2.morphologyEx(cu.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)
    bridged = mask.bridge_ink(cu, ink)
    band = np.zeros_like(cu)
    for ticks in ribbon_ticks_px:
        t = np.asarray(ticks, float)
        bx0, bx1 = int(t[:, 0].min()) - BAND_SIDE_PX - x0, int(t[:, 0].max()) + BAND_SIDE_PX - x0
        by0, by1 = int(t[:, 1].min()) - BAND_UP_PX - y0, int(t[:, 1].max()) + BAND_DOWN_PX - y0
        band[max(by0, 0):by1, max(bx0, 0):bx1] = True
    out = np.where(band, cu, bridged)
    n, lab, st, _ = cv2.connectedComponentsWithStats(out.astype(np.uint8), connectivity=8)
    keep = st[:, 4] >= mask.MIN_AREA_PX
    keep[0] = False
    return keep[lab]


def build_copper(gray, warp, outline, pads_json, res=RES, origin=RASTER_ORIGIN, shape=RASTER_SHAPE,
                 box_px=(380, 2080, 4600, 2960)):
    """CopperRaster of the synth board in roland_mm: scan copper (see copper_scan_px) resampled through the warp,
    plus ribbon pads as discs (d_mm at tick end + offset), clipped to the Roland board edge (estimate)."""
    ticks = []
    for _, gname in GROUPS:
        ticks.append([p["src_xy"] for p in pads_json["pads"] if p["group"] == gname])
    cu = copper_scan_px(gray, box_px, ticks)
    A, t = similarity_matrix(warp)
    Ai = np.linalg.inv(A)
    M = np.zeros((2, 3))
    M[:, :2] = Ai * res
    M[:, 2] = Ai @ (np.asarray(origin) - t) - np.asarray(box_px[:2], float)
    arr = cv2.warpAffine(cu.astype(np.float32), M, (shape[1], shape[0]),
                         flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP) > 0.5
    arr = arr.astype(np.uint8)
    for _, gname in GROUPS:
        for p in pads_json["pads"]:
            if p["group"] != gname:
                continue
            cx = (p["xy_mm"][0] + PAD_OFFSET_MM[0] - origin[0]) / res
            cy = (p["xy_mm"][1] + PAD_OFFSET_MM[1] - origin[1]) / res
            cv2.circle(arr, (int(round(cx)), int(round(cy))), int(round(p["d_mm"] / 2 / res)), 1, -1)
    edge = np.asarray(outline["edge"]["polygon_mm"], float)
    clip = np.zeros_like(arr)
    cv2.fillPoly(clip, [np.round((edge - origin) / res).astype(np.int32)], 1)
    return CopperRaster((arr & clip).astype(bool), res, origin)


def cached_copper(inputs, cache=WORK / "cache" / "euro-copper.npz", log=print):
    from .register import load_warp
    key = hashlib.sha256(json.dumps([inputs["sha256"][rel(p)] for p in (PADS_JSON, OUTLINE_JSON, WARP_JSON, geom.SCAN)]
                                    + [sha256(pathlib.Path(mask.__file__)), RES, list(RASTER_ORIGIN),
                                       list(RASTER_SHAPE), PAD_OFFSET_MM, BAND_UP_PX, BAND_DOWN_PX, BAND_SIDE_PX]
                                    ).encode()).hexdigest()
    if cache.exists():
        z = np.load(cache)
        if str(z["key"]) == key:
            return CopperRaster(z["arr"], float(z["res"]), tuple(z["origin"]))
    log("euro: building the copper raster in roland_mm")
    cr = build_copper(geom.load_scan(), load_warp(), inputs["outline"], inputs["pads"])
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache, arr=cr.arr, res=cr.res, origin=np.array(cr.origin), key=key)
    return cr


# ------------------------------------------------------------------------------------------------ shift terms

def shift_range(edge_poly, outline_bbox, margin=0.0):
    """(dx_lo, dx_hi, dy_lo, dy_hi) for which the Roland polygon (roland_mm) lies inside the Rev-A box (euro_mm)."""
    e = np.asarray(edge_poly, float)
    x0, y0, x1, y1 = outline_bbox
    return (x0 + margin - e[:, 0].min(), x1 - margin - e[:, 0].max(),
            y0 + margin - e[:, 1].min(), y1 - margin - e[:, 1].max())


def outline_inside(edge_poly, outline_bbox, dx, dy, margin=0.0):
    lo_x, hi_x, lo_y, hi_y = shift_range(edge_poly, outline_bbox, margin)
    t = 1e-4                                   # shift grids are rounded to 1e-4 mm
    return (np.asarray(dx) >= lo_x - t) & (np.asarray(dx) <= hi_x + t) & \
        (np.asarray(dy) >= lo_y - t) & (np.asarray(dy) <= hi_y + t)


def line_offsets(groups):
    """Per group: pin_x - pad_x (roland) of each line; the sideways shift of a line is offset - dx."""
    return [np.array([ln["pin_xy"][0] - ln["pad_xy"][0] for ln in g["lines"]]) for g in groups]


def max_shift(groups, dx):
    """Largest |sideways shift| over all lines (and per group) for dx (array ok)."""
    dx = np.asarray(dx, float)
    per = [np.max(np.abs(o[(None,) * dx.ndim] - dx[..., None]), axis=-1) for o in line_offsets(groups)]
    return np.max(np.stack(per), axis=0), per


def minimax_dx(groups):
    """dx minimising the largest sideways shift: the middle of the extreme offsets."""
    o = np.concatenate(line_offsets(groups))
    return (o.max() + o.min()) / 2, (o.max() - o.min()) / 2


def zone_terms(cr, holes, groups, dx, dy, r_keep):
    """(c) for a shift (scalars or broadcast arrays).
    holes: H keep-out: distance from the H centre to Roland copper (dist) and the violation (dist < r_keep).
    bodies: copper cells under the connector body + BODY_MARGIN.  pins: deepest intrusion of copper into
    pin pad + CLEARANCE (mm, > 0 = violation)."""
    dx, dy = np.asarray(dx, float), np.asarray(dy, float)
    out = {"holes": {}, "bodies": {}, "pins": {}}
    for h in holes:
        d = cr.dist_at(np.stack([h["x"] - dx, h["y"] - dy], -1))
        out["holes"][h["ref"]] = {"dist": d, "bad": d < r_keep}
    for g in groups:
        x0, y0, x1, y1 = body_rect(g, BODY_MARGIN)
        n = cr.count_rect(x0 - dx, y0 - dy, x1 - dx, y1 - dy)
        out["bodies"][g["ref"]] = {"cells": n, "area_mm2": n * cr.res ** 2, "bad": n > 0}
        worst = None
        for ln in g["lines"]:
            px, py = ln["pin_xy"]
            d = cr.dist_at(np.stack([px - dx, py - dy], -1))
            need = max(ln["pin_size"]) / 2 + CLEARANCE
            depth = need - d
            worst = depth if worst is None else np.maximum(worst, depth)
        out["pins"][g["ref"]] = {"depth": worst, "bad": worst > 0}
    return out


# ------------------------------------------------------------------------------------------------ draft buses

def group_geometry(group, dx, dy):
    """Pins (euro) and pad centres (euro) of a group for the shift."""
    pins = [ln["pin_xy"] for ln in group["lines"]]
    pads = [(ln["pad_xy"][0] + dx, ln["pad_xy"][1] + dy) for ln in group["lines"]]
    return pins, pads


def _obstacle_discs(groups, dx, dy, skip, pad_extra=0.0):
    """Discs (centre, radius) of all pins and ribbon pads except the line `skip` = (group index, line index)."""
    c, r, what = [], [], []
    for gi, g in enumerate(groups):
        pins, pads = group_geometry(g, dx, dy)
        for li, ln in enumerate(g["lines"]):
            if (gi, li) == skip:
                continue
            c.append(pins[li]); r.append(max(ln["pin_size"]) / 2); what.append(("pin", g["ref"], ln["pin"]))
            c.append(pads[li]); r.append(ln["pad_d"] / 2 + pad_extra)
            what.append(("pad", g["ref"], f"P{ln['roland_no']}"))
    return np.asarray(c, float), np.asarray(r, float), what


NEIGHBOURS = 3          # line-line clearance is checked against the next 3 lines (parallel lines further away are farther)


def slack_terms(lines, gi, groups, dx, dy, w, outline_bbox, holes, r_keep, pad_extra=0.0, local=None):
    """Layer-independent clearances of the draft lines of group gi (numpy, discs for pads): list of
    (slack_mm, kind, line index, other).  slack < 0 = violation."""
    out = []
    segs = [_segs(l) for l in lines]
    for i in range(len(lines)):
        for j in range(i + 1, min(i + 1 + NEIGHBOURS, len(lines))):
            d = polyline_dist(lines[i], lines[j])
            out.append((d - (w + CLEARANCE), "line-line", i, j))
    x0, y0, x1, y1 = outline_bbox
    for i, (a, b) in enumerate(segs):
        C, R, what = local[i] if local is not None else _obstacle_discs(groups, dx, dy, (gi, i), pad_extra)
        if len(C):
            d = seg_point_dist(a, b, C).min(0) - R
            for kk in np.argsort(d)[:3]:
                out.append((d[kk] - (w / 2 + CLEARANCE), what[kk][0], i, f"{what[kk][1]}.{what[kk][2]}"))
        c = np.r_[a, b[-1:]]
        de = np.min(np.c_[c[:, 0] - x0, x1 - c[:, 0], c[:, 1] - y0, y1 - c[:, 1]])
        out.append((de - (w / 2 + EDGE_CLEARANCE), "edge", i, "Rev-A"))
        hc = np.array([[h["x"], h["y"]] for h in holes])
        dh = seg_point_dist(a, b, hc).min(0)
        kk = int(np.argmin(dh))
        out.append((dh[kk] - (r_keep + w / 2), "H keep-out", i, holes[kk]["ref"]))
    return out


def route_group(group, gi, groups, dx, dy, w, outline_bbox, holes, r_keep, steps=None, pad_extra=0.0):
    """Draft jog lines of a group: l1 (after the pin) and l2 (before the pad) common to the group, chosen to
    maximise the smallest layer-independent slack.  Returns (lines, l1, l2, min_slack, terms)."""
    pins, pads = group_geometry(group, dx, dy)
    dyy = min(abs(q[1] - p[1]) for p, q in zip(pins, pads))
    if steps is None:
        steps = np.arange(0.3, max(dyy - 0.3, 0.31), 0.1)
    local = [_obstacle_discs(groups, dx, dy, (gi, i), pad_extra) for i in range(len(pins))]
    best = None
    for l1 in steps:
        for l2 in steps:
            if l1 + l2 > dyy - 0.05:
                continue
            lines = [jog(p, q, l1, l2) for p, q in zip(pins, pads)]
            terms = slack_terms(lines, gi, groups, dx, dy, w, outline_bbox, holes, r_keep, pad_extra, local)
            m = min(t[0] for t in terms)
            if best is None or m > best[3] + 1e-9:
                best = (lines, float(l1), float(l2), m, terms)
    if best is None:                       # no room at all: straight lines
        lines = [LineString([p, q]) for p, q in zip(pins, pads)]
        terms = slack_terms(lines, gi, groups, dx, dy, w, outline_bbox, holes, r_keep, pad_extra, local)
        best = (lines, 0.0, 0.0, min(t[0] for t in terms), terms)
    return best


def exact_pin_check(lines, gi, groups, dx, dy, w):
    """Pins with their real shapes (pin 1 of J15/J11 is square): smallest clearance of each line to other pins."""
    shapes = []
    for gj, g in enumerate(groups):
        for li, ln in enumerate(g["lines"]):
            shapes.append(((gj, li), pin_shape(ln["pin_xy"], ln["pin_size"], ln["pin_shape"]), f"{g['ref']}.{ln['pin']}"))
    out = []
    for i, l in enumerate(lines):
        best = min(((float(l.distance(s)), name) for key, s, name in shapes if key != (gi, i)), key=lambda t: t[0])
        out.append((best[0] - w / 2 - CLEARANCE, "pin(exact)", i, best[1]))
    return out


def bcu_check(cr, lines, group, dx, dy, w, pad_free=0.15):
    """B.Cu: the draft lines against the Roland copper (minus the line's own pad disc).
    Per line: number of copper pieces crossed by the centreline, smallest clearance (0 when crossing)."""
    xs = [c[0] for l in lines for c in l.coords]
    ys = [c[1] for l in lines for c in l.coords]
    m = 2.0
    obs = cr.polygons(min(xs) - dx - m, min(ys) - dy - m, max(xs) - dx + m, max(ys) - dy + m)
    obs = shapely.affinity.translate(obs, dx, dy)
    out = []
    for l, ln in zip(lines, group["lines"]):
        q = (ln["pad_xy"][0] + dx, ln["pad_xy"][1] + dy)
        own = Point(q).buffer(ln["pad_d"] / 2 + pad_free, 32)
        o = obs.difference(own)
        inter = l.intersection(o)
        n = 0 if inter.is_empty else len(getattr(inter, "geoms", [inter]))
        d = float(l.distance(o)) if not o.is_empty else math.inf
        out.append({"crossings": n, "clear_mm": d - w / 2, "slack_mm": d - w / 2 - CLEARANCE,
                    "crossed_len_mm": float(inter.length) if not inter.is_empty else 0.0})
    return out, obs


def bcu_reachable(cr, group, dx, dy, w, outline_bbox, pad_free=0.15, margin_mm=30.0):
    """Topological check on B.Cu: is pad k reachable from pin k through space free of Roland copper (copper of
    other nets dilated by w/2 + clearance, own pad disc removed) inside the Rev-A edge?  Any path, any shape."""
    pins, pads = group_geometry(group, dx, dy)
    xs = [p[0] for p in pins + pads]
    x0, x1 = min(xs) - dx - margin_mm, max(xs) - dx + margin_mm
    y0, y1 = cr.origin[1], cr.origin[1] + cr.arr.shape[0] * cr.res
    sub, (ox, oy) = cr.crop(x0, y0, x1, y1)
    r = int(math.ceil((w / 2 + CLEARANCE) / cr.res))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    H, W = sub.shape
    yy, xx = np.mgrid[0:H, 0:W]
    X, Y = ox + xx * cr.res + dx, oy + yy * cr.res + dy          # euro coordinates of the cells
    bx0, by0, bx1, by1 = outline_bbox
    e = EDGE_CLEARANCE + w / 2
    inside = (X >= bx0 + e) & (X <= bx1 - e) & (Y >= by0 + e) & (Y <= by1 - e)
    out = []
    for p, q, ln in zip(pins, pads, group["lines"]):
        own = (X - q[0]) ** 2 + (Y - q[1]) ** 2 <= (ln["pad_d"] / 2 + pad_free) ** 2
        cu = sub & ~own
        blocked = cv2.dilate(cu.astype(np.uint8), ker).astype(bool)
        free = (~blocked & inside).astype(np.uint8)
        n, lab = cv2.connectedComponents(free, connectivity=8)
        near_p = ((X - p[0]) ** 2 + (Y - p[1]) ** 2 <= (max(ln["pin_size"]) / 2) ** 2) & (free > 0)
        near_q = own & (free > 0)
        lp, lq = set(np.unique(lab[near_p])) - {0}, set(np.unique(lab[near_q])) - {0}
        out.append({"reachable": bool(lp & lq), "pin_free": bool(lp), "pad_free": bool(lq)})
    return out


def fcu_check(lines, group, gi, groups, dx, dy, w, comp_pads):
    """F.Cu: the draft lines against the Roland component pads (THT, every scan hole in the band, disc
    COMPONENT_PAD_D, translated).  Pins, ribbon pads, edge and H are in slack_terms."""
    out = []
    if len(comp_pads) == 0:
        return [{"slack_mm": math.inf, "near": None} for _ in lines]
    C = np.asarray(comp_pads, float) + [dx, dy]
    for l in lines:
        a, b = _segs(l)
        d = seg_point_dist(a, b, C).min(0) - COMPONENT_PAD_D / 2
        k = int(np.argmin(d))
        out.append({"slack_mm": float(d[k] - w / 2 - CLEARANCE), "near": C[k].round(2).tolist()})
    return out


def component_pads(holes_json, pads_json, exclude_mm=1.2):
    """Roland THT holes of the synth board (roland_mm), without those at ribbon pads."""
    rib = np.array([np.add(p["xy_mm"], PAD_OFFSET_MM) for p in pads_json["pads"]
                    if p["group"] in dict((g, 1) for _, g in GROUPS)])
    out = []
    for h in holes_json["holes"]:
        if h.get("board") != "synth" or h.get("class") != "hole":
            continue
        q = np.asarray(h["xy_mm"], float)
        if len(rib) and np.min(np.hypot(*(rib - q).T)) < exclude_mm:
            continue
        out.append(q)
    return np.asarray(out, float).reshape(-1, 2)


# ------------------------------------------------------------------------------------------------ shift choice

def scan_shifts(cr, groups, holes, edge_poly, outline_bbox, r_keep, step=0.1, margin=0.0):
    """Cheap terms on the whole grid of shifts allowed by (d): max shift, H, bodies, pins.  The grid holds the
    exact minimax dx of (a) when it is in the range."""
    lo_x, hi_x, lo_y, hi_y = shift_range(edge_poly, outline_bbox, margin)
    DX = np.round(np.arange(lo_x, hi_x + 1e-9, step), 4)
    dx_a, _ = minimax_dx(groups)
    if lo_x <= dx_a <= hi_x:
        DX = np.unique(np.r_[DX, round(dx_a, 4)])
    DY = np.round(np.arange(lo_y, hi_y + 1e-9, step), 4)
    if len(DY) == 0 or len(DX) == 0:
        return None
    if DY[-1] < hi_y - 1e-6:
        DY = np.r_[DY, round(hi_y, 4)]
    if DX[-1] < hi_x - 1e-6:
        DX = np.r_[DX, round(hi_x, 4)]
    gx, gy = np.meshgrid(DX, DY)
    smax, per = max_shift(groups, gx)
    z = zone_terms(cr, holes, groups, gx, gy, r_keep)
    zero = np.zeros(gx.shape, int)
    n_h = sum((v["bad"].astype(int) for v in z["holes"].values()), zero)
    n_b = sum((v["bad"].astype(int) for v in z["bodies"].values()), zero)
    n_p = sum((v["bad"].astype(int) for v in z["pins"].values()), zero)
    return {"dx": gx, "dy": gy, "smax": smax, "per_group": per, "n_holes": n_h, "n_bodies": n_b, "n_pins": n_p,
            "zones": z, "range": (lo_x, hi_x, lo_y, hi_y)}


def choose_shift(scan, bus_slack_fn, n_candidates=40):
    """Lexicographic choice among the shifts allowed by (d):
      1. draft bus geometry feasible (layer-independent slack >= 0 in all groups), else the largest slack;
      2. fewest H keep-outs with Roland copper;  3. fewest connector bodies with copper;
      4. fewest connectors whose pins touch copper;  5. smallest largest shift (a);  6. largest bus slack.
    The bus slack is expensive: computed for the n_candidates best shifts by 2-5 of each dy row and dx column
    near the optimum of (a)."""
    gx, gy = scan["dx"], scan["dy"]
    key = np.stack([scan["n_holes"], scan["n_bodies"], scan["n_pins"], np.round(scan["smax"], 3)], -1)
    flat = key.reshape(-1, 4)
    order = np.lexsort(flat.T[::-1])
    cand = []
    seen = set()
    for k in order:
        i, j = np.unravel_index(k, gx.shape)
        t = (round(float(gx[i, j]), 3), round(float(gy[i, j]), 3))
        if t not in seen:
            seen.add(t)
            cand.append((i, j))
        if len(cand) >= n_candidates:
            break
    # add the (a)-optimum on every dy row (bus room grows with the pad-to-pin distance)
    for i in range(gx.shape[0]):
        j = int(np.argmin(scan["smax"][i]))
        t = (round(float(gx[i, j]), 3), round(float(gy[i, j]), 3))
        if t not in seen:
            seen.add(t)
            cand.append((i, j))
    rows = []
    for i, j in cand:
        sl = bus_slack_fn(float(gx[i, j]), float(gy[i, j]))
        rows.append({"dx": float(gx[i, j]), "dy": float(gy[i, j]), "bus_slack": sl, "bus_ok": sl >= 0,
                     "n_holes": int(scan["n_holes"][i, j]), "n_bodies": int(scan["n_bodies"][i, j]),
                     "n_pins": int(scan["n_pins"][i, j]), "smax": float(scan["smax"][i, j])})
    any_ok = any(r["bus_ok"] for r in rows)
    rows.sort(key=lambda r: ((0 if r["bus_ok"] else 1) if any_ok else -r["bus_slack"], r["n_holes"], r["n_bodies"],
                             r["n_pins"], round(r["smax"], 3), -r["bus_slack"]))
    return rows[0], rows


# ------------------------------------------------------------------------------------------------ orientation

def _translations(Q, H, centre, window, tol_mm, keep=15):
    """Translations putting nearly all points of Q on holes H (count >= max(0.8 n, best - 1)), footprint centre
    within window of centre; up to `keep` nearest to centre.  Returns (best count, [(count, centre_xy)])."""
    near = H[np.hypot(*(H - centre).T) < window + 30]
    qc = Q.mean(0)
    found = []
    for q0 in Q:
        for h in near:
            t = h - q0
            c = qc + t
            if np.hypot(*(c - centre)) > window:
                continue
            d = np.min(np.hypot(*(Q[:, None, :] + t - near[None]).transpose(2, 0, 1)), axis=1)
            found.append((int((d < tol_mm).sum()), c))
    if not found:
        return 0, []
    best = max(n for n, _ in found)
    ok = [(n, c) for n, c in found if n >= max(0.8 * len(Q), best - 1)]
    out = []
    for n, c in sorted(ok, key=lambda t: (-t[0], float(np.hypot(*(t[1] - centre))))):
        if all(np.hypot(*(c - c2)) > 0.5 for _, c2 in out):
            out.append((n, c))
    out.sort(key=lambda t: float(np.hypot(*(t[1] - centre))))
    return best, out[:keep]


def orientation_check(reva, holes_json, approx_shift, search_mm=20.0, tol_mm=0.4, inlier_mm=3.0,
                      slope_range=(0.8, 1.2)):
    """No mirror between euro (Rev-A) and roland.  Every IC of Rev-A (>= 8 pads) gets its candidate places on
    Roland holes (scan holes + grid candidates) where nearly all its pads land, within search_mm of
    (Rev-A centre - shift).  DIP/SIP pads are symmetric and small parts also fit inside bigger ones, so a single
    match proves nothing; the layout does: RANSAC over pairs of parts fits Roland = s * Rev-A + o per axis with
    |s| in slope_range, the sign free, and keeps the model with most parts within inlier_mm.  A mirrored board
    gives a negative slope."""
    H = np.array([h["xy_mm"] for h in holes_json["holes"] if h.get("board") == "synth"]
                 + [g["xy_mm"] for g in holes_json.get("grid_candidates", []) if g.get("board") == "synth"], float)
    dx0, dy0 = approx_shift
    parts, cands = [], []
    for p in reva["parts"]:
        if not p["ref"].startswith("U") or len(p["pads"]) < 8:
            continue
        P = np.array([[q["x"], q["y"]] for q in p["pads"]], float)
        c = P.mean(0)
        best, cs = _translations(P, H, c - [dx0, dy0], search_mm, tol_mm)
        parts.append({"ref": p["ref"], "value": p["value"], "n_pads": len(P), "best_count": best,
                      "n_candidates": len(cs), "reva_xy": c.round(3).tolist()})
        cands.append(np.array([cc for _, cc in cs], float).reshape(-1, 2))
    R = np.array([p["reva_xy"] for p in parts], float)
    lo, hi = slope_range
    best = None
    by_sign = {}
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            ddx, ddy = R[j] - R[i]
            if abs(ddx) < 20 or abs(ddy) < 5:
                continue
            for ci in cands[i]:
                for cj in cands[j]:
                    sx, sy = (cj[0] - ci[0]) / ddx, (cj[1] - ci[1]) / ddy
                    if not (lo <= abs(sx) <= hi and lo <= abs(sy) <= hi):
                        continue
                    ox, oy = ci[0] - sx * R[i, 0], ci[1] - sy * R[i, 1]
                    pred = R * [sx, sy] + [ox, oy]
                    n = 0
                    for k in range(len(parts)):
                        if len(cands[k]) and np.min(np.hypot(*(cands[k] - pred[k]).T)) < inlier_mm:
                            n += 1
                    sg = f"{'+' if sx > 0 else '-'}x {'+' if sy > 0 else '-'}y"
                    by_sign[sg] = max(by_sign.get(sg, 0), n)
                    if best is None or n > best[0]:
                        best = (n, sx, sy, ox, oy)
    if best is None:
        return {"parts": parts, "fit_roland_vs_reva": None, "mirror": None}
    # refit on the inliers of the best model (nearest candidate of each part)
    _, sx, sy, ox, oy = best
    for _ in range(2):
        sel, X = [], []
        for k in range(len(parts)):
            if not len(cands[k]):
                continue
            d = np.hypot(*(cands[k] - (R[k] * [sx, sy] + [ox, oy])).T)
            m = int(np.argmin(d))
            if d[m] < inlier_mm:
                sel.append(k)
                X.append(cands[k][m])
        if len(sel) < 3:
            break
        X = np.array(X)
        (sx, ox), (sy, oy) = np.polyfit(R[sel, 0], X[:, 0], 1), np.polyfit(R[sel, 1], X[:, 1], 1)
    for k, p in enumerate(parts):
        pred = R[k] * [sx, sy] + [ox, oy]
        if len(cands[k]):
            d = np.hypot(*(cands[k] - pred).T)
            m = int(np.argmin(d))
            p["roland_xy"] = cands[k][m].round(3).tolist()
            p["fit_err_mm"] = round(float(d[m]), 3)
        else:
            p["roland_xy"], p["fit_err_mm"] = None, None
    inl = [p for p in parts if p["fit_err_mm"] is not None and p["fit_err_mm"] < inlier_mm]
    fit = {"n_parts": len(parts), "n_inliers": len(inl), "slope_x": float(sx), "slope_y": float(sy),
           "offset_x": float(ox), "offset_y": float(oy),
           "rms_mm": float(np.sqrt(np.mean([p["fit_err_mm"] ** 2 for p in inl]))) if inl else None}
    return {"parts": parts, "fit_roland_vs_reva": fit, "mirror": bool(sx < 0 or sy < 0),
            "best_inliers_by_slope_sign": by_sign}


# ------------------------------------------------------------------------------------------------ frames

def frame_orig(inputs):
    o, pj = inputs["outline"], inputs["pads"]
    ribbon = {g for _, g in GROUPS}
    pads = []
    for p in pj["pads"]:
        d = {k: p[k] for k in ("id", "group", "family", "roland_no", "schematic_contact", "reva_pin", "control_pin",
                               "side", "d_mm", "drill_mm", "shape", "coordinate_status") if k in p}
        d["xy_mm"] = p["xy_mm"]
        if p["group"] in ribbon:
            d["centre_mm_est"] = [round(p["xy_mm"][0] + PAD_OFFSET_MM[0], 5), round(p["xy_mm"][1] + PAD_OFFSET_MM[1], 5)]
            d["centre_note"] = ("xy_mm = конец засечки; centre_mm_est = конец + (-0.44, -0.84) мм по точкам сверла у 6 "
                                "засечек (Task 4), неопределённость ±0.5 мм")
        pads.append(d)
    return {
        "frame": "roland_mm", "variant": "orig", "task": "5a",
        "transform": {"type": "identity", "rule": "orig = roland_mm", "dx": 0.0, "dy": 0.0},
        "outline": {"edge": {"status": o["edge"]["status"], "polygon_mm": o["edge"]["polygon_mm"]},
                    "copper_hull": {"status": o["copper_hull"]["status"], "polygon_mm": o["copper_hull"]["polygon_mm"]}},
        "mounting_holes": [{k: m[k] for k in m if k in ("id", "xy_mm", "d_mm", "d_status", "center_status")}
                           for m in o["mounting_holes"]],
        "wire_pads": pads,
        "counts": {"wire_pads": len(pads), "ribbon_pads": sum(1 for p in pads if p["group"] in ribbon),
                   "mounting_holes": len(o["mounting_holes"])},
        "inputs": {k: v for k, v in inputs["sha256"].items() if not k.endswith(".jpg")},
        "note": "Разъёмов J*, H1–H7 и макетного поля в orig нет (план Task 5a/5b).",
    }


# ------------------------------------------------------------------------------------------------ drawing

def draw(cr, groups, holes, reva, shift, routes, zones, r_keep, out_png, edge_poly, ppm_over=3.0, ppm=14.0):
    dx, dy = shift
    bx0, by0, bx1, by1 = reva["outline"]["bbox"]
    font = cv2.FONT_HERSHEY_SIMPLEX

    def board_img(x0, y0, x1, y1, s):
        """Roland copper (shifted) in a euro box at s px/mm."""
        W, H = int((x1 - x0) * s), int((y1 - y0) * s)
        sub, (ox, oy) = cr.crop(x0 - dx - 1, y0 - dy - 1, x1 - dx + 1, y1 - dy + 1)
        M = np.array([[1 / (s * cr.res), 0, (x0 - dx - ox) / cr.res], [0, 1 / (s * cr.res), (y0 - dy - oy) / cr.res]])
        cu = cv2.warpAffine(sub.astype(np.float32), M, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP) > 0.5
        img = np.full((H, W, 3), 255, np.uint8)
        img[cu] = (150, 195, 235)
        return img

    def P(x, y, x0, y0, s):
        return (int(round((x - x0) * s)), int(round((y - y0) * s)))

    # overview
    m = 3
    ov = board_img(bx0 - m, by0 - m, bx1 + m, by1 + m, ppm_over)
    o0 = (bx0 - m, by0 - m)
    cv2.rectangle(ov, P(bx0, by0, *o0, ppm_over), P(bx1, by1, *o0, ppm_over), (0, 120, 0), 2)
    e = np.asarray(edge_poly) + [dx, dy]
    cv2.polylines(ov, [np.array([P(x, y, *o0, ppm_over) for x, y in e])], True, (0, 0, 220), 1)
    for h in holes:
        bad = bool(zones["holes"][h["ref"]]["bad"])
        col = (0, 0, 230) if bad else (0, 160, 0)
        c = P(h["x"], h["y"], *o0, ppm_over)
        cv2.circle(ov, c, int(r_keep * ppm_over), col, 2)
        cv2.putText(ov, h["ref"], (c[0] + 12, c[1] - 12), font, 0.5, col, 1, cv2.LINE_AA)
    for g in groups:
        x0, y0, x1, y1 = body_rect(g)
        col = (0, 0, 230) if bool(zones["bodies"][g["ref"]]["bad"]) else (0, 160, 0)
        cv2.rectangle(ov, P(x0, y0, *o0, ppm_over), P(x1, y1, *o0, ppm_over), col, 2)
        cv2.putText(ov, g["ref"], P(x0, y1 + 5, *o0, ppm_over), font, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.putText(ov, f"euro_mm = roland_mm + ({dx:+.2f}, {dy:+.2f}) mm   red: Roland edge (estimate), green: Rev-A outline; "
                    f"H keep-out r {r_keep:.2f} mm (red = Roland copper inside)",
                (8, ov.shape[0] - 8), font, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    # group panels
    panels = []
    for g, rt in zip(groups, routes):
        pins, pads = group_geometry(g, dx, dy)
        xs = [p[0] for p in pins + pads]
        x0, x1 = min(xs) - 6, max(xs) + 6
        y0, y1 = by0 - 0.5, max(p[1] for p in pads) + 6
        im = board_img(x0, y0, x1, y1, ppm)
        cv2.line(im, P(x0, by0, x0, y0, ppm), P(x1, by0, x0, y0, ppm), (0, 120, 0), 2)
        bx = body_rect(g)
        cv2.rectangle(im, P(bx[0], bx[1], x0, y0, ppm), P(bx[2], bx[3], x0, y0, ppm),
                      (0, 0, 230) if bool(zones["bodies"][g["ref"]]["bad"]) else (90, 90, 90), 1)
        for h in holes:
            c = P(h["x"], h["y"], x0, y0, ppm)
            cv2.circle(im, c, int(r_keep * ppm), (200, 0, 200), 2)
        for l, b, f in zip(rt["lines"], rt["bcu"], rt["fcu"]):
            pts = np.array([P(x, y, x0, y0, ppm) for x, y in l.coords])
            col = (0, 0, 220) if b["crossings"] > 0 else (0, 150, 0)
            cv2.polylines(im, [pts], False, col, max(int(TRACK_W * ppm), 1), cv2.LINE_AA)
        for p, ln in zip(pins, g["lines"]):
            cv2.circle(im, P(*p, x0, y0, ppm), int(max(ln["pin_size"]) / 2 * ppm), (0, 0, 0), 1, cv2.LINE_AA)
        for q, ln in zip(pads, g["lines"]):
            cv2.circle(im, P(*q, x0, y0, ppm), int(ln["pad_d"] / 2 * ppm), (200, 60, 0), 1, cv2.LINE_AA)
            cv2.circle(im, P(*q, x0, y0, ppm), int((ln["pad_d"] / 2 + PAD_UNCERT_MM) * ppm), (230, 170, 120), 1,
                       cv2.LINE_AA)
        fcu_ok = rt["geom_violations"] == 0 and all(f["slack_mm"] >= 0 for f in rt["fcu"])
        lab1 = (f"{g['ref']} (control {g['mate']}) <- P{g['lines'][0]['roland_no']}-P{g['lines'][-1]['roland_no']}: "
                f"shift {rt['shift_minmax'][0]:+.2f}..{rt['shift_minmax'][1]:+.2f}, pin->pad {rt['dy_pin_pad']:.2f} mm")
        lab2 = (f"slack {rt['slack']:+.2f} (pads +-0.5: {rt['slack_uncert']:+.2f}); B.Cu: "
                f"{sum(1 for b in rt['bcu'] if b['crossings'])}/{len(rt['bcu'])} cross; F.Cu: {'ok' if fcu_ok else 'NO'}")
        bar = np.full((36, im.shape[1], 3), 255, np.uint8)
        cv2.putText(bar, lab1, (4, 14), font, 0.42, (0, 0, 0), 1, cv2.LINE_AA)
        cv2.putText(bar, lab2, (4, 31), font, 0.42, (0, 0, 0), 1, cv2.LINE_AA)
        panels.append(np.vstack([bar, im]))
    W = ov.shape[1]
    rows, cur, curw = [], [], 0
    for p in panels:
        if cur and curw + p.shape[1] + 10 > W:
            rows.append(cur)
            cur, curw = [], 0
        cur.append(p)
        curw += p.shape[1] + 10
    if cur:
        rows.append(cur)
    out = [ov]
    for r in rows:
        h = max(p.shape[0] for p in r)
        row = np.full((h + 10, W, 3), 255, np.uint8)
        x = 0
        for p in r:
            pw = min(p.shape[1], W - x)
            row[:p.shape[0], x:x + pw] = p[:, :pw]
            x += p.shape[1] + 10
        out.append(row)
    leg = np.full((24, W, 3), 255, np.uint8)
    cv2.putText(leg, "panels: blue-beige = Roland copper (scan mask, shifted); black circles = Rev-A pins; brown = Roland "
                     "ribbon pads (pale: +0.5 mm uncertainty); lines = draft buses 0.4 mm (red: cross Roland copper on "
                     "B.Cu); magenta = H keep-out", (6, 16), font, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
    out.append(leg)
    cv2.imwrite(str(out_png), np.vstack(out))


# ------------------------------------------------------------------------------------------------ run

def _f(v, nd=3):
    return None if v is None else round(float(v), nd)


def analyse(inputs, cr, shift, w=TRACK_W, comp=None):
    """All checks at one shift: zones, routes on both layers, topology."""
    reva = inputs["reva"]
    groups = ribbon_groups(reva, inputs["pads"])
    holes = reva["holes"]
    r_keep, _ = keepout_radius()
    bbox = reva["outline"]["bbox"]
    dx, dy = shift
    if comp is None:
        comp = component_pads(inputs["holes"], inputs["pads"])
    z = zone_terms(cr, holes, groups, dx, dy, r_keep)
    routes = []
    for gi, g in enumerate(groups):
        lines, l1, l2, sl, terms = route_group(g, gi, groups, dx, dy, w, bbox, holes, r_keep)
        terms_unc = slack_terms(lines, gi, groups, dx, dy, w, bbox, holes, r_keep, pad_extra=PAD_UNCERT_MM)
        terms_exact = exact_pin_check(lines, gi, groups, dx, dy, w)
        bcu, _ = bcu_check(cr, lines, g, dx, dy, w)
        reach = bcu_reachable(cr, g, dx, dy, w, bbox)
        fcu = fcu_check(lines, g, gi, groups, dx, dy, w, comp)
        pins, pads = group_geometry(g, dx, dy)
        sh = [p[0] - q[0] for p, q in zip(pins, pads)]
        per_line = []
        for i, (l, ln, b, r, f) in enumerate(zip(lines, g["lines"], bcu, reach, fcu)):
            mine = [t for t in terms + terms_exact if t[2] == i or (t[1] == "line-line" and t[3] == i)]
            mine_u = [t for t in terms_unc if t[2] == i or (t[1] == "line-line" and t[3] == i)]
            worst = min(mine, key=lambda t: t[0])
            worst_u = min(mine_u, key=lambda t: t[0])
            per_line.append({"pin": f"{g['ref']}.{ln['pin']}", "pad": f"P{ln['roland_no']}", "net": ln["net"],
                             "control_pin": ln["control_pin"], "shift_mm": _f(sh[i]), "length_mm": _f(l.length),
                             "geom_slack_mm": _f(worst[0]), "geom_worst": f"{worst[1]} {worst[3]}",
                             "geom_slack_uncert_mm": _f(worst_u[0]), "geom_worst_uncert": f"{worst_u[1]} {worst_u[3]}",
                             "bcu_crossings": b["crossings"], "bcu_clear_mm": _f(b["clear_mm"]),
                             "bcu_reachable": r["reachable"], "fcu_comp_pad_slack_mm": _f(f["slack_mm"]),
                             "coords": [[_f(x, 4), _f(y, 4)] for x, y in l.coords]})
            per_line[-1]["_line"] = l
        geom_viol = sum(1 for t in terms + terms_exact if t[0] < 0)
        geom_viol_u = sum(1 for t in terms_unc + terms_exact if t[0] < 0)
        routes.append({"ref": g["ref"], "group": g["group"], "mate": g["mate"], "n": len(lines), "l1": l1, "l2": l2,
                       "lines": lines, "bcu": bcu, "fcu": fcu, "reach": reach, "per_line": per_line,
                       "slack": min(sl, min(t[0] for t in terms_exact)),
                       "slack_uncert": min(min(t[0] for t in terms_unc), min(t[0] for t in terms_exact)),
                       "geom_violations": geom_viol, "geom_violations_uncert": geom_viol_u,
                       "shift_minmax": (min(sh), max(sh)), "max_abs_shift": max(abs(s) for s in sh),
                       "dy_pin_pad": min(abs(q[1] - p[1]) for p, q in zip(pins, pads)),
                       "length_total": sum(l.length for l in lines), "length_max": max(l.length for l in lines)})
    return groups, z, routes, r_keep


def evaluate(inputs, cr, shift, comp, holes_never=(), bodies_never=()):
    """Routes, zones and the gate numbers at one shift."""
    reva = inputs["reva"]
    holes = reva["holes"]
    r_keep, _ = keepout_radius()
    bbox = reva["outline"]["bbox"]
    edge = inputs["outline"]["edge"]["polygon_mm"]
    groups, z, routes, _ = analyse(inputs, cr, shift, comp=comp)
    dx_a, s_a = minimax_dx(groups)
    # copper inside the H zones at the shift: pieces and depth
    hz = {}
    for h in holes:
        c = (h["x"] - shift[0], h["y"] - shift[1])
        d = float(cr.dist_at(np.array(c)))
        poly = cr.polygons(c[0] - r_keep - 0.5, c[1] - r_keep - 0.5, c[0] + r_keep + 0.5, c[1] + r_keep + 0.5)
        inside = poly.intersection(Point(c).buffer(r_keep, 64)) if not poly.is_empty else Polygon()
        n = 0 if inside.is_empty else len(getattr(inside, "geoms", [inside]))
        hz[h["ref"]] = {"x": h["x"], "y": h["y"], "roland_xy": [round(c[0], 3), round(c[1], 3)],
                        "dist_to_copper_mm": round(d, 3), "bad": d < r_keep, "intrusion_mm": round(max(r_keep - d, 0), 3),
                        "hole_itself_hit": d < HOLE_D / 2 + KEEPOUT_MARGIN, "copper_pieces": n,
                        "copper_area_mm2": round(inside.area, 3) if not inside.is_empty else 0.0}

    conn = {}
    for g in groups:
        x0, y0, x1, y1 = body_rect(g, BODY_MARGIN)
        pins = []
        for ln in g["lines"]:
            d = float(cr.dist_at(np.array([ln["pin_xy"][0] - shift[0], ln["pin_xy"][1] - shift[1]])))
            pins.append({"pin": ln["pin"], "dist_to_copper_mm": round(d, 3),
                         "intrusion_mm": round(max(max(ln["pin_size"]) / 2 + CLEARANCE - d, 0), 3)})
        conn[g["ref"]] = {"mate": g["mate"], "side": g["side"], "body_rect_mm": [x0, y0, x1, y1],
                          "body_copper_mm2": round(float(z["bodies"][g["ref"]]["area_mm2"]), 3),
                          "pins_hit": [p["pin"] for p in pins if p["intrusion_mm"] > 0],
                          "max_pin_intrusion_mm": max(p["intrusion_mm"] for p in pins), "pins": pins}

    in_out = bool(outline_inside(edge, bbox, *shift))
    crossings = sum(b["crossings"] for r in routes for b in r["bcu"])
    lines_cross = sum(1 for r in routes for b in r["bcu"] if b["crossings"] > 0)
    unreachable = sum(1 for r in routes for x in r["reach"] if not x["reachable"])
    fcu_bad = sum(1 for r in routes for f in r["fcu"] if f["slack_mm"] < 0)
    geom_bad = sum(r["geom_violations"] for r in routes)
    gate = {
        "a_max_shift_mm": round(max(r["max_abs_shift"] for r in routes), 3),
        "a_minimax_possible_mm": round(s_a, 3), "a_minimax_dx": round(dx_a, 3),
        "b_bcu_lines_crossing": lines_cross, "b_bcu_crossings": crossings, "b_bcu_unreachable_any_path": unreachable,
        "b_geometry_violations": geom_bad,
        "b_geometry_violations_uncert": sum(r["geom_violations_uncert"] for r in routes),
        "b_fcu_comp_pad_violations": fcu_bad,
        "c_holes_with_copper": [h for h, v in hz.items() if v["bad"]],
        "c_holes_never_free": list(holes_never),
        "c_bodies_with_copper": [g for g, v in conn.items() if v["body_copper_mm2"] > 0],
        "c_bodies_never_free": list(bodies_never),
        "c_connectors_pins_hit": [g for g, v in conn.items() if v["pins_hit"]],
        "d_outline_inside": in_out,
    }
    gate["pass"] = (lines_cross == 0 and geom_bad == 0 and not gate["c_holes_with_copper"]
                    and not gate["c_bodies_with_copper"] and not gate["c_connectors_pins_hit"] and in_out)
    gate["pass_fcu_bus"] = geom_bad == 0 and fcu_bad == 0
    return groups, z, routes, hz, conn, gate


def run(log=print, images=True, step=0.1):
    inputs = load_inputs()
    cr = cached_copper(inputs, log=log)
    reva = inputs["reva"]
    groups = ribbon_groups(reva, inputs["pads"])
    holes = reva["holes"]
    r_keep, keep_parts = keepout_radius()
    bbox = reva["outline"]["bbox"]
    edge = inputs["outline"]["edge"]["polygon_mm"]
    hull = inputs["outline"]["copper_hull"]["polygon_mm"]

    scan = scan_shifts(cr, groups, holes, edge, bbox, r_keep, step=step)
    dx_a, s_a = minimax_dx(groups)

    def bus_slack(dx, dy):
        return min(route_group(g, gi, groups, dx, dy, TRACK_W, bbox, holes, r_keep,
                               steps=np.arange(0.3, 3.01, 0.3))[3] for gi, g in enumerate(groups))

    log("euro: choosing the shift")
    best, table = choose_shift(scan, bus_slack)
    shift = (best["dx"], best["dy"])
    log(f"euro: shift {shift}")
    comp = component_pads(inputs["holes"], inputs["pads"])
    routes_05 = analyse(inputs, cr, shift, w=0.5, comp=comp)[2]
    orient = orientation_check(reva, inputs["holes"], shift)
    # the competing hypothesis: Rev-A mirrored in x, its own centring shift, the same window
    mreva = {"parts": [{**p, "pads": [{**q, "x": -q["x"]} for q in p["pads"]]} for p in reva["parts"]]}
    hx = np.mean([h["xy_mm"][0] for h in inputs["holes"]["holes"] if h.get("board") == "synth"])
    px = np.mean([q["x"] for p in reva["parts"] for q in p["pads"]])
    orient_m = orientation_check(mreva, inputs["holes"], (-px - hx, shift[1]))
    orient["mirror_x_hypothesis"] = {"fit": orient_m["fit_roland_vs_reva"],
                                     "parts_matched": sum(1 for q in orient_m["parts"] if q.get("fit_err_mm") is not None
                                                          and q["fit_err_mm"] < 3.0)}

    # sensitivity: standoff only (B side), hole only
    sens = {}
    for name, r in (("standoff_B_only", standoff_corner_d() / 2 + KEEPOUT_MARGIN),
                    ("hole_only", HOLE_D / 2 + KEEPOUT_MARGIN)):
        zz = zone_terms(cr, holes, groups, scan["dx"], scan["dy"], r)
        nh = sum(v["bad"].astype(int) for v in zz["holes"].values())
        never = [h for h, v in zz["holes"].items() if v["bad"].all()]
        sens[name] = {"r_keep_mm": round(r, 3), "min_bad_over_range": int(nh.min()), "never_free": never,
                      "at_shift": [h for h, v in zone_terms(cr, holes, groups, *shift, r)["holes"].items()
                                   if bool(v["bad"])]}
    holes_never = [h for h, v in scan["zones"]["holes"].items() if v["bad"].all()]
    bodies_never = [g for g, v in scan["zones"]["bodies"].items() if v["bad"].all()]
    hull_rng = shift_range(hull, bbox, EDGE_CLEARANCE)

    groups, z, routes, hz, conn, gate = evaluate(inputs, cr, shift, comp, holes_never, bodies_never)
    # alternative: (d) measured by the Roland copper (>= 0.3 mm inside the Rev-A edge) instead of the edge estimate
    alt_shift = (shift[0], math.floor(hull_rng[3] * 1e4) / 1e4)
    _, _, routes_alt, hz_alt, conn_alt, gate_alt = evaluate(inputs, cr, alt_shift, comp, holes_never, bodies_never)
    alt = {"shift": list(alt_shift), "why": "dy at the limit of copper hull + 0.3 mm inside Rev-A (instead of the Roland edge estimate)",
           "gate": gate_alt, "holes": {k: {kk: v[kk] for kk in ("dist_to_copper_mm", "intrusion_mm", "bad")} for k, v in hz_alt.items()},
           "connectors": {k: {kk: v[kk] for kk in ("body_copper_mm2", "pins_hit", "max_pin_intrusion_mm")} for k, v in conn_alt.items()},
           "groups": [{"ref": r["ref"], "slack": round(r["slack"], 3), "slack_uncert": round(r["slack_uncert"], 3),
                       "dy_pin_pad": round(r["dy_pin_pad"], 3), "max_abs_shift": round(r["max_abs_shift"], 3),
                       "geom_violations_uncert": r["geom_violations_uncert"]} for r in routes_alt]}

    frame = {
        "frame": "euro_mm", "variant": "euro", "from_frame": "roland_mm", "task": "5a",
        "transform": {"type": "translate", "rule": "euro_mm = roland_mm + (dx, dy); no rotation, no scale",
                      "dx": round(shift[0], 4), "dy": round(shift[1], 4)},
        "status": ("gate passed" if gate["pass"] else
                   "gate NOT passed: shift is the best compromise; decision at stop 5c"),
        "selection": {
            "rule": ["(d) Roland edge (estimate) inside the Rev-A outline — hard",
                     "(b) draft bus geometry (layer-independent) feasible, else largest slack",
                     "(c) fewest H keep-outs with Roland copper", "(c) fewest connector bodies with copper",
                     "(c) fewest connectors whose pins touch copper", "(a) smallest largest sideways shift",
                     "largest bus slack"],
            "grid_step_mm": step, "range_d": [round(v, 4) for v in scan["range"]],
            "range_copper_hull_0.3": [round(v, 4) for v in hull_rng],
            "candidates": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in table[:15]],
        },
        "gate": gate,
        "alternative_d_by_copper": alt,
        "keepout": {"r_mm": round(r_keep, 3), "parts_d_mm": {k: round(v, 3) for k, v in keep_parts.items()},
                    "margin_mm": KEEPOUT_MARGIN, "sensitivity": sens},
        "outline": {"reva_bbox": bbox, "reva_polygon": reva["outline"]["polygon"],
                    "roland_edge_shifted": (np.asarray(edge) + shift).round(4).tolist()},
        "holes": hz,
        "connectors": conn,
        "ribbon_pads": [{"group": g["group"], "connector": g["ref"], "pin": ln["pin"], "roland_no": ln["roland_no"],
                         "pad_id": ln["pad_id"], "net": ln["net"], "control_pin": ln["control_pin"],
                         "pin_xy": list(ln["pin_xy"]),
                         "pad_xy": [round(ln["pad_xy"][0] + shift[0], 4), round(ln["pad_xy"][1] + shift[1], 4)],
                         "tick_xy": [round(ln["tick_xy"][0] + shift[0], 4), round(ln["tick_xy"][1] + shift[1], 4)],
                         "pad_d": ln["pad_d"]} for g in groups for ln in g["lines"]],
        "groups": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()
                    if k not in ("lines", "bcu", "fcu", "reach", "per_line")}
                   | {"lines": [{k: v for k, v in pl.items() if k != "_line"} for pl in r["per_line"]],
                      "width_0.5": {"slack": _f(r5["slack"]), "geom_violations": r5["geom_violations"]}}
                   for r, r5 in zip(routes, routes_05)],
        "orientation": {k: v for k, v in orient.items() if k != "parts"} | {"parts": orient["parts"]},
        "params": {"track_w": TRACK_W, "clearance": CLEARANCE, "edge_clearance": EDGE_CLEARANCE,
                   "pad_offset_mm": PAD_OFFSET_MM, "pad_uncert_mm": PAD_UNCERT_MM,
                   "warp_end_uncert_mm": WARP_END_UNCERT_MM, "body_half_mm": BODY_HALF, "body_margin_mm": BODY_MARGIN,
                   "component_pad_d_assumed": COMPONENT_PAD_D, "raster_res_mm": RES},
        "inputs": {k: v for k, v in inputs["sha256"].items()},
    }
    (DATA / "frame-euro.json").write_text(json.dumps(frame, ensure_ascii=False, indent=1, default=_json_default))
    (DATA / "frame-orig.json").write_text(json.dumps(frame_orig(inputs), ensure_ascii=False, indent=1))
    if images:
        draw(cr, groups, holes, reva, shift, routes, z, r_keep, WORK / "euro-routes-draft.png", edge)
    return {"frame": frame, "scan": scan, "routes": routes, "routes_05": routes_05, "zones": z, "cr": cr,
            "orientation": orient}


def _json_default(o):
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


if __name__ == "__main__":
    import sys
    run(images="--no-images" not in sys.argv)
