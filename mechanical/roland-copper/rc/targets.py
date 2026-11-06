"""Original pin layout ("target") of every part, from the original hole centres.

Rulings: R9 curation file (holes-curated.json), R10 hole membership.
"""
import json
import math
import pathlib
import re

from .holes import Hole

ROOT = pathlib.Path(__file__).resolve().parents[1]
CURATED = ROOT / "holes-curated.json"
EXPAND = 2.0          # mm, courtyard expansion
REMOVE_TOL = 0.5      # mm, a removal matches the nearest automatic hole within this

BOM_REFS = ([f"RV{i}" for i in range(9, 26)] + ["S2", "S3", "SW4", "SW5", "S6", "S7"])
AUTO_RE = re.compile(r"^(R|C|D|Q|U)\d+$")


def load_curated(path=CURATED):
    d = json.loads(pathlib.Path(path).read_text())
    for k in ("add", "remove"):
        d.setdefault(k, [])
    for k in ("parts", "lugs", "slots", "notes"):
        d.setdefault(k, {})
    return d


def lugs_for(curated, ref):
    """Mounting / lug / frame holes of a BOM part (not electrical pins)."""
    return [tuple(p) for p in curated.get("lugs", {}).get(ref, [])]


def apply_curation(holes, curated):
    """holes + add - remove.  A removal drops the nearest automatic hole within 0.5 mm."""
    out = list(holes)
    for rm in curated.get("remove", []):
        best = min(range(len(out)), key=lambda i: math.hypot(out[i].x - rm["x"], out[i].y - rm["y"]),
                   default=None)
        if best is not None and math.hypot(out[best].x - rm["x"], out[best].y - rm["y"]) <= REMOVE_TOL:
            out.pop(best)
    for ad in curated.get("add", []):
        out.append(Hole(ad["x"], ad["y"], 0.0, 0.0))
    return out


def _owner(h, fps, pads_by_ref):
    best, bd = None, 1e9
    for f in fps:
        c = f.get("crtyd")
        if not c:
            continue
        if not (c[0] - EXPAND <= h.x <= c[2] + EXPAND and c[1] - EXPAND <= h.y <= c[3] + EXPAND):
            continue
        d = min((math.hypot(p["x"] - h.x, p["y"] - h.y) for p in pads_by_ref.get(f["ref"], [])),
                default=1e9)
        if d < bd:
            best, bd = f["ref"], d
    return best


def targets_for(board, holes, curated=None):
    """holes: corrected hole list (holes.json + add - remove).  Returns {ref: [(x, y), ...]}."""
    curated = load_curated() if curated is None else curated
    pads_by_ref = {}
    for p in board["pads"]:
        pads_by_ref.setdefault(p["ref"], []).append(p)
    fps = board["footprints"]
    out = {}
    for ref in BOM_REFS:
        if ref not in curated["parts"]:
            raise KeyError(f"{ref}: missing from holes-curated.json 'parts'")
        out[ref] = [tuple(p) for p in curated["parts"][ref]]
    for h in holes:
        ref = _owner(h, fps, pads_by_ref)
        if ref and AUTO_RE.match(ref):
            out.setdefault(ref, []).append((h.x, h.y))
    return out
