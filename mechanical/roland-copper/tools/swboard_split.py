"""Move the SW-board buttons and LEDs from the control schematic to the Intellijel 1U tile (Task 5a).

usage: swboard_split.py <control.kicad_sch> <tile_dir> [report.json]

Text level, stdlib only.  Edits <control.kicad_sch> IN PLACE (run it on candidate/, never on
sh101-control/) and writes the tile project into <tile_dir> (sh101-sw-1u.kicad_{sch,pro},
sym-lib-table, fp-lib-table copied from the control project).

Control sheet:
  - the mounting hole H8 (DELETED; only the control board had it, spec amendment 1) is removed;
  - the symbols MOVED (SW8-SW14, D40-D46) and every wire / junction of their drawing (found by
    connectivity from their pins; it may touch only their pins and the ribbon pins J7.49-56 and
    J8.1-8) are removed;
  - J7.49-56 and J8.1-8 get a local label each, at the pin end;
  - J20 (Connector_Generic:Conn_02x08_Odd_Even) is added with the same labels on its pins:
    J20 pin k <-> RIBBON[k-1] (ruling R24).
Tile sheet: the same symbols, wires and junctions (moved by TILE_OFFSET so they fit on A4, otherwise
as drawn), a label at each former ribbon pin end, and the mating J1 (Conn_02x08_Odd_Even) with the
same labels: tile J1 pin k <-> control J20 pin k.  New uuids are uuid5 (re-running gives the same file).
"""
import json
import math
import pathlib
import re
import shutil
import sys
import uuid

MOVED = tuple([f"SW{i}" for i in range(8, 15)] + [f"D{i}" for i in range(40, 47)])
DELETED = ("H8",)
RIBBON = tuple([("J7", str(p)) for p in range(49, 57)] + [("J8", str(p)) for p in range(1, 9)])
TILE_NAME = "sh101-sw-1u"
CTL_J20_AT = (369.57, 403.86)        # below the scanned SW BOARD drawing, where the sheet is empty
TILE_OFFSET = (-254.0, -254.0)
TILE_J1_AT = (119.38, 147.32)
CONN = "Connector_Generic:Conn_02x08_Odd_Even"
KICAD_SYMBOLS = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols")
NS = uuid.UUID("5a0d6c2e-1b0f-4e0a-9a4b-5ab1e1015a0a")          # namespace for this tool's uuid5s

HEADER = {      # the ribbon connectors (ruling R24; MPN per review fix d)
    "J20": dict(footprint="Connector_IDC:IDC-Header_2x08_P2.54mm_Horizontal", mpn="61201621721",
                datasheet="https://www.we-online.com/components/products/datasheet/61201621721.pdf",
                description="Ribbon to the SW board tile (sh101-sw-1u J1): shrouded IDC box header 2x08, "
                            "2.54 mm, right angle, on B.Cu, opening towards the bottom edge"),
    "J1": dict(footprint="Connector_IDC:IDC-Header_2x08_P2.54mm_Vertical", mpn="61201621621",
               datasheet="https://www.we-online.com/components/products/datasheet/61201621621.pdf",
               description="Ribbon to the control board (sh101-control J20): shrouded IDC box header 2x08, "
                           "2.54 mm, vertical"),
}


def label_name(ref, pin):
    return f"SWB_{ref}_{pin}"


def uid(*parts):
    return str(uuid.uuid5(NS, "/".join(parts)))


def fmt(v):
    s = f"{round(v, 4):.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def block_end(text, i, indent):
    j = text.find("\n" + indent + ")", i + 1)
    if j < 0:
        raise ValueError(f"unterminated block at {i}")
    return j + len(indent) + 2


def top_blocks(text, kind):
    """[(start, end)] of the top-level blocks of a kind (all multi-line in a KiCad 10 schematic)."""
    return [(m.start(), block_end(text, m.start(), "\t")) for m in re.finditer(r"\n\t\(" + kind + r"\n", text)]


def lib_symbol_blocks(text):
    li = text.find("\n\t(lib_symbols\n")
    lj = block_end(text, li, "\t")
    out = {}
    for m in re.finditer(r'\n\t\t\(symbol "([^"]+)"\n', text[li:lj]):
        i = li + m.start()
        out[m.group(1)] = (i, block_end(text, i, "\t\t"))
    return out


def lib_pins(block):
    return [(n, float(x), float(y)) for x, y, n in re.findall(
        r'\(pin \w+ \w+\s*\n\s*\(at ([-\d.]+) ([-\d.]+) [-\d.]+\)(?:.|\n)*?\(number "([^"]*)"', block)]


def xf(px, py, at, rot, mirror):
    """Library pin point -> sheet point (rotation, then mirror; checked against today's wiring)."""
    x, y = px, -py
    a = math.radians(rot)
    x, y = x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a)
    if mirror == "x":
        y = -y
    elif mirror == "y":
        x = -x
    return (round(at[0] + x, 3), round(at[1] + y, 3))


def symbols(text):
    """{ref: dict(span, lib_id, at, rot, mirror)} of the placed symbols."""
    out = {}
    for i, j in top_blocks(text, "symbol"):
        b = text[i:j]
        ref = re.search(r'\n\t\t\(property "Reference" "([^"]*)"', b).group(1)
        at = re.search(r"\n\t\t\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)", b)
        mir = re.search(r"\n\t\t\(mirror ([xy])\)", b)
        out[ref] = dict(span=(i, j), lib_id=re.search(r'\(lib_id "([^"]*)"\)', b).group(1),
                        at=(float(at.group(1)), float(at.group(2))), rot=float(at.group(3)),
                        mirror=mir.group(1) if mir else "")
    return out


def pin_points(text, syms, libs, ref):
    s = syms[ref]
    i, j = libs[s["lib_id"]]
    return {n: xf(x, y, s["at"], s["rot"], s["mirror"]) for n, x, y in lib_pins(text[i:j])}


def on_segment(p, a, b, eps=1e-6):
    (px, py), (ax, ay), (bx, by) = p, a, b
    if abs((bx - ax) * (py - ay) - (by - ay) * (px - ax)) > eps * max(1.0, math.hypot(bx - ax, by - ay)):
        return False
    return min(ax, bx) - eps <= px <= max(ax, bx) + eps and min(ay, by) - eps <= py <= max(ay, by) + eps


def drawing_of(text, start_points):
    """Wires and junctions connected to the start points: ([(start, end) of wires], [... junctions], points)."""
    wires = []
    for i, j in top_blocks(text, "wire"):
        pts = [(float(x), float(y)) for x, y in re.findall(r"\(xy ([-\d.]+) ([-\d.]+)\)", text[i:j])]
        wires.append(((i, j), (round(pts[0][0], 3), round(pts[0][1], 3)), (round(pts[1][0], 3), round(pts[1][1], 3))))
    reached, pts = set(), set(start_points)
    changed = True
    while changed:
        changed = False
        for k, (_, a, b) in enumerate(wires):
            if k in reached:
                continue
            hit = a in pts or b in pts or any(on_segment(p, a, b) for p in pts)
            hit = hit or any(on_segment(a, wires[r][1], wires[r][2]) or on_segment(b, wires[r][1], wires[r][2])
                             for r in reached)
            if hit:
                reached.add(k)
                pts |= {a, b}
                changed = True
    juncs = []
    for i, j in top_blocks(text, "junction"):
        x, y = re.search(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)\)", text[i:j]).groups()
        p = (round(float(x), 3), round(float(y), 3))
        if any(on_segment(p, wires[r][1], wires[r][2]) for r in reached):
            juncs.append((i, j))
    return [wires[k][0] for k in sorted(reached)], juncs, pts


def translate(block, dx, dy):
    f = lambda m: f"({m.group(1)} {fmt(float(m.group(2)) + dx)} {fmt(float(m.group(3)) + dy)}"
    return re.sub(r"\((at|xy) ([-\d.]+) ([-\d.]+)", f, block)


def label_block(name, p, angle, key):
    just = "left bottom" if angle in (0, 90) else "right bottom"
    return (f'\n\t(label "{name}"\n\t\t(at {fmt(p[0])} {fmt(p[1])} {angle})\n\t\t(effects\n\t\t\t(font\n'
            f'\t\t\t\t(size 1.27 1.27)\n\t\t\t)\n\t\t\t(justify {just})\n\t\t)\n\t\t(uuid "{uid(key, name)}")\n\t)')


def text_block(txt, at, key):
    return (f'\n\t(text "{txt}"\n\t\t(exclude_from_sim no)\n\t\t(at {fmt(at[0])} {fmt(at[1])} 0)\n\t\t(effects\n'
            f'\t\t\t(font\n\t\t\t\t(size 1.27 1.27)\n\t\t\t)\n\t\t\t(justify left bottom)\n\t\t)\n'
            f'\t\t(uuid "{uid(key, "text")}")\n\t)')


def prop(name, value, at, hide, ind="\t\t"):
    h = f"{ind}\t(hide yes)\n" if hide else ""
    return (f'\n{ind}(property "{name}" "{value}"\n{ind}\t(at {fmt(at[0])} {fmt(at[1])} 0)\n{h}'
            f"{ind}\t(show_name no)\n{ind}\t(do_not_autoplace no)\n{ind}\t(effects\n{ind}\t\t(font\n"
            f"{ind}\t\t\t(size 1.27 1.27)\n{ind}\t\t)\n{ind}\t)\n{ind})")


def header_symbol(ref, at, project, root, key):
    h = HEADER[ref]
    desc = ("Generic connector, double row, 02x08, odd/even pin numbering scheme (row 1 odd numbers, row 2 "
            "even numbers). " + h["description"])
    s = (f'\n\t(symbol\n\t\t(lib_id "{CONN}")\n\t\t(at {fmt(at[0])} {fmt(at[1])} 0)\n\t\t(unit 1)\n'
         f"\t\t(body_style 1)\n\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board yes)\n"
         f'\t\t(in_pos_files yes)\n\t\t(dnp no)\n\t\t(uuid "{uid(key, ref)}")')
    s += prop("Reference", ref, (at[0] + 1.27, at[1] - 10.16), False)
    s += prop("Value", "Conn_02x08_Odd_Even", (at[0] + 1.27, at[1] + 12.7), False)
    s += prop("Footprint", h["footprint"], at, True)
    s += prop("Datasheet", h["datasheet"], at, True)
    s += prop("Description", desc, at, True)
    s += prop("MPN", h["mpn"], at, True)
    for k in range(1, 17):
        s += f'\n\t\t(pin "{k}"\n\t\t\t(uuid "{uid(key, ref, "pin", str(k))}")\n\t\t)'
    s += (f'\n\t\t(instances\n\t\t\t(project "{project}"\n\t\t\t\t(path "/{root}"\n\t\t\t\t\t(reference "{ref}")\n'
          f"\t\t\t\t\t(unit 1)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)")
    return s


def header_pins(at):
    """Conn_02x08_Odd_Even, rotation 0: pin k -> sheet point (odd pins left, even pins right)."""
    out = {}
    for k in range(1, 17):
        row = (k - 1) // 2
        out[k] = (round(at[0] + (-5.08 if k % 2 else 7.62), 3), round(at[1] - 7.62 + 2.54 * row, 3))
    return out


def header_labels(at, key):
    out = []
    for k, p in header_pins(at).items():
        ref, pin = RIBBON[k - 1]
        out.append(label_block(label_name(ref, pin), p, 180 if k % 2 else 0, key))
    return "".join(out)


def conn_lib_block():
    t = (KICAD_SYMBOLS / "Connector_Generic.kicad_sym").read_text()
    i = t.find('\n\t(symbol "Conn_02x08_Odd_Even"\n')
    if i < 0:
        raise SystemExit("Conn_02x08_Odd_Even not in KiCad's Connector_Generic library")
    blk = t[i:block_end(t, i, "\t")]
    if "(extends" in blk:
        raise SystemExit("Conn_02x08_Odd_Even is a derived symbol; flatten it first")
    blk = blk.replace('\n\t(symbol "Conn_02x08_Odd_Even"', f'\n\t(symbol "{CONN}"', 1)
    return blk.replace("\n\t", "\n\t\t")


def split(ctl_text):
    syms = symbols(ctl_text)
    libs = lib_symbol_blocks(ctl_text)
    root = re.search(r'\n\t\(uuid "([^"]*)"\)', ctl_text).group(1)
    project = re.search(r'\(project "([^"]*)"', ctl_text).group(1)
    missing = [r for r in MOVED + DELETED + ("J7", "J8") if r not in syms]
    if missing:
        raise SystemExit(f"symbols not found: {missing}")
    moved_pts = {p for r in MOVED for p in pin_points(ctl_text, syms, libs, r).values()}
    ribbon_pt = {(r, n): pin_points(ctl_text, syms, libs, r)[n] for r, n in RIBBON}
    wires, juncs, pts = drawing_of(ctl_text, moved_pts)
    # the drawing may touch only the moved pins and the ribbon pins
    for ref in syms:
        if ref in MOVED or ref.startswith("#"):
            continue
        for n, p in pin_points(ctl_text, syms, libs, ref).items() if syms[ref]["lib_id"] in libs else ():
            if p in pts and (ref, n) not in ribbon_pt:
                raise SystemExit(f"the SW drawing touches {ref} pin {n}")
    for k, p in ribbon_pt.items():
        if p not in pts:
            raise SystemExit(f"ribbon pin {k} is not on the SW drawing")
    moved_spans = sorted([syms[r]["span"] for r in MOVED] + wires + juncs)
    moved_text = {s: ctl_text[s[0]:s[1]] for s in moved_spans}
    for r in DELETED:
        i, j = libs[syms[r]["lib_id"]]
        if lib_pins(ctl_text[i:j]):
            raise SystemExit(f"{r} has pins; deleting it would change the netlist")
    # ---- control
    out, pos = [], 0
    for i, j in sorted(moved_spans + [syms[r]["span"] for r in DELETED]):
        out.append(ctl_text[pos:i])
        pos = j
    out.append(ctl_text[pos:])
    ctl = "".join(out)
    add = "".join(label_block(label_name(r, n), ribbon_pt[(r, n)], 90, "ctl-pin") for r, n in RIBBON)
    add += header_symbol("J20", CTL_J20_AT, project, root, "ctl") + header_labels(CTL_J20_AT, "ctl-j20")
    add += text_block("to the SW BOARD tile: sh101-sw-1u J1 (16-way IDC ribbon, pin k = pin k)",
                      (CTL_J20_AT[0] - 19.05, CTL_J20_AT[1] + 17.78), "ctl-j20")
    k = ctl.index("\n\t(sheet_instances\n")
    ctl = ctl[:k] + add + ctl[k:]
    libs2 = lib_symbol_blocks(ctl)
    if CONN not in libs2:
        after = max(n for n in libs2 if n.startswith("Connector_Generic:") and n < CONN)
        e = libs2[after][1]
        ctl = ctl[:e] + conn_lib_block() + ctl[e:]
    dropped = []
    for name in sorted(set(syms[r]["lib_id"] for r in MOVED + DELETED)):
        if f'(lib_id "{name}")' not in ctl:
            i, j = lib_symbol_blocks(ctl)[name]
            ctl = ctl[:i] + ctl[j:]
            dropped.append(name)
    # ---- tile
    troot = uid("tile", "root")
    dx, dy = TILE_OFFSET
    body = []
    for s in moved_spans:
        b = translate(moved_text[s], dx, dy)
        if b.startswith("\n\t(symbol"):
            b, n = re.subn(r'\(project "[^"]*"\n(\t+)\(path "/[^"]*"', lambda m: f'(project "{TILE_NAME}"\n'
                           f'{m.group(1)}(path "/{troot}"', b)
            if n != 1:
                raise SystemExit("symbol instance path not found")
        body.append(b)
    for r, n in RIBBON:
        x, y = ribbon_pt[(r, n)]
        body.append(label_block(label_name(r, n), (x + dx, y + dy), 270, "tile-pin"))
    body.append(header_symbol("J1", TILE_J1_AT, TILE_NAME, troot, "tile") + header_labels(TILE_J1_AT, "tile-j1"))
    body.append(text_block("to the control board: sh101-control J20 (16-way IDC ribbon, pin k = pin k)",
                           (TILE_J1_AT[0] - 19.05, TILE_J1_AT[1] + 17.78), "tile-j1"))
    tl = ctl_text
    lib_txt = "".join(tl[libs[n][0]:libs[n][1]] for n in sorted(set(syms[r]["lib_id"] for r in MOVED)))
    lib_txt += conn_lib_block()
    tile = ('(kicad_sch\n\t(version 20260306)\n\t(generator "eeschema")\n\t(generator_version "10.0")\n'
            f'\t(uuid "{troot}")\n\t(paper "A4")\n\t(title_block\n\t\t(title "SH-101 SW board (Intellijel 1U tile)")\n'
            '\t\t(date "2026-11-06")\n\t\t(rev "A")\n'
            '\t\t(comment 1 "SW8-SW14, D40-D46 moved from sh101-control (SW BOARD OPH177-3)")\n'
            '\t\t(comment 2 "J1 pin k = sh101-control J20 pin k (16-way ribbon)")\n\t)\n'
            "\t(lib_symbols" + lib_txt + "\n\t)" + "".join(body)
            + '\n\t(sheet_instances\n\t\t(path "/"\n\t\t\t(page "1")\n\t\t)\n\t)\n\t(embedded_fonts no)\n)\n')
    table = []
    for k in range(1, 17):
        r, n = RIBBON[k - 1]
        table.append(dict(pin=k, label=label_name(r, n), control=f"{r}.{n}"))
    rep = dict(moved_symbols=list(MOVED), deleted_symbols=list(DELETED), wires=len(wires), junctions=len(juncs), dropped_lib_symbols=dropped,
               control_root=root, tile_root=troot, J20_at=CTL_J20_AT, J1_at=TILE_J1_AT, tile_offset=TILE_OFFSET,
               ribbon=table)
    return ctl, tile, rep


def tile_project(ctl_pro, troot):
    d = json.loads(pathlib.Path(ctl_pro).read_text())
    d["meta"]["filename"] = f"{TILE_NAME}.kicad_pro"
    d["sheets"] = [[troot, TILE_NAME]]
    d["schematic"]["top_level_sheets"] = [dict(filename=f"{TILE_NAME}.kicad_sch", name=TILE_NAME, uuid=troot)]
    d["erc"]["erc_exclusions"] = []
    d["boards"] = []
    return json.dumps(d, indent=2) + "\n"


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    sch, tdir = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    work = (pathlib.Path(__file__).resolve().parents[3] / "sh101-control").resolve()
    if sch.resolve().parent == work:
        raise SystemExit(f"refusing to edit the working project in place: {sch}")
    ctl, tile, rep = split(sch.read_text())
    tdir.mkdir(parents=True, exist_ok=True)
    sch.write_text(ctl)
    (tdir / f"{TILE_NAME}.kicad_sch").write_text(tile)
    (tdir / f"{TILE_NAME}.kicad_pro").write_text(tile_project(sch.with_suffix(".kicad_pro"), rep["tile_root"]))
    for t in ("sym-lib-table", "fp-lib-table"):
        shutil.copyfile(sch.parent / t, tdir / t)
    if len(sys.argv) > 3:
        pathlib.Path(sys.argv[3]).write_text(json.dumps(rep, indent=1))
    print(f"deleted {list(DELETED)}; moved {len(MOVED)} symbols, {rep['wires']} wires, {rep['junctions']} junctions; "
          f"dropped lib symbols {rep['dropped_lib_symbols']}")
    for r in rep["ribbon"]:
        print(f"J20/J1 pin {r['pin']:2d}  {r['label']:10s}  control {r['control']}")


if __name__ == "__main__":
    main()
