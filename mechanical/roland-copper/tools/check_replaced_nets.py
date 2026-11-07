"""Task 9c (rulings R49/R50): replaced-part net gate.

For every original terminal hole of the replaced parts (RV9-RV25, S2, S3, SW4, SW5, S6, S7) the copper net
at that hole is compared with the schematic net of the pin the hole belongs to.  Replaced parts are not net
sources (R33), so a pipeline error at their holes (a neck, a wrong join) shows nowhere else.

usage: check_replaced_nets.py [--curated holes-curated.json] [--copper work/copper.json]
                              [--board work/board.json] [--registration work/registration.json | --no-warp]
                              [--refs RV9,RV10,...] [--out work/replaced_nets.json]
exit:  0 = every mismatch is on the allowed list; 1 = an unexplained mismatch; 2 = could not check

Rule
----
hole        holes-curated.json "parts"[ref] (DRAWING mm, rc.geom), moved to board mm through the registration
            (work/registration.json), the frame of copper.json (0.02-0.14 mm apart on this drawing).
pin         slide pots RV10-RV25: Task 5d fix 1 function map (tools/apply_sliders30.py ORIG_HOLE): hole 0
            lower-left = wiper (pin 2), hole 1 lower-right = pin 1, hole 2 top = pin 3.  Switches: the Task 5
            map (tools/apply_footprints.py FUNC, pin -> its original holes), for S2/S3 the copper-corrected
            map (apply_footprints.ORIG_HOLE_S23, R53).  RV9 (three low-confidence slots,
            probably support tabs, Task 5 report) and the switch holes the Task 5 map does not name have no pin.
copper net  the unions of work/copper.json (B.Cu tracks and zones, F.Cu jumper ENDS) within HIT_R_MM of the hole
            (the land; the diagnosis and the Task 9b contacts use 0.8 mm), nearest first; floating copper has
            no net.
status      floating   no copper there, or only floating copper (no net, no evidence);
            match      pin known: every net there is the pin's schematic net;
                       pin unknown ("part" level): every net there is a net of one of the part's pins;
            mismatch   anything else, each with its reasons:
                         "net"    another net, two nets, or copper on an unconnected-* pin;
                         conflict copper: the hole touches a multi_net or contact_unconnected union (R52);
                         "union"  a NON-assigned union (floating / multi_net / contact_unconnected) reaches pin-level
                                  terminals whose schematic nets differ: each of them is a mismatch even when every
                                  hole alone reads "floating" (R52; assigned unions are covered by "net");
                       the cause comes from ALLOWED (key "REF.PIN", or "REF[hole]" for a hole with no pin) only when
                       the copper nets there are exactly the allowance's pinned "copper" nets and "net" is the only
                       reason; otherwise the mismatch is unexplained.
            An allowance that matched no mismatching terminal is listed as "allowed_unused" (stale, not a failure).
"""
import argparse
import hashlib
import json
import pathlib
import sys
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

WORK = ROOT / "work"
REFS = [f"RV{i}" for i in range(9, 26)] + ["S2", "S3", "SW4", "SW5", "S6", "S7"]
HIT_R_MM = 0.8
EPS = 1e-9
UNCONNECTED = "unconnected-"

# hole index -> pin, Task 5d fix 1 (inverse of tools/apply_sliders30.py ORIG_HOLE = {"1": 1, "2": 0, "3": 2})
POT_HOLE_PIN = {0: "2", 1: "1", 2: "3"}
POTS = {f"RV{i}" for i in range(10, 26)}
# pin -> original holes: Task 5 (copy of tools/apply_footprints.py FUNC) for SW4/SW5/S6/S7; for S2/S3 the map
# corrected from the copper in Task 9c fix round 1 (R53, apply_footprints.ORIG_HOLE_S23: pin order 2->5 runs
# counter-clockwise, i.e. positions 1->4 = pins 5,4,3,2 = pole A holes 8,9,10,11 and pins 9,8,7,6 = pole C holes
# 4,5,6,7 run clockwise on the drawing; commons 13 / 14).  The keys are SYMBOL pins: since Task 5g S2/S3 are the
# Grayhill 56DP30-01-2-AJN, whose pinmap footprint (make_footprints.GH56_MAP) puts pins 5,4,3,2 on its positions
# 1-4 of pole 1 (common C1 = pin 1) and 9,8,7,6 on pole 2 (C2 = pin 10), so the map is the same as for the KC34
# (R55 pad map).  Tests check that the copies agree and that the map fits the Grayhill footprint.
_S23 = {"1": {13}, "10": {14}, "2": {11}, "3": {10}, "4": {9}, "5": {8}, "6": {7}, "7": {6}, "8": {5}, "9": {4}}
_L203 = {"1": {0, 1}, "4": {6, 7}}                                  # T1 on the top row, T3 on the bottom row
SWITCH_FUNC = {"S2": _S23, "S3": _S23, "SW4": _L203, "SW5": _L203,
               "S7": {"2": {0}, "4": {3}, "6": {4}, "8": {7}},         # pole A = left column, throw 2 on top
               "S6": {"3": {0, 1}, "2": {2, 3}, "1": {4, 5}}}          # pin 3 on top, 2 = middle common

# genuine drawing != service-manual sheet differences (R51): the schematic wins, Task 12 cuts / re-routes
ALLOWED = {
    "RV15.1": {"cause": "drawing ≠ sheet (R51)", "copper": ["GNDPWR"],
               "evidence": "work/diag12/report.md (e): the lower-right land runs through a 1.5 mm bar to jumper 12 "
                           "(x 294.6), whose top hole sits in the GND pour (R180.1, VR15 upper lug, TR41.E); the "
                           "sheet puts VR15's bottom end on +5V (mixer reference, work/sim12/report.md); crops "
                           "work/diag12/raw_vr15_holes.png, raw_j12_top.png, raw_j12_bot.png"},
    "RV18.1": {"cause": "drawing ≠ sheet (R51)", "copper": ["+5V"],
               "evidence": "work/diag12/report.md (e): the lower-right land lies inside the +5V pour (R188.2, U18.5, "
                           "RV19/RV20 pin 1); the sheet puts it on GND (work/diag12/sch_vr16_20.png); crop "
                           "work/diag12/raw_vr18_low.png"},
}


def hole_pins(ref, n):
    """{hole index: pin number or None} for the n original holes of ref."""
    if ref in POTS:
        return {k: POT_HOLE_PIN.get(k) for k in range(n)}
    inv = {h: p for p, hs in SWITCH_FUNC.get(ref, {}).items() for h in hs}
    return {k: inv.get(k) for k in range(n)}


class CopperIndex:
    """copper.json (tracks, zones, jumpers) -> hits near a point, one per union."""

    def __init__(self, copper):
        from shapely.geometry import LineString, Point, Polygon
        from shapely.strtree import STRtree
        geoms, meta = [], []
        for t in copper.get("tracks", []):
            p = t["pts"]
            g = LineString(p) if len(p) > 1 and LineString(p).length > 0 else Point(p[0])
            geoms.append(g.buffer(t["width"] / 2, quad_segs=16))
            meta.append((t.get("net"), t.get("union"), t.get("kind"), "track"))
        for z in copper.get("zones", []):
            geoms.append(Polygon(z["polygon"], z.get("holes", [])))
            meta.append((z.get("net"), z.get("union"), z.get("kind"), "zone"))
        for j in copper.get("jumpers", []):          # an F.Cu jumper reaches B.Cu only at its ends
            for k in ("a", "b"):
                geoms.append(Point(j[k]))
                meta.append((j.get("net"), j.get("union"), j.get("kind"), "jumper_end"))
        self.geoms, self.meta = geoms, meta
        self.tree = STRtree(geoms)

    def hits(self, xy, r=HIT_R_MM):
        """[{"net", "union", "kind", "item", "d"}] of the unions with copper within r of xy, nearest first."""
        from shapely.geometry import Point
        p = Point(float(xy[0]), float(xy[1]))
        best = {}
        for i in self.tree.query(p.buffer(r + 1e-6)):
            d = float(self.geoms[int(i)].distance(p))
            if d > r + EPS:
                continue
            net, union, kind, item = self.meta[int(i)]
            if union not in best or d < best[union]["d"]:
                best[union] = {"net": net, "union": union, "kind": kind, "item": item, "d": round(d, 4)}
        return sorted(best.values(), key=lambda h: (h["d"], str(h["union"])))


CONFLICT_KINDS = ("multi_net", "contact_unconnected")


def classify(hits, pin_net, part_nets):
    """Status of one hole.  pin_net None = the hole's pin is unknown (part-level check against part_nets).
    -> {"status", "level", "copper_nets", "no_copper", "reasons"}."""
    nets = sorted({h["net"] for h in hits if h["net"]})
    reasons = [f"{h['kind']} copper (union {h['union']})" for h in hits if h.get("kind") in CONFLICT_KINDS]
    if nets and (nets != [pin_net] if pin_net is not None else not set(nets) <= set(part_nets)):
        reasons.insert(0, "net")
    status = "mismatch" if reasons else "match" if nets else "floating"
    return {"status": status, "level": "part" if pin_net is None else "pin", "copper_nets": nets,
            "no_copper": not hits, "reasons": reasons}


def reason_kind(reason):
    """"net" | "conflict_copper" | "union" (the three reasons of a mismatch)."""
    return "net" if reason == "net" else "union" if " ties " in reason else "conflict_copper"


def union_conflicts(rows):
    """R52: {row index: reason} for the pin-level rows reached by a non-assigned union whose pin-level terminals
    carry different schematic nets."""
    by_union = {}
    for i, x in enumerate(rows):
        if x["level"] != "pin":
            continue
        for h in x["hits"]:
            if h.get("kind") != "assigned":
                by_union.setdefault(h["union"], (h.get("kind"), []))[1].append(i)
    out = {}
    for u, (kind, idx) in by_union.items():
        if len({rows[i]["schematic_net"] for i in idx}) < 2:
            continue
        for i in idx:
            others = sorted({rows[j]["key"] for j in idx if rows[j]["key"] != rows[i]["key"]})
            out.setdefault(i, []).append(f"{kind} union {u} ties {', '.join(others)}")
    return out


def pin_table(pads):
    """{ref: {pin: net}} of the numbered pads (a pin with two pads must carry one net)."""
    out = {}
    for p in pads:
        if not p.get("num"):
            continue
        net = p.get("net") or ""
        old = out.setdefault(p["ref"], {}).setdefault(p["num"], net)
        if old != net:
            raise ValueError(f"{p['ref']} pin {p['num']}: two nets {old!r} / {net!r}")
    return out


def check(parts, index, pads, allowed=None, refs=REFS, to_board=None, r=HIT_R_MM):
    """-> (rows, summary).  parts: holes-curated "parts" (drawing mm); index: CopperIndex; pads: board.json
    pads; to_board: drawing mm -> board mm (default identity)."""
    allowed = ALLOWED if allowed is None else allowed
    to_board = to_board or (lambda xy: (float(xy[0]), float(xy[1])))
    pins = pin_table(pads)
    rows = []
    for ref in refs:
        if ref not in parts or ref not in pins:
            raise KeyError(f"{ref}: no original holes or no pads")
        holes = parts[ref]
        part_nets = {n for n in pins[ref].values() if n and not n.startswith(UNCONNECTED)}
        for k, pin in hole_pins(ref, len(holes)).items():
            if pin is not None and pin not in pins[ref]:
                raise KeyError(f"{ref}: hole {k} maps to pin {pin}, which today's part does not have")
            xy = [round(float(v), 4) for v in holes[k]]
            b = [round(float(v), 4) for v in to_board(xy)]
            hits = index.hits(b, r)
            pin_net = pins[ref][pin] if pin is not None else None
            res = classify(hits, pin_net, part_nets)
            key = f"{ref}.{pin}" if pin is not None else f"{ref}[{k}]"
            rows.append({"ref": ref, "hole": k, "pin": pin, "key": key, "xy_drawing": xy, "xy_board": b,
                         "schematic_net": pin_net, "part_nets": sorted(part_nets), **res, "cause": None,
                         "hits": hits})
    for i, why in union_conflicts(rows).items():
        rows[i]["reasons"].extend(why)
        rows[i]["status"] = "mismatch"
    for x in rows:
        a = allowed.get(x["key"])
        if x["status"] == "mismatch" and a and x["reasons"] == ["net"] and x["copper_nets"] == sorted(a["copper"]):
            x["cause"] = a["cause"]
    c = Counter(x["status"] for x in rows)
    by_reason = Counter(reason_kind(r) for x in rows if x["status"] == "mismatch" for r in x["reasons"])
    used = {x["key"] for x in rows if x["status"] == "mismatch" and x["cause"]}
    summary = {"terminals": len(rows), "match": c["match"], "floating": c["floating"], "mismatch": c["mismatch"],
               "mismatch_allowed": sum(1 for x in rows if x["status"] == "mismatch" and x["cause"]),
               "mismatch_unexplained": sum(1 for x in rows if x["status"] == "mismatch" and not x["cause"]),
               "no_copper": sum(1 for x in rows if x["no_copper"]),
               "match_pin_level": sum(1 for x in rows if x["status"] == "match" and x["level"] == "pin"),
               "match_part_level": sum(1 for x in rows if x["status"] == "match" and x["level"] == "part"),
               "mismatch_by_reason": dict(sorted(by_reason.items())),
               "allowed_unused": sorted(set(allowed) - used)}
    return rows, summary


def _sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--curated", default=str(ROOT / "holes-curated.json"))
    ap.add_argument("--copper", default=str(WORK / "copper.json"))
    ap.add_argument("--board", default=str(WORK / "board.json"))
    ap.add_argument("--registration", default=str(WORK / "registration.json"))
    ap.add_argument("--no-warp", action="store_true", help="holes are already in board mm (tests)")
    ap.add_argument("--refs", default=",".join(REFS))
    ap.add_argument("--out", default=str(WORK / "replaced_nets.json"))
    a = ap.parse_args(argv)
    refs = [s for s in a.refs.split(",") if s]
    try:
        parts = json.loads(pathlib.Path(a.curated).read_text())["parts"]
        copper = json.loads(pathlib.Path(a.copper).read_text())
        pads = json.loads(pathlib.Path(a.board).read_text())["pads"]
        to_board = None
        if not a.no_warp:
            import numpy as np
            from rc.geom import mm_to_px
            from rc.register import Warp
            warp = Warp.load(pathlib.Path(a.registration))

            def to_board(xy):
                return tuple(warp.apply(np.array([mm_to_px(*xy)], float))[0])
        rows, summary = check(parts, CopperIndex(copper), pads, ALLOWED, refs=refs, to_board=to_board)
    except (OSError, KeyError, ValueError) as e:
        print(f"check_replaced_nets: cannot check: {e}", file=sys.stderr)
        return 2
    out = {"meta": {"rule": "tools/check_replaced_nets.py docstring", "hit_r_mm": HIT_R_MM,
                    "pot_hole_pin": {str(k): v for k, v in POT_HOLE_PIN.items()},
                    "switch_func": {r: {p: sorted(h) for p, h in f.items()} for r, f in SWITCH_FUNC.items()},
                    "allowed": ALLOWED, "warp": not a.no_warp,
                    "inputs": {k: {"path": str(v), "sha256": _sha(v)} for k, v in
                               (("curated", a.curated), ("copper", a.copper), ("board", a.board))}},
           "summary": summary, "terminals": rows}
    pathlib.Path(a.out).write_text(json.dumps(out, indent=1, ensure_ascii=False))
    keys = Counter(x["key"] for x in rows)
    for ref in refs:
        cells = []
        for x in (x for x in rows if x["ref"] == ref):
            tag = {"match": "ok", "floating": "-", "mismatch": "MISMATCH"}[x["status"]]
            name = x["key"] + (f"#{x['hole']}" if keys[x["key"]] > 1 else "")
            cells.append(f"{name}={tag}" + (f"({','.join(x['copper_nets'])})" if x["status"] == "mismatch" else ""))
        print(f"{ref:5s} " + " ".join(cells))
    for x in rows:
        if x["status"] == "mismatch":
            print(f"mismatch {x['key']} hole {x['hole']} at {x['xy_board']}: copper {x['copper_nets']} vs schematic "
                  f"{x['schematic_net'] or x['part_nets']} [{'; '.join(x['reasons'])}] -> "
                  f"{x['cause'] or 'UNEXPLAINED'}")
    print(json.dumps(summary, ensure_ascii=False))
    return 1 if summary["mismatch_unexplained"] else 0


if __name__ == "__main__":
    sys.exit(main())
