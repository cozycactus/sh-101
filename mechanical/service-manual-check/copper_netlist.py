#!/usr/bin/env python3
"""Build a netlist from the PCB copper geometry alone.

Every pad, track, arc, via and filled-zone polygon on F.Cu / B.Cu is a copper
item.  Two items are connected when their copper shapes touch or overlap on the
same layer.  Vias and PTH pads join their F.Cu and B.Cu items (plated barrel).
A union-find then yields copper islands; every island with at least one pad is
a net named isl_<n>.

This is deliberately independent of KiCad net names: it answers the question
"what does the copper actually connect?".

Run with the KiCad Python:
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 \
      copper_netlist.py

Writes  cmp/control-copper.json        (parts + isl_* nets, compare.py format)
        cmp/control-copper-islands.json (shorts/opens and coordinates, for information)
"""

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pcbnew

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
DEFAULT_BOARD = (REPO / "mechanical/roland-copper/work/view-12c-2026-11-08"
                 / "sh101-control/sh-101_control_board.kicad_pcb")
DEFAULT_CONTROL = HERE / "cmp/control.json"
DEFAULT_OUT = HERE / "cmp/control-copper.json"
DEFAULT_DIAG = HERE / "cmp/control-copper-islands.json"

COPPER_LAYERS = (pcbnew.F_Cu, pcbnew.B_Cu)
CLEARANCE = 0  # nm; touching counts


class UnionFind:
    def __init__(self, n):
        self.p = list(range(n))
        self.rank = [0] * n

    def find(self, i):
        p = self.p
        while p[i] != i:
            p[i] = p[p[i]]
            i = p[i]
        return i

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a == b:
            return
        if self.rank[a] < self.rank[b]:
            a, b = b, a
        self.p[b] = a
        if self.rank[a] == self.rank[b]:
            self.rank[a] += 1


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def mm(v):
    return round(v / 1e6, 4)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pad_label(pad):
    """Netlist pin name, matching cmp/control.json (unnumbered mount pads -> MP)."""
    ref = pad.GetParentFootprint().GetReference()
    return f"{ref}.{pad.GetNumber() or 'MP'}"


def add_item(items, kind, layer, shape, pad=None):
    bb = shape.BBox()
    items.append({
        "kind": kind,
        "layer": layer,
        "shape": shape,
        "bbox": bb,
        "pad": pad,
        "pads": [pad_label(pad)] if pad is not None else [],
        "nets": [pad.GetNetname()] if pad is not None else [],
    })
    return len(items) - 1


def build_items(board):
    """Return the copper item list (one item per shape per layer)."""
    items = []
    pad_barrels = []                # (item id, item id) joined by PTH plating
    via_barrels = []                # (item id, item id) joined by via plating

    pads = [p for fp in board.GetFootprints() for p in fp.Pads()]
    skipped_npth = 0
    for pad in pads:
        if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
            skipped_npth += 1
            continue
        ids = []
        for layer in COPPER_LAYERS:
            if not pad.IsOnLayer(layer):
                continue
            shape = pad.GetEffectiveShape(layer)
            if shape is None:
                continue
            ids.append(add_item(items, "pad", layer, shape, pad=pad))
        if len(ids) > 1:  # plated through-hole pad: barrel joins the layers
            for other in ids[1:]:
                pad_barrels.append((ids[0], other))

    # GetTracks() contains PCB_TRACK, PCB_ARC and PCB_VIA.
    for track in board.GetTracks():
        if isinstance(track, pcbnew.PCB_VIA):
            ids = []
            for layer in COPPER_LAYERS:
                if not track.IsOnLayer(layer):
                    continue
                shape = track.GetEffectiveShape(layer)
                if shape is None:
                    continue
                ids.append(add_item(items, "via", layer, shape))
            if len(ids) > 1:
                for other in ids[1:]:
                    via_barrels.append((ids[0], other))
        else:
            layer = track.GetLayer()
            if layer not in COPPER_LAYERS:
                continue
            shape = track.GetEffectiveShape(layer)
            if shape is None:
                continue
            kind = "arc" if isinstance(track, pcbnew.PCB_ARC) else "track"
            add_item(items, kind, layer, shape)

    # Filled zone polygons: each outline is a separate copper region; its holes
    # are subtracted.  One zone can contain several disconnected fills.
    zone_outlines = 0
    for zone in board.Zones():
        for layer in COPPER_LAYERS:
            if not zone.HasFilledPolysForLayer(layer):
                continue
            filled = zone.GetFilledPolysList(layer)
            for oi in range(filled.OutlineCount()):
                poly = pcbnew.SHAPE_POLY_SET()
                poly.AddOutline(filled.COutline(oi))
                for hi in range(filled.HoleCount(oi)):
                    poly.AddHole(filled.CHole(oi, hi), oi)
                add_item(items, "zone", layer, poly)
                zone_outlines += 1

    return items, via_barrels, skipped_npth, zone_outlines, pad_barrels


def connect_layer(items, uf):
    """Sweep-line over item bounding boxes, exact shape Collide for candidates."""
    active = []
    order = sorted(range(len(items)), key=lambda i: items[i]["bbox"].GetX())
    checks = 0
    for i in order:
        b = items[i]["bbox"]
        bx0, by0 = b.GetX(), b.GetY()
        bx1, by1 = bx0 + b.GetWidth(), by0 + b.GetHeight()
        still = []
        for j in active:
            a = items[j]["bbox"]
            ax1, ay1 = a.GetX() + a.GetWidth(), a.GetY() + a.GetHeight()
            if ax1 < bx0:           # expired in x
                continue
            still.append(j)
            if ay1 < by0 or by1 < a.GetY():   # no y overlap
                continue
            checks += 1
            if items[i]["shape"].Collide(items[j]["shape"], CLEARANCE):
                uf.union(i, j)
        active = still
        active.append(i)
    return checks


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("board", nargs="?", default=str(DEFAULT_BOARD))
    ap.add_argument("--control", default=str(DEFAULT_CONTROL),
                    help="schematic netlist whose parts are copied (default cmp/control.json)")
    ap.add_argument("--out", default=str(DEFAULT_OUT),
                    help="copper netlist output (default cmp/control-copper.json)")
    ap.add_argument("--diag", default=str(DEFAULT_DIAG),
                    help="islands diagnostics output (default cmp/control-copper-islands.json)")
    args = ap.parse_args(argv)

    board_path = Path(args.board).resolve()
    control_path = Path(args.control).resolve()
    out_path = Path(args.out).resolve()
    diag_path = Path(args.diag).resolve()

    if not board_path.is_file():
        raise SystemExit(f"board not found: {board_path}")
    if not control_path.is_file():
        raise SystemExit(f"control netlist not found: {control_path}")

    board_hash = sha256(board_path)
    print(f"board {board_path}")
    print(f"sha256 {board_hash}")

    # Read-only on the frozen board: pcbnew works on a private copy.
    tmpdir = tempfile.mkdtemp(prefix="copper-netlist-")
    try:
        work = Path(tmpdir) / board_path.name
        shutil.copy2(board_path, work)
        board = pcbnew.LoadBoard(str(work))

        print(f"filling {len(board.Zones())} zones in memory ...", flush=True)
        filler = pcbnew.ZONE_FILLER(board)
        if not filler.Fill(board.Zones()):
            raise SystemExit("zone fill failed")
    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise

    try:
        items, via_barrels, skipped_npth, zone_outlines, pad_barrels = build_items(board)
        print(f"copper items {len(items)} "
              f"(pads {sum(1 for i in items if i['kind'] == 'pad')}, "
              f"tracks/arcs {sum(1 for i in items if i['kind'] in ('track', 'arc'))}, "
              f"vias {sum(1 for i in items if i['kind'] == 'via')}, "
              f"zone outlines {zone_outlines}); NPTH skipped {skipped_npth}")

        uf = UnionFind(len(items))
        for a, b in pad_barrels:              # plated pad barrels
            uf.union(a, b)
        for a, b in via_barrels:              # plated via barrels
            uf.union(a, b)

        checks = 0
        for layer in COPPER_LAYERS:
            idx = [i for i, it in enumerate(items) if it["layer"] == layer]
            sub = [items[i] for i in idx]
            layer_uf = UnionFind(len(sub))
            checks += connect_layer(sub, layer_uf)
            for a in range(len(sub)):
                ra = layer_uf.find(a)
                if ra != a:
                    uf.union(idx[a], idx[ra])
        print(f"candidate contacts tested {checks}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    # Aggregate islands.
    islands = defaultdict(list)
    for i in range(len(items)):
        islands[uf.find(i)].append(i)

    # An island is a net only if it contains at least one pad.
    pad_islands = []
    floating = 0
    for root, members in islands.items():
        pads = []
        for i in members:
            pads.extend(items[i]["pads"])
        if not pads:
            floating += 1
            continue
        # de-duplicate pin names (several unnumbered mount pads share REF.MP)
        pads = sorted(set(pads), key=natkey)
        bb = items[members[0]]["bbox"]
        x0, y0 = bb.GetX(), bb.GetY()
        x1, y1 = x0 + bb.GetWidth(), y0 + bb.GetHeight()
        for i in members[1:]:
            b = items[i]["bbox"]
            x0, y0 = min(x0, b.GetX()), min(y0, b.GetY())
            x1 = max(x1, b.GetX() + b.GetWidth())
            y1 = max(y1, b.GetY() + b.GetHeight())
        nets = sorted({n for i in members for n in items[i]["nets"] if n})
        pad_detail = []
        seen = set()
        for i in members:
            for p in items[i]["pads"]:
                if p in seen:
                    continue
                seen.add(p)
                pad_detail.append((p, items[i]["nets"][0] if items[i]["nets"] else ""))
        pad_islands.append({
            "members": members,
            "pads": pads,
            "nets": nets,
            "bbox_mm": [mm(x0), mm(y0), mm(x1), mm(y1)],
            "pad_detail": sorted(pad_detail, key=lambda t: natkey(t[0])),
        })

    # Deterministic island numbering: by first pad name.
    pad_islands.sort(key=lambda isl: natkey(isl["pads"][0]))
    nets = {}
    for n, isl in enumerate(pad_islands, 1):
        isl["name"] = f"isl_{n}"
        nets[isl["name"]] = isl["pads"]

    # Pads of each KiCad net -> islands (a net split over >1 island is an open).
    net_islands = defaultdict(list)
    for isl in pad_islands:
        for pad, net in isl["pad_detail"]:
            if net:
                net_islands[net].append(isl)

    shorts = []
    for isl in pad_islands:
        if len(isl["nets"]) > 1:
            shorts.append({
                "island": isl["name"],
                "kicad_nets": isl["nets"],
                "pads": [{"pin": p, "net": n} for p, n in isl["pad_detail"]],
                "bbox_mm": isl["bbox_mm"],
            })

    opens = []
    for net, isls in sorted(net_islands.items(), key=lambda kv: natkey(kv[0])):
        uniq = {isl["name"]: isl for isl in isls}
        if len(uniq) < 2:
            continue
        opens.append({
            "kicad_net": net,
            "islands": [{
                "island": isl["name"],
                "pads": [p for p, _ in isl["pad_detail"]],
                "bbox_mm": isl["bbox_mm"],
            } for isl in sorted(uniq.values(), key=lambda isl: natkey(isl["name"]))],
        })

    # Pin -> island map for reading the report.
    pin_island = {}
    for isl in pad_islands:
        for pad in isl["pads"]:
            pin_island.setdefault(pad, isl["name"])

    control = json.load(open(control_path))
    out = {"parts": control["parts"], "nets": nets}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")

    diag = {
        "board": str(board_path),
        "board_sha256": board_hash,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": "pcbnew shapes, SHAPE.Collide on F.Cu/B.Cu; zones filled in memory; "
                  "via and PTH barrels join layers",
        "counts": {
            "copper_items": len(items),
            "islands_total": len(islands),
            "islands_with_pads": len(pad_islands),
            "floating_islands_no_pads": floating,
            "pads": sum(len(i["pads"]) for i in pad_islands),
            "shorts": len(shorts),
            "opens": len(opens),
        },
        "islands": [{
            "island": isl["name"],
            "pads": isl["pads"],
            "kicad_nets": isl["nets"],
            "bbox_mm": isl["bbox_mm"],
            "items": {
                kind: sum(1 for i in isl["members"] if items[i]["kind"] == kind)
                for kind in ("pad", "track", "arc", "via", "zone")
            },
        } for isl in pad_islands],
        "shorts": shorts,
        "opens": opens,
        "pin_island": dict(sorted(pin_island.items(), key=lambda kv: natkey(kv[0]))),
    }
    with open(diag_path, "w") as f:
        json.dump(diag, f, indent=1)
        f.write("\n")

    print(f"islands {len(islands)}: with pads {len(pad_islands)}, "
          f"floating/no-pad {floating}")
    print(f"copper nets written {len(nets)} -> {out_path}")
    print(f"shorts (island with >1 KiCad net) {len(shorts)}")
    if shorts:
        for s in shorts:
            print(f"  SHORT {s['island']}: {', '.join(s['kicad_nets'])}")
    print(f"opens (KiCad net on >1 island) {len(opens)}")
    for o in opens:
        print(f"  OPEN {o['kicad_net']}: "
              + ", ".join(f"{x['island']}({len(x['pads'])}p)" for x in o["islands"]))
    print(f"diagnostics -> {diag_path}")


if __name__ == "__main__":
    sys.exit(main())
