"""Pilot step 4: geom.json -> a new KiCad 10 board (pilot only; never used on a working board).

Usage: KiCad python build_pcb.py <out dir>
Writes <out>/pilot.kicad_pcb: B.Cu arcs/segments, one-pad footprints at the drill holes (teardrops enabled on
each pad), smoothed pours as zones, own curved teardrop zones at every track end on a pad, Edge.Cuts around
the window.  Nets: one per copper component of the drawing (the pilot has no schematic).
The teardrop zones are marked as KiCad teardrop areas by a text edit after saving (the TEARDROP_TYPE enum is
not exposed to Python in 10.0.7), so KiCad treats them as teardrops.
"""
import json
import math
import pathlib
import re
import sys

import numpy as np
import pcbnew

OFF = (20.0, 20.0)                  # mm of window pixel (0, 0)
PAD_D, PAD_D_DIP, DRILL = 2.0, 1.6, 0.8
TD_LEN = 0.9                        # mm beyond the pad edge where the teardrop meets the track
TD_PAD_W = 0.75                     # teardrop width at the pad centre, x pad diameter
CLEAR = 0.2


def mm(v):
    return pcbnew.FromMM(float(v))


def P(xy, s):
    return pcbnew.VECTOR2I(mm(OFF[0] + xy[0] * s), mm(OFF[1] + xy[1] * s))


def arc_pts(p, k=16):
    a, m, b = (np.array(p[x]) for x in ("start", "mid", "end"))
    ax, ay = a; bx, by = m; cx, cy = b
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax**2 + ay**2) * (by - cy) + (bx**2 + by**2) * (cy - ay) + (cx**2 + cy**2) * (ay - by)) / d
    uy = ((ax**2 + ay**2) * (cx - bx) + (bx**2 + by**2) * (ax - cx) + (cx**2 + cy**2) * (bx - ax)) / d
    c = np.array([ux, uy]); r = np.hypot(*(a - c))
    t0, tm, t1 = (math.atan2(q[1] - uy, q[0] - ux) for q in (a, m, b))
    s1, sm = (t1 - t0) % (2 * math.pi), (tm - t0) % (2 * math.pi)
    sweep = s1 if sm <= s1 else s1 - 2 * math.pi
    ang = t0 + np.linspace(0, sweep, k)
    return c + r * np.c_[np.cos(ang), np.sin(ang)]


def polyline(t):
    out = []
    for p in t["pieces"]:
        q = np.array([p["start"], p["end"]]) if p["type"] == "seg" else arc_pts(p)
        out.append(q if not out else q[1:])
    return np.concatenate(out)


def teardrop(center, pts_from_pad, pad_r, w):
    """Curved teardrop polygon (mm) from a pad of radius pad_r at center along the track polyline (mm, starting
    at/near the pad)."""
    c = np.asarray(center)
    d = np.hypot(*(pts_from_pad - c).T)
    L = pad_r + TD_LEN
    i = int(np.argmax(d >= L)) if np.any(d >= L) else len(d) - 1
    q = pts_from_pad[i]
    u = q - c
    n0 = np.hypot(*u)
    if n0 < pad_r * 0.8:
        return None
    u = u / n0
    nrm = np.array([-u[1], u[0]])
    hw_pad = TD_PAD_W * pad_r
    a1, a2 = q + nrm * w / 2, q - nrm * w / 2
    b1, b2 = c + nrm * hw_pad, c - nrm * hw_pad
    def bez(p0, p1, ctrl, k=10):
        t = np.linspace(0, 1, k)[:, None]
        return (1 - t) ** 2 * p0 + 2 * (1 - t) * t * ctrl + t ** 2 * p1
    # concave sides: the control point sits near the track line, so the flare hugs the track then opens
    ctrl1 = c + u * (0.55 * n0) + nrm * (w / 2)
    ctrl2 = c + u * (0.55 * n0) - nrm * (w / 2)
    side1 = bez(b1, a1, ctrl1)
    side2 = bez(a2, b2, ctrl2)
    back = c - u * (0.3 * pad_r)
    return np.r_[side1, side2, [back]]


def main():
    out = pathlib.Path(sys.argv[1])
    g = json.load(open(out / "geom.json"))
    s = g["mm_per_px"]
    path = out / "pilot.kicad_pcb"
    board = pcbnew.NewBoard(str(path))
    ds = board.GetDesignSettings()
    ds.m_MinClearance = mm(0.15)
    ds.m_TrackMinWidth = mm(0.2)
    nets = {}

    def net(comp):
        if comp not in nets:
            ni = pcbnew.NETINFO_ITEM(board, f"C{comp}")
            board.Add(ni)
            nets[comp] = ni
        return nets[comp]

    # tracks
    n_arc = n_seg = 0
    for t in g["tracks"]:
        w = mm(max(round(t["width_px"] * s / 0.05) * 0.05, 0.3))
        ni = net(t["comp"])
        for p in t["pieces"]:
            if p["type"] == "arc":
                a = pcbnew.PCB_ARC(board)
                a.SetStart(P(p["start"], s)); a.SetMid(P(p["mid"], s)); a.SetEnd(P(p["end"], s))
                n_arc += 1
            else:
                a = pcbnew.PCB_TRACK(board)
                a.SetStart(P(p["start"], s)); a.SetEnd(P(p["end"], s))
                n_seg += 1
            a.SetWidth(w); a.SetLayer(pcbnew.B_Cu); a.SetNet(ni)
            board.Add(a)
    # pads
    hole_comp = g["hole_comp"]
    dip = set()
    for i, (x, y) in enumerate(g["holes"]):
        fp = pcbnew.FOOTPRINT(board)
        fp.SetReference(f"P{i + 1}")
        fp.SetPosition(P((x, y), s))
        pad = pcbnew.PAD(fp)
        pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        pad.SetLayerSet(pcbnew.PAD.PTHMask())
        d = PAD_D
        pad.SetSize(pcbnew.VECTOR2I(mm(d), mm(d)))
        pad.SetDrillSize(pcbnew.VECTOR2I(mm(DRILL), mm(DRILL)))
        pad.SetNumber("1")
        pad.SetPosition(P((x, y), s))
        if hole_comp[i]:
            pad.SetNet(net(hole_comp[i]))
        pad.SetTeardropsEnabled(True)
        pad.SetTeardropCurved(True)
        fp.Add(pad)
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        board.Add(fp)
    # pours
    for zd in g["zones"]:
        z = pcbnew.ZONE(board)
        z.SetLayer(pcbnew.B_Cu)
        z.SetNet(net(zd["comp"]))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        z.SetMinThickness(mm(0.1))
        z.SetLocalClearance(mm(CLEAR))
        z.SetAssignedPriority(1)
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
        ol = z.Outline()
        oi = ol.NewOutline()
        for x, y in zd["outline"]:
            ol.Append(mm(OFF[0] + x * s), mm(OFF[1] + y * s))
        for h in zd["holes"]:
            hi = ol.NewHole(oi)
            for x, y in h:
                ol.Append(mm(OFF[0] + x * s), mm(OFF[1] + y * s), oi, hi)
        board.Add(z)
    # own teardrops
    n_td = 0
    holes = np.array(g["holes"])
    for t in g["tracks"]:
        pl = polyline(t) * s + np.array(OFF)
        w = max(round(t["width_px"] * s / 0.05) * 0.05, 0.3)
        for k, (kind, idx) in enumerate(t["ends"]):
            if kind != "pad":
                continue
            c = holes[idx] * s + np.array(OFF)
            pts = pl if k == 0 else pl[::-1]
            poly = teardrop(c, pts, PAD_D / 2, w)
            if poly is None:
                continue
            z = pcbnew.ZONE(board)
            z.SetLayer(pcbnew.B_Cu)
            z.SetNet(net(t["comp"]))
            z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
            z.SetMinThickness(mm(0.0254))
            z.SetLocalClearance(mm(0))
            z.SetAssignedPriority(30000)
            z.SetZoneName("$teardrop_padvia$")
            ol = z.Outline()
            ol.NewOutline()
            for x, y in poly:
                ol.Append(mm(x), mm(y))
            board.Add(z)
            n_td += 1
    # outline
    xs = [x for zd in g["zones"] for x, _ in zd["outline"]] + [x for x, _ in g["holes"]]
    H, W = 455, 525                      # window + margin, px
    rect = pcbnew.PCB_SHAPE(board)
    rect.SetShape(pcbnew.SHAPE_T_RECT)
    rect.SetStart(P((-2, -2), s)); rect.SetEnd(P((W, H), s))
    rect.SetLayer(pcbnew.Edge_Cuts); rect.SetWidth(mm(0.1))
    board.Add(rect)
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    board.Save(str(path))
    txt = path.read_text()
    txt, k = re.subn(r'\(name "\$teardrop_padvia\$"\)', '(name "$teardrop_padvia$")\n\t\t(attr\n\t\t\t(teardrop\n\t\t\t\t(type padvia)\n\t\t\t)\n\t\t)', txt)
    path.write_text(txt)
    print(f"arcs {n_arc} segments {n_seg} pads {len(g['holes'])} pours {len(g['zones'])} teardrops {n_td} marked {k} nets {len(nets)}")


if __name__ == "__main__":
    main()
