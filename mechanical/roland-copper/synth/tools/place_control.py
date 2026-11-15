"""Task C-2 (KiCad Python): control board footprints (sh101-control) onto their Roland places of page 8
-> data/control/placement.json, data/control/variants.json, work/control-placement-overlay.png.

    KPY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
    $KPY tools/place_control.py [--no-run]

Step 1 (here, pcbnew): sh101-control/sh-101_control_board.kicad_pcb is COPIED to a temp directory and the copy is
loaded (the working board is never opened by pcbnew, nothing is saved); every footprint's pads are written in the
footprint's LOCAL frame (unrotated, relative to the footprint origin, mm, y down) to work/place/control_footprints.json.
Self-check: the local pads, put back with rc.deviation's convention (rot clockwise, kicad_rot = (-rot) % 360, any
angle, also the -148.5 deg of the rotary switches), reproduce the board's absolute pads (0 failures, else exit 1).

Step 2 (venv): `python -m sc.place_control` (fit, variants, overlay).  `--no-run` stops after step 1.
"""
import argparse
import hashlib
import json
import math
import pathlib
import shutil
import subprocess
import sys
import tempfile

import pcbnew

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
BOARD = REPO / "sh101-control" / "sh-101_control_board.kicad_pcb"
VENV_PY = SYNTH.parent / ".venv" / "bin" / "python"
OUT = SYNTH / "work" / "place" / "control_footprints.json"
ND = 6


def mmv(v):
    return round(pcbnew.ToMM(v), ND)


def rotate_cw(pts, deg):
    """rc.deviation._rotate: visually clockwise on screen (y down)."""
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return [(x * c - y * s, x * s + y * c) for x, y in pts]


def export(board_path):
    raw = pathlib.Path(board_path).read_bytes()
    with tempfile.TemporaryDirectory() as td:
        path = pathlib.Path(td) / "control-copy.kicad_pcb"
        shutil.copyfile(board_path, path)
        board = pcbnew.LoadBoard(str(path))
        fps, fails = [], []
        for fp in board.GetFootprints():
            ref = fp.GetReference()
            if not ref:
                continue
            pos = fp.GetPosition()
            rot = fp.GetOrientationDegrees()
            side = "B" if fp.IsFlipped() else "F"
            pads = []
            for pad in fp.Pads():
                rel = pad.GetFPRelativePosition()
                a = pad.GetPosition()
                pads.append({"num": pad.GetNumber(), "lx": mmv(rel.x), "ly": mmv(rel.y), "x": mmv(a.x), "y": mmv(a.y),
                             "drill": mmv(min(pad.GetDrillSize().x, pad.GetDrillSize().y)),
                             "npth": pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH,
                             "size": [mmv(pad.GetSize(pcbnew.F_Cu).x), mmv(pad.GetSize(pcbnew.F_Cu).y)]})
            if side == "F" and pads:
                loc = [(p["lx"], p["ly"]) for p in pads]
                back = rotate_cw(loc, (-rot) % 360)
                px, py = mmv(pos.x), mmv(pos.y)
                err = max(math.hypot(bx + px - p["x"], by + py - p["y"]) for (bx, by), p in zip(back, pads))
                if err > 1e-3:
                    fails.append((ref, err))
            fps.append({"ref": ref, "value": fp.GetValue(), "fpid": fp.GetFPIDAsString(), "x": mmv(pos.x),
                        "y": mmv(pos.y), "rot": round(rot, 6), "side": side, "pads": pads})
    fps.sort(key=lambda f: f["ref"])
    return {"frame": "fp_local_mm",
            "note": "lx, ly: pad position in the footprint's own frame (unrotated, mm, y down); x, y: absolute on "
                    "sh101-control (board_mm); rot: KiCad GetOrientationDegrees (CCW on screen)",
            "source": {"file": str(pathlib.Path(board_path).resolve().relative_to(REPO)),
                       "sha256": hashlib.sha256(raw).hexdigest(), "read": "temporary copy, not saved"},
            "selfcheck_failures": fails, "footprints": fps}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", default=str(BOARD))
    ap.add_argument("--no-run", action="store_true")
    a = ap.parse_args()
    data = export(a.board)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    print(f"footprints: {len(data['footprints'])}  self-check failures: {len(data['selfcheck_failures'])} -> {OUT}")
    if data["selfcheck_failures"]:
        print(data["selfcheck_failures"][:10])
        sys.exit(1)
    if not a.no_run:
        r = subprocess.run([str(VENV_PY), "-m", "sc.place_control"], cwd=str(SYNTH))
        sys.exit(r.returncode)


if __name__ == "__main__":
    main()
