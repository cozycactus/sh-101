"""KiCad Python, read-only: exact pad-to-pad gaps of some footprints to every pad of the other footprints (Task 5h).

usage: pad_clearance.py <pcb> <out.json> [REF,REF,...]      (default: the sliders RV10-RV25)

For every pad of the listed footprints and every pad of another footprint within NEAR mm on a shared copper layer,
the gap is found with KiCad's own shape collision (PAD.GetEffectiveShape(layer).Collide(other, clearance), what DRC
uses), by bisection to 1 nm.  Pads of two listed footprints are checked once.  Out: {"rule_mm", "pairs": [{ref, num,
at, other, other_num, other_at, layer, gap_mm, net, other_net}]} (smallest gap per pad pair, sorted by gap).
rule_mm = the board's minimum copper clearance (BOARD_DESIGN_SETTINGS.m_MinClearance).  The board is never saved.
"""
import json
import math
import sys

import pcbnew

NEAR = 6.0
LAYERS = {"F.Cu": pcbnew.F_Cu, "B.Cu": pcbnew.B_Cu}


def mm(v):
    return pcbnew.ToMM(v)


def gap(a, b, layer):
    """Exact distance (mm) between the copper of pads a and b on layer (0 when they touch)."""
    sa, sb = a.GetEffectiveShape(layer), b.GetEffectiveShape(layer)
    if sa.Collide(sb, 0):
        return 0.0
    lo, hi = 0, pcbnew.FromMM(NEAR + 10)
    if not sa.Collide(sb, hi):
        return mm(hi)
    while hi - lo > 1:                       # Collide(c) is true iff the distance is < c
        mid = (lo + hi) // 2
        if sa.Collide(sb, mid):
            hi = mid
        else:
            lo = mid
    return mm(lo)


def main():
    pcb, out = sys.argv[1], sys.argv[2]
    refs = set(sys.argv[3].split(",")) if len(sys.argv) > 3 else {f"RV{i}" for i in range(10, 26)}
    board = pcbnew.LoadBoard(pcb)
    pads = [(fp.GetReference(), p) for fp in board.GetFootprints() for p in fp.Pads()]
    rows = []
    for ref, p in pads:
        if ref not in refs:
            continue
        pp = p.GetPosition()
        for oref, q in pads:
            if oref == ref or (oref in refs and oref < ref):
                continue
            qp = q.GetPosition()
            if math.hypot(mm(pp.x - qp.x), mm(pp.y - qp.y)) > NEAR:
                continue
            best = None
            for name, lid in LAYERS.items():
                if p.IsOnLayer(lid) and q.IsOnLayer(lid):
                    g = gap(p, q, lid)
                    if best is None or g < best[0]:
                        best = (g, name)
            if best is None:
                continue
            rows.append({"ref": ref, "num": p.GetNumber(), "at": [round(mm(pp.x), 4), round(mm(pp.y), 4)],
                         "other": oref, "other_num": q.GetNumber(), "other_at": [round(mm(qp.x), 4), round(mm(qp.y), 4)],
                         "layer": best[1], "gap_mm": round(best[0], 6), "net": p.GetNetname(),
                         "other_net": q.GetNetname()})
    rows.sort(key=lambda r: r["gap_mm"])
    rule = mm(board.GetDesignSettings().m_MinClearance)
    json.dump({"pcb": pcb, "rule_mm": rule, "pairs": rows}, open(out, "w"), indent=1)
    for r in rows[:12]:
        print(f"{r['gap_mm']:.4f}  {r['ref']}.{r['num'] or 'lug'} {r['at']}  {r['other']}.{r['other_num']} "
              f"{r['other_at']}  {r['layer']}")
    print("rule", rule)


if __name__ == "__main__":
    main()
