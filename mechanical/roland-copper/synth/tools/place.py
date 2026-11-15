"""Task 5b (KiCad Python): Rev-A footprints onto their places on the Roland drawing -> data/placement.json.

    KPY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
    $KPY tools/place.py [--tag Rev-A] [--no-run]

Step 1 (here, pcbnew): the Rev-A board is read from the git tag (`git show Rev-A:sh-101.kicad_pcb` into a temp copy;
the working board is never opened, nothing is saved) and every footprint's pads are written in the footprint's LOCAL
frame (unrotated, relative to the footprint origin, mm, y down) to work/place/footprints.json.  Self-check: the local
pads, put back with rc.deviation's convention (rot clockwise, kicad_rot = (-rot) % 360), reproduce Rev-A's absolute
pads at Rev-A's orientation (0 failures, else exit 1).

Step 2 (venv, `python -m sc.place`, then `python -m sc.variants`): the fit itself (numpy / scipy / OpenCV) -> data/placement.json, data/variants.json,
work/placement-overlay.png.  `--no-run` stops after step 1.
"""
import argparse
import hashlib
import json
import math
import pathlib
import subprocess
import sys
import tempfile

import pcbnew

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
VENV_PY = SYNTH.parent / ".venv" / "bin" / "python"
OUT = SYNTH / "work" / "place" / "footprints.json"
ND = 6


def mmv(v):
    return round(pcbnew.ToMM(v), ND)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def rotate_cw(pts, deg):
    """rc.deviation._rotate: visually clockwise on screen (y down)."""
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return [(x * c - y * s, x * s + y * c) for x, y in pts]


def export(tag):
    commit = subprocess.run(["git", "-C", str(REPO), "rev-list", "-n", "1", tag], check=True,
                            capture_output=True, text=True).stdout.strip()
    text = subprocess.run(["git", "-C", str(REPO), "show", f"{tag}:sh-101.kicad_pcb"], check=True,
                          capture_output=True).stdout
    with tempfile.TemporaryDirectory() as td:
        path = pathlib.Path(td) / "reva-copy.kicad_pcb"
        path.write_bytes(text)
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
                pads.append({"num": pad.GetNumber(), "lx": mmv(rel.x), "ly": mmv(rel.y),
                             "x": mmv(a.x), "y": mmv(a.y),
                             "drill": mmv(min(pad.GetDrillSize().x, pad.GetDrillSize().y)),
                             "size": [mmv(pad.GetSize(pcbnew.F_Cu).x), mmv(pad.GetSize(pcbnew.F_Cu).y)]
                             if hasattr(pad, "GetSize") else None})
            # self-check (F side only; B side is mirrored and not placed by this task)
            if side == "F" and pads:
                loc = [(p["lx"], p["ly"]) for p in pads]
                back = rotate_cw(loc, (-rot) % 360)          # kicad_rot = (-rot_cw) % 360  <=>  rot_cw = (-kicad_rot) % 360
                px, py = mmv(pos.x), mmv(pos.y)
                err = max(math.hypot(bx + px - p["x"], by + py - p["y"]) for (bx, by), p in zip(back, pads))
                if err > 1e-3:
                    fails.append((ref, err))
            fps.append({"ref": ref, "value": fp.GetValue(), "fpid": fp.GetFPIDAsString(), "x": mmv(pos.x),
                        "y": mmv(pos.y), "rot": round(rot, 6), "side": side, "pads": pads})
    fps.sort(key=lambda f: f["ref"])
    return {"frame": "fp_local_mm", "note": "lx, ly: pad position in the footprint's own frame (unrotated, mm, y down); "
            "x, y: Rev-A absolute (euro_mm); rot: KiCad GetOrientationDegrees (CCW on screen)",
            "source": {"tag": tag, "commit": commit, "file": "sh-101.kicad_pcb", "sha256": sha256_bytes(text)},
            "selfcheck_failures": fails, "footprints": fps}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="Rev-A")
    ap.add_argument("--no-run", action="store_true")
    a = ap.parse_args()
    data = export(a.tag)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    print(f"footprints: {len(data['footprints'])}  self-check failures: {len(data['selfcheck_failures'])} -> {OUT}")
    if data["selfcheck_failures"]:
        print(data["selfcheck_failures"][:10])
        sys.exit(1)
    if not a.no_run:
        for mod in ("sc.place", "sc.variants"):
            r = subprocess.run([str(VENV_PY), "-m", mod], cwd=str(SYNTH))
            if r.returncode:
                sys.exit(r.returncode)


if __name__ == "__main__":
    main()
