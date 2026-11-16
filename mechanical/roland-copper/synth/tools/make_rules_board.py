"""Task 2a (KiCad Python): a small test board for the Rev-B design rules.

    python3 tools/make_rules_board.py --kind bad|good --out-dir work/rules-test/<kind> --project ../../../sh101-synth-rb-euro

`bad`  : one violation of each rule, just outside the limit (clearance 0.18, width 0.28, ring 0.14 on a via and on a pad,
         copper-edge 0.28) plus widths outside the set (track 0.45, arc 0.7).
`good` : the same copper just inside the limits (0.22, 0.4, 0.15, 0.32; widths 0.5 and 1.27) - passes the plan's rules
         but would fail Rev-A's (clearance 0.3, copper-edge 0.5), so a clean report proves the new rules were read.
The project's .kicad_pro and .kicad_dru are copied next to the board under the board's name. Writes only into --out-dir
(a new test board, never a working board).
"""
import argparse
import pathlib
import shutil

import pcbnew

mm = pcbnew.FromMM


def v(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def net(board, name):
    n = pcbnew.NETINFO_ITEM(board, name)
    board.Add(n)
    return n


def track(board, n, a, b, w):
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(v(*a))
    t.SetEnd(v(*b))
    t.SetWidth(mm(w))
    t.SetLayer(pcbnew.B_Cu)
    t.SetNet(n)
    board.Add(t)


def arc(board, n, a, m, b, w):
    t = pcbnew.PCB_ARC(board)
    t.SetStart(v(*a))
    t.SetMid(v(*m))
    t.SetEnd(v(*b))
    t.SetWidth(mm(w))
    t.SetLayer(pcbnew.B_Cu)
    t.SetNet(n)
    board.Add(t)


def via(board, n, p, d, drill):
    t = pcbnew.PCB_VIA(board)
    t.SetPosition(v(*p))
    t.SetWidth(mm(d))
    t.SetDrill(mm(drill))
    t.SetNet(n)
    board.Add(t)


def tht_pad(board, n, p, d, drill):
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference("TP1")
    fp.SetValue("ring")
    pad = pcbnew.PAD(fp)
    pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
    pad.SetLayerSet(pcbnew.PAD.PTHMask())
    pad.SetShape(pcbnew.F_Cu, pcbnew.PAD_SHAPE_CIRCLE)
    pad.SetSize(pcbnew.F_Cu, v(d, d))
    pad.SetDrillShape(pcbnew.PAD_DRILL_SHAPE_CIRCLE)
    pad.SetDrillSize(v(drill, drill))
    pad.SetNumber("1")
    fp.Add(pad)
    fp.SetPosition(v(*p))
    board.Add(fp)
    pad.SetNet(n)


def build(kind, path):
    bad = kind == "bad"
    b = pcbnew.NewBoard(str(path)) if hasattr(pcbnew, "NewBoard") else pcbnew.BOARD()
    edge = pcbnew.PCB_SHAPE(b)
    edge.SetShape(pcbnew.SHAPE_T_RECT)
    edge.SetStart(v(0, 0))
    edge.SetEnd(v(80, 50))
    edge.SetLayer(pcbnew.Edge_Cuts)
    edge.SetWidth(mm(0.05))
    b.Add(edge)
    A, B, C, D, E, F, G = (net(b, s) for s in "ABCDEFG")
    gap = 0.18 if bad else 0.22                          # clearance >= 0.2
    track(b, A, (10, 10), (30, 10), 0.4)
    track(b, B, (10, 10.4 + gap), (30, 10.4 + gap), 0.4)
    track(b, C, (10, 20), (30, 20), 0.28 if bad else 0.4)    # width >= 0.3 (0.28 is also outside the set)
    track(b, D, (10, 25), (30, 25), 0.45 if bad else 0.5)    # width set
    arc(b, D, (10, 32), (20, 37), (30, 32), 0.7 if bad else 1.27)
    via(b, E, (50, 10), 0.6, 0.32 if bad else 0.3)          # ring >= 0.15 (via)
    tht_pad(b, F, (50, 20), 1.1, 0.82 if bad else 0.8)      # ring >= 0.15 (pad)
    y = 0.2 + (0.28 if bad else 0.32)                       # copper to edge >= 0.3 (track centre = edge + w/2 + gap)
    track(b, G, (40, y), (70, y), 0.4)
    return b


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=["bad", "good"], required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--project", required=True, help="project dir with <name>.kicad_pro and <name>.kicad_dru")
    a = ap.parse_args()
    out = pathlib.Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    proj = pathlib.Path(a.project)
    name = f"rules-{a.kind}"
    path = out / f"{name}.kicad_pcb"
    board = build(a.kind, path)          # NewBoard writes the file: never a relative name in the cwd
    pcbnew.SaveBoard(str(path), board)
    shutil.copyfile(proj / f"{proj.name}.kicad_pro", out / f"{name}.kicad_pro")
    shutil.copyfile(proj / f"{proj.name}.kicad_dru", out / f"{name}.kicad_dru")
    print(path)


if __name__ == "__main__":
    main()
