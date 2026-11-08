"""Task 14: build the Intellijel 1U tile PCB (sh101-sw-1u.kicad_pcb) from the tile schematic's netlist.

    <KiCad python> tools/task14_pcb.py <tile_dir> <netlist.xml>

A NEW board (the never-Board.Save() rule is for the control board): placed, pre-routed and maze-routed here, saved
with pcbnew.  Geometry (KiCad mm, front view = F side = panel side; y down):
  - panel 28HP (Doepfer width table: 141.90 mm) x 39.65 mm (Intellijel 1U), drawn on Dwgs.User with its four
    rail holes (dia 3.2, 7.5 mm from the left edge, 3.0 mm from the top / bottom edge, right column 25 HP further);
  - PCB 140.0 x 22.0 mm, centred on the panel (Intellijel: 22.5 mm PCB space between the 1U rails);
  - SW14 ... SW8 left to right (LOAD, PLAY, DOWN, U&D, UP, HOLD, KEY TRANSP., as on the Roland SW board), pitch
    17.78 mm (3.5 HP), LED D(n+32) 8.8 mm above SW n;
  - J2 (synth J8 cable) and J1 (synth J7 cable): Wurth 61300811021 right-angle 1x8 headers on B.Cu at the top edge,
    pins pointing up (towards the 3U row), pin 1 on the left seen from the front; J1 pin 1 is 61.5 mm right of
    J2 pin 1, the same spacing as synth J8.1 -> J7.49, so both cables hang straight and parallel;
  - two M3 holes (H1, H2, board only) for standoffs to the panel.
Rules: 2 layers, clearance 0.4 mm, tracks 0.3 mm (bus 0.5 mm), vias 0.6 / 0.3 mm.
"""
import heapq
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pcbnew

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
KICAD_FP = Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints")
LIBS = {"sh-101": REPO / "lib" / "footprints" / "sh-101.pretty"}

# ---------------------------------------------------------------- geometry
X0, Y0, W, H = 100.0, 100.0, 140.0, 22.0                     # PCB
HP = 5.08
PANEL_HP, PANEL_W, PANEL_H = 28, 141.90, 39.65
PX0, PY0 = X0 + (W - PANEL_W) / 2, Y0 + (H - PANEL_H) / 2      # panel top-left
RAIL_HOLES = [(PX0 + 7.5 + dx, PY0 + dy) for dx in (0.0, (PANEL_HP - 3) * HP) for dy in (3.0, PANEL_H - 3.0)]
PITCH = 3.5 * HP                                               # 17.78
ORDER = ["SW14", "SW13", "SW12", "SW11", "SW10", "SW9", "SW8"]  # left to right, front view
CX = [X0 + W / 2 + (k - 3) * PITCH for k in range(7)]
CY = Y0 + 15.0                                                 # button body centre
LED_Y = CY - 8.8                                               # B3F courtyard clear
J_Y = Y0 + 3.9                                                 # header pad row
J2_X = X0 + W / 2 - (61.5 + 7 * 2.54) / 2                      # J2 pin 1
J1_X = J2_X + 61.5                                             # J1 pin 1 (synth J8.1 -> J7.49 spacing)
HOLES = [(X0 + 4.5, Y0 + H / 2), (X0 + W - 4.5, Y0 + H / 2)]
TW, BUS_W, VIA_D, VIA_DRILL, CLR = 0.3, 0.5, 0.6, 0.3, 0.4


def led_of(sw):
    return f"D{int(sw[2:]) + 32}"


# ---------------------------------------------------------------- board helpers
def mm(v):
    return pcbnew.FromMM(v)


def vec(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def load_fp(fpid):
    lib, name = fpid.split(":")
    path = LIBS.get(lib, KICAD_FP / f"{lib}.pretty")
    fp = pcbnew.FootprintLoad(str(path), name)
    if fp is None:
        raise SystemExit(f"footprint not found: {fpid}")
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def pads_xy(fp):
    return {p.GetNumber(): (pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y))
            for p in fp.Pads() if p.GetNumber()}


def place_header(fp, x, y):
    """B.Cu, pads along +x with pin 1 on the left, body and pins towards -y (up)."""
    fp.SetPosition(vec(0, 0))
    fp.SetOrientationDegrees(0)
    fp.Flip(vec(0, 0), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    for rot in (0, 90, 180, 270):
        fp.SetOrientationDegrees(rot)
        p = pads_xy(fp)
        ys = [pcbnew.ToMM(v) for g in fp.GraphicalItems() if g.GetLayer() == pcbnew.B_CrtYd
              for v in (g.GetBoundingBox().GetTop(), g.GetBoundingBox().GetBottom())]
        cy = (min(ys) + max(ys)) / 2
        if abs(p["1"][1] - p["8"][1]) < 1e-6 and p["1"][0] < p["8"][0] and cy < p["1"][1]:
            break
    else:
        raise SystemExit("no header orientation found")
    dx, dy = x - p["1"][0], y - p["1"][1]
    fp.SetPosition(vec(dx, dy))


def add_track(board, net, layer, a, b, w=TW):
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(vec(*a))
    t.SetEnd(vec(*b))
    t.SetWidth(mm(w))
    t.SetLayer(layer)
    t.SetNet(net)
    board.Add(t)


def add_via(board, net, at):
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(vec(*at))
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    v.SetDrill(mm(VIA_DRILL))
    v.SetWidth(mm(VIA_D))
    v.SetNet(net)
    board.Add(v)


def add_line(board, layer, a, b, w=0.1):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(vec(*a))
    s.SetEnd(vec(*b))
    s.SetLayer(layer)
    s.SetWidth(mm(w))
    board.Add(s)


def add_rect(board, layer, x0, y0, x1, y1, w=0.1):
    for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        add_line(board, layer, a, b, w)


def add_circle(board, layer, c, r, w=0.1):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_CIRCLE)
    s.SetCenter(vec(*c))
    s.SetEnd(vec(c[0] + r, c[1]))
    s.SetLayer(layer)
    s.SetWidth(mm(w))
    board.Add(s)


def add_text(board, layer, at, txt, size=1.0, mirror=False, justify_left=False):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(txt)
    t.SetPosition(vec(*at))
    t.SetLayer(layer)
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(size * 0.15))
    if mirror:
        t.SetMirrored(True)
    if justify_left:
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
    board.Add(t)


# ---------------------------------------------------------------- maze router (0.1 mm grid, 2 layers)
G = 0.1
NX, NY = int(round(W / G)) + 1, int(round(H / G)) + 1
FREE, HARD = -1, -2
INFL = CLR + TW / 2 + 0.05                         # pad / copper edge -> other net's track centreline
DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]


class Grid:
    def __init__(self):
        self.own = np.full((2, NX, NY), FREE, dtype=np.int32)
        xs = X0 + np.arange(NX) * G
        ys = Y0 + np.arange(NY) * G
        self.X, self.Y = np.meshgrid(xs, ys, indexing="ij")

    def ij(self, x, y):
        return int(round((x - X0) / G)), int(round((y - Y0) / G))

    def xy(self, i, j):
        return round(X0 + i * G, 4), round(Y0 + j * G, 4)

    def _mark(self, layers, mask, net):
        for l in layers:
            o = self.own[l]
            if net == HARD:
                o[mask] = HARD
            else:
                o[mask & (o == FREE)] = net
                o[mask & (o != net) & (o != FREE)] = HARD

    def dist_rect(self, cx, cy, hw, hh):
        dx = np.maximum(np.abs(self.X - cx) - hw, 0)
        dy = np.maximum(np.abs(self.Y - cy) - hh, 0)
        return np.hypot(dx, dy)

    def dist_seg(self, a, b):
        ax, ay = a
        bx, by = b
        vx, vy = bx - ax, by - ay
        L2 = vx * vx + vy * vy
        t = np.clip(((self.X - ax) * vx + (self.Y - ay) * vy) / L2, 0, 1) if L2 > 0 else 0
        return np.hypot(self.X - (ax + t * vx), self.Y - (ay + t * vy))

    def pad(self, cx, cy, hw, hh, net):
        self._mark((0, 1), self.dist_rect(cx, cy, hw, hh) <= INFL, net)

    def hole(self, cx, cy, r):
        self._mark((0, 1), np.hypot(self.X - cx, self.Y - cy) <= r, HARD)

    def seg(self, l, a, b, w, net):
        self._mark((l,), self.dist_seg(a, b) <= w / 2 + INFL, net)

    def via(self, at, net):
        self._mark((0, 1), np.hypot(self.X - at[0], self.Y - at[1]) <= VIA_D / 2 + INFL, net)

    def edge(self):
        m = ((self.X - X0) < 0.5 + TW / 2 + 0.05) | ((X0 + W - self.X) < 0.5 + TW / 2 + 0.05) | \
            ((self.Y - Y0) < 0.5 + TW / 2 + 0.05) | ((Y0 + H - self.Y) < 0.5 + TW / 2 + 0.05)
        self._mark((0, 1), m, HARD)


def astar(grid, net, sources, targets, pref):
    """sources / targets: sets of (l, i, j).  pref[l] = 'h' or 'v': the layer's preferred direction."""
    own = grid.own
    ok = (own == FREE) | (own == net)
    vr = int(math.ceil((VIA_D / 2 - TW / 2 + 0.05) / G))
    tl = np.array(sorted(targets))
    imin, imax, jmin, jmax = tl[:, 1].min(), tl[:, 1].max(), tl[:, 2].min(), tl[:, 2].max()

    def hfun(i, j):
        dx = max(0, imin - i, i - imax)
        dy = max(0, jmin - j, j - jmax)
        return (max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy))

    def via_ok(i, j):
        if i - vr < 0 or j - vr < 0 or i + vr >= NX or j + vr >= NY:
            return False
        return bool(ok[:, i - vr:i + vr + 1, j - vr:j + vr + 1].all())

    best = {}
    heap = []
    for s in sources:
        st = (s[0], s[1], s[2], 8)
        best[st] = 0.0
        heapq.heappush(heap, (hfun(s[1], s[2]), 0.0, st, None))
    parent = {}
    while heap:
        f, g, st, par = heapq.heappop(heap)
        if best.get(st, 1e18) < g:
            continue
        if st in parent:
            continue
        parent[st] = par
        l, i, j, d = st
        if (l, i, j) in targets:
            path = []
            while st is not None:
                path.append(st[:3])
                st = parent[st]
            return path[::-1]
        for nd, (di, dj) in enumerate(DIRS):
            ni, nj = i + di, j + dj
            if not (0 <= ni < NX and 0 <= nj < NY) or not ok[l, ni, nj]:
                continue
            step = math.sqrt(2) if di and dj else 1.0
            if di and dj:
                step *= 1.3
            elif (pref[l] == "h" and dj) or (pref[l] == "v" and di):
                step *= 1.6
            turn = 0.0
            if d != 8 and d != nd:
                a = min((nd - d) % 8, (d - nd) % 8)
                turn = {1: 1.0, 2: 6.0}.get(a, 1e6)
            ng = g + step + turn
            ns = (l, ni, nj, nd)
            if ng < best.get(ns, 1e18):
                best[ns] = ng
                heapq.heappush(heap, (ng + hfun(ni, nj), ng, ns, st))
        ol = 1 - l
        ns = (ol, i, j, 8)
        if ok[ol, i, j] and via_ok(i, j):
            ng = g + 25.0
            if ng < best.get(ns, 1e18):
                best[ns] = ng
                heapq.heappush(heap, (ng + hfun(i, j), ng, ns, st))
    return None


def path_to_items(grid, path):
    """[(l, i, j)] -> segments [(l, a, b)] and vias [xy] (collinear runs merged)."""
    segs, vias = [], []
    run = [path[0]]
    for p in path[1:]:
        q = run[-1]
        if p[0] != q[0]:
            if len(run) > 1:
                segs.append((q[0], grid.xy(*run[0][1:]), grid.xy(*q[1:])))
            vias.append(grid.xy(*q[1:]))
            run = [p]
            continue
        if len(run) > 1:
            d0 = (run[1][1] - run[0][1], run[1][2] - run[0][2])
            d1 = (p[1] - q[1], p[2] - q[2])
            if d0 != d1:
                segs.append((q[0], grid.xy(*run[0][1:]), grid.xy(*q[1:])))
                run = [q]
        run.append(p)
    if len(run) > 1:
        segs.append((run[0][0], grid.xy(*run[0][1:]), grid.xy(*run[-1][1:])))
    return segs, vias


# ---------------------------------------------------------------- build
def build(tile_dir, netlist):
    root = ET.parse(netlist).getroot()
    comps = {}
    for c in root.iter("comp"):
        fields = {f.get("name"): (f.text or "") for f in c.iter("field")}
        comps[c.get("ref")] = {"value": c.findtext("value"), "fp": c.findtext("footprint"),
                               "uuid": c.find("tstamps").text.split()[0] if c.find("tstamps") is not None
                               else c.find("tstamp").text, "fields": fields}
    nets = {}
    for n in root.iter("net"):
        nets[n.get("name")] = [(x.get("ref"), x.get("pin")) for x in n.iter("node")]

    pcb_path = Path(tile_dir) / "sh101-sw-1u.kicad_pcb"
    board = pcbnew.NewBoard(str(pcb_path))
    ds = board.GetDesignSettings()
    ds.SetCopperLayerCount(2)

    netinfo = {}
    for name in sorted(nets):
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        netinfo[name] = ni
    pin_net = {(r, p): name for name, nodes in nets.items() for r, p in nodes}

    fps = {}
    for ref, c in sorted(comps.items()):
        fp = load_fp(c["fp"])
        fp.SetReference(ref)
        fp.SetValue(c["value"])
        fp.SetPath(pcbnew.KIID_PATH("/" + c["uuid"]))
        fp.SetSheetname("/")
        fp.SetSheetfile("sh101-sw-1u.kicad_sch")
        for fname, fval in c["fields"].items():
            if fname not in ("Reference", "Value", "Footprint"):
                fp.SetField(fname, fval)
                fp.GetField(fname).SetVisible(False)
        board.Add(fp)
        fps[ref] = fp
    # placement
    for k, sw in enumerate(ORDER):
        fps[sw].SetPosition(vec(CX[k] - 6.25, CY - 2.5))
        d = led_of(sw)
        fps[d].SetPosition(vec(CX[k] - 1.27, LED_Y))
    for j in ("J1", "J2"):
        assert comps[j]["fp"] == "sh-101:PinHeader_1x08_P2.54mm_Horizontal_Mirror", comps[j]["fp"]
    place_header(fps["J2"], J2_X, J_Y)
    place_header(fps["J1"], J1_X, J_Y)
    for fp in fps.values():
        for p in fp.Pads():
            key = (fp.GetReference(), p.GetNumber())
            if key in pin_net:
                p.SetNet(netinfo[pin_net[key]])
    for k, (x, y) in enumerate(HOLES):
        fp = load_fp("MountingHole:MountingHole_3.2mm_M3")
        fp.SetReference(f"H{k + 1}")
        fp.SetValue("M3 standoff to the 1U panel")
        fp.SetAttributes(pcbnew.FP_BOARD_ONLY | pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_EXCLUDE_FROM_POS_FILES)
        fp.SetPosition(vec(x, y))
        board.Add(fp)

    # outline, panel drawing, notes
    add_rect(board, pcbnew.Edge_Cuts, X0, Y0, X0 + W, Y0 + H)
    add_rect(board, pcbnew.Dwgs_User, PX0, PY0, PX0 + PANEL_W, PY0 + PANEL_H)
    for c in RAIL_HOLES:
        add_circle(board, pcbnew.Dwgs_User, c, 1.6)
    add_text(board, pcbnew.Dwgs_User, (PX0 + 12, PY0 + 1.6), "Intellijel 1U panel 28HP 141.90 x 39.65 mm, rail holes "
             "dia 3.2 (intellijel.com/support/1u-technical-specifications/)", 1.0, justify_left=True)
    add_text(board, pcbnew.B_SilkS, (J2_X + 8.89, Y0 + 1.6), "J2 > synth J8 (1-8)", 0.9, mirror=True)
    add_text(board, pcbnew.B_SilkS, (J1_X + 8.89, Y0 + 1.6), "J1 > synth J7 (49-56)", 0.9, mirror=True)
    add_text(board, pcbnew.B_SilkS, (X0 + W / 2, Y0 + H - 1.0), "SH-101 SW tile, Intellijel 1U 28HP, Rev A", 0.9,
             mirror=True)

    # ---- pre-routed copper
    grid = Grid()
    grid.edge()
    for x, y in HOLES:
        grid.hole(x, y, 3.5)
    copper = {}                                   # net -> set of (l, i, j) on its copper (targets)

    def own_pad_cells(p, net):
        x, y = pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)
        sz = p.GetSize(pcbnew.F_Cu) if hasattr(p, "GetSize") else p.GetSize()
        hw, hh = pcbnew.ToMM(sz.x) / 2, pcbnew.ToMM(sz.y) / 2
        if p.GetShape(pcbnew.F_Cu) == pcbnew.PAD_SHAPE_CIRCLE:
            inside = np.hypot(grid.X - x, grid.Y - y) <= hw - 0.15
        else:
            inside = grid.dist_rect(x, y, hw - 0.15, hh - 0.15) <= 0
        cells = {(l, int(i), int(j)) for l in (0, 1) for i, j in zip(*np.nonzero(inside))}
        copper.setdefault(net, set()).update(cells)
        return x, y, hw, hh, p.GetShape(pcbnew.F_Cu) == pcbnew.PAD_SHAPE_CIRCLE

    netid = {name: k for k, name in enumerate(sorted(nets))}
    pad_geo = {}
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                x, y = pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)
                grid.hole(x, y, pcbnew.ToMM(p.GetDrillSize().x) / 2 + 0.25 + TW / 2 + 0.05)
                continue
            name = p.GetNetname()
            if not name:
                continue
            x, y, hw, hh, circ = own_pad_cells(p, name)
            pad_geo[(fp.GetReference(), p.GetNumber(), round(x, 3))] = (x, y)
            if circ:
                grid._mark((0, 1), np.hypot(grid.X - x, grid.Y - y) <= hw + INFL, netid[name])
            else:
                grid.pad(x, y, hw, hh, netid[name])

    def pre(net_name, l, a, b, w=TW):
        add_track(board, netinfo[net_name], pcbnew.F_Cu if l == 0 else pcbnew.B_Cu, a, b, w)
        grid.seg(l, a, b, w, netid[net_name])
        m = grid.dist_seg(a, b) <= 0.05
        copper[net_name].update((l, int(i), int(j)) for i, j in zip(*np.nonzero(m)))

    def padxy(ref, num):
        return sorted((pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y))
                      for p in fps[ref].Pads() if p.GetNumber() == num)

    # LED chain links (F.Cu, along the LED row): D(n).K -- D(n+1).A
    for n in range(40, 46):
        a = padxy(f"D{n}", "1")[0]
        b = padxy(f"D{n + 1}", "2")[0]
        pre(fps[f"D{n}"].FindPadByNumber("1").GetNetname(), 0, a, b)
    # switch pin-1 pad pairs (F.Cu), pin-2 pads to the common bus (B.Cu)
    bus_y = Y0 + 21.0
    common = fps["SW8"].FindPadByNumber("2").GetNetname()
    for sw in ORDER:
        p1 = padxy(sw, "1")
        pre(fps[sw].FindPadByNumber("1").GetNetname(), 0, p1[0], p1[1])
        for x, y in padxy(sw, "2"):
            pre(common, 1, (x, y), (x, bus_y), BUS_W)
    xs = [x for sw in ORDER for x, _ in padxy(sw, "2")]
    pre(common, 1, (min(xs), bus_y), (max(xs), bus_y), BUS_W)

    # ---- maze-route each header pin to its net
    pref = {0: "h", 1: "v"}
    jobs = []
    for ref in ("J1", "J2"):
        for k in range(1, 9):
            p = fps[ref].FindPadByNumber(str(k))
            jobs.append((p.GetNetname(), p))
    # longest first
    def span(job):
        name, p = job
        tx = [grid.xy(i, j)[0] for _, i, j in copper[name]]
        px = pcbnew.ToMM(p.GetPosition().x)
        return -min(abs(px - t) for t in tx)
    jobs.sort(key=span)
    failed = []
    for name, p in jobs:
        px, py = pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)
        pi, pj = grid.ij(px, py)
        src = {c for c in copper[name] if abs(c[1] - pi) <= 8 and abs(c[2] - pj) <= 8}
        tgt = copper[name] - src
        path = astar(grid, netid[name], src, tgt, pref)
        if path is None:
            failed.append(name)
            continue
        segs, vias = path_to_items(grid, path)
        first = path[0]
        start_xy = grid.xy(first[1], first[2])
        if math.hypot(start_xy[0] - px, start_xy[1] - py) > 1e-6:
            segs.insert(0, (first[0], (px, py), start_xy))
        for l, a, b in segs:
            pre(name, l, a, b)
        for v in vias:
            add_via(board, netinfo[name], v)
            grid.via(v, netid[name])
    pcbnew.SaveBoard(str(pcb_path), board)
    return failed


def set_rules(tile_dir):
    """Default net class: clearance 0.4 mm, track 0.3 mm (brief step 2), text-level edit of the .kicad_pro."""
    pro = Path(tile_dir) / "sh101-sw-1u.kicad_pro"
    t = pro.read_text()
    i = t.index('"net_settings"')
    j = t.index('"name": "Default"', i)
    k = t.index("}", j)
    blk = t[i:k]
    blk2 = re.sub(r'("clearance": )[0-9.]+', r"\g<1>0.4", blk, count=1)
    blk2 = re.sub(r'("track_width": )[0-9.]+', r"\g<1>0.3", blk2, count=1)
    pro.write_text(t[:i] + blk2 + t[k:])


if __name__ == "__main__":
    tile, net = sys.argv[1], sys.argv[2]
    failed = build(tile, net)
    set_rules(tile)
    print("routing failed:", failed if failed else "none")
