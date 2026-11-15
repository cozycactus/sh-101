#!/usr/bin/env python3
"""compare.py for schematic `control orig` (Task C-3): wire pads P<n> instead of the ribbon pin headers J1/J2/J4/J5/J6/J11.

compare.py is not changed: this wrapper runs its text with
- the contact table pointed at the pads: sheet contact n -> P<n>.1 (compare.py's own command-line override, as `extra`),
  for the 51 contacts of CONTACTS (1-12, 42-48, 57-61, 62-69, 74-82, 83-92);
- --swap17 and --netlist as verify.sh runs it;
- its one write (cmp/diff.json) redirected to --output, so the committed cmp/diff.json is not touched;
- Task C-3b, decision R18 (user, 15 Nov 2026): S1 of control orig is a DPDT (C&K L202011MS02Q), not the 3-pole switch of
  the sheet. Poles 2 and 3 of the sheet are in parallel (commons -> P5, lower throws -> P6), so they become the one pole 2
  of the DPDT. For --contacts orig the wrapper feeds compare.py the transcript with that merge done (S1.C3 -> S1.C2,
  S1.P3_LOWER -> S1.P2_LOWER; region_A.json itself is not changed) and lists it in the report under "decisions" -- an
  explicit decision, not a difference. For --contacts current "decisions" is empty (S1 is not on that board).
The netlist is built as verify.sh builds it (Task 5h): the control netlist and the 1U tile netlist (sh101-sw-1u) side by
side, no ribbon between them; the tile's cable connectors are J1_tile / J2_tile (SW-board contacts 26-33 / 49-56).

    python compare_orig.py                                  # control orig -> cmp/control-orig.json, cmp/diff-orig.json
    python compare_orig.py --contacts current --sch ../../../sh101-control/sh-101_control_board.kicad_sch \
        --netlist-out /tmp/ctl.json --output /tmp/diff-current.json      # the same run for the current control
"""
import argparse
import builtins
import hashlib
import importlib.util
import io
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
COMPARE = HERE / "compare.py"
TILE = ROOT / "sh101-sw-1u" / "sh101-sw-1u.kicad_sch"
ORIG_SCH = ROOT / "sh101-control-orig" / "sh101-control-orig.kicad_sch"
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
GROUPS = [(1, 12), (42, 48), (57, 61), (62, 69), (74, 82), (83, 92)]
ORIG_CONTACTS = {str(n): f"P{n}.1" for a, b in GROUPS for n in range(a, b + 1)}
SCAN = HERE.parent / "scan"
R18 = {"id": "R18", "what": "S1 POWER is a DPDT (C&K L202011MS02Q, R19): poles 2 and 3 of the sheet (in parallel) are "
                            "pole 2 of the DPDT; the sheet's pole-3 roles are read as pole-2 roles",
       "merge": {"S1.C3": "S1.C2", "S1.P3_LOWER": "S1.P2_LOWER"}}


def merged_transcript(path, merge):
    """The JSON text of a scan region with S1 roles renamed by `merge` (duplicates in a net dropped, order kept)."""
    d = json.loads(pathlib.Path(path).read_text())
    for n in d.get("nets", []):
        pins = []
        for p in n["pins"]:
            p = merge.get(p, p)
            if p not in pins:
                pins.append(p)
        n["pins"] = pins
    return json.dumps(d)


def _vs():
    spec = importlib.util.spec_from_file_location("verify_summary", ROOT / "mechanical/roland-copper/tools/verify_summary.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_netlist(sch, out):
    """kicad-cli netlists of `sch` and of the 1U tile, side by side (verify_summary union), written to `out`."""
    vs = _vs()
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        for name, s in (("ctl", sch), ("tile", TILE)):
            r = subprocess.run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", str(td / f"{name}.xml"),
                                str(s)], capture_output=True, text=True)
            if r.returncode:
                raise SystemExit(r.stderr)
            vs.netlist(td / f"{name}.xml", td / f"{name}.json")
        vs.union(td / "ctl.json", td / "tile.json", out)


def run(netlist, output, contacts="orig"):
    """Run compare.py on `netlist`; its report goes to `output` (plus "decisions"). Returns (report, printed summary line)."""
    argv = ["compare.py"]
    decisions = []
    if contacts == "orig":
        argv.append(json.dumps(ORIG_CONTACTS))
        decisions.append(R18)
    argv += ["--swap17", "--netlist", str(netlist)]
    target = (HERE / "diff.json").resolve()
    scan_dir = SCAN.resolve()
    real_open = builtins.open
    merge = {k: v for d in decisions for k, v in d["merge"].items()}

    def redirected(f, mode="r", *a, **kw):
        path = pathlib.Path(f).resolve()
        if "w" in mode and path == target:
            f = output
        elif "r" in mode and merge and path.parent == scan_dir and path.name.startswith("region_"):
            return io.StringIO(merged_transcript(path, merge))
        return real_open(f, mode, *a, **kw)

    old_argv = sys.argv
    lines = []
    g = {"__file__": str(COMPARE), "__name__": "compare_control", "open": redirected,
         "print": lambda *a, **k: lines.append(" ".join(map(str, a)))}
    try:
        sys.argv = argv
        exec(compile(COMPARE.read_text(), str(COMPARE), "exec"), g)
    finally:
        sys.argv = old_argv
    rep = json.loads(pathlib.Path(output).read_text())
    rep["decisions"] = decisions
    pathlib.Path(output).write_text(json.dumps(rep, indent=1) + "\n")
    return rep, "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sch", type=pathlib.Path, default=ORIG_SCH)
    ap.add_argument("--contacts", choices=("orig", "current"), default="orig")
    ap.add_argument("--netlist-out", type=pathlib.Path, default=HERE / "control-orig.json")
    ap.add_argument("--output", type=pathlib.Path, default=HERE / "diff-orig.json")
    a = ap.parse_args()
    build_netlist(a.sch, a.netlist_out)
    rep, line = run(a.netlist_out, a.output, a.contacts)
    print(line)
    print(f"compare.py {hashlib.sha256(COMPARE.read_bytes()).hexdigest()}")
    print(f"netlist {a.netlist_out} {hashlib.sha256(a.netlist_out.read_bytes()).hexdigest()}")
    print(f"report {a.output} {hashlib.sha256(a.output.read_bytes()).hexdigest()}")
