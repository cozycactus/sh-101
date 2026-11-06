"""Task 10: find the J jumpers on the drawing -> work/jumpers.json, work/jumpers-review.md,
crops work/jumpers/*.png.  Cross-check against net-less F.Cu segments of the current board
(work/fcu_jumpers.json, exported with KiCad Python by `--export-board`)."""
import json
import math
import pathlib
import subprocess
import sys
from collections import Counter

import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.geom import K, load_ref_gray, mm_to_px  # noqa: E402
from rc.holes import Hole  # noqa: E402
from rc.jumpers import dash_mask, find  # noqa: E402
from rc.register import Warp  # noqa: E402
from rc.targets import apply_curation, load_curated  # noqa: E402

WORK = ROOT / "work"
PCB = ROOT.parents[1] / "sh101-control" / "sh-101_control_board.kicad_pcb"
KPY = "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"
MATCH_TOL = 2.0      # mm, a drawing end matches a board via within this

EXPORT = """
# every F.Cu segment of the board (net name '' = net-less); the comparison keeps the 1.0 mm ones
import json, sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
out = []
for t in b.GetTracks():
    if t.GetClass() == 'PCB_TRACK' and t.GetLayerName() == 'F.Cu':
        out.append({'a': [pcbnew.ToMM(t.GetStart().x), pcbnew.ToMM(t.GetStart().y)],
                    'b': [pcbnew.ToMM(t.GetEnd().x), pcbnew.ToMM(t.GetEnd().y)],
                    'width': round(pcbnew.ToMM(t.GetWidth()), 3), 'net': t.GetNetname()})
json.dump(out, open(sys.argv[2], 'w'), indent=0)
"""


def export_fcu():
    s = WORK / "fcu_export.py"
    s.write_text(EXPORT)
    subprocess.run([KPY, str(s), str(PCB), str(WORK / "fcu_jumpers.json")], check=True)


def crop(img, a, b, name, color):
    (x0, y0), (x1, y1) = mm_to_px(*a), mm_to_px(*b)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    r = int(max(abs(x1 - x0), abs(y1 - y0)) / 2 + 3 / K)
    xa, ya = max(int(cx) - r, 0), max(int(cy) - r, 0)
    xb, yb = min(int(cx) + r, img.shape[1]), min(int(cy) + r, img.shape[0])
    c = cv2.cvtColor(img[ya:yb, xa:xb], cv2.COLOR_GRAY2BGR)
    for p in (a, b):
        px, py = mm_to_px(*p)
        cv2.circle(c, (int(px - xa), int(py - ya)), int(0.5 / K), color, 1)
    cv2.line(c, (int(x0 - xa), int(y0 - ya)), (int(x1 - xa), int(y1 - ya)), color, 1)
    sc = 600 / max(c.shape[:2])
    if sc != 1:
        c = cv2.resize(c, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(WORK / "jumpers" / name), c)


def main():
    (WORK / "jumpers").mkdir(exist_ok=True)
    if "--export-board" in sys.argv or not (WORK / "fcu_jumpers.json").exists():
        export_fcu()
    gray = load_ref_gray()
    mask = dash_mask(np.load(WORK / "masks" / "masks.npz")["silk"])
    warp = Warp.load()
    holes = apply_curation([Hole(h["x"], h["y"], h["r"], h["pad_r"])
                            for h in json.loads((WORK / "holes.json").read_text())], load_curated())
    copper = json.loads((WORK / "copper_geom.json").read_text())
    rej = []
    curated = load_curated().get("jumpers", []) if "--no-curated" not in sys.argv else []
    js = find(mask, warp, holes, copper, rej, curated)
    for i, j in enumerate(js):
        j["id"] = i
    (WORK / "jumpers.json").write_text(json.dumps(js, indent=1))

    allf = json.loads((WORK / "fcu_jumpers.json").read_text())
    # today's jumper segments: F.Cu, width 1.0 (the 0.7 F.Cu pieces are ordinary stubs)
    old = [o for o in allf if o["width"] >= 0.99 and math.hypot(o["a"][0] - o["b"][0], o["a"][1] - o["b"][1]) >= 1.0]
    stubs = sum(1 for o in allf if o["width"] >= 0.99) - len(old)

    def near(p, q):
        return math.hypot(p[0] - q[0], p[1] - q[1]) <= MATCH_TOL

    def same(j, o):
        return (near(j["a"], o["a"]) and near(j["b"], o["b"])) or (near(j["a"], o["b"]) and near(j["b"], o["a"]))

    new_only = [j for j in js if not any(same(j, o) for o in old)]
    old_only = [o for o in old if not any(same(j, o) for j in js)]
    for f in (WORK / "jumpers").glob("*.png"):
        if not f.name.startswith("confirm_"):
            f.unlink()
    for j in js:
        crop(gray, j["a"], j["b"], f"j{j['id']:02d}.png", (0, 0, 255) if j in new_only else (0, 160, 0))
    for k, o in enumerate(old_only):
        crop(gray, o["a"], o["b"], f"old{k:02d}.png", (255, 0, 0))

    fl = Counter()
    for j in js:
        for s in ("flag_a", "flag_b"):
            fl[j[s] or "unresolved"] += 1
    hist = Counter(int(j["length"] // 2) * 2 for j in js)
    two = [j for j in js if j["comp_a"] is not None and j["comp_b"] is not None]
    diff = [j for j in two if j["comp_a"] != j["comp_b"]]
    L = ["# Jumpers (Task 10)", "",
         f"- jumpers found on the drawing: {len(js)}; F.Cu segments of width 1.0 and length >= 1 mm on the current board: {len(old)} ({sum(1 for o in old if not o['net'])} net-less; {stubs} shorter stubs between vias ignored)",
         f"- end flags: {dict(fl)}",
         f"- both ends on copper: {len(two)}; linking two different components: {len(diff)}; "
         f"same component: {len(two) - len(diff)}",
         f"- length histogram (2 mm bins): {dict(sorted(hist.items()))}",
         f"- on the drawing and on the board (ends within {MATCH_TOL} mm): {len(js) - len(new_only)}", "",
         f"## On the drawing, missing on the board ({len(new_only)})", ""]
    for j in new_only:
        L.append(f"- j{j['id']:02d}  a={j['a']} b={j['b']} len={j['length']} comps={j['comp_a']}/{j['comp_b']} "
                 f"flags={j['flag_a']}/{j['flag_b']}  crop work/jumpers/j{j['id']:02d}.png")
    L += ["", f"## On the board, not found on the drawing ({len(old_only)})", ""]
    for k, o in enumerate(old_only):
        L.append(f"- a={[round(v, 2) for v in o['a']]} b={[round(v, 2) for v in o['b']]} net={o['net']!r} "
                 f"len={math.hypot(o['a'][0] - o['b'][0], o['a'][1] - o['b'][1]):.2f}  crop work/jumpers/old{k:02d}.png")
    L += ["", "## Suspect (length < 9.5 mm, the standard jumper is ~10 mm)", ""]
    for j in js:
        if j["suspect"]:
            L.append(f"- j{j['id']:02d} a={j['a']} b={j['b']} len={j['length']} comps={j['comp_a']}/{j['comp_b']} "
                     f"flags={j['flag_a']}/{j['flag_b']} dashes={j['n_dashes']}; evidence: work/jumpers/confirm_*.png "
                     "(hand-checked); the dash column is short on the drawing (dashes at the pad only)")
    L += ["", f"## Dash lines rejected as not jumpers ({len(rej)})", ""]
    for k, r in enumerate(rej):
        L.append(f"- a={r['a']} b={r['b']} len={r['length']} dashes={r['n_dashes']} "
                 f"flags={r['flag_a']}/{r['flag_b']} comps={r['comp_a']}/{r['comp_b']}  crop work/jumpers/rej{k:02d}.png")
        crop(gray, r["a"], r["b"], f"rej{k:02d}.png", (0, 140, 255))
    L += ["", "## All jumpers (flag = how the end was resolved: hole, dash_on_pad, extended, curated)", ""]
    for j in js:
        L.append(f"- j{j['id']:02d} a={j['a']} b={j['b']} len={j['length']} comps={j['comp_a']}/{j['comp_b']} "
                 f"flags={j['flag_a']}/{j['flag_b']} dashes={j['n_dashes']}")
    (WORK / "jumpers-review.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:12]))


if __name__ == "__main__":
    main()
