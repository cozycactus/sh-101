"""Cut the control board to the Eurorack 3U row (Task 5a, spec amendment 1).

usage: eurorack_cut.py <board.kicad_pcb> --bottom <y_mm>

Edits the PCB IN PLACE, at text level (every other byte stays as it was; run it on candidate/,
never on sh101-control/):
  - the bottom edge of the Edge.Cuts outline (one gr_rect) moves to y_mm; the other edges stay;
  - the footprints CUT_REFS are removed: the SW-board buttons SW8-SW14 and LEDs D40-D46 (they move
    to the Intellijel 1U tile, sh101-sw-1u/) and the mounting hole H8;
  - every segment / arc with an end (or arc midpoint) below y_mm and every via below y_mm is removed.
Every removed object is printed.  Objects that also reach below y_mm but are not copper
(dimensions, reference images, texts) are listed as kept.  A footprint that is not in CUT_REFS
but sits below y_mm, or a zone that reaches below y_mm, stops the tool with an error.
Stdlib only.
"""
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from splice import blocks_by_ref, iter_blocks, remove_blocks  # noqa: E402

CUT_REFS = tuple([f"SW{i}" for i in range(8, 15)] + [f"D{i}" for i in range(40, 47)] + ["H8"])
COPPER_KINDS = ("segment", "arc", "via")
_NUM = r"(-?[\d.]+)"
_XY = re.compile(r"\((?:start|mid|end|at|xy) " + _NUM + " " + _NUM)
_UUID = re.compile(r'\n\t\t\(uuid "([^"]*)"\)')


def fmt(v):
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _uuid(block):
    m = _UUID.search(block)
    return m.group(1) if m else "?"


def outline_rect(text):
    """(start, end, x0, y0, x1, y1) of the board outline, which must be exactly one Edge.Cuts gr_rect."""
    rects, others = [], []
    for kind in ("gr_rect", "gr_line", "gr_arc", "gr_poly", "gr_circle", "gr_curve"):
        for i, j in iter_blocks(text, kind):
            if '\n\t\t(layer "Edge.Cuts")' in text[i:j]:
                (rects if kind == "gr_rect" else others).append((i, j))
    if len(rects) != 1 or others:
        raise ValueError(f"expected one Edge.Cuts gr_rect, found {len(rects)} rects and {len(others)} other shapes")
    i, j = rects[0]
    blk = text[i:j]
    sx, sy = map(float, re.search(r"\n\t\t\(start " + _NUM + " " + _NUM + r"\)", blk).groups())
    ex, ey = map(float, re.search(r"\n\t\t\(end " + _NUM + " " + _NUM + r"\)", blk).groups())
    return i, j, min(sx, ex), min(sy, ey), max(sx, ex), max(sy, ey)


def outline_height(text):
    _, _, _, y0, _, y1 = outline_rect(text)
    return round(y1 - y0, 6)


def _points(block):
    return [(float(x), float(y)) for x, y in _XY.findall(block)]


def copper_below(text, y):
    """[(kind, uuid, block)] for the segments / arcs / vias with a point below y."""
    out = []
    for kind in COPPER_KINDS:
        for i, j in iter_blocks(text, kind):
            blk = text[i:j]
            if any(py > y for _, py in _points(blk)):
                out.append((kind, _uuid(blk), blk))
    return out


def _describe(kind, blk):
    net = re.search(r'\n\t\t\(net "([^"]*)"\)', blk)
    pts = " ".join(f"({fmt(x)},{fmt(y)})" for x, y in _points(blk))
    return f"{kind} {_uuid(blk)} net={net.group(1) if net else ''!r} {pts}"


def _check(text, y, refs):
    bad = []
    for i, j in iter_blocks(text, "footprint"):
        blk = text[i:j]
        ref = re.search(r'\n\t\t\(property "Reference" "([^"]*)"', blk)
        at = re.search(r"\n\t\t\(at " + _NUM + " " + _NUM, blk)
        if ref and ref.group(1) not in refs and at and float(at.group(2)) > y:
            bad.append(f"{ref.group(1)} at y={at.group(2)}")
    if bad:
        raise ValueError(f"footprints below the cut that are not to be removed: {bad}")
    for i, j in iter_blocks(text, "zone"):
        if any(py > y for _, py in _points(text[i:j])):
            raise ValueError(f"zone {_uuid(text[i:j])} reaches below the cut (not handled)")


def strip_below(text, y, refs=CUT_REFS):
    """The text without what cut() may change: the footprints refs, the copper below y and the outline."""
    uuids = {re.search(r'\n\t\t\(uuid "([^"]*)"\)', b).group(1) for b in blocks_by_ref(text, set(refs)).values()}
    uuids |= {u for _, u, _ in copper_below(text, y)}
    i, j = outline_rect(text)[:2]
    text = text[:i] + text[j:]
    return remove_blocks(text, uuids) if uuids else text


def cut(text, y, refs=CUT_REFS):
    """Return (new text, [description of every removed object])."""
    _check(text, y, refs)
    fps = blocks_by_ref(text, set(refs))
    missing = set(refs) - set(fps)
    if missing:
        raise ValueError(f"footprints to remove not found: {sorted(missing)}")
    removed = []
    for ref in refs:
        blk = fps[ref]
        fpid = re.match(r'\n\t\(footprint "([^"]*)"', blk).group(1)
        at = re.search(r"\n\t\t\(at ([^)]*)\)", blk).group(1)
        removed.append(f"footprint {ref} {fpid} at ({at})")
    cu = copper_below(text, y)
    removed += [_describe(k, b) for k, _, b in cu]
    uuids = {re.search(r'\n\t\t\(uuid "([^"]*)"\)', b).group(1) for b in fps.values()} | {u for _, u, _ in cu}
    i, j, x0, y0, x1, y1 = outline_rect(text)
    if not y0 < y < y1:
        raise ValueError(f"cut y={y} is not inside the outline ({y0}..{y1})")
    blk = text[i:j]
    new_blk, n = re.subn(r"(\n\t\t\((?:start|end) " + _NUM + " )" + re.escape(fmt(y1)) + r"\)",
                         lambda m: m.group(1) + fmt(y) + ")", blk)
    if n != 1:
        raise ValueError("cannot find the outline's bottom coordinate")
    removed.append(f"outline bottom edge y {fmt(y1)} -> {fmt(y)} (height {fmt(y1 - y0)} -> {fmt(y - y0)} mm)")
    text = text[:i] + new_blk + text[j:]
    return remove_blocks(text, uuids), removed


def image_extent(blk):
    """(x0, y0, x1, y1) of a reference image: PNG size from IHDR, ppi from pHYs (else 300), times scale."""
    import base64
    import struct
    at = re.search(r"\n\t\t\(at " + _NUM + " " + _NUM, blk)
    sc = re.search(r"\n\t\t\(scale " + _NUM + r"\)", blk)
    chunks = re.findall(r'"([A-Za-z0-9+/=]+)"', blk[blk.find("(data"):blk.find("(data") + 20000])
    raw = base64.b64decode("".join(chunks)[:12000] + "==="[:(-len("".join(chunks)[:12000])) % 4])
    w, h = struct.unpack(">II", raw[16:24])
    ppi = 300.0
    k = raw.find(b"pHYs")
    if k > 0:
        ppx, _, unit = struct.unpack(">IIB", raw[k + 4:k + 13])
        if unit == 1 and ppx:
            ppi = ppx * 0.0254
    f = 25.4 / ppi * (float(sc.group(1)) if sc else 1.0)
    cx, cy = float(at.group(1)), float(at.group(2))
    return cx - w * f / 2, cy - h * f / 2, cx + w * f / 2, cy + h * f / 2


def kept_below(text, y):
    """Non-copper top-level objects that reach below y (left in place, listed for the report)."""
    out = []
    for kind in ("gr_text", "gr_line", "gr_rect", "gr_poly", "gr_arc", "gr_circle", "dimension", "image",
                 "target", "group"):
        for i, j in iter_blocks(text, kind):
            blk = text[i:j]
            if kind == "image":
                ext = image_extent(blk)
                if ext[3] > y:
                    lay = re.search(r'\n\t\t\(layer "([^"]*)"', blk)
                    out.append(f"image {_uuid(blk)} layer={lay.group(1) if lay else '?'} "
                               f"x {fmt(ext[0])}..{fmt(ext[2])} y {fmt(ext[1])}..{fmt(ext[3])}")
                continue
            pts = _points(blk)
            if any(py > y for _, py in pts):
                lay = re.search(r'\n\t\t\(layer "([^"]*)"', blk)
                txt = re.match(r'\n\t\(\w+ "([^"]*)"', blk)
                out.append(f"{kind} {_uuid(blk)} layer={lay.group(1) if lay else '?'} "
                           f"{('text=' + repr(txt.group(1)) + ' ') if txt else ''}max_y={fmt(max(p for _, p in pts))}")
    return out


def main():
    if len(sys.argv) != 4 or sys.argv[2] != "--bottom":
        raise SystemExit(__doc__)
    pcb = pathlib.Path(sys.argv[1])
    y = float(sys.argv[3])
    work = (pathlib.Path(__file__).resolve().parents[3] / "sh101-control").resolve()
    if pcb.resolve().parent == work:
        raise SystemExit(f"refusing to edit the working project in place: {pcb}")
    text = pcb.read_text()
    new, removed = cut(text, y)
    pcb.write_text(new)
    for r in removed:
        print("removed:", r)
    for k in kept_below(new, y):
        print("kept (reaches below the cut, not copper):", k)
    print(f"outline height {outline_height(new)} mm")


if __name__ == "__main__":
    main()
