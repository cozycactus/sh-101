"""Helpers for verify.sh (system python3, stdlib only).

  netlist <kicadxml> <out.json>        -> {"parts": {ref: {value, fp}}, "nets": {name: ["REF.PIN"]}}
  erc <erc.json>                        -> prints "ERC errors=N warnings=N", writes multiset to $2 if given
  drc <drc.json>                        -> prints "DRC errors=N shorts=N unconnected=N parity=N"
  merge <control.json> <tile.json> <out.json> [ctl_ref tile_ref]
                                        -> one netlist of both boards: the net on control J20 pin k and
                                           the net on tile J1 pin k are one net; J20 / J1 are dropped (Task 5a)
  union <control.json> <tile.json> <out.json> [tile_ref]
                                        -> one netlist of both boards with no ribbon between them (Task 5h:
                                           the tile's cable connectors go to the synth board: J1 -> J7, J2 -> J8
                                           (Task 14); they stay, renamed J1_tile / J2_tile, as the cable ends;
                                           the tile's nets are prefixed)
"""
import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter


def netlist(src, dst):
    root = ET.parse(src).getroot()
    parts = {}
    for c in root.iter("comp"):
        v = c.findtext("value") or ""
        fp = c.findtext("footprint") or ""
        parts[c.get("ref")] = {"value": v, "fp": fp}
    nets = {}
    for n in root.iter("net"):
        name = n.get("name")
        nodes = [f'{x.get("ref")}.{x.get("pin")}' for x in n.iter("node")]
        if nodes:
            nets[name] = sorted(nodes)
    json.dump({"parts": parts, "nets": nets}, open(dst, "w"), indent=1)


def merge_netlists(ctl, tile, a="J20", b="J1", prefix="sw1u:"):
    """Join two {"parts", "nets"} netlists through a ribbon: control a.k <-> tile b.k (same k)."""
    def pins(nl, ref):
        return {p.split(".", 1)[1]: n for n, ps in nl["nets"].items() for p in ps if p.split(".", 1)[0] == ref}
    pa, pb = pins(ctl, a), pins(tile, b)
    if set(pa) != set(pb) or not pa:
        raise ValueError(f"ribbon pins differ: control {a} {sorted(pa)} vs tile {b} {sorted(pb)}")
    dup = (set(ctl["parts"]) - {a}) & (set(tile["parts"]) - {b})
    if dup:
        raise ValueError(f"references on both boards: {sorted(dup)}")
    keys = [("c", n) for n in ctl["nets"]] + [("t", n) for n in tile["nets"]]
    parent = {k: k for k in keys}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    for k in pa:
        parent[find(("t", pb[k]))] = find(("c", pa[k]))
    groups = {}
    for k in keys:
        groups.setdefault(find(k), []).append(k)
    nets = {}
    for members in groups.values():
        nodes = sorted({p for side, n in members for p in (ctl if side == "c" else tile)["nets"][n]
                        if p.split(".", 1)[0] != (a if side == "c" else b)})
        if not nodes:
            continue
        cn = sorted(n for side, n in members if side == "c")
        name = cn[0] if cn else prefix + sorted(n for _, n in members)[0]
        nets[name] = nodes
    parts = {r: v for r, v in ctl["parts"].items() if r != a}
    parts.update({r: v for r, v in tile["parts"].items() if r != b})
    return {"parts": parts, "nets": nets}


def union_netlists(ctl, tile, b=("J1", "J2"), prefix="sw1u:", suffix="_tile"):
    """Both boards' netlists side by side (Task 5h): control as it is, the tile's nets prefixed, the tile's cable
    connectors b renamed <ref>_tile (Task 14: J1 -> synth J7, J2 -> synth J8; compare.py reads the SW-board
    contacts there)."""
    ren = {r: r + suffix for r in ((b,) if isinstance(b, str) else b)}
    dup = set(ctl["parts"]) & {ren.get(r, r) for r in tile["parts"]}
    if dup:
        raise ValueError(f"references on both boards: {sorted(dup)}")

    def node(p):
        r, pin = p.split(".", 1)
        return f"{ren.get(r, r)}.{pin}"
    nets = {n: list(ps) for n, ps in ctl["nets"].items()}
    for n, ps in tile["nets"].items():
        nets[prefix + n] = sorted(node(p) for p in ps)
    parts = dict(ctl["parts"])
    parts.update({ren.get(r, r): v for r, v in tile["parts"].items()})
    return {"parts": parts, "nets": nets}


def union(ctl_path, tile_path, dst, b=("J1", "J2")):
    m = union_netlists(json.load(open(ctl_path)), json.load(open(tile_path)), b)
    json.dump(m, open(dst, "w"), indent=1)


def merge(ctl_path, tile_path, dst, a="J20", b="J1"):
    m = merge_netlists(json.load(open(ctl_path)), json.load(open(tile_path)), a, b)
    json.dump(m, open(dst, "w"), indent=1)


def erc_items(path):
    d = json.load(open(path))
    out = []
    for sh in d.get("sheets", []):
        for v in sh.get("violations", []):
            out.append((v.get("severity"), v.get("type"), v.get("description")))
    return out


def erc(path, dump=None):
    items = erc_items(path)
    e = sum(1 for s, _, _ in items if s == "error")
    w = sum(1 for s, _, _ in items if s == "warning")
    print(f"ERC errors={e} warnings={w}")
    if dump:
        json.dump(sorted(map(list, items)), open(dump, "w"), indent=1)


def drc(path):
    d = json.load(open(path))
    # --severity-all also lists the violations the project excludes (a .kicad_dru rule with (severity exclusion),
    # Task 12c ruling R65): they carry "excluded": true and are counted apart, not as errors
    v = [x for x in d.get("violations", []) if not x.get("excluded")]
    ex = sum(1 for x in d.get("violations", []) if x.get("excluded"))
    # R65 allows only courtyard exclusions: anything else excluded is an error
    e = sum(1 for x in v if x.get("severity") == "error") + sum(
        1 for x in d.get("violations", []) if x.get("excluded") and x.get("type") != "courtyards_overlap")
    sh = sum(1 for x in v if x.get("type") == "shorting_items")
    un = len(d.get("unconnected_items", []))
    pa = len(d.get("schematic_parity", []))
    print(f"DRC errors={e} shorts={sh} unconnected={un} parity={pa}" + (f" excluded={ex}" if ex else ""))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "netlist":
        netlist(sys.argv[2], sys.argv[3])
    elif cmd == "erc":
        erc(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    elif cmd == "drc":
        drc(sys.argv[2])
    elif cmd == "merge":
        merge(*sys.argv[2:])
    elif cmd == "union":
        union(*sys.argv[2:])
