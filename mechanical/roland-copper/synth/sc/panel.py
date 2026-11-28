"""Task C4-b: panel parts of control orig (RV9-RV25, S2, S3, SW4, SW5, S6, S7).

Layer 1: the Roland holes of each panel part (placement.json -> pool_holes_claimed, i.e. the holes-curated
targets "parts" then "lugs") are the pins of the Roland drawing.  Each hole gets its copper piece from the run
without panel pins (work/task-C4/nopanel/, sc.nets: pads[id].piece; a curated hole that is no pad of that run:
the dominant comp of the 9a raster within 1 mm), the piece its group's nets.  The table hole -> pin of our part
(netlist control orig = Rev-A, R22) is solved with an evidence class per row:

  net        the hole's piece carries exactly one net (from the non-panel pins, or propagated from a panel pin
             already placed) and a pin of our part has that net
  template   same Roland part, same hole layout: index -> pin learned from the net rows of the other instances
             (sliders RV10-RV25), the S2 rows carried to S3 by hole index, the 2 x 4 slide switch rows (SW4, SW5:
             pin = row + 1; S7, EG2301B numbering: pin = row + 1 + 4 * column), checked against every net row
  elimination  one pin left, one piece left (all holes of that piece are one net)
  unresolved   no basis -- the pin is not placed in the derived run (listed, counted)

A template row is placed even where the hole's piece already carries another net: that shows as a conflict.
Lugs (no number) carry no net and are not placed; a Roland hole without a pin of ours stays a plain hole.

Layer 2 (measure) lives in work/task-C4/panel/measure.py; this module keeps the shared loaders."""
import json
import math
import pathlib
import re
from collections import Counter, defaultdict

import numpy as np

SYNTH = pathlib.Path(__file__).resolve().parents[1]
WORK = SYNTH / "work"
CDATA = SYNTH / "data" / "control"
PLACEMENT = CDATA / "placement.json"
NOPANEL = WORK / "task-C4" / "nopanel"
NETLIST_XML = WORK / "control-c4" / "nets" / "nets-control-netlist.xml"
SLIDERS = [f"RV{i}" for i in range(10, 26)]
PANEL = set(SLIDERS) | {"RV9", "S2", "S3", "S6", "S7", "SW4", "SW5"}
EG_ROWS = (-8.0, -4.0, 0.0, 8.0)       # mm, rows of the Roland 2 x 4 slide switch (SW4, SW5, S7) from its actuator
S6_ROWS = (-4.0, 0.0, 4.0)
RING_MM = 1.0                          # curated hole (no pad of the run): copper comp within this radius


def load(p):
    return json.loads(pathlib.Path(p).read_text())


def pool_xy():
    """{pool id: (kind, xy_mm)} -- the C-2 hole pool rebuilt exactly as sc.place_control.run (read only)."""
    from . import place_control as PC
    from .register import load_warp
    hm, hp = PC.load_json(PC.HOLES_MM_JSON), PC.load_json(PC.HOLES_PX_JSON)
    outline, pair = PC.load_json(PC.OUTLINE_JSON), PC.load_json(PC.PAIR_MM_JSON)
    link, cur, auto = PC.load_json(PC.REF1_LINK_JSON), PC.load_json(PC.CURATED_JSON), PC.load_json(PC.AUTO_JSON)
    warp = load_warp(PC.WARP_JSON)
    M_rc = np.array(link["rc_mm_to_roland_mm"], float)
    extra = [(g["id"], "grid", g["xy_mm"]) for g in hm["grid_candidates"]]
    unc = [c for c in hp["candidates"] if c.get("class") == "unclear"]
    if unc:
        q = warp.apply(np.array([[c["x"], c["y"]] for c in unc], float))
        extra += [(c["id"], "unclear", m) for c, m in zip(unc, q)]
    cextra, _ = PC.curated_extra(cur, auto, M_rc)
    pool, _ = PC.build_pool(hm["holes"], extra + cextra, [c["ctrl_pad_mm"] for c in pair["contacts"]],
                            [m["xy_mm"] for m in outline["mounting_holes"]])
    return {i: (k, [float(v) for v in xy]) for i, k, xy in zip(pool.ids, pool.kind, pool.xy)}


def similarity_px():
    """mm -> scan px as sc.graph.run maps placement pins (similarity of the warp)."""
    from .euro import similarity_matrix
    from .register import load_warp
    A, t = similarity_matrix(load_warp())
    Ai = np.linalg.inv(A)
    return lambda q: (np.asarray(q, float).reshape(-1, 2) - t) @ Ai.T


def nopanel_run(d=NOPANEL, name="control-nopanel"):
    g = load(d / f"graph-{name}.json")
    n = load(d / f"nets-{name}.json")
    z = np.load(d / f"graph-{name}.npz")
    return g, n, z


def comp_ring(comp, origin, px, rmax_mm=RING_MM, mm_px=0.12144):
    """(comp at the point, Counter of comps > 0 within rmax_mm)."""
    ox, oy = int(origin[0]), int(origin[1])
    r = int(math.ceil(rmax_mm / mm_px))
    x, y = int(round(px[0])) - ox, int(round(px[1])) - oy
    win = comp[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1]
    yy, xx = np.mgrid[max(y - r, 0) - y:max(y - r, 0) - y + win.shape[0], max(x - r, 0) - x:max(x - r, 0) - x + win.shape[1]]
    m = (np.hypot(xx, yy) * mm_px <= rmax_mm) & (win > 0)
    c0 = int(comp[y, x]) if 0 <= y < comp.shape[0] and 0 <= x < comp.shape[1] else 0
    return c0, Counter(int(v) for v in win[m])


def local_frame(part):
    """Roland mm -> mm from the part's actuator centre (Roland x / y kept: every panel part is drawn
    axis-aligned or, S2 / S3, compared only by radius and hole index)."""
    c = np.asarray(part["actuator"]["centre"], float)
    return lambda xy: np.asarray(xy, float) - c


def hole_rows(placement=None, run=None, pool=None):
    """One row per claimed Roland hole of every panel part: ref, k (index in pool_holes_claimed = holes-curated
    order: pins first, then lugs), hole id, role, pool kind, xy_mm, local xy, piece (+ how), group, group nets."""
    PL = load(PLACEMENT) if placement is None else placement
    g, n, z = nopanel_run() if run is None else run
    pool = pool_xy() if pool is None else pool
    m2p = similarity_px()
    gpads = {p["id"]: p for p in g["pads"]}
    npads = n["pads"]
    piece = {p["id"]: p for p in n["pieces"]}
    group = {q["id"]: q for q in n["groups"]}
    rows = []
    for part in PL["parts"]:
        if part["kind"] != "panel":
            continue
        loc = local_frame(part)
        for k, hid in enumerate(part["pool_holes_claimed"]):
            kind, xy = pool[hid]
            if hid in npads:
                pc, how = npads[hid]["piece"], "pad"
                px = gpads[hid]["px"]
            else:
                px = m2p(xy)[0].tolist()
                c0, cnt = comp_ring(z["comp"], z["origin"], px)
                pc, how = (c0, "ring-centre") if c0 > 0 else ((cnt.most_common(1)[0][0], "ring") if cnt else (None, "none"))
            gid = piece[pc]["group"] if pc in piece else None
            rows.append({"ref": part["ref"], "k": k, "hole": hid, "role": "pin" if k < part["n_roland_pins"] else "lug",
                         "pool_kind": kind, "xy_mm": [round(v, 4) for v in xy],
                         "local": [round(float(v), 3) for v in loc(xy)], "px": [round(float(v), 2) for v in px],
                         "piece": pc, "piece_by": how, "group": gid,
                         "copper_nets": list(group[gid]["nets"]) if gid is not None else [],
                         "group_status": group[gid]["status"] if gid is not None else None})
    return rows


def netlist(xml=NETLIST_XML):
    from . import nets as N
    nl = N.read_netlist(xml)
    return nl, N.pin_to_net(nl["nets"])


def our_pads(part):
    """Our footprint pads that are pins (lugs out): [(pad index, num, xy)]."""
    return [(i, q["num"], (q["x"], q["y"])) for i, q in enumerate(part["pins"]) if q["role"] == "pin"]


def eg_cell(local, rows=EG_ROWS):
    col = 0 if local[0] < 0 else 1
    row = int(np.argmin([abs(local[1] - r) for r in rows]))
    return col, row


def solve(rows, placement, p2n):
    """Fill row["pin"] (num), row["pad"] (pad index of our footprint), row["evidence"], row["note"].
    One loop of passes until nothing changes: net (a group's single net, seeded by the copper of the run without
    panel pins or carried by a panel pin placed earlier -- evidence "net" / "net<-net" / "net<-template" ...),
    parallel (another hole of the same part on the same group already holds the pin), templates, elimination.
    Returns (rows, unplaced pads [{ref, num, net, pad, lib_xy}], log)."""
    PL = {p["ref"]: p for p in placement["parts"] if p["kind"] == "panel"}
    log = []
    gnet = defaultdict(dict)             # group -> {net: source}  (source "copper" or the evidence of the row)
    for r in rows:
        if r["group"] is not None:
            for n in r["copper_nets"]:
                gnet[r["group"]][n] = "copper"
        r.update(pin=None, pad=None, evidence=None, note="")
    used = defaultdict(set)
    by_ref = defaultdict(list)
    for r in rows:
        if r["role"] == "pin":
            by_ref[r["ref"]].append(r)
    for ref in ("SW4", "SW5", "S7"):
        for r in by_ref[ref]:
            col, row = eg_cell(r["local"])
            r["cell"] = [col, row]
            r["template_pin"] = str(row + 1) if ref in ("SW4", "SW5") else str(row + 1 + 4 * col)

    def place(r, pad, num, ev, note=""):
        r.update(pin=num, pad=pad, evidence=ev, note=note)
        used[r["ref"]].add(pad)
        n = p2n.get(f"{r['ref']}.{num}")
        if r["group"] is not None and n and n not in gnet[r["group"]]:
            gnet[r["group"]][n] = f"{r['ref']} hole {r['k']} ({ev})"

    def free_pads(ref, net=None, num=None):
        return [(i, nm, xy) for i, nm, xy in our_pads(PL[ref]) if i not in used[ref]
                and (net is None or p2n.get(f"{ref}.{nm}") == net) and (num is None or nm == num)]

    def nearest(r, cands):
        return min(cands, key=lambda c: math.dist(c[2], r["xy_mm"]))

    def open_rows(ref):
        return [r for r in by_ref[ref] if r["evidence"] is None]

    def pass_net():
        ch = False
        for ref in by_ref:
            for r in open_rows(ref):
                ns = gnet.get(r["group"], {}) if r["group"] is not None else {}
                if len(ns) != 1:
                    continue
                net, src = next(iter(ns.items()))
                cands = free_pads(ref, net=net)
                if not cands:
                    continue
                i, nm, xy = nearest(r, cands)
                ev = "net" if src == "copper" else "net<-" + src.split("(")[-1].rstrip(")")
                place(r, i, nm, ev, f"piece {r['piece']} carries {net}" + ("" if src == "copper" else f" from {src}"))
                ch = True
        return ch

    def pass_parallel():
        ch = False
        for ref in by_ref:
            for r in open_rows(ref):
                mates = [q for q in by_ref[ref] if q is not r and r["group"] is not None and q["group"] == r["group"]
                         and q["pin"] is not None]
                if mates:
                    r.update(evidence="parallel", note=f"same piece as {ref} hole {mates[0]['k']} (pin "
                                                       f"{mates[0]['pin']}); no pad of ours")
                    ch = True
        return ch

    tmpl_log = {}

    def pass_template():
        ch = False
        votes = defaultdict(Counter)
        for ref in SLIDERS:
            for r in by_ref[ref]:
                if r["evidence"] == "net":
                    votes[r["k"]][r["pin"]] += 1
        tmpl = {k: c.most_common(1)[0][0] for k, c in votes.items()}
        tmpl_log["slider"] = {k: dict(c) for k, c in votes.items()}
        for ref in SLIDERS:
            for r in open_rows(ref):
                if r["k"] in tmpl:
                    c = free_pads(ref, num=tmpl[r["k"]])
                    if c:
                        place(r, c[0][0], c[0][1], "template", f"slider template: hole {r['k']} -> pin {tmpl[r['k']]}")
                        ch = True
        for ref in ("SW4", "SW5", "S7"):
            for r in open_rows(ref):
                c = free_pads(ref, num=r["template_pin"])
                if c:
                    i, nm, xy = nearest(r, c)
                    place(r, i, nm, "template", f"2x4 slide switch cell {r['cell']} -> pin {nm}")
                    ch = True
                elif not [q for q in our_pads(PL[ref]) if q[1] == r["template_pin"]]:
                    r.update(evidence="no-pin", note=f"cell {r['cell']} = pin {r['template_pin']}: not a pin of "
                                                       "ours (not in the netlist)")
                    ch = True
        s2 = {r["k"]: r for r in by_ref["S2"]}
        for r in open_rows("S3"):
            q = s2.get(r["k"])
            if q is not None and q["evidence"] == "net":
                c = free_pads("S3", num=q["pin"])
                if c:
                    place(r, c[0][0], c[0][1], "template", f"S2 hole {q['k']} is pin {q['pin']} by net")
                    ch = True
        return ch

    def pass_elimination():
        ch = False
        for ref in by_ref:
            free, orows = free_pads(ref), open_rows(ref)
            if not free or not orows:
                continue
            free_nets = {p2n.get(f"{ref}.{nm}") for _, nm, _ in free}
            groups = {r["group"] for r in orows}
            if len(free_nets) == 1 and len(groups) == 1:
                gid = next(iter(groups))
                if gnet.get(gid) and set(gnet[gid]) != free_nets:
                    continue
                for r in sorted(orows, key=lambda r: min(math.dist(f[2], r["xy_mm"]) for f in free)):
                    c = free_pads(ref)
                    if c:
                        i, nm, xy = nearest(r, c)
                        place(r, i, nm, "elimination", f"last free pin(s) of {ref}, last free piece {r['piece']}")
                ch = True
        for ref in ("S2", "S3"):                 # the one inner pin left onto the one inner piece left
            inner_free = [f for f in free_pads(ref) if math.dist(f[2], PL[ref]["actuator"]["centre"]) < 3.5]
            inner_rows = [r for r in open_rows(ref) if math.hypot(*r["local"]) < 8.0]
            if len(inner_free) == 1 and inner_rows and len({r["group"] for r in inner_rows}) == 1:
                n = p2n.get(f"{ref}.{inner_free[0][1]}")
                gid = inner_rows[0]["group"]
                if gnet.get(gid) and set(gnet[gid]) != {n}:
                    continue
                r = min(inner_rows, key=lambda r: math.dist(inner_free[0][2], r["xy_mm"]))
                place(r, inner_free[0][0], inner_free[0][1], "elimination",
                      f"the one inner pin left on the one inner piece left ({r['piece']})")
                ch = True
        return ch

    for it in range(50):
        if pass_net() or pass_parallel():
            continue
        if pass_template():
            continue
        if pass_elimination():
            continue
        break
    log.append(f"passes: {it + 1}")
    log.append(f"slider template votes (net rows): {tmpl_log.get('slider')}")
    seeds = [(ref, r["k"], r["pin"], r["template_pin"], r["pin"] == r["template_pin"])
             for ref in ("SW4", "SW5", "S7") for r in by_ref[ref] if r["evidence"] == "net"]
    log.append(f"2x4 switch net rows (ref, hole, pin, template pin, agree): {seeds}")
    for r in rows:
        if r["role"] == "lug":
            r.update(evidence="lug", note="Roland lug hole")
        elif r["evidence"] is None:
            r.update(evidence="unresolved", note="no net on its piece, no template")
    unplaced = []
    for ref, part in PL.items():
        for i, nm, xy in our_pads(part):
            if i not in used[ref]:
                twin = [r for r in by_ref[ref] if r["pin"] == nm]
                unplaced.append({"ref": ref, "num": nm, "pad": i, "net": p2n.get(f"{ref}.{nm}"),
                                 "lib_xy": [round(xy[0], 4), round(xy[1], 4)],
                                 "why": (f"second pad of pin {nm}; pin {nm} is on hole {twin[0]['k']}" if twin
                                         else "no Roland hole found for it (unresolved)")})
    nets_of = defaultdict(set)
    for r in rows:
        if r["group"] is not None:
            nets_of[r["group"]] |= set(r["copper_nets"])
            if r["pin"] is not None:
                nets_of[r["group"]].add(p2n.get(f"{r['ref']}.{r['pin']}"))
    for r in rows:
        ns = sorted(n for n in nets_of.get(r["group"], ()) if n)
        mine = p2n.get(f"{r['ref']}.{r['pin']}") if r["pin"] is not None else None
        r.update(nets_after=ns, pin_net=mine, consistent=len(ns) <= 1,
                 disagree=bool(mine and r["copper_nets"] and mine not in r["copper_nets"]))
    return rows, unplaced, log


def derived_placement(placement, rows, holes_mm):
    """Copy of placement.json: panel parts get their pins on the Roland holes of the table (lugs and unplaced pins
    out); a hole of data/control/holes_mm.json is referenced by id ("hole", "kind": "hole", dev 0) so that
    sc.graph.merge_pads puts the pin onto that pad.  Other parts unchanged."""
    hm = {h["id"] for h in holes_mm["holes"]}
    out = json.loads(json.dumps(placement))
    by = defaultdict(list)
    for r in rows:
        if r["pin"] is not None:
            by[r["ref"]].append(r)
    for part in out["parts"]:
        if part["kind"] != "panel":
            continue
        pins = []
        for r in sorted(by[part["ref"]], key=lambda r: (int(r["pin"]) if r["pin"].isdigit() else 99, r["k"])):
            rec = {"num": r["pin"], "x": r["xy_mm"][0], "y": r["xy_mm"][1], "role": "pin", "own_hole": True,
                   "dev": 0.0, "roland_hole": r["hole"], "evidence": r["evidence"]}
            if r["hole"] in hm:
                rec.update(hole=r["hole"], kind="hole")
            pins.append(rec)
        part["pins"] = pins
        part["status"] = "panel_on_roland_holes"
    out["task"] = "C4-b layer 1 (derived): panel pins on the Roland holes (work/task-C4/panel/holes-to-pins.json)"
    return out


def _sorted_pins(nums):
    return sorted(nums, key=lambda s: (int(s) if s.isdigit() else 99, s))


def summary(rows, unplaced):
    pins = [r for r in rows if r["role"] == "pin"]
    ev = Counter(r["evidence"] for r in pins)
    return {"holes": len(rows), "pin_holes": len(pins), "lug_holes": len(rows) - len(pins),
            "evidence": dict(ev), "placed_pads": sum(r["pin"] is not None for r in pins),
            "unplaced_pads": len(unplaced), "disagree": sum(r["disagree"] for r in pins),
            "inconsistent_groups": len({r["group"] for r in pins if not r["consistent"]})}


def main():
    import argparse
    ap = argparse.ArgumentParser(description="C4-b layer 1: Roland hole -> pin table and the derived placement")
    ap.add_argument("--out", default=str(WORK / "task-C4" / "panel"))
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    PL = load(PLACEMENT)
    nl, p2n = netlist()
    rows = hole_rows(PL)
    rows, unplaced, log = solve(rows, PL, p2n)
    for s in log:
        print(s)
    S = summary(rows, unplaced)
    doc = {"task": "C4-b layer 1", "frame": "roland_mm",
           "inputs": {"placement": str(PLACEMENT.relative_to(SYNTH)), "nopanel": str(NOPANEL.relative_to(SYNTH)),
                      "netlist": str(NETLIST_XML.relative_to(SYNTH))},
           "evidence_classes": __doc__.split("Layer 2")[0].strip(), "summary": S, "log": log,
           "rows": rows, "unplaced": unplaced}
    (out / "holes-to-pins.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    holes_mm = load(CDATA / "holes_mm.json")
    der = derived_placement(PL, rows, holes_mm)
    (out / "placement-p1.json").write_text(json.dumps(der, indent=1, ensure_ascii=False))
    print(json.dumps(S))


if __name__ == "__main__":
    main()
