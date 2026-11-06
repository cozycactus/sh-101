"""Write work/targets.json and work/deviation-current.md."""
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.deviation import best_fit  # noqa: E402
from rc.holes import Hole  # noqa: E402
from rc.targets import BOM_REFS, apply_curation, load_curated, lugs_for, targets_for  # noqa: E402


def main():
    work = ROOT / "work"
    board = json.loads((work / "board.json").read_text())
    curated = load_curated()
    holes = [Hole(h["x"], h["y"], h["r"], h["pad_r"]) for h in json.loads((work / "holes.json").read_text())]
    holes = apply_curation(holes, curated)
    tg = targets_for(board, holes, curated)
    (work / "targets.json").write_text(json.dumps({k: [list(p) for p in v] for k, v in tg.items()}, indent=0))
    pads = {}
    for p in board["pads"]:
        pads.setdefault(p["ref"], []).append((p["x"], p["y"], p["num"]))
    rows = []
    for ref in sorted(tg, key=lambda r: (r not in BOM_REFS, r.rstrip("0123456789"), int("".join(c for c in r if c.isdigit())))):
        allp = pads.get(ref, [])
        elec = [q for q in allp if q[2].isdigit()] if ref in BOM_REFS else allp
        mount = len(allp) - len(elec)
        pa = np.array([(x, y) for x, y, _ in elec])
        t = np.array(tg[ref])
        if len(pa) == 0 or len(t) == 0:
            continue
        f = best_fit(pa, t)
        extra = ",".join(elec[i][2] or "-" for i in f.extra_pads) or "-"
        rows.append((ref, ref in BOM_REFS, len(pa), len(t), f.rot, f.max_dev, extra, len(f.missing_targets),
                     len(lugs_for(curated, ref)), mount))
    L = ["# Deviation of current footprints from the original pin layout", "",
         "BOM parts: electrical pads (numeric pad numbers) are fitted to the original pin list only; lugs = original mounting holes (holes-curated.json \"lugs\"), cur mount = current non-electrical pads.  max_dev: largest pad-to-target distance (mm) after the best rotation and shift; "
         "extra pads: current pads without an original hole; missing: original holes without a pad.", "",
         "## BOM-group parts (input for Task 4)", "",
         "| part | pads | targets | rot | max_dev mm | extra pads | missing holes | orig lugs | cur mount pads |", "|---|---|---|---|---|---|---|---|---|"]
    fmt = lambda r: f"| {r[0]} | {r[2]} | {r[3]} | {r[4]} | {r[5]:.2f} | {r[6]} | {r[7]} | {r[8]} | {r[9]} |"
    L += [fmt(r) for r in rows if r[1]]
    L += ["", "## Other parts (automatic membership)", "",
          "| part | pads | targets | rot | max_dev mm | extra pads | missing holes | orig lugs | cur mount pads |", "|---|---|---|---|---|---|---|---|---|"]
    L += [fmt(r) for r in rows if not r[1]]
    (work / "deviation-current.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
