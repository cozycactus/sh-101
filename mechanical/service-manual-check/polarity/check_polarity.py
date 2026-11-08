#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Three-way polarity check for every polarized two-pin part on the SH-101
control board, plus the 1U tile schematic (D40-D46).

Checks, per part:
  1. service-manual scan transcript vs schematic netlist: which net is on the
     K / + pin and on the A / - pin;
  2. schematic pin vs working-PCB footprint pad: pad 1 of the KiCad D_*, LED_*
     and CP_* footprints is K / + (verified from the footprint silk), so pad 1
     must carry the schematic K / + net;
  3. the one board-drawing polarity reading recorded earlier (C63, ruling R36);
  4. the pad nets on the Task 12c board (read from a copy) must equal the
     working board's.

The KiCad files are opened read-only. Netlists are exported to a temporary
directory; the 12c board is copied to a temporary directory before it is read.

Run with any Python 3 (the script re-execs itself with KiCad's Python if
pcbnew is not importable), or explicitly with KiCad's Python:

  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 \
      mechanical/service-manual-check/polarity/check_polarity.py
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]                       # .../mechanical/service-manual-check/polarity
SERVICE = REPO / "mechanical" / "service-manual-check"
SCAN_DIR = SERVICE / "scan"

CONTROL_SCH = REPO / "sh101-control" / "sh-101_control_board.kicad_sch"
TILE_SCH = REPO / "sh101-sw-1u" / "sh101-sw-1u.kicad_sch"
WORK_PCB = REPO / "sh101-control" / "sh-101_control_board.kicad_pcb"
BOARD_12C = (REPO / "mechanical" / "roland-copper" / "work"
             / "view-12c-2026-11-08" / "sh101-control"
             / "sh-101_control_board.kicad_pcb")
C63_ROT = REPO / "mechanical" / "roland-copper" / "work" / "c63_rot.json"

KICAD_CLI = Path(os.environ.get(
    "KICAD_CLI", "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"))
KICAD_PYTHON = Path(os.environ.get(
    "KICAD_PYTHON",
    "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/"
    "Versions/Current/bin/python3"))


def ensure_pcbnew():
    """Import pcbnew, re-execing with KiCad's Python if necessary."""
    try:
        import pcbnew  # noqa: F401
        return pcbnew
    except ImportError:
        if KICAD_PYTHON.exists() and Path(sys.executable).resolve() != KICAD_PYTHON.resolve():
            os.execv(str(KICAD_PYTHON),
                     [str(KICAD_PYTHON), str(Path(__file__).resolve()), *sys.argv[1:]])
        raise


pcbnew = ensure_pcbnew()

# Scan reference -> KiCad reference aliases.  The scan uses the service-manual
# designators; the KiCad project uses the same numbers with different prefixes.
ALIAS = {"R_TR42E": "R195"}


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------
# netlist export / parsing


def export_netlist(sch: Path, out: Path) -> None:
    cmd = [str(KICAD_CLI), "sch", "export", "netlist", "--format", "kicadxml",
           "-o", str(out), str(sch)]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def parse_netlist(path: Path):
    root = ET.parse(path).getroot()

    libparts = {}
    for lp in root.find("libparts"):
        key = (lp.get("lib"), lp.get("part"))
        libparts[key] = {p.get("num"): (p.get("name") or "")
                         for p in lp.findall("pins/pin")}

    comps = {}
    for c in root.find("components"):
        ref = c.get("ref")
        lib = c.find("libsource").get("lib")
        part = c.find("libsource").get("part")
        pins = [p.get("num") for u in c.findall("units/unit")
                for p in u.findall("pins/pin")]
        desc = ""
        for f in c.findall("fields/field"):
            if f.get("name") == "Description":
                desc = f.text or ""
        comps[ref] = {
            "ref": ref,
            "value": c.findtext("value") or "",
            "footprint": c.findtext("footprint") or "",
            "lib": lib,
            "part": part,
            "pins": pins,
            "pin_names": libparts.get((lib, part), {}),
            "description": desc,
        }

    nets = []
    pin2net = {}
    for net in root.find("nets"):
        name = net.get("name")
        members = [(n.get("ref"), n.get("pin")) for n in net.findall("node")]
        nets.append({"name": name, "members": members})
        for m in members:
            pin2net[m] = name
    return comps, nets, pin2net


# --------------------------------------------------------------------------
# scan transcript

RAILS = {"+5V", "+14V", "+15V", "GND", "+9V", "-15V"}

CONTACTS = {}
for k in range(1, 13):
    CONTACTS[k] = ("J1", str(k))
for k in range(42, 49):
    CONTACTS[k] = ("J11", str(k - 41))
for k in range(57, 62):
    CONTACTS[k] = ("J2", str(k - 56))
for k in range(62, 70):
    CONTACTS[k] = ("J4", str(k - 61))
for k in range(74, 83):
    CONTACTS[k] = ("J5", str(k - 73))
for k in range(83, 93):
    CONTACTS[k] = ("J6", str(k - 82))


def load_scan():
    nets = []
    parts = {}
    for path in sorted(SCAN_DIR.glob("region_*.json")):
        data = json.load(open(path))
        for p in data.get("parts", []):
            parts.setdefault(p["ref"], []).append((path.name, p))
        for n in data.get("nets", []):
            nets.append({
                "region": path.name,
                "name": n.get("name"),
                "pins": n.get("pins", []),
                "note": n.get("note", ""),
                "uncertain": n.get("uncertain", False),
            })
    return nets, parts


SCAN_NETS, SCAN_PARTS = load_scan()


def scan_alias(ref: str, comps) -> str:
    ref = ALIAS.get(ref, ref)
    m = re.fullmatch(r"TR(\d+)", ref)
    if m:
        return f"Q{m.group(1)}"
    m = re.fullmatch(r"VR(\d+)", ref)
    if m:
        return f"RV{m.group(1)}"
    m = re.fullmatch(r"IC(\d+)", ref)
    if m:
        return f"U{m.group(1)}"
    m = re.fullmatch(r"S(\d+)", ref)
    if m and f"SW{m.group(1)}" in comps:
        return f"SW{m.group(1)}"
    return ref


def resolve_pin(ref: str, token, comps):
    """Translate a scan pin name to a KiCad symbol pin number, or None."""
    comp = comps[ref]
    if token is None:
        return None
    for num, name in comp["pin_names"].items():
        if name == token:
            return num
    if comp["part"] == "C_Polarized":
        if token == "+":
            return "1"
        if token == "-":
            return "2"
    if ref.startswith("Q") and token in ("E", "C", "B"):
        return {"E": "1", "C": "2", "B": "3"}[token]
    if token.isdigit() and token in comp["pins"]:
        return token
    return None


def translate_member(member: str, comps, board: str):
    """Translate scan net member -> (KiCad ref, pin number or None, raw)."""
    if member in RAILS or member.startswith("CN "):
        return None
    if re.fullmatch(r"P\d+", member):
        n = int(member[1:])
        if board == "tile":
            if 49 <= n <= 56:
                return ("J1", str(n - 48), member)
            return None
        if n in CONTACTS:
            ref, pin = CONTACTS[n]
            if ref in comps:
                return (ref, pin, member)
        return None
    bits = member.split(".", 1)
    ref = scan_alias(bits[0], comps)
    if ref not in comps:
        return None
    token = bits[1] if len(bits) > 1 else None
    return (ref, resolve_pin(ref, token, comps), member)


def pin_net(pin2net, ref, pin):
    return pin2net.get((ref, str(pin)))


def net_members(nets, name):
    for n in nets:
        if n["name"] == name:
            return n["members"]
    return []


def check_scan(ref, scan_pin, comps, nets, pin2net, board):
    """Compare one polar pin's scan net with the schematic net."""
    scan_ref = ref
    key = f"{scan_ref}.{scan_pin}"
    candidates = [n for n in SCAN_NETS if key in n["pins"]]
    if not candidates:
        return {"status": "silent", "scan_net": None, "missing": [], "unknown": []}

    # A pin normally belongs to one scan net.  If the transcript has variants,
    # the first net is the one the note describes; report any disagreement.
    net = candidates[0]
    pin = resolve_pin(ref, scan_pin, comps)
    sname = pin_net(pin2net, ref, pin)
    if sname is None:
        return {"status": "mismatch", "scan_net": net,
                "missing": [f"{ref}.{scan_pin} not in schematic"], "unknown": []}
    members = net_members(nets, sname)
    have = set(members)
    have_refs = {r for r, _ in have}

    missing = []
    unknown = []
    for m in net["pins"]:
        if m == key:
            continue
        t = translate_member(m, comps, board)
        if t is None:
            unknown.append(m)
            continue
        r, p, raw = t
        if p is None:
            if r not in have_refs:
                missing.append(raw)
        elif (r, p) not in have:
            missing.append(raw)

    return {
        "status": "match" if not missing else "mismatch",
        "scan_net": net,
        "schematic_net": sname,
        "members": members,
        "missing": missing,
        "unknown": unknown,
    }


def check_scan_bp(ref, comps, nets, pin2net, board):
    """C61 is bipolar: both scan nets must match the two schematic nets."""
    scan_keys = [n for n in SCAN_NETS if ref in n["pins"]]
    sch_nets = []
    for pin in ("1", "2"):
        name = pin_net(pin2net, ref, pin)
        if name and name not in [x["name"] for x in sch_nets]:
            sch_nets.append({"name": name, "members": net_members(nets, name)})
    results = []
    for sn in scan_keys:
        best = None
        for kn in sch_nets:
            have = set(kn["members"])
            have_refs = {r for r, _ in have}
            missing = []
            unknown = []
            for m in sn["pins"]:
                if m == ref:
                    continue
                t = translate_member(m, comps, board)
                if t is None:
                    unknown.append(m)
                    continue
                r, p, raw = t
                if p is None:
                    if r not in have_refs:
                        missing.append(raw)
                elif (r, p) not in have:
                    missing.append(raw)
            if not missing:
                best = (kn, unknown)
                break
        results.append({"scan_net": sn, "match": best,
                        "unknown": best[1] if best else []})
    ok = all(r["match"] for r in results)
    return {"status": "nonpolar" if ok else "mismatch", "results": results}


# --------------------------------------------------------------------------
# PCB


def load_board(path: Path):
    board = pcbnew.LoadBoard(str(path))
    parts = {}
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        pads = {}
        for p in fp.Pads():
            pos = p.GetPosition()
            pads[p.GetNumber()] = {
                "net": p.GetNetname(),
                "x": round(pcbnew.ToMM(pos.x), 4),
                "y": round(pcbnew.ToMM(pos.y), 4),
            }
        pos = fp.GetPosition()
        parts[ref] = {
            "footprint": str(fp.GetFPID().GetUniStringLibId()).split(":")[-1],
            "value": fp.GetValue(),
            "orientation": fp.GetOrientationDegrees(),
            "x": round(pcbnew.ToMM(pos.x), 4),
            "y": round(pcbnew.ToMM(pos.y), 4),
            "pads": pads,
        }
    return board, parts


PAD1_EVIDENCE = {
    "D_DO-35_SOD27_P10.16mm_Horizontal":
        "silk 'K' at pad 1; pad 2 at +10.16 mm; three cathode bars near pad 1",
    "LED_Rectangular_W5.0mm_H2.0mm":
        "double cathode bar on the pad-1 side (x=-1.17/-1.29 mm); pad 2 at +2.54 mm",
    "CP_Radial_D5.0mm_P2.00mm":
        "silk '+' mark at pad 1 (x=-1.55, y=-1.48 mm); pad 2 at +2.00 mm",
}


def pad1_evidence(footprint: str) -> str:
    return PAD1_EVIDENCE.get(footprint.split(":")[-1],
                            "no polarity mark (non-polar footprint)")


# --------------------------------------------------------------------------
# main


def main():
    work = Path(tempfile.mkdtemp(prefix="sh101-polarity-"))
    try:
        control_xml = work / "control.xml"
        tile_xml = work / "tile.xml"
        export_netlist(CONTROL_SCH, control_xml)
        export_netlist(TILE_SCH, tile_xml)

        ctl_comps, ctl_nets, ctl_pin2net = parse_netlist(control_xml)
        tile_comps, tile_nets, tile_pin2net = parse_netlist(tile_xml)

        # Copy the 12c board first, then read only the copy.
        board_copy = work / "sh-101_control_board.kicad_pcb"
        shutil.copy2(BOARD_12C, board_copy)
        assert sha256(BOARD_12C) == sha256(board_copy)
        _, work_parts = load_board(WORK_PCB)
        _, parts_12c = load_board(board_copy)

        # --- target selection -------------------------------------------
        def targets(comps):
            out = {}
            for ref, c in comps.items():
                if len(c["pins"]) != 2:
                    continue
                part = c["part"]
                desc = (c["description"] or "").lower()
                fp = c["footprint"]
                if part in ("D", "LED"):
                    out[ref] = "diode"
                elif part == "C_Polarized":
                    out[ref] = "cap_polar"
                elif ref == "C61":
                    out[ref] = "cap_bipolar"
                elif (("polarized" in desc and "unpolarized" not in desc)
                      or "electrolytic" in desc or "tantalum" in desc
                      or fp.startswith("Capacitor_THT:CP")):
                    out[ref] = "cap_polar_other"
            return out

        ctl_targets = targets(ctl_comps)
        tile_targets = targets(tile_comps)

        rows = []

        def add_row(board_name, ref, comps, nets, pin2net, pcb_parts, is_tile):
            kind = ctl_targets.get(ref) if not is_tile else tile_targets.get(ref)
            c = comps[ref]
            polar_pin = "K" if kind in ("diode", "led") else (
                "+" if kind.startswith("cap_polar") else None)
            other_pin = "A" if polar_pin == "K" else (
                "-" if polar_pin == "+" else None)

            if kind == "cap_bipolar":
                sc = check_scan_bp(ref, comps, nets, pin2net, "tile" if is_tile else "control")
                scan_status = sc["status"]
                scan_text = scan_part_text(ref)
                net_plus = pin_net(pin2net, ref, "1")
                net_minus = pin_net(pin2net, ref, "2")
                pads_ok = "n/a — non-polar"
                ev = pad1_evidence(c["footprint"])
                pads_note = ev
                d12 = check_12c_pads(ref, pcb_parts, parts_12c) if not is_tile else None
                drawing = "n/a — non-polar"
                verdict = "OK (non-polar)" if scan_status == "nonpolar" else "MISMATCH"
            else:
                s1 = check_scan(ref, polar_pin, comps, nets, pin2net,
                                "tile" if is_tile else "control")
                s2 = check_scan(ref, other_pin, comps, nets, pin2net,
                                "tile" if is_tile else "control")
                scan_status = ("match" if s1["status"] == "match" and s2["status"] == "match"
                               else ("silent" if s1["status"] == "silent" and s2["status"] == "silent"
                                     else "mismatch"))
                scan_text = scan_part_text(ref)
                net_plus = pin_net(pin2net, ref, polar_pin and resolve_pin(ref, polar_pin, comps))
                net_minus = pin_net(pin2net, ref, other_pin and resolve_pin(ref, other_pin, comps))
                ev = pad1_evidence(c["footprint"])
                if is_tile:
                    pads_ok = "n/a — tile PCB not built"
                    d12 = None
                else:
                    pads_ok = check_work_pads(ref, pcb_parts, pin2net)
                    d12 = check_12c_pads(ref, pcb_parts, parts_12c)
                drawing = check_drawing(ref, pcb_parts)
                verdict = "match" if scan_status == "match" and (
                    pads_ok.startswith("ok") or pads_ok.startswith("n/a")) and (
                    d12 is None or d12["ok"]) else "MISMATCH"
                pads_note = ev

            rows.append({
                "board": board_name,
                "ref": ref,
                "value": c["value"],
                "kind": kind,
                "scan_status": scan_status,
                "scan_text": scan_text,
                "net_plus": net_plus,
                "net_minus": net_minus,
                "pads_ok": pads_ok,
                "pads_note": pads_note,
                "d12": d12,
                "drawing": drawing,
                "verdict": verdict,
            })

        for ref in sorted(ctl_targets, key=natkey):
            add_row("control", ref, ctl_comps, ctl_nets, ctl_pin2net, work_parts, False)
        for ref in sorted(tile_targets, key=natkey):
            add_row("tile", ref, tile_comps, tile_nets, tile_pin2net, {}, True)

        # --- report -----------------------------------------------------
        print("Polarity check — control board + 1U tile")
        print(f"control targets: {', '.join(sorted(ctl_targets, key=natkey))}")
        print(f"tile targets:    {', '.join(sorted(tile_targets, key=natkey))}")
        print()
        for r in rows:
            print(f"[{r['board']}] {r['ref']} ({r['value']}) kind={r['kind']}")
            print(f"  scan: {r['scan_status']}")
            if r["scan_text"]:
                print(f"        {r['scan_text']}")
            print(f"  schematic K/+: {r['net_plus']}")
            print(f"  schematic A/-: {r['net_minus']}")
            print(f"  pads: {r['pads_ok']} — {r['pads_note']}")
            if r["d12"]:
                print(f"  12c:  {'ok' if r['d12']['ok'] else 'MISMATCH'} {r['d12'].get('detail','')}")
            print(f"  drawing: {r['drawing']}")
            print(f"  verdict: {r['verdict']}")
            print()

        mismatches = [r for r in rows if r["verdict"] == "MISMATCH"]
        print(f"parts: {len(rows)}  mismatches: {len(mismatches)}")
        if mismatches:
            for r in mismatches:
                print(f"  MISMATCH {r['ref']}: scan={r['scan_status']} pads={r['pads_ok']}")
            return 1
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


def scan_part_text(ref: str) -> str:
    if ref not in SCAN_PARTS:
        return ""
    note = SCAN_PARTS[ref][0][1].get("note", "")
    # D41-D46 are transcribed only as "SW BOARD"; the D40 note gives the
    # orientation of the whole series string.
    if (re.fullmatch(r"D4[1-6]", ref) and note.strip() == "SW BOARD"
            and "D40" in SCAN_PARTS):
        return ("SW BOARD; D40 note applies: "
                + SCAN_PARTS["D40"][0][1].get("note", ""))
    return note


def check_work_pads(ref: str, pcb_parts, pin2net) -> str:
    if ref not in pcb_parts:
        return "MISMATCH — part missing on working PCB"
    pads = pcb_parts[ref]["pads"]
    exp1 = pin2net.get((ref, "1"))
    exp2 = pin2net.get((ref, "2"))
    got1 = pads.get("1", {}).get("net")
    got2 = pads.get("2", {}).get("net")
    if got1 == exp1 and got2 == exp2:
        return f"ok — pad 1 ({got1}) = K/+, pad 2 ({got2}) = A/-"
    return (f"MISMATCH — pad 1 net {got1!r} vs schematic pin 1 {exp1!r}; "
            f"pad 2 net {got2!r} vs schematic pin 2 {exp2!r}")


def check_12c_pads(ref: str, working, board12c):
    if ref not in working or ref not in board12c:
        return {"ok": False, "detail": "part missing on one board"}
    w = working[ref]["pads"]
    c = board12c[ref]["pads"]
    diffs = []
    for num in sorted(set(w) | set(c), key=natkey):
        wn = w.get(num, {}).get("net")
        cn = c.get(num, {}).get("net")
        if wn != cn:
            diffs.append(f"pad {num}: working {wn!r} != 12c {cn!r}")
    return {"ok": not diffs, "detail": "; ".join(diffs)}


def check_drawing(ref: str, pcb_parts) -> str:
    if ref != "C63":
        return "not checked"
    rot = json.load(open(C63_ROT))
    after = rot["after"]
    p1 = after["pads"]["1"]
    p2 = after["pads"]["2"]
    cur = pcb_parts["C63"]["pads"]
    lower = cur["1"]["y"] > cur["2"]["y"]
    plus_5v = p1[2] == "+5V" and p2[2] == "GNDPWR"
    if lower and plus_5v:
        return ("match — R36: + на нижнем отверстии, шина +5 В; "
                f"pad 1 y={cur['1']['y']} (нижнее), net={cur['1']['net']}")
    return (f"MISMATCH — R36 требует + на нижнем отверстии/+5 В; "
            f"pad 1 y={cur['1']['y']}, net={cur['1']['net']}")


if __name__ == "__main__":
    sys.exit(main())
