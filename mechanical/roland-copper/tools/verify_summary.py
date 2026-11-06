"""Helpers for verify.sh (system python3, stdlib only).

  netlist <kicadxml> <out.json>        -> {"parts": {ref: {value, fp}}, "nets": {name: ["REF.PIN"]}}
  erc <erc.json>                        -> prints "ERC errors=N warnings=N", writes multiset to $2 if given
  drc <drc.json>                        -> prints "DRC errors=N shorts=N unconnected=N parity=N"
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
    v = d.get("violations", [])
    e = sum(1 for x in v if x.get("severity") == "error")
    sh = sum(1 for x in v if x.get("type") == "shorting_items")
    un = len(d.get("unconnected_items", []))
    pa = len(d.get("schematic_parity", []))
    print(f"DRC errors={e} shorts={sh} unconnected={un} parity={pa}")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "netlist":
        netlist(sys.argv[2], sys.argv[3])
    elif cmd == "erc":
        erc(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    elif cmd == "drc":
        drc(sys.argv[2])
