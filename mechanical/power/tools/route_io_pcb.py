#!/usr/bin/env python3
"""Router for the 1U jack board. Reads work/io-pads.json, writes work/io-routes.json (mm from the board corner).

Uses the A* grid of route_power_pcb.py. The portamento node, its guard ring and the exits of the JFET are
drawn by hand below; everything else is routed net by net. GND is not routed, except the wide spine on B.Cu
from J13 pin 10 to the op-amp decoupling; the rest of the ground is the B.Cu pour.
"""
import json
import math
import os
import pathlib
import random

import numpy as np

import route_power_pcb as rp

ROOT = pathlib.Path(__file__).resolve().parents[3]
WORK = ROOT / "mechanical/power/work"
OFFSET = (6.0, 7.6)  # panel = board + offset

GUARD_NET = "CV_FOLLOW"
GUARD_ALLOWED = {"PORT_C", GUARD_NET, "CV_PORT"}
# Panel coordinates of the F.Cu guard ring (0.5 mm wide), closed polygon, and its ties to the op-amp pins.
RING_WIDTH = 0.5
RING = [(82.5, 18.65), (85.2, 18.65), (85.2, 14.6), (92.7, 14.6), (92.7, 26.4), (82.5, 26.4)]
RING_TIES = [("U1", "2", (82.5, 22.46)), ("U1", "1", (82.5, 25.0))]
NODE_WIDTH = 0.4

# Signals 0.3 mm (a 22 mm strip, 12 panel parts in a row: long runs share the lanes above and below the jack row).
WIDTHS = {"POWER_A": 0.8, "POWER_B": 0.8, "RAW+": 0.6, "RAW-": 0.6, "P15V": 0.5, "9V": 0.5, "14V": 0.4, "5V": 0.4}
DEFAULT_WIDTH = 0.3
ORDER = ["POWER_A", "POWER_B", "RAW+", "RAW-", "P15V", "14V", "5V", "9V", "M5V", "CV_PORT", "PORT_GATE", GUARD_NET,
         "VOL_W", "VCA_OUT", "AUD_BUF", "MOD_SUM", "MOD_REF", "VCO_MOD", "VCO_MOD_IN", "TR5_B", "TR4_B", "TR5_C", "TR4_C"]
SPINE_WIDTH = 1.0
B_COST = float(os.environ.get("IO_BCOST", "2.0"))  # B.Cu carries the pour, but long runs need both layers
FIRST = ["RAW-", "P15V", "MOD_REF", "MOD_SUM", "VCO_MOD", "PORTA_OFF", "M5V", "5V", "CV_PORT", "PORT_GATE", GUARD_NET, "VCO_MOD_IN", "14V", "GATE_TAP", "HOLD", "CLK_IN", "CLK", "GATE_OUT", "CV_IN", "GATE_IN", "CV_OUT", "9V", "MUTE_D"]


def p2b(point):
    return round(point[0] - OFFSET[0], 3), round(point[1] - OFFSET[1], 3)


class Grid(rp.Grid):
    spine_only_b = False

    def blocked(self, net, width, via=False):
        half = rp.VIA_R if via else width / 2
        everything = self.pads
        self.pads = [p for p in everything if not p.get("b_smd")]
        masks = super().blocked(net, width, via=via)
        self.pads = everything
        for pad in everything:
            if pad.get("b_smd") and pad["net"] != net:
                i0, j0, sub = self._pad_mask(pad, rp.CLEAR + half + rp.MARGIN)
                masks[1][i0 : i0 + sub.shape[0], j0 : j0 + sub.shape[1]] |= sub
        if self.spine_only_b and net.lstrip("/") == "GND":
            masks[0][:] = True  # the spine stays on B.Cu, in the pour
        return masks


def setup_rp():
    rp.GRID = 0.2
    rp.CLEAR = 0.25
    rp.MARGIN = 0.05
    rp.EDGE_CLEAR = 0.5
    rp.VIA_COST = 9.0
    rp.B_COST = B_COST
    rp.TURN_COST = 0.8
    rp.TPS_REF = "U1"  # DIP pads 1.6 on 2.54 pitch: a 0.4 mm track passes between them at 0.2 clearance (project rule, sh101-io-1u.kicad_dru)
    rp.TPS_CLEAR = 0.15
    rp.CHOKE_KEEPOUT = []  # filled in main() from the standoff position
    # Guard area (panel x 85..95, y 13.3..28.6, right of the U1 pins): only the guarded nets.
    x0, y0 = p2b((85.0, 13.3))
    x1, y1 = p2b((95.0, 27.2))
    rp.PART_KEEPOUTS = [(x0, y0, x1, y1, GUARD_ALLOWED)]


def route_connection(grid, net, width, sources, targets):
    """A* like route_power_pcb.route_connection, with extra step cost near connector pads (grid.penalty)."""
    import heapq
    block = grid.blocked(net, width)
    block_via = grid.blocked(net, width, via=True)
    tset = set(targets)
    tcx = sum(t[0] for t in targets) / len(targets)
    tcy = sum(t[1] for t in targets) / len(targets)

    def h(i, j):
        dx, dy = abs(i - tcx), abs(j - tcy)
        return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)

    best, parent, pq = {}, {}, []
    for i, j, layer in sources:
        for d in range(8):
            state = (i, j, layer, d)
            best[state] = 0.0
            parent[state] = None
            heapq.heappush(pq, (h(i, j), 0.0, state))
    goal = None
    penalty = grid.penalty
    while pq:
        f, g, state = heapq.heappop(pq)
        if best.get(state, 1e18) < g - 1e-9:
            continue
        i, j, layer, d = state
        if (i, j, layer) in tset:
            goal = state
            break
        for nd, (dx, dy) in enumerate(rp.DIRS):
            ni, nj = i + dx, j + dy
            if not (0 <= ni < grid.nx and 0 <= nj < grid.ny):
                continue
            if block[layer][ni, nj] and (ni, nj, layer) not in tset:
                continue
            turn = abs(((nd - d + 4) % 8) - 4)
            if turn > 2:
                continue
            step = (math.sqrt(2) if dx and dy else 1.0) * (rp.B_COST if layer == 1 else 1.0) + rp.TURN_COST * turn + penalty[ni, nj]
            ng = g + step
            nstate = (ni, nj, layer, nd)
            if ng < best.get(nstate, 1e18) - 1e-9:
                best[nstate] = ng
                parent[nstate] = state
                heapq.heappush(pq, (ng + h(ni, nj), ng, nstate))
        if not block_via[0][i, j] and not block_via[1][i, j]:
            other = 1 - layer
            nstate = (i, j, other, d)
            ng = g + rp.VIA_COST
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


def add_seg(segments, grid, net, layer, width, a, b):
    segments.append(rp._seg(net, width, layer, a[0], a[1], b[0], b[1]))
    grid.tracks.append((net, 0 if layer == "F" else 1, a[0], a[1], b[0], b[1], width))


def main():
    setup_rp()
    data = json.loads((WORK / "io-pads.json").read_text())
    so = data["standoff"]
    rp.CHOKE_KEEPOUT = [(so[0], so[1], so[2], set())]  # no copper of any net round the standoff screw
    grid = Grid(data)
    grid.neck_cells = np.zeros((grid.nx, grid.ny), bool)
    # Long runs stay off the rows of connector pads, so each pin keeps an escape: extra cost within 2.2 mm of them.
    grid.penalty = np.zeros((grid.nx, grid.ny))
    for pad in data["pads"]:
        if pad["ref"].startswith("J_J") or pad["ref"] == "J_OP1":
            di = int(2.2 / rp.GRID)
            ci, cj = grid.cell(pad["x"], pad["y"])
            grid.penalty[max(0, ci - di) : ci + di + 1, max(0, cj - di) : cj + di + 1] = 1.5
    index = {}
    for pad in data["pads"]:
        index.setdefault((pad["ref"], pad["number"]), []).append(pad)

    def pad_xy(ref, number):
        pad = index[(ref, number)][0]
        return pad["x"], pad["y"]

    real = {p["net"].lstrip("/"): p["net"] for p in data["pads"] if p["net"]}
    segments, vias = [], []

    def seg(net, layer, width, a, b):
        add_seg(segments, grid, real[net], layer, width, a, b)

    def chain(net, layer, width, pts):
        for a, b in zip(pts, pts[1:]):
            seg(net, layer, width, a, b)

    def via(net, point):
        vias.append({"net": real[net], "x": point[0], "y": point[1]})
        grid.vias.append((real[net], point[0], point[1], rp.VIA_R))

    # ---- guard ring on F.Cu
    ring = [p2b(p) for p in RING]
    chain(GUARD_NET, "F", RING_WIDTH, ring + [ring[0]])
    for ref, number, leg in RING_TIES:
        chain(GUARD_NET, "F", RING_WIDTH, [p2b(leg), pad_xy(ref, number)])

    # ---- the portamento node: U1.3 -> Q_TR1.1 -> C10.1 -> RV_PORT1.1, F.Cu only, no via
    u13 = pad_xy("U1", "3")
    q1 = pad_xy("Q_TR1", "1")
    c1 = pad_xy("C10", "1")
    rv1 = pad_xy("RV_PORT1", "1")
    chain("PORT_C", "F", NODE_WIDTH, [u13, q1])
    chain("PORT_C", "F", NODE_WIDTH, [q1, (q1[0], c1[1] + 0.9), c1])
    chain("PORT_C", "F", NODE_WIDTH, [c1, rv1])

    # ---- CV_PORT inside the ring on F.Cu, out under the ring on B.Cu to R17
    q2 = pad_xy("Q_TR1", "2")
    pin3 = pad_xy("RV_PORT1", "3")
    pin2 = pad_xy("RV_PORT1", "2")
    r17_1 = pad_xy("R17", "1")
    chain("CV_PORT", "F", 0.4, [q2, (q2[0], q2[1] + 0.8), p2b((90.2, 22.62)), pin3])
    chain("CV_PORT", "F", 0.4, [pin3, pin2])
    chain("CV_PORT", "B", 0.4, [pin3, p2b((92.2, 22.6)), p2b((92.2, 26.6)), p2b((93.6, 27.1)), r17_1])

    # ---- JFET gate: F.Cu to a via, out on B.Cu south past the ring to R17.2, at least 1.5 mm from C10.1 and RV_PORT1.1
    q3 = pad_xy("Q_TR1", "3")
    r17_2 = pad_xy("R17", "2")
    v = (q3[0], q3[1] - 1.0)
    chain("PORT_GATE", "F", 0.4, [q3, v])
    via("PORT_GATE", v)
    chain("PORT_GATE", "B", 0.4, [v, p2b((88.44, 24.0)), p2b((90.8, 27.0)), p2b((90.8, 28.75)), p2b((103.4, 28.75)), r17_2])

    # ---- B.Cu guard, CV_FOLLOW, 0.5 mm, round the same area as the F.Cu ring; open at the south where CV_PORT and
    # PORT_GATE cross. U1.3 and the pads of the node see only the guard on the solder side.
    g_mid = p2b((82.5, 22.46))
    chain(GUARD_NET, "B", 0.5, [pad_xy("U1", "2"), g_mid, p2b((82.5, 18.65)), p2b((85.2, 18.65)), p2b((85.2, 14.6)), p2b((92.7, 14.6)), p2b((92.7, 21.0))])
    chain(GUARD_NET, "B", 0.5, [g_mid, p2b((82.5, 26.4)), p2b((87.2, 26.4))])
    # The open ends of the B.Cu guard are tied to the F.Cu ring, so no end is dangling and both layers carry the same potential.
    via(GUARD_NET, p2b((92.7, 21.0)))
    via(GUARD_NET, p2b((87.2, 26.4)))

    # ---- Decoupling, B.Cu 0805 between the DIP columns, at pins 4 and 11; the ground pads are joined and go to the spine.
    u4, u11 = pad_xy("U1", "4"), pad_xy("U1", "11")
    cp1, cm2 = pad_xy("C_U1P1", "1"), pad_xy("C_U1M1", "2")
    cp2, cm1 = pad_xy("C_U1P1", "2"), pad_xy("C_U1M1", "1")
    chain("P15V", "B", 0.5, [u4, cp1])
    chain("RAW-", "B", 0.5, [u11, cm2])
    chain("GND", "B", 0.6, [cp2, cm1])

    # ---- J_J10: OCT_COM pins 2, 3 and 5 joined by hand, on B.Cu round pin 4 (PORTA_OFF keeps its way out on F.Cu)
    oct2, oct3, oct5 = pad_xy("J_J10", "2"), pad_xy("J_J10", "3"), pad_xy("J_J10", "5")
    chain("OCT_COM", "F", 0.4, [oct2, oct3])
    chain("OCT_COM", "B", 0.4, [oct3, (oct3[0], oct3[1] + 2.0), (oct5[0], oct5[1] + 2.0), oct5])

    pre_connected = {
        real["OCT_COM"]: None,
        real["P15V"]: {("U1", "4"), ("C_U1P1", "1")},
        real["RAW-"]: {("U1", "11"), ("C_U1M1", "2")},
        real["PORT_C"]: None,  # None = finished by hand
        real[GUARD_NET]: {("U1", "1"), ("U1", "2")},
        real["CV_PORT"]: {("Q_TR1", "2"), ("RV_PORT1", "2"), ("RV_PORT1", "3"), ("R17", "1")},
        real["PORT_GATE"]: {("Q_TR1", "3"), ("R17", "2")},
    }

    nets = {}
    for pad in data["pads"]:
        if pad["net"] and not pad["npth"]:
            nets.setdefault(pad["net"], []).append(pad)

    order = [real[n] for n in ORDER if n in real and real[n] in nets]
    order += [n for n in sorted(nets) if n not in order and n != "GND" and not n.startswith("unconnected-")]
    prio_file = WORK / "io-priority.json"
    prio = json.loads(prio_file.read_text()) if prio_file.exists() else []
    first = [n for n in prio if n in nets] + [real[n] for n in FIRST if n in real and real[n] in nets]
    first = list(dict.fromkeys(first))
    seed = os.environ.get("IO_SEED")
    if seed:  # try other net orders; rest of the ordering is shuffled, the fragile short nets keep their place
        rnd = random.Random(int(seed))
        tail = first[6:]
        rnd.shuffle(tail)
        first = first[:6] + tail
    rest = [n for n in order if n not in first]

    failed = []
    # ---- ground spine on B.Cu first: the bottom lane below the header rows
    grid.spine_only_b = True
    rp.B_COST = 1.0
    route_spine(grid, data, real, segments, vias, index)
    grid.spine_only_b = False
    rp.B_COST = B_COST
    protected = (len(segments), len(vias), len(grid.tracks), len(grid.vias))  # hand-drawn copper and the spine stay

    for net in first:
        route_net(grid, net, nets, pre_connected, segments, vias, failed)

    for net in rest:
        route_net(grid, net, nets, pre_connected, segments, vias, failed)

    rip_up_and_retry(grid, nets, pre_connected, segments, vias, failed, protected, random.Random(int(seed or 0)))

    suffix = f"-{seed}" if seed else ""
    (WORK / f"io-routes{suffix}.json").write_text(json.dumps({"segments": segments, "vias": vias}, indent=0))
    print("segments", len(segments), "vias", len(vias), "failed", failed)
    if failed and seed:
        return
    if failed:
        # Nets that failed move to the front of the next attempt (mechanical/power/work/io-priority.json)
        names = [f[0] for f in failed]
        (WORK / "io-priority.json").write_text(json.dumps(list(dict.fromkeys(names + prio))))
        raise SystemExit(1)


RIP_ATTEMPTS = 40


def _sample(a, b, step=0.1):
    n = max(1, int(math.dist(a, b) / step))
    return [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]


def _dist_point_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy or 1.0
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1])


def _rip(grid, net, segments, vias, protected, failed):
    """Remove every routed (not hand-drawn) piece of a net."""
    seg_n, via_n, track_n, gvia_n = protected
    segments[seg_n:] = [s for s in segments[seg_n:] if s["net"] != net]
    vias[via_n:] = [v for v in vias[via_n:] if v["net"] != net]
    grid.tracks[track_n:] = [t for t in grid.tracks[track_n:] if t[0] != net]
    grid.vias[gvia_n:] = [v for v in grid.vias[gvia_n:] if v[0] != net]
    failed[:] = [f for f in failed if f[0] != net]


def _blockers(grid, net, nets, pre_connected, segments, vias, protected):
    """Nets whose routed copper lies on the path this net would take if only hand-drawn copper were in the way."""
    seg_n, via_n, track_n, gvia_n = protected
    saved_tracks, saved_vias = list(grid.tracks[track_n:]), list(grid.vias[gvia_n:])
    saved_segments, saved_seg_vias = list(segments[seg_n:]), list(vias[via_n:])
    grid.tracks[track_n:] = []
    grid.vias[gvia_n:] = []
    segments[seg_n:] = []
    vias[via_n:] = []
    trial = []
    route_net(grid, net, nets, pre_connected, segments, vias, trial)
    new_tracks, new_vias = list(grid.tracks[track_n:]), list(grid.vias[gvia_n:])
    grid.tracks[track_n:] = saved_tracks
    grid.vias[gvia_n:] = saved_vias
    segments[seg_n:] = saved_segments
    vias[via_n:] = saved_seg_vias
    if trial:
        return None
    hit = set()
    for _n, layer, x0, y0, x1, y1, width in new_tracks:
        for point in _sample((x0, y0), (x1, y1)):
            for other in saved_tracks:
                if other[1] == layer and _dist_point_seg(point, other[2:4], other[4:6]) < (width + other[6]) / 2 + rp.CLEAR:
                    hit.add(other[0])
            for other in saved_vias:
                if math.hypot(point[0] - other[1], point[1] - other[2]) < width / 2 + other[3] + rp.CLEAR:
                    hit.add(other[0])
    for _n, x, y, radius in new_vias:
        for other in saved_tracks:
            if _dist_point_seg((x, y), other[2:4], other[4:6]) < radius + other[6] / 2 + rp.CLEAR:
                hit.add(other[0])
        for other in saved_vias:
            if math.hypot(x - other[1], y - other[2]) < radius + other[3] + rp.CLEAR:
                hit.add(other[0])
    hit.discard(net)
    return hit


def rip_up_and_retry(grid, nets, pre_connected, segments, vias, failed, protected, rnd):
    """For a net that found no way: take up the nets on its unobstructed path, route it first, then route them again."""
    for attempt in range(RIP_ATTEMPTS):
        if not failed:
            break
        net = rnd.choice(sorted({f[0] for f in failed}))
        _rip(grid, net, segments, vias, protected, failed)
        blockers = _blockers(grid, net, nets, pre_connected, segments, vias, protected)
        if blockers is None:
            print(f"rip-up {attempt}: {net} has no path even alone")
            route_net(grid, net, nets, pre_connected, segments, vias, failed)
            continue
        for victim in blockers:
            _rip(grid, victim, segments, vias, protected, failed)
        route_net(grid, net, nets, pre_connected, segments, vias, failed)
        victims = sorted(blockers)
        rnd.shuffle(victims)
        for victim in victims:
            route_net(grid, victim, nets, pre_connected, segments, vias, failed)
        print(f"rip-up {attempt}: {net}, took up {len(blockers)} nets, {len(failed)} connections still open", flush=True)


def route_net(grid, net, nets, pre_connected, segments, vias, failed):
    if net in pre_connected and pre_connected[net] is None:
        return
    width = WIDTHS.get(net.lstrip("/"), DEFAULT_WIDTH)
    pads = nets[net]
    connected = pre_connected.get(net) or set()
    tree = []
    for pad in pads:
        if (pad["ref"], pad["number"]) in connected and not pad["smd"]:
            add_pad_cells(grid, pad, tree)
    remaining = [p for p in pads if (p["ref"], p["number"]) not in connected]
    if not tree:
        if not remaining:
            return
        first = remaining.pop(0)
        add_pad_cells(grid, first, tree)
    while remaining:
        cx = sum(t[0] for t in tree) / len(tree) * rp.GRID
        cy = sum(t[1] for t in tree) / len(tree) * rp.GRID
        remaining.sort(key=lambda p: math.hypot(p["x"] - cx, p["y"] - cy))
        target = remaining.pop(0)
        targets = []
        add_pad_cells(grid, target, targets)
        path = route_connection(grid, net, width, tree, targets)
        if path is None:
            print(f"ROUTE FAILED: {net} to {target['ref']}.{target['number']}")
            failed.append((net, target["ref"], target["number"]))
            continue
        segs, new_vias = rp.path_to_segments(grid, net, width, path, None, target)
        start = path[0]
        for pad in pads:
            sx, sy = grid.point(start[0], start[1])
            if (start[0], start[1]) in set(rp.pad_cells(grid, pad)) and (start[2] == 0 or not pad["smd"]):
                if (sx, sy) != (pad["x"], pad["y"]):
                    segs.append(rp._seg(net, width, "F" if start[2] == 0 else "B", pad["x"], pad["y"], sx, sy))
                break
        for s in segs:
            segments.append(s)
            grid.tracks.append((net, 0 if s["layer"] == "F" else 1, s["x0"], s["y0"], s["x1"], s["y1"], width))
        for v2 in new_vias:
            vias.append(v2)
            grid.vias.append((net, v2["x"], v2["y"], rp.VIA_R))
        for i, j, lay, _d in path:
            tree.append((i, j, lay))
        add_pad_cells(grid, target, tree)
        print(f"routed {net:14s} {target['ref']}.{target['number']}: {len(path)} cells, {len(new_vias)} vias")


def add_pad_cells(grid, pad, out):
    for i, j in rp.pad_cells(grid, pad):
        if pad.get("b_smd"):
            out.append((i, j, 1))
            continue
        out.append((i, j, 0))
        if not pad["smd"]:
            out.append((i, j, 1))


def route_spine(grid, data, real, segments, vias, index):
    net = "GND"
    tree = []
    start = index[("J_J13", "10")][0]
    add_pad_cells(grid, start, tree)
    tree = [c for c in tree if c[2] == 1]
    for ref, number in (("C_U1M1", "1"),):
        target_pad = index[(ref, number)][0]
        targets = []
        add_pad_cells(grid, target_pad, targets)
        targets = [c for c in targets if c[2] == 1]
        path = route_connection(grid, net, SPINE_WIDTH, tree, targets)
        if path is None:
            print(f"ROUTE FAILED: spine to {ref}.{number}")
            continue
        segs, new_vias = rp.path_to_segments(grid, net, SPINE_WIDTH, path, None, target_pad)
        assert not new_vias
        # start stub from the pad centre
        first = path[0]
        if tuple(grid.point(first[0], first[1])) != (start["x"], start["y"]) and ref == "C_U1M1":
            sx, sy = grid.point(first[0], first[1])
            segs.append(rp._seg(net, SPINE_WIDTH, "B", start["x"], start["y"], sx, sy))
        for s in segs:
            segments.append(s)
            grid.tracks.append((net, 1, s["x0"], s["y0"], s["x1"], s["y1"], SPINE_WIDTH))
        tree.extend(p[:3] for p in path)
        print("spine to", ref, len(path), "cells")


if __name__ == "__main__":
    main()
