"""Add (locked yes) to every top-level footprint of a KiCad PCB that lacks it, keeping every other byte.

Usage: lock_footprints.py <in.kicad_pcb> <out.kicad_pcb> [--unlock REF ...]
KiCad writes the flag as the first child of the footprint, right before its (layer ...) line.
Footprints named after --unlock are left as they are.  Stdlib only.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from splice import iter_blocks  # noqa: E402

_REF = re.compile(r'\n\t\t\(property "Reference" "([^"]*)"')


def lock_all(text, skip=()):
    """Return (new_text, number_of_footprints_locked)."""
    out, pos, n = [], 0, 0
    for i, j in iter_blocks(text, "footprint"):
        blk = text[i:j]
        m = _REF.search(blk)
        ref = m.group(1) if m else None
        if "\n\t\t(locked yes)" in blk or ref in skip:
            continue
        k = blk.find("\n\t\t(layer ")
        if k < 0:
            raise ValueError(f"no layer line in footprint {ref}")
        out.append(text[pos:i])
        out.append(blk[:k] + "\n\t\t(locked yes)" + blk[k:])
        pos = j
        n += 1
    out.append(text[pos:])
    return "".join(out), n


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    skip = sys.argv[sys.argv.index("--unlock") + 1:] if "--unlock" in sys.argv else []
    with open(src, "rb") as f:
        t = f.read().decode("utf-8")
    new, n = lock_all(t, skip)
    with open(dst, "wb") as f:
        f.write(new.encode("utf-8"))
    print(f"locked {n} footprints")
