#!/usr/bin/env python3
"""compare.py for schematic `orig` (Task 6b): wire pads P<n> instead of the Rev-A connector pins.

compare.py and mapping.json are not changed: this wrapper loads compare.py as a module and hands it a copy of mapping.json
whose contacts point at P<n>.1 (contact n of the sheet = wire pad P<n> of `orig`) instead of the Rev-A connector pin
(J15.1, J1.83, ...). Everything else (aliases, equivalences, scan regions, review) is the same, so the result can be put
side by side with the euro run (cmp/diff.json).

    python compare_orig.py [--netlist cmp/synth-orig.json] [--output cmp/diff-orig.json]
"""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def load_compare():
    spec = importlib.util.spec_from_file_location("compare_synth", HERE / "compare.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def orig_mapping(mapping):
    m = copy.deepcopy(mapping)
    for k, c in m["contacts"].items():
        c["reva_pin"] = c["pin"]
        c["pin"] = f"P{int(k)}.1"
    return m


def run(netlist, literal=False):
    cmp = load_compare()
    src = HERE / "mapping.json"
    mapping = orig_mapping(json.loads(src.read_text()))
    read = cmp.read

    def patched(p):
        return copy.deepcopy(mapping) if Path(p).resolve() == src else read(p)

    cmp.read = patched
    report = cmp.run(Path(netlist).resolve(), literal=literal)
    key = str(src.relative_to(ROOT))
    report["inputs"][key + " (orig: contacts -> P<n>.1)"] = hashlib.sha256(
        json.dumps(mapping, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    report["inputs"][str((HERE / "compare_orig.py").relative_to(ROOT))] = hashlib.sha256(
        (HERE / "compare_orig.py").read_bytes()).hexdigest()
    report["variant"] = "orig"
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--netlist", type=Path, default=HERE / "cmp/synth-orig.json")
    ap.add_argument("--output", type=Path, default=HERE / "cmp/diff-orig.json")
    ap.add_argument("--literal-references", action="store_true")
    a = ap.parse_args()
    r = run(a.netlist, literal=a.literal_references)
    Path(a.output).write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(r["summary"], ensure_ascii=False, indent=2))
