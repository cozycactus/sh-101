"""Task 11 step 2 (KiCad Python): write work/copper.json into a candidate PCB.

usage: apply_copper.py <pcb> <copper.json> [conflicts.json]      (edits <pcb> IN PLACE; candidate copies only)

  * old copper (rulings R45 / R46): top-level segments / arcs / vias with every point inside ORIG_REGION and
    zones wholly inside it are removed; one that crosses the region boundary is kept and listed in
    conflicts.json as kind "region_boundary" (the file written by build_copper.py is updated in place);
  * the two stray drawing items outside the outline (Task 5a minor, R46: the SW-board B.Cu reference image and
    one Dwgs.User dimension) are removed;
  * pcbnew builds the new copper on a scratch copy (old copper stripped from its text first): one PCB_TRACK
    per polyline piece (KiCad writes one "segment" block per straight piece), jumpers as F.Cu tracks, a through
    via per jumper end that is not on a pad, zones on B.Cu: solid fill, clearance 0.4 mm, pads connected solid,
    island removal never, saved unfilled (DRC --refill-zones fills them).  Net None -> no net.  The scratch is
    written by the plugin (PCB_IO_MGR.Save), which keeps the nets of copper.json: board.Save() would first
    propagate pad nets onto every track touching a pad;
  * only the scratch's new segment / via / zone blocks are spliced into the original text, at the place of the
    old track section (zones after the tracks).  Never Board.Save() on the original (CLAUDE.md).

Text helpers (nm, old_copper, rewrite) are stdlib only; pcbnew is imported inside main().
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from splice import block_end, block_uuid, iter_blocks  # noqa: E402
from rc.geom import ORIG_REGION  # noqa: E402

TRACK_KINDS = ("segment", "arc", "via")
COPPER_KINDS = TRACK_KINDS + ("zone",)
# R46 / Task 5a report: SW-board B.Cu reference image (y <= 247.89) and Dwgs.User dimension (y <= 236.35)
STRAY_UUIDS = ("3f504653-ec9b-481d-bd35-6725dde7d03c", "0fef49d2-4514-4eb8-b940-de22c21ba8d8")
ZONE_CLEARANCE = 0.4
_XY = re.compile(r"\((?:xy|start|end|mid|at) (-?[\d.]+) (-?[\d.]+)")
_TAIL = ("\n\t(group", "\n\t(generated", "\n\t(embedded_fonts")


def nm(v):
    """mm -> KiCad internal nm (rounded; pcbnew.FromMM truncates)."""
    return int(round(float(v) * 1e6))


def _kind(blk):
    return re.match(r"\n\t\(([a-z_]+)", blk).group(1)


def _points(kind, blk):
    if kind == "zone":
        k = blk.find("(filled_polygon")
        blk = blk if k < 0 else blk[:k]
        m = re.search(r"\n\t\t\(polygon\n", blk)
        blk = blk[m.start():] if m else ""
    return [(float(x), float(y)) for x, y in _XY.findall(blk)]


def _inside(p, region):
    return region[0] <= p[0] <= region[2] and region[1] <= p[1] <= region[3]


def old_copper(text, region=ORIG_REGION):
    """-> (uuids to remove, region_boundary conflict entries), both in text order."""
    found = []
    for kind in COPPER_KINDS:
        for i, j in iter_blocks(text, kind):
            found.append((i, kind, text[i:j]))
    remove, boundary = [], []
    for _, kind, blk in sorted(found):
        pts = _points(kind, blk)
        ins = [_inside(p, region) for p in pts]
        if pts and all(ins):
            remove.append(block_uuid(blk))
        elif any(ins):
            net = re.search(r'\n\t\t\(net "([^"]*)"\)', blk)
            lay = re.search(r'\n\t\t\(layers? "([^"]+)"', blk)
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            boundary.append({"kind": "region_boundary", "type": kind, "uuid": block_uuid(blk),
                             "layer": lay.group(1) if lay else None, "net": net.group(1) if net else "",
                             "bbox": [min(xs), min(ys), max(xs), max(ys)], "area": 0.0})
    return remove, boundary


def _spans(text, uuids):
    uuids = set(uuids)
    spans = []
    for m in re.finditer(r"\n\t\(([a-z_]+)[ \n]", text):
        j = block_end(text, m.start())
        if j < 0:
            continue
        u = re.search(r'\n\t\t\(uuid "([^"]*)"\)', text[m.start():j])
        if u and u.group(1) in uuids:
            spans.append((m.start(), j, u.group(1)))
    got = [s[2] for s in spans]
    if sorted(got) != sorted(uuids):
        raise KeyError(f"blocks to remove not found exactly once: {sorted(uuids ^ set(got))}")
    return sorted(spans)


def _tail(text):
    pos = [text.find(t) for t in _TAIL if text.find(t) >= 0]
    return min(pos) if pos else text.rstrip().rfind("\n)")


def rewrite(text, remove_uuids, new_blocks):
    """Remove the blocks with the given uuids and insert new_blocks (KiCad's own segment / arc / via / zone
    text): tracks where the old track section began, zones right after the last track block."""
    for b in new_blocks:
        if not (b.startswith("\n\t(") and b.endswith("\n\t)")) or _kind(b) not in COPPER_KINDS:
            raise ValueError("new blocks must be top-level segment / arc / via / zone blocks")
    tracks = [b for b in new_blocks if _kind(b) in TRACK_KINDS]
    zones = [b for b in new_blocks if _kind(b) == "zone"]
    old_tracks = sorted(s for k in TRACK_KINDS for s in iter_blocks(text, k))
    old_zones = sorted(iter_blocks(text, "zone"))
    t_at = old_tracks[0][0] if old_tracks else old_zones[0][0] if old_zones else _tail(text)
    z_at = old_tracks[-1][1] if old_tracks else t_at
    spans = _spans(text, remove_uuids)
    for i, j, _ in spans:
        if i < t_at < j or i < z_at < j:
            raise ValueError("insertion point inside a removed block")
    inserts = {t_at: "".join(tracks)}
    inserts[z_at] = inserts.get(z_at, "") + "".join(zones)
    cuts = sorted([(p, 0, None) for p in inserts] + [(i, 1, j) for i, j, _ in spans])
    out, pos = [], 0
    for p, typ, j in cuts:
        out.append(text[pos:p])
        pos = p
        if typ == 0:
            out.append(inserts[p])
        else:
            pos = j
    out.append(text[pos:])
    return "".join(out)


def _ancestors():
    pids, pid = set(), os.getpid()
    while pid > 1 and pid not in pids:
        pids.add(pid)
        r = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True)
        pid = int(r.stdout.strip() or 1)
    return pids


def kicad_running():
    """The CLAUDE.md check (pgrep -fl -i 'kicad|eeschema|pcbnew'), minus this process, its parent shells and the
    continuation lines of multi-line command lines."""
    r = subprocess.run(["pgrep", "-fl", "-i", "kicad|eeschema|pcbnew"], capture_output=True, text=True)
    skip = _ancestors()
    out = []
    for line in r.stdout.splitlines():
        m = re.match(r"(\d+) (.*)", line)
        if m and int(m.group(1)) not in skip and "pgrep" not in m.group(2):
            out.append(line)
    return out


def _build(board, cu):
    import pcbnew

    def pt(p):
        return pcbnew.VECTOR2I(nm(p[0]), nm(p[1]))

    nets = {}

    def net(name):
        if name is None:
            return None
        if name not in nets:
            n = board.FindNet(name)
            if n is None:
                raise SystemExit(f"net {name!r} not on the board")
            nets[name] = n
        return nets[name]

    def track(a, b, w, layer, name):
        if (nm(a[0]), nm(a[1])) == (nm(b[0]), nm(b[1])):
            raise SystemExit(f"zero-length segment at {a}")
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(pt(a))
        t.SetEnd(pt(b))
        t.SetWidth(nm(w))
        t.SetLayer(layer)
        n = net(name)
        if n is None:
            t.SetNetCode(0)
        else:
            t.SetNet(n)
        board.Add(t)

    for tr in cu["tracks"]:
        for a, b in zip(tr["pts"], tr["pts"][1:]):
            track(a, b, tr["width"], pcbnew.B_Cu, tr["net"])
    for j in cu["jumpers"]:
        track(j["a"], j["b"], j["width"], pcbnew.F_Cu, j["net"])
    for v in cu["vias"]:
        via = pcbnew.PCB_VIA(board)
        via.SetPosition(pt(v["at"]))
        via.SetViaType(pcbnew.VIATYPE_THROUGH)
        via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        via.SetWidth(nm(v["size"]))
        via.SetDrill(nm(v["drill"]))
        n = net(v["net"])
        if n is None:
            via.SetNetCode(0)
        else:
            via.SetNet(n)
        board.Add(via)
    for z in cu["zones"]:
        zone = pcbnew.ZONE(board)
        zone.SetLayer(pcbnew.B_Cu)
        n = net(z["net"])
        if n is None:
            zone.SetNetCode(0)
        else:
            zone.SetNet(n)
        zone.SetLocalClearance(nm(ZONE_CLEARANCE))
        zone.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
        zone.SetFillMode(pcbnew.ZONE_FILL_MODE_POLYGONS)
        zone.SetIsFilled(False)
        o = zone.Outline()
        o.NewOutline()
        for x, y in z["polygon"]:
            o.Append(nm(x), nm(y))
        for h in z["holes"]:
            k = o.NewHole()
            for x, y in h:
                o.Append(nm(x), nm(y), -1, k)
        if o.OutlineCount() != 1 or o.HoleCount(0) != len(z["holes"]):
            raise SystemExit(f"zone of union {z['union']}: outline / holes not built")
        board.Add(zone)


def expected(cu):
    return {"segment": sum(len(t["pts"]) - 1 for t in cu["tracks"]) + len(cu["jumpers"]),
            "via": len(cu["vias"]), "zone": len(cu["zones"]), "arc": 0}


def main():
    pcb = pathlib.Path(sys.argv[1]).resolve()
    cu_path = pathlib.Path(sys.argv[2])
    cf_path = pathlib.Path(sys.argv[3]) if len(sys.argv) > 3 else cu_path.with_name("conflicts.json")
    if "candidate" not in pcb.parts:
        raise SystemExit("refusing to edit a PCB outside candidate/ (working files are replaced in Task 13)")
    running = kicad_running()
    if running:
        raise SystemExit("KiCad is running: " + "; ".join(running))
    import pcbnew

    cu = json.loads(cu_path.read_text())
    text = pcb.read_text()
    remove, boundary = old_copper(text)
    every = [block_uuid(text[i:j]) for k in COPPER_KINDS for i, j in iter_blocks(text, k)]
    with tempfile.TemporaryDirectory() as td:
        scratch = pathlib.Path(td) / pcb.name
        # the scratch starts without any copper item, so every copper block pcbnew writes there is new.
        # (Removed at text level: BOARD.Remove() from Python breaks KiCad 10's SWIG type table.)
        scratch.write_text(rewrite(text, every, []))
        for f in pcb.parent.glob(pcb.stem + ".kicad_pro"):
            shutil.copy(f, pathlib.Path(td) / f.name)
        board = pcbnew.LoadBoard(str(scratch))
        if len(board.GetTracks()) or len(board.Zones()):
            raise SystemExit("scratch board still has copper items")
        _build(board, cu)
        # The plugin save, not board.Save(): SaveBoard() builds connectivity first, and its PropagateNets
        # moves every track touching a pad onto that pad's net (1925 of 9556 segments here), so the file
        # would not carry the nets of copper.json (R45).  KiCad repeats that propagation in memory on load.
        pcbnew.PCB_IO_MGR.Save(pcbnew.PCB_IO_MGR.KICAD_SEXP, str(scratch), board)
        stext = scratch.read_text()
    new = sorted((i, stext[i:j]) for k in COPPER_KINDS for i, j in iter_blocks(stext, k))
    new = [b for _, b in new]
    got = {k: sum(1 for b in new if _kind(b) == k) for k in COPPER_KINDS}
    if got != expected(cu):
        raise SystemExit(f"scratch blocks {got} != expected {expected(cu)}")
    if any(block_uuid(b) in text for b in new):
        raise SystemExit("a new block's uuid already exists in the original")
    out = rewrite(text, remove + [u for u in STRAY_UUIDS if u in text], new)
    pcb.write_text(out)

    cf = json.loads(cf_path.read_text()) if cf_path.exists() else {"conflicts": []}
    cf["conflicts"] = [c for c in cf["conflicts"] if c["kind"] != "region_boundary"] + boundary
    summary = {}
    for c in cf["conflicts"]:
        s = summary.setdefault(c["kind"], {"count": 0, "area": 0.0})
        s["count"] += 1
        s["area"] = round(s["area"] + float(c.get("area", 0.0)), 4)
    summary.setdefault("region_boundary", {"count": 0, "area": 0.0})
    cf["summary"] = summary
    cf_path.write_text(json.dumps(cf, indent=1))
    removed = {k: 0 for k in COPPER_KINDS}
    for k in COPPER_KINDS:
        for i, j in iter_blocks(text, k):
            if block_uuid(text[i:j]) in remove:
                removed[k] += 1
    print(json.dumps({"written": got, "removed_old": removed, "removed_stray": [u for u in STRAY_UUIDS if u in text],
                      "region_boundary": len(boundary), "lines_before": text.count("\n"),
                      "lines_after": out.count("\n")}))


if __name__ == "__main__":
    main()
