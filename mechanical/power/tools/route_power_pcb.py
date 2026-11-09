#!/usr/bin/env python3
"""Maze router for the power board. Reads work/pads.json, writes work/routes.json (mm from the board corner).

A* over a 0.2 mm grid on F.Cu and B.Cu, routing net by net: each pad joins the tree of its net. Copper
of other nets is blocked by exact distance (pad or track edge plus clearance plus half the track width).
B.Cu costs more and is closed under the neck so the ground pour stays whole. GND is not routed: it is the
B.Cu pour, and SMD ground pads reach it through the hand-placed vias below.
"""
import heapq
import json
import math
import pathlib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[3]
WORK = ROOT / "mechanical/power/work"

GRID = 0.2
CLEAR = 0.4
TPS_CLEAR = 0.15
MARGIN = 0.07
EDGE_CLEAR = 0.55
VIA_R = 0.3
VIA_COST = 14.0
B_COST = 3.0
TURN_COST = 0.8
TPS_REF = "U_RAWM1"
# Open-core chokes: other nets keep out of their field. (centre x, y, radius, nets allowed inside)
CHOKE_KEEPOUT = [
    (42.5, 30.0, 5.5, {"+24", "LC_P"}),
    (16.5, 46.0, 5.5, {"-12RAW", "LC_M"}),
]
# Local TPS7A3001 parts: other nets keep out. (x0, y0, x1, y1, nets allowed)
PART_KEEPOUTS = [
    (55.2, 21.7, 57.2, 25.1, {"NR_M", "GND"}),  # C_NR1, the high-impedance noise-reduction node
    (55.5, 26.3, 59.5, 31.7, {"LC_M", "GND"}),  # C_LCM1, input capacitor at IN
]

WIDTHS = {
    "VIN": 0.8, "VINF": 0.8, "P12": 0.8, "+12S": 0.8, "+24": 0.8, "-12RAW": 0.8,
    "LC_P": 0.6, "LC_M": 0.5, "REG_P": 0.6, "REG_M": 0.5, "RAW+": 0.6, "RAW-": 0.6,
    "+9V": 0.6, "V9IN": 0.6, "M1_VIN": 0.8, "M2_VIN": 0.8,
}
DEFAULT_WIDTH = 0.4
# Order: the sensitive short nets first, the long power nets last.
ORDER = [
    "ADJ_P", "ADJ_9", "FB_M", "TRIM_P", "REG_P", "V9IN", "+9V", "REG_M",
    "VIN", "VINF", "P12", "M1_VIN", "M2_VIN", "+24", "+12S", "-12RAW", "LC_P", "LC_M", "RAW+", "RAW-",
]


class Grid:
    def __init__(self, data):
        self.w = data["width"]
        self.h = data["height"]
        self.nx = int(round(self.w / GRID)) + 1
        self.ny = int(round(self.h / GRID)) + 1
        self.xs = np.arange(self.nx) * GRID
        self.ys = np.arange(self.ny) * GRID
        self.pads = data["pads"]
        self.tracks = []  # (net, layer, x0, y0, x1, y1, width)
        self.vias = []  # (net, x, y, radius)

    def cell(self, x, y):
        return int(round(x / GRID)), int(round(y / GRID))

    def point(self, i, j):
        return round(i * GRID, 3), round(j * GRID, 3)

    def _pad_mask(self, pad, inflate):
        margin = pad["sx"] / 2 + pad["sy"] / 2 + inflate + 0.5
        i0 = max(0, int((pad["x"] - margin) / GRID))
        i1 = min(self.nx - 1, int((pad["x"] + margin) / GRID) + 1)
        j0 = max(0, int((pad["y"] - margin) / GRID))
        j1 = min(self.ny - 1, int((pad["y"] + margin) / GRID) + 1)
        xs = self.xs[i0 : i1 + 1] - pad["x"]
        ys = self.ys[j0 : j1 + 1] - pad["y"]
        xx, yy = np.meshgrid(xs, ys, indexing="ij")
        if pad["round"]:
            dist = np.hypot(xx, yy) - pad["sx"] / 2
        else:
            ax, ay = pad["sx"] / 2, pad["sy"] / 2
            dx = np.maximum(np.abs(xx) - ax, 0)
            dy = np.maximum(np.abs(yy) - ay, 0)
            dist = np.hypot(dx, dy)
        return i0, j0, dist <= inflate

    @staticmethod
    def _dist_segment(xx, yy, x0, y0, x1, y1):
        dx, dy = x1 - x0, y1 - y0
        length2 = dx * dx + dy * dy
        if length2 < 1e-12:
            return np.hypot(xx - x0, yy - y0)
        t = np.clip(((xx - x0) * dx + (yy - y0) * dy) / length2, 0, 1)
        return np.hypot(xx - (x0 + t * dx), yy - (y0 + t * dy))

    def _mark_track(self, mask, x0, y0, x1, y1, width, inflate):
        half = width / 2 + inflate
        i0 = max(0, int((min(x0, x1) - half) / GRID) - 1)
        i1 = min(self.nx - 1, int((max(x0, x1) + half) / GRID) + 1)
        j0 = max(0, int((min(y0, y1) - half) / GRID) - 1)
        j1 = min(self.ny - 1, int((max(y0, y1) + half) / GRID) + 1)
        xx, yy = np.meshgrid(self.xs[i0 : i1 + 1], self.ys[j0 : j1 + 1], indexing="ij")
        mask[i0 : i1 + 1, j0 : j1 + 1] |= self._dist_segment(xx, yy, x0, y0, x1, y1) <= half

    def blocked(self, net, width, via=False):
        """Boolean arrays [F, B]: cells where a track (or via, if via=True) of this net cannot be placed."""
        half = VIA_R if via else width / 2
        masks = [np.zeros((self.nx, self.ny), bool), np.zeros((self.nx, self.ny), bool)]
        for layer in (0, 1):
            mask = masks[layer]
            # board edge
            edge = int(math.ceil((EDGE_CLEAR + half) / GRID))
            mask[: edge, :] = True
            mask[-edge:, :] = True
            mask[:, : edge] = True
            mask[:, -edge:] = True
        for cx, cy, radius, own in CHOKE_KEEPOUT:
            if net.lstrip("/") not in own:
                xx, yy = np.meshgrid(self.xs, self.ys, indexing="ij")
                inside = np.hypot(xx - cx, yy - cy) <= radius + half
                masks[0] |= inside
                masks[1] |= inside
        for x0, y0, x1, y1, own in PART_KEEPOUTS:
            if net.lstrip("/") in own:
                continue
            i0, j0 = self.cell(x0 - half, y0 - half)
            i1, j1 = self.cell(x1 + half, y1 + half)
            masks[0][i0 : i1 + 1, j0 : j1 + 1] = True
            masks[1][i0 : i1 + 1, j0 : j1 + 1] = True
        for pad in self.pads:
            if pad["npth"]:
                inflate = 1.0 + half
                for layer in (0, 1):
                    i0, j0, sub = self._pad_mask({**pad, "round": True, "sx": pad["drill"], "sy": pad["drill"]}, inflate)
                    masks[layer][i0 : i0 + sub.shape[0], j0 : j0 + sub.shape[1]] |= sub
                continue
            if pad["net"] == net:
                continue
            inflate = (TPS_CLEAR if pad["ref"] == TPS_REF else CLEAR) + half + MARGIN
            i0, j0, sub = self._pad_mask(pad, inflate)
            for layer in ([0] if pad["smd"] else [0, 1]):
                masks[layer][i0 : i0 + sub.shape[0], j0 : j0 + sub.shape[1]] |= sub
        for tnet, layer, x0, y0, x1, y1, w in self.tracks:
            if tnet == net:
                continue
            self._mark_track(masks[layer], x0, y0, x1, y1, w, CLEAR + half + MARGIN)
        for vnet, x, y, r in self.vias:
            if vnet == net:
                continue
            for layer in (0, 1):
                self._mark_track(masks[layer], x, y, x, y, 2 * r, CLEAR + half + MARGIN)
        return masks


DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]


def route_connection(grid, net, width, sources, targets, neck_closed):
    """A* from any source cell to any target cell; both sets of (i, j, layer)."""
    block = grid.blocked(net, width)
    block_via = grid.blocked(net, width, via=True)
    # close B.Cu across the neck so the pour keeps its width there
    slot = grid.neck_cells
    block[1][slot] = True
    block_via[0][slot] = True
    block_via[1][slot] = True

    tset = set(targets)
    tcx = sum(t[0] for t in targets) / len(targets)
    tcy = sum(t[1] for t in targets) / len(targets)

    def h(i, j):
        dx, dy = abs(i - tcx), abs(j - tcy)
        return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)

    start_states = []
    best = {}
    parent = {}
    pq = []
    for i, j, layer in sources:
        for d in range(8):
            state = (i, j, layer, d)
            best[state] = 0.0
            parent[state] = None
            heapq.heappush(pq, (h(i, j), 0.0, state))
    goal = None
    while pq:
        f, g, state = heapq.heappop(pq)
        if best.get(state, 1e18) < g - 1e-9:
            continue
        i, j, layer, d = state
        if (i, j, layer) in tset:
            goal = state
            break
        for nd, (dx, dy) in enumerate(DIRS):
            ni, nj = i + dx, j + dy
            if not (0 <= ni < grid.nx and 0 <= nj < grid.ny):
                continue
            if block[layer][ni, nj] and (ni, nj, layer) not in tset:
                continue
            turn = abs(((nd - d + 4) % 8) - 4)
            if turn > 2:  # no sharp U-turns
                continue
            step = (math.sqrt(2) if dx and dy else 1.0) * (B_COST if layer == 1 else 1.0) + TURN_COST * turn
            ng = g + step
            nstate = (ni, nj, layer, nd)
            if ng < best.get(nstate, 1e18) - 1e-9:
                best[nstate] = ng
                parent[nstate] = state
                heapq.heappush(pq, (ng + h(ni, nj), ng, nstate))
        # layer change
        if not block_via[0][i, j] and not block_via[1][i, j]:
            other = 1 - layer
            nstate = (i, j, other, d)
            ng = g + VIA_COST
            if ng < best.get(nstate, 1e18) - 1e-9:
                best[nstate] = ng
                parent[nstate] = state
                heapq.heappush(pq, (ng + h(i, j), ng, nstate))
    if goal is None:
        return None
    path = []
    state = goal
    while state is not None:
        path.append(state)
        state = parent[state]
    path.reverse()
    return path


def path_to_segments(grid, net, width, path, start_pad, end_pad):
    """Runs of (x, y) by layer; returns segments and vias, joined to the exact pad centres."""
    segments = []
    vias = []
    layer = path[0][2]
    pts = []
    first = path[0]
    for k, (i, j, lay, _d) in enumerate(path):
        p = grid.point(i, j)
        if lay != layer:
            segments.extend(_merge(net, width, layer, pts))
            vias.append({"net": net, "x": p[0], "y": p[1]})
            layer = lay
            pts = [p]
            continue
        if not pts or pts[-1] != p:
            pts.append(p)
    segments.extend(_merge(net, width, layer, pts))
    if start_pad is not None:
        p0 = grid.point(first[0], first[1])
        if (p0[0], p0[1]) != (start_pad["x"], start_pad["y"]):
            segments.append(_seg(net, width, _layer_of(first[2]), start_pad["x"], start_pad["y"], p0[0], p0[1]))
    if end_pad is not None:
        last = path[-1]
        p1 = grid.point(last[0], last[1])
        if (p1[0], p1[1]) != (end_pad["x"], end_pad["y"]):
            segments.append(_seg(net, width, _layer_of(last[2]), p1[0], p1[1], end_pad["x"], end_pad["y"]))
    return segments, vias


def _layer_of(index):
    return "F" if index == 0 else "B"


def _seg(net, width, layer, x0, y0, x1, y1):
    return {"net": net, "width": width, "layer": layer, "x0": x0, "y0": y0, "x1": x1, "y1": y1}


def _merge(net, width, layer, pts):
    """Collapse collinear runs."""
    if len(pts) < 2:
        return []
    out = []
    a = pts[0]
    prev = pts[1]
    pdir = (round(prev[0] - a[0], 3), round(prev[1] - a[1], 3))
    for p in pts[2:]:
        d = (round(p[0] - prev[0], 3), round(p[1] - prev[1], 3))
        if abs(d[0] * pdir[1] - d[1] * pdir[0]) > 1e-6:
            out.append(_seg(net, width, _layer_of(layer), a[0], a[1], prev[0], prev[1]))
            a = prev
            pdir = d
        prev = p
    out.append(_seg(net, width, _layer_of(layer), a[0], a[1], prev[0], prev[1]))
    return out


def pad_cells(grid, pad):
    """Grid cells inside a pad, on the layers the pad exists on."""
    i0, j0, sub = grid._pad_mask(pad, -0.05 if not pad["round"] else 0.0)
    cells = []
    for di in range(sub.shape[0]):
        for dj in range(sub.shape[1]):
            if sub[di, dj]:
                cells.append((i0 + di, j0 + dj))
    if not cells:
        cells = [grid.cell(pad["x"], pad["y"])]
    return cells


# TPS7A3001 fan-out by hand: its 0.65 mm pins do not sit on the routing grid. Points in mm, board frame.
def tps_preroutes(pad_at):
    """Segments and vias around U_RAWM1, as (net, layer, width, x0, y0, x1, y1)."""
    segs = []
    vias = []
    x_w, x_e = 57.85, 62.15
    y_out, y_fb, y_gnd, y_en, y_nr, y_in = 25.47, 24.83, 23.53, 23.53, 24.17, 25.47
    pin = {n: pad_at("U_RAWM1", n) for n in ("1", "2", "4", "5", "6", "8", "9")}
    # GND pin 4 joins the exposed pad on F.Cu
    segs.append(("GND", "F", 0.4, pin["4"]["x"], pin["4"]["y"], pin["9"]["x"] + 0.7, pin["4"]["y"]))
    segs.append(("GND", "F", 0.4, pin["9"]["x"] + 0.7, pin["4"]["y"], pin["9"]["x"], pin["9"]["y"]))
    # IN goes straight to its input capacitor C_LCM1; the feed from the choke arrives at the capacitor pad.
    cap = pad_at("C_LCM1", "2")
    segs.append(("LC_M", "F", 0.5, pin["8"]["x"], pin["8"]["y"], cap["x"], cap["y"]))
    # EN carries no current: from the pin north, around C_NR1, down the column to the capacitor pad.
    x_j, y_n, y_j = 54.6, 20.4, 26.0  # (x_j, y_j) on the routing grid: the router starts from this column point
    segs.append(("LC_M", "F", 0.5, pin["5"]["x"], pin["5"]["y"], pin["5"]["x"], y_n))
    segs.append(("LC_M", "F", 0.5, pin["5"]["x"], y_n, x_j, y_n))
    segs.append(("LC_M", "F", 0.5, x_j, y_n, x_j, y_j))
    segs.append(("LC_M", "F", 0.5, x_j, y_j, x_j, cap["y"]))
    segs.append(("LC_M", "F", 0.5, x_j, cap["y"], cap["x"], cap["y"]))
    # NR: pin 6 straight west to C_NR1, F.Cu only, no via
    nr = pad_at("C_NR1", "1")
    segs.append(("NR_M", "F", 0.4, pin["6"]["x"], pin["6"]["y"], nr["x"], nr["y"]))
    # OUT leaves south-east, FB north-east
    segs.append(("REG_M", "F", 0.5, pin["1"]["x"], pin["1"]["y"], 63.0, pin["1"]["y"]))
    segs.append(("REG_M", "F", 0.5, 63.0, pin["1"]["y"], 64.0, pin["1"]["y"] + 1.0))
    segs.append(("FB_M", "F", 0.4, pin["2"]["x"], pin["2"]["y"], 62.95, pin["2"]["y"]))
    segs.append(("FB_M", "F", 0.4, 62.95, pin["2"]["y"], 63.6, pin["2"]["y"] - 0.65))
    return segs, vias, {"REG_M": (64.0, pin["1"]["y"] + 1.0), "FB_M": (63.6, pin["2"]["y"] - 0.65)}


def gnd_stubs(pad_at):
    segs = []
    # (via, pad) pairs for SMD ground pads: D_TVSM1 cathode, D_TVSP1 anode, D_TVS9 anode
    segs.append(("GND", "F", 0.6, 57.5, 11.3, *_xy(pad_at("D_TVSM1", "1"))))
    segs.append(("GND", "F", 0.6, 85.0, 9.5, *_xy(pad_at("D_TVSP1", "2"))))
    segs.append(("GND", "F", 0.6, 108.5, 11.3, *_xy(pad_at("D_TVS9", "2"))))
    # 1210 ceramics: short stub to the via next to the ground pad
    segs.append(("GND", "F", 0.6, 59.5, 30.46, *_xy(pad_at("C_LCM1", "1"))))
    segs.append(("GND", "F", 0.4, 56.05, 21.4, *_xy(pad_at("C_NR1", "2"))))
    segs.append(("GND", "F", 0.6, 63.7, 30.36, *_xy(pad_at("C_TPSO1", "1"))))
    segs.append(("GND", "F", 0.6, 111.2, 18.0, *_xy(pad_at("C_9", "2"))))
    segs.append(("GND", "F", 0.6, 25.2, 34.0, *_xy(pad_at("C_12S1", "2"))))
    segs.append(("GND", "F", 0.6, 51.2, 38.0, *_xy(pad_at("C_LCP1", "2"))))
    segs.append(("GND", "F", 0.6, 95.9, 22.0, *_xy(pad_at("C_9IN1", "2"))))
    return segs


def _xy(p):
    return p["x"], p["y"]


def main():
    data = json.loads((WORK / "pads.json").read_text())
    grid = Grid(data)
    pad_index = {}
    for pad in data["pads"]:
        pad_index[(pad["ref"], pad["number"])] = pad

    def pad_at(ref, number):
        return pad_index[(ref, number)]

    x0, x1 = data["slot"]
    n0, n1 = data["neck"]
    # B.Cu closed at the neck, 0.6 mm on each side of it
    i0, j0 = grid.cell(x0 - 0.6, n0 - 0.6)
    i1, j1 = grid.cell(x1 + 0.6, n1 + 0.6)
    neck = np.zeros((grid.nx, grid.ny), bool)
    neck[i0 : i1 + 1, j0 : j1 + 1] = True
    grid.neck_cells = neck

    segments = []
    vias = []
    real = {p["net"].lstrip("/"): p["net"] for p in data["pads"] if p["net"]}
    pre_segs, pre_vias, tips = tps_preroutes(pad_at)
    tips = {real[k]: v for k, v in tips.items()}
    for net, layer, width, ax, ay, bx, by in pre_segs + gnd_stubs(pad_at):
        net = real[net]
        segments.append(_seg(net, width, layer, ax, ay, bx, by))
        grid.tracks.append((net, 0 if layer == "F" else 1, ax, ay, bx, by, width))
    for net, x, y in pre_vias:
        net = real[net]
        vias.append({"net": net, "x": x, "y": y})
        grid.vias.append((net, x, y, VIA_R))
    # GND vias: EP vias with the given dimensions, on the SMD ground pads
    for x, y in data["gnd_vias"]:
        vias.append({"net": "GND", "x": x, "y": y})
        grid.vias.append(("GND", x, y, VIA_R))

    pre_connected = {real["LC_M"]: {("U_RAWM1", "5"), ("U_RAWM1", "8"), ("C_LCM1", "2")}, real["NR_M"]: {("U_RAWM1", "6"), ("C_NR1", "1")}}

    nets = {}
    for pad in data["pads"]:
        if pad["net"] and not pad["npth"]:
            nets.setdefault(pad["net"], []).append(pad)

    order = [real[n] for n in ORDER if n in real and real[n] in nets]
    order += [n for n in nets if n not in order and n != "GND"]
    for net in order:
        if net == real["NR_M"]:
            continue
        width = WIDTHS.get(net.lstrip("/"), DEFAULT_WIDTH)
        pads = nets[net]
        connected = set(pre_connected.get(net, set()))
        # tree cells from pads connected by the preroutes
        tree = []
        for pad in pads:
            if (pad["ref"], pad["number"]) in connected:
                pass
        remaining = [p for p in pads if (p["ref"], p["number"]) not in connected]
        if net in tips:
            # the pin's tip is the tree start
            i, j = grid.cell(*tips[net])
            tree = [(i, j, 0)]
            start_point = {"x": tips[net][0], "y": tips[net][1]}
            pin_ref = ("U_RAWM1", "1") if net == real["REG_M"] else ("U_RAWM1", "2")
            remaining = [p for p in remaining if (p["ref"], p["number"]) != pin_ref]
            connected.add(pin_ref)
            # join the tip exactly to the grid
            segments.append(_seg(net, width, "F", tips[net][0], tips[net][1], *grid.point(i, j)))
            grid.tracks.append((net, 0, tips[net][0], tips[net][1], *grid.point(i, j), width))
        elif connected:
            # LC_M: the join column of the hand fan-out is the tree start
            i, j = grid.cell(54.6, 26.0)
            tree = [(i, j, 0)]
        else:
            first = remaining.pop(0)
            for i, j in pad_cells(grid, first):
                tree.append((i, j, 0))
                if not first["smd"]:
                    tree.append((i, j, 1))

        # nearest-first: connect the pad closest to the current tree
        while remaining:
            cx = sum(t[0] for t in tree) / len(tree) * GRID
            cy = sum(t[1] for t in tree) / len(tree) * GRID
            remaining.sort(key=lambda p: math.hypot(p["x"] - cx, p["y"] - cy))
            target = remaining.pop(0)
            targets = []
            for i, j in pad_cells(grid, target):
                targets.append((i, j, 0))
                if not target["smd"]:
                    targets.append((i, j, 1))
            path = route_connection(grid, net, width, tree, targets, neck)
            if path is None:
                raise SystemExit(f"route failed: {net} to {target['ref']}.{target['number']}")
            segs, new_vias = path_to_segments(grid, net, width, path, None, target)
            # a run that starts inside a pad must reach the pad centre
            start = path[0]
            for pad in pads:
                sx, sy = grid.point(start[0], start[1])
                if (start[0], start[1]) in set(pad_cells(grid, pad)) and start[2] == 0:
                    if (sx, sy) != (pad["x"], pad["y"]):
                        segs.append(_seg(net, width, "F", pad["x"], pad["y"], sx, sy))
                    break
            for s in segs:
                segments.append(s)
                lay = 0 if s["layer"] == "F" else 1
                grid.tracks.append((net, lay, s["x0"], s["y0"], s["x1"], s["y1"], width))
            for v in new_vias:
                vias.append(v)
                grid.vias.append((net, v["x"], v["y"], VIA_R))
            for i, j, lay, _d in path:
                tree.append((i, j, lay))
            for i, j in pad_cells(grid, target):
                tree.append((i, j, 0))
                if not target["smd"]:
                    tree.append((i, j, 1))
            print(f"routed {net:8s} {target['ref']}.{target['number']}: {len(path)} cells, {len(new_vias)} vias")

    (WORK / "routes.json").write_text(json.dumps({"segments": segments, "vias": vias}, indent=0))
    print("segments", len(segments), "vias", len(vias))


if __name__ == "__main__":
    main()
