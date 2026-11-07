"""Task 5h (user decisions 2026-11-07), text level, stdlib only.  Edits candidate copies IN PLACE, never the working
project (sh101-control/).

usage: apply_5h.py remove <pcb> <sch> [report.json]
           part A: J7, J8, J20 leave the control board (the 1U tile cables go straight to synth J7 / J8):
           schematic - the three symbols, the 32 SWB_* labels on their pins, the ribbon note, and the lib symbols that
           only J7 / J20 used (KiCad drops an unused cached lib symbol on save); PCB - the three footprint blocks
           (their pads are the only carriers of the 16 /SWB_* nets: KiCad 10 boards keep no net table).
           Whole blocks only: every other byte stays.
       apply_5h.py clear <pcb> <slider> <resistor> [report.json]
           part B, ruling R59, step 2: when a slider lug is still closer than the board clearance to a resistor pad
           after the smaller lug land, move the resistor along its own axis by the smallest 0.01 mm step (either
           way) that clears every pad of the slider; only the block's (at x y r) line changes (footprint children
           are local).  Circles (lugs, resistor pads) are exact; a non-circular slider pad counts as its
           circumscribed circle.

The tile's own files (sh101-sw-1u) are Task 14's: its cable will go to synth J7 / J8.
"""
import json
import math
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from splice import blocks_by_ref, iter_blocks  # noqa: E402

REPO = HERE.parents[2]
REMOVED = ("J7", "J8", "J20")
LABEL_PREFIX = "SWB_"
NOTE = "to the SW BOARD tile: sh101-sw-1u J1"
CLEAR = 0.4                     # the board's minimum copper clearance (sh-101_control_board.kicad_pro)
STEP = 0.01


def refuse_working(*paths):
    work = (REPO / "sh101-control").resolve()
    for f in paths:
        if pathlib.Path(f).resolve().parent == work:
            raise SystemExit(f"refusing to edit the working project in place: {f}")


# ---------------------------------------------------------------------------------------------------- part A
def _ref(block):
    m = re.search(r'\n\t\t\(property "Reference" "([^"]*)"', block)
    return m.group(1) if m else None


def _lib_span(text, name):
    i = text.find(f'\n\t\t(symbol "{name}"\n')
    if i < 0:
        return None
    j = text.find("\n\t\t)", i + 1)
    return i, j + 4


def remove_sch(text):
    """-> (new text, report).  Deletes whole top-level blocks (and lib_symbols entries nothing uses any more)."""
    spans, rep = [], {"symbols": [], "labels": [], "notes": 0, "lib_symbols": []}
    lib_ids = {}
    for i, j in iter_blocks(text, "symbol"):
        r = _ref(text[i:j])
        if r in REMOVED:
            spans.append((i, j))
            rep["symbols"].append(r)
            lib_ids[r] = re.search(r'\n\t\t\(lib_id "([^"]*)"\)', text[i:j]).group(1)
    if sorted(rep["symbols"]) != sorted(REMOVED):
        raise SystemExit(f"symbols found {rep['symbols']}, expected {list(REMOVED)}")
    for i, j in iter_blocks(text, "label"):
        if text[i:j].startswith(f'\n\t(label "{LABEL_PREFIX}'):
            spans.append((i, j))
            rep["labels"].append(re.match(r'\n\t\(label "([^"]*)"', text[i:j]).group(1))
    for i, j in iter_blocks(text, "text"):
        if NOTE in text[i:j]:
            spans.append((i, j))
            rep["notes"] += 1
    if len(rep["labels"]) != 32 or rep["notes"] != 1:
        raise SystemExit(f"expected 32 {LABEL_PREFIX} labels and 1 note, got {len(rep['labels'])} / {rep['notes']}")
    out, pos = [], 0
    for i, j in sorted(spans):
        out.append(text[pos:i])
        pos = j
    new = "".join(out) + text[pos:]
    for name in sorted(set(lib_ids.values())):
        if f'(lib_id "{name}")' in new:
            continue
        s = _lib_span(new, name)
        if s is None:
            raise SystemExit(f"lib symbol {name} not found")
        new = new[:s[0]] + new[s[1]:]
        rep["lib_symbols"].append(name)
    if LABEL_PREFIX in new:
        raise SystemExit(f"{LABEL_PREFIX} still in the schematic")
    rep["lib_ids"] = lib_ids
    return new, rep


def remove_pcb(text):
    blocks = blocks_by_ref(text, set(REMOVED))
    if set(blocks) != set(REMOVED):
        raise SystemExit(f"footprints found {sorted(blocks)}, expected {list(REMOVED)}")
    rep = {"footprints": sorted(blocks), "nets": sorted(set(re.findall(r'\(net "(/SWB_[^"]*)"\)',
                                                                        "".join(blocks.values()))))}
    for b in blocks.values():
        if text.count(b) != 1:
            raise SystemExit("footprint block not unique")
        text = text.replace(b, "")
    if "/SWB_" in text:
        raise SystemExit("an /SWB_ net is still on the board (copper?)")
    return text, rep


# ---------------------------------------------------------------------------------------------------- part B
_AT = re.compile(r"\n\t\t\(at (-?[\d.]+) (-?[\d.]+)(?: (-?[\d.]+))?\)")
_PAD = re.compile(r'\n\t\t\(pad "([^"]*)" (thru_hole|np_thru_hole|smd) (\w+)\n\t\t\t\(at (-?[\d.]+) (-?[\d.]+)[^\n]*\n'
                  r'\t\t\t\(size ([\d.]+) ([\d.]+)\)')


def rot(x, y, deg):
    """KiCad orientation (visually CCW, y down): local -> board offset."""
    t = math.radians(deg)
    return x * math.cos(t) + y * math.sin(t), -x * math.sin(t) + y * math.cos(t)


def at(block):
    m = _AT.search(block)
    return float(m.group(1)), float(m.group(2)), float(m.group(3) or 0), m


def pad_circles(block, x=None, y=None):
    """[(num, bx, by, radius)] of a block's copper pads; a non-circle by its circumscribed circle."""
    bx0, by0, r, _ = at(block)
    bx0, by0 = (bx0 if x is None else x), (by0 if y is None else y)
    out = []
    for m in _PAD.finditer(block):
        if m.group(2) == "np_thru_hole":
            continue
        dx, dy = rot(float(m.group(4)), float(m.group(5)), r)
        w, h = float(m.group(6)), float(m.group(7))
        rad = w / 2 if m.group(3) == "circle" else math.hypot(w, h) / 2
        out.append((m.group(1), bx0 + dx, by0 + dy, rad))
    return out


def min_gap(a, b):
    return min(math.dist((p[1], p[2]), (q[1], q[2])) - p[3] - q[3] for p in a for q in b)


def fmt(v):
    s = f"{round(v, 6):.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def clear(text, slider, resistor, limit=2.0):
    """-> (new text, report): the resistor moved along its own axis by the smallest STEP multiple that puts all its
    pads >= CLEAR from every pad of the slider; no move if they already clear."""
    blocks = blocks_by_ref(text, {slider, resistor})
    sb, rb = blocks[slider], blocks[resistor]
    sp = pad_circles(sb)
    x, y, r, m = at(rb)
    ux, uy = rot(1.0, 0.0, r)                       # the resistor's axis: local x (its two pads lie on it)
    g0 = min_gap(sp, pad_circles(rb))
    rep = {"slider": slider, "resistor": resistor, "gap_before": round(g0, 4), "axis": [round(ux, 6), round(uy, 6)]}
    if g0 >= CLEAR:
        return text, dict(rep, move=0.0, gap_after=round(g0, 4))
    for k in range(1, int(limit / STEP) + 1):
        for s in (1, -1):
            d = s * k * STEP
            nx, ny = round(x + d * ux, 6), round(y + d * uy, 6)
            g = min_gap(sp, pad_circles(rb, nx, ny))
            if g >= CLEAR:
                line = f"\n\t\t(at {fmt(nx)} {fmt(ny)}" + (f" {m.group(3)})" if m.group(3) else ")")
                nb = rb[:m.start()] + line + rb[m.end():]
                if text.count(rb) != 1:
                    raise SystemExit(f"{resistor}: block not unique")
                return text.replace(rb, nb), dict(rep, move=round(d, 4), at_before=[x, y], at_after=[nx, ny],
                                                  gap_after=round(g, 4))
    raise SystemExit(f"{resistor}: no move within {limit} mm clears {slider}")


def main():
    a = sys.argv[1:]
    if len(a) >= 3 and a[0] == "remove":
        pcb, sch = pathlib.Path(a[1]), pathlib.Path(a[2])
        refuse_working(pcb, sch)
        s, rs = remove_sch(sch.read_text())
        p, rp = remove_pcb(pcb.read_text())
        sch.write_text(s)
        pcb.write_text(p)
        rep = {"schematic": rs, "pcb": rp}
        out = a[3] if len(a) > 3 else None
    elif len(a) >= 4 and a[0] == "clear":
        pcb = pathlib.Path(a[1])
        refuse_working(pcb)
        p, rep = clear(pcb.read_text(), a[2], a[3])
        pcb.write_text(p)
        out = a[4] if len(a) > 4 else None
    else:
        raise SystemExit(__doc__)
    if out:
        pathlib.Path(out).write_text(json.dumps(rep, indent=1) + "\n")
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
