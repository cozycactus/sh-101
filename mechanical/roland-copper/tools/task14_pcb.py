"""Task 14 / 1U panel plan Task 2: build the Intellijel 1U tile PCB (sh101-sw-1u.kicad_pcb) from the tile netlist.

    <KiCad python> tools/task14_pcb.py <tile_dir> <netlist.xml>

A NEW board (the never-Board.Save() rule is for the control board): placed and routed here (hand-planned lanes, not
a maze router), saved with pcbnew.  Geometry (KiCad mm, front view = F side = panel side; y down):
  - panel 28HP (Doepfer width table: 141.90 mm) x 39.65 mm (Intellijel 1U), drawn on Dwgs.User with its four
    rail holes (dia 3.2, 7.5 mm from the left edge, 3.0 mm from the top / bottom edge, right column 25 HP further);
  - PCB 140.0 x 21.6 mm between the case bars, its centre 1.0 mm above the panel centre (spec "Положение в корпусе");
  - SW14 ... SW8 left to right (LOAD, PLAY, DOWN, U&D, UP, HOLD, KEY TRANSP., as on the Roland SW board), pitch
    17.78 mm (3.5 HP), LED D(n+32) 8.8 mm above SW n;
  - J2 (synth J8 cable) and J1 (synth J7 cable): Wurth 61300811121 straight 1x8 headers on B.Cu, pads at x = 132.47
    ... 150.25 and 193.97 ... 211.75, y = 103.9, pin 1 on the left seen from the front;
  - four M3 standoff holes (H1..H4, board only).  H3 / H4 at y = 103: hex standoff (6.35 across corners) on the F
    side, M3 screw head (dia 5.6) on the B side, no copper within 3.5 mm of those two centres.

Routing (2 layers, clearance 0.4, tracks 0.3, bus 0.5, vias 0.6 / 0.3).  The header pins are in full reverse order
against their LEDs and buttons (pin 1 left, its LED / button on the right), so the lanes are stacked so that no two
nets cross on a layer:
  - F.Cu: LED chain links (except the two that pass under H3 / H4), J1.1-J1.3 at the top right, J2.1-J2.3 along the
    top edge and down the corridor left of H3 into three lanes above the buttons, button pin-1 pad pairs;
  - B.Cu: J1.4-J1.8 straight down and into five lanes running left, J2.5 / 7 / 8 along the top edge to the left end,
    J2.6 straight down, button pin-2 bus along y = 117.5, the LED links under H3 / H4 (dipped away from the holes);
  - two vias only: J2.4 and J2.5 change layer once.
"""
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pcbnew

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
KICAD_FP = Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints")
LIBS = {"sh-101": REPO / "lib" / "footprints" / "sh-101.pretty"}

# ---------------------------------------------------------------- geometry
X0, Y0, W, H = 100.0, 100.0, 140.0, 21.6                     # PCB
HP = 5.08
PANEL_HP, PANEL_W, PANEL_H = 28, 141.90, 39.65
PX0, PY0 = X0 + (W - PANEL_W) / 2, Y0 + (H - PANEL_H) / 2 + 1.0  # panel top-left (PCB centre 1.0 mm above panel centre)
RAIL_HOLES = [(PX0 + 7.5 + dx, PY0 + dy) for dx in (0.0, (PANEL_HP - 3) * HP) for dy in (3.0, PANEL_H - 3.0)]
PITCH = 3.5 * HP                                               # 17.78
ORDER = ["SW14", "SW13", "SW12", "SW11", "SW10", "SW9", "SW8"]  # left to right, front view
CX = [X0 + W / 2 + (k - 3) * PITCH for k in range(7)]
CY = Y0 + 15.0                                                 # button body centre
LED_Y = CY - 8.8                                               # B3F courtyard clear
J_Y = 103.9                                                    # header pad row
J2_X, J1_X = 132.47, 193.97                                    # pin 1 (J1 - J2 = 61.5, synth J8.1 -> J7.49)
HOLES = [(104.5, 111.0), (235.5, 111.0), (161.11, 103.0), (178.89, 103.0)]    # H1, H2 (ends), H3, H4 (inner)
TW, BUS_W, VIA_D, VIA_DRILL = 0.3, 0.5, 0.6, 0.3
HEADER_FP = "Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical"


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
    """Straight header on B.Cu, pads along +x with pin 1 on the left seen from the front."""
    fp.SetPosition(vec(0, 0))
    fp.SetOrientationDegrees(0)
    fp.Flip(vec(0, 0), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    for rot in (0, 90, 180, 270):
        fp.SetOrientationDegrees(rot)
        p = pads_xy(fp)
        if abs(p["1"][1] - p["8"][1]) < 1e-6 and p["1"][0] < p["8"][0]:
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


# ---------------------------------------------------------------- routing
def chamfered(pts, c=0.5):
    """Replace every 90-degree corner of a polyline by a 45-degree chamfer of leg c (where both legs are long enough)."""
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        p0, p1, p2 = pts[i - 1], pts[i], pts[i + 1]
        ax, ay, bx, by = p0[0] - p1[0], p0[1] - p1[1], p2[0] - p1[0], p2[1] - p1[1]
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)
        if abs(ax * bx + ay * by) < 1e-6 and la >= 2 * c and lb >= 2 * c:
            out += [(p1[0] + ax / la * c, p1[1] + ay / la * c), (p1[0] + bx / lb * c, p1[1] + by / lb * c)]
        else:
            out.append(p1)
    out.append(pts[-1])
    return out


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
        assert comps[j]["fp"] == HEADER_FP, comps[j]["fp"]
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
        fp.Reference().SetVisible(False)
        board.Add(fp)

    # silk: reference texts where they touch nothing, pin-1 marks on both sides, labels on the back
    set_silk(board, fps)

    # outline, panel drawing
    add_rect(board, pcbnew.Edge_Cuts, X0, Y0, X0 + W, Y0 + H)
    add_rect(board, pcbnew.Dwgs_User, PX0, PY0, PX0 + PANEL_W, PY0 + PANEL_H)
    for c in RAIL_HOLES:
        add_circle(board, pcbnew.Dwgs_User, c, 1.6)
    add_text(board, pcbnew.Dwgs_User, (PX0 + 12, PY0 + 1.6), "Intellijel 1U panel 28HP 141.90 x 39.65 mm, rail holes "
             "dia 3.2 (intellijel.com/support/1u-technical-specifications/)", 1.0, justify_left=True)

    def net_of(ref, pin):
        return fps[ref].FindPadByNumber(str(pin)).GetNetname()

    def pad(ref, pin):
        """Position of the first pad with that number, in mm."""
        return sorted((pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y))
                      for p in fps[ref].Pads() if p.GetNumber() == str(pin))[0]

    def track(ref, pin, layer, pts, w=TW, chamfer=True):
        p = chamfered(pts) if chamfer else pts
        for a, b in zip(p, p[1:]):
            add_track(board, netinfo[net_of(ref, pin)], layer, a, b, w)

    F, B = pcbnew.F_Cu, pcbnew.B_Cu
    led_k = lambda n: pad(f"D{n}", 1)       # cathode (left pad)
    led_a = lambda n: pad(f"D{n}", 2)       # anode (right pad)
    sw_l = lambda sw: (min(x for x, _ in pads_of(fps[sw], "1")), 112.5)
    sw_r = lambda sw: (max(x for x, _ in pads_of(fps[sw], "1")), 112.5)
    j1 = lambda k: pad("J1", k)
    j2 = lambda k: pad("J2", k)
    # lanes
    TOP = [100.8, 101.5, 102.2]             # along the top edge, above the header pads
    Y1 = [107.65, 108.4, 109.15]            # above the buttons (LED pads above, the buttons' NPTH pegs below)
    Y_T2 = [114.6, 115.5]                   # between the two button pad rows (B.Cu)
    Y_F2 = 114.75                           # between the two button pad rows (F.Cu, J2.4)

    # ---- LED chain: D(n).K -- D(n+1).A along the LED row; the two links past H3 / H4 run on B.Cu, dipped away
    for n in range(40, 46):
        a, b = led_k(n), led_a(n + 1)
        if n in (42, 43):                   # passes H4 (n = 42) / H3 (n = 43)
            y = LED_Y + 0.5
            track(f"D{n}", 1, B, [a, (a[0] - 0.5, y), (b[0] + 0.5, y), b], chamfer=False)
        else:
            track(f"D{n}", 1, F, [a, b])
    # ---- button pin-1 pad pairs (F.Cu), pin-2 bus (B.Cu, straight through all 14 pads)
    for sw in ORDER:
        track(sw, 1, F, [sw_l(sw), sw_r(sw)])
    track(ORDER[0], 2, B, [(sw_l(ORDER[0])[0], 117.5), (sw_r(ORDER[-1])[0], 117.5)], BUS_W)

    # ---- J1: LED lines
    # J1.1, J1.2 go up and right along the top edge (F.Cu); J1.3 drops straight onto its chain link
    track("J1", 1, F, [j1(1), (j1(1)[0], TOP[1]), (led_a(40)[0], TOP[1]), led_a(40)])
    drop = X0 + W / 2 + 2.5 * PITCH                       # gap column between D40 and D41 (214.45)
    track("J1", 2, F, [j1(2), (j1(2)[0], TOP[2]), (drop, TOP[2]), (drop, LED_Y)])
    track("J1", 3, F, [j1(3), (j1(3)[0], LED_Y)], chamfer=False)
    # J1.4 .. J1.8 go down and left (B.Cu), each lane under the previous one
    x4 = j1(4)[0]
    track("J1", 4, B, [j1(4), (x4, Y1[0]), (led_k(42)[0], Y1[0]), led_k(42)])
    track("J1", 5, B, [j1(5), (203.0, 104.5), (202.6, 105.0), (202.6, Y1[1]), (led_k(43)[0], Y1[1]), led_k(43)])
    track("J1", 6, B, [j1(6), (208.3, j1(6)[1] + (208.3 - j1(6)[0])), (208.3, Y1[2]), (led_k(44)[0], Y1[2]), led_k(44)])
    track("J1", 7, B, [j1(7), (209.05, j1(7)[1] + 0.16), (209.05, Y_T2[0]), (133.0, Y_T2[0]), (133.0, led_k(45)[1] + 0.4),
                       led_k(45)], chamfer=True)
    x8 = 213.9
    track("J1", 8, B, [j1(8), (x8, j1(8)[1] + (x8 - j1(8)[0])), (x8, Y_T2[1]), (115.2, Y_T2[1]), (115.2, led_k(46)[1] + 0.4),
                       led_k(46)], chamfer=True)

    # ---- J2: switch lines
    # J2.1 .. J2.3 go up, right along the top edge, down the corridor left of H3 and into the lanes above the buttons
    # (F.Cu; the outer lane on top goes furthest)
    for k, sw, col in ((1, "SW8", 156.6), (2, "SW9", 155.85), (3, "SW10", 155.1)):
        top = TOP[k - 1]
        y1 = Y1[k - 1]
        x1 = sw_l(sw)[0]
        track("J2", k, F, [j2(k), (j2(k)[0], top), (col, top), (col, y1), (x1, y1), (x1, 112.5)])
    # J2.4 -> SW11.1: B.Cu down to the gap column between SW13 and SW12, one via, F.Cu to the left pad of SW11
    via4 = (X0 + W / 2 - 1.5 * PITCH, 113.45)             # 143.33
    x4, y4 = j2(4)
    x = via4[0]
    track("J2", 4, B, [(x4, y4), (x4, 106.14), (x, 106.14 + (x - x4)), via4], chamfer=False)
    add_via(board, netinfo[net_of("J2", 4)], via4)
    track("J2", 4, F, [via4, (x, Y_F2), (sw_l("SW11")[0], Y_F2), (sw_l("SW11")[0], 112.5)])
    # J2.5 (common): up, left along the top edge (B.Cu), one via, F.Cu to the left pin-2 pad of SW13
    p5 = j2(5)
    via5 = (130.3, 114.45)
    track("J2", 5, B, [p5, (p5[0], TOP[2]), (130.3, TOP[2]), via5])
    add_via(board, netinfo[net_of("J2", 5)], via5)
    tgt = (sw_l("SW13")[0], 117.5)
    track("J2", 5, F, [via5, (tgt[0], via5[1] + (via5[0] - tgt[0])), tgt], chamfer=False)
    # J2.6: straight down to the left pad of SW12 (B.Cu)
    s6 = sw_l("SW12")
    track("J2", 6, B, [j2(6), (j2(6)[0], s6[1] - (s6[0] - j2(6)[0])), s6], chamfer=False)
    # J2.7, J2.8: up, left along the top edge (B.Cu) to SW13 / SW14 left and right pads
    s7 = sw_l("SW13")
    track("J2", 7, B, [j2(7), (j2(7)[0], TOP[1]), (s7[0], TOP[1]), s7])
    s8 = sw_r("SW14")
    track("J2", 8, B, [j2(8), (j2(8)[0], TOP[0]), (s8[0], TOP[0]), s8])
    pcbnew.SaveBoard(str(pcb_path), board)


def pads_of(fp, num):
    return [(pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)) for p in fp.Pads() if p.GetNumber() == num]


def set_text(fp_text, at, layer=None, size=1.0, mirror=None, visible=True):
    fp_text.SetPosition(vec(*at))
    fp_text.SetTextAngleDegrees(0)
    if layer is not None:
        fp_text.SetLayer(layer)
    fp_text.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    fp_text.SetTextThickness(mm(size * 0.15))
    if mirror is not None:
        fp_text.SetMirrored(mirror)
    fp_text.SetVisible(visible)


def clip_silk_to_pads(fp, centres, r):
    """Cut the footprint's silk segments (world coordinates) where they come closer than r to the given points; a
    stock outline may run up to another footprint's pad.  Keeps the runs that are at least 0.3 mm long."""
    for g in list(fp.GraphicalItems()):
        if g.GetLayer() not in (pcbnew.F_SilkS, pcbnew.B_SilkS) or g.GetShape() != pcbnew.SHAPE_T_SEGMENT:
            continue
        a = pcbnew.ToMM(g.GetStart().x), pcbnew.ToMM(g.GetStart().y)
        b = pcbnew.ToMM(g.GetEnd().x), pcbnew.ToMM(g.GetEnd().y)
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        step = 0.02
        n = int(L / step) + 1
        pts = [(a[0] + (b[0] - a[0]) * i / (n - 1), a[1] + (b[1] - a[1]) * i / (n - 1)) for i in range(n)]
        ok = [all(math.hypot(q[0] - cx, q[1] - cy) >= r for cx, cy in centres) for q in pts]
        if all(ok):
            continue
        runs, start = [], None
        for i, flag in enumerate(ok + [False]):
            if flag and start is None:
                start = i
            elif not flag and start is not None:
                runs.append((start, i - 1))
                start = None
        for i0, i1 in runs:
            if (i1 - i0) * step < 0.3:
                continue
            h = pcbnew.PCB_SHAPE(fp)
            h.SetShape(pcbnew.SHAPE_T_SEGMENT)
            h.SetLayer(g.GetLayer())
            h.SetWidth(g.GetWidth())
            h.SetStart(vec(*pts[i0]))
            h.SetEnd(vec(*pts[i1]))
            fp.Add(h)
        fp.Remove(g)


def set_silk(board, fps):
    F, B = pcbnew.F_SilkS, pcbnew.B_SilkS
    # the stock header outline runs up to the LED pads on the other side of the board: cut it there
    leds = [(pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y))
            for d in range(40, 47) for p in fps[f"D{d}"].Pads()]
    for j in ("J1", "J2"):
        clip_silk_to_pads(fps[j], leds, 1.45)
    for k, sw in enumerate(ORDER):
        set_text(fps[sw].Reference(), (CX[k], CY + 0.6))
        set_text(fps[led_of(sw)].Reference(), (CX[k], LED_Y + 1.9), size=0.8)
    for j, x in (("J2", J2_X), ("J1", J1_X)):
        c = x + 3.5 * 2.54
        set_text(fps[j].Reference(), (c, J_Y + 2.3), layer=B, mirror=True, visible=False)
        add_text(board, B, (x - 1.85, J_Y + 0.05), "1", 0.8, mirror=True)
        add_text(board, F, (x - 2.3, J_Y), "1", 0.8)
        label = "J1 к synth J7" if j == "J1" else "J2 к synth J8"
        # J2's label sits below the header: the three top-edge lanes run above it on B.Cu
        add_text(board, B, (c, 101.45) if j == "J1" else (c, 107.9), label, 0.9, mirror=True)
    add_text(board, B, (226.0, 103.4), "SH-101 SW tile, 1U 28HP, Rev A", 0.9, mirror=True)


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
    build(tile, net)
    set_rules(tile)
