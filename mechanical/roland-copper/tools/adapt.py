"""Task 12: apply local copper adaptations to the frozen Task 11 result, at text level only.

usage: adapt.py <base.kicad_pcb> <adaptations.json> <out.kicad_pcb>

  <base>   the frozen Task 11 result (work/t12/base.kicad_pcb); <base>.sha256 must exist and match;
  <list>   [{"id", "where": [x, y], "reason", "remove": [uuid, ...], "add": [block text, ...]}, ...]
  <out>    written from scratch on every run: base + every adaptation, in list order (same input -> same bytes).

Rules (CLAUDE.md, brief 12a):
  * text only, stdlib only; pcbnew is never used.  KiCad re-nets net-less copper on load (work/t11/
    propagation.json), so a load -> edit -> save tool would write nets nobody chose;
  * "remove" names top-level segment / arc / via / zone blocks of the base by their own uuid; each base block is
    changed by at most one adaptation; an unknown uuid is an error (KeyError);
  * "add" holds complete top-level segment / arc / via / zone blocks in KiCad 10 text ("\\n\\t(segment ...
    \\n\\t)"), each with its own uuid (re-using the uuid of a block the same list removed is allowed: a re-net);
    every (net "...") must be "" or a net that already exists in the base;
  * every byte outside the removed blocks is kept; added track blocks go to one slot at the end of the base's
    track section (after the position of its last segment / arc / via), added zones to one slot after the
    position of its last zone, both in list order.  So the output does not depend on which neighbours are
    removed, and revert() can rebuild "the list without one entry" from the text alone.
"""
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
from collections import namedtuple

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from splice import block_end  # noqa: E402

TRACK_KINDS = ("segment", "arc", "via")
COPPER_KINDS = TRACK_KINDS + ("zone",)
TAIL_KINDS = ("group", "generated", "embedded_fonts")
FIELDS = ("id", "where", "reason", "remove", "add")
REPO = HERE.parents[2]
PROTECTED = (REPO / "sh101-control", REPO / "sh101-sw-1u",            # working projects: replaced in Task 13
             HERE.parent / "before")                                      # backups ("before" copies) are read-only
_TOP = re.compile(r"\n\t\(([a-z_]+)[ \n]")
_UUID = re.compile(r'\n\t\t\(uuid "([^"]*)"\)')
_NET = re.compile(r'\(net "((?:[^"\\]|\\.)*)"\)')

Block = namedtuple("Block", "kind uuid start end")


def top_blocks(text):
    """Every top-level item of a KiCad PCB text, in order: Block(kind, own uuid or None, start, end)."""
    out = []
    for m in _TOP.finditer(text):
        i = m.start()
        if out and i < out[-1].end:
            continue
        j = block_end(text, i)
        if j < 0:
            raise ValueError(f"unterminated {m.group(1)} block at offset {i}")
        u = _UUID.search(text, i, j)
        out.append(Block(m.group(1), u.group(1) if u else None, i, j))
    return out


class _Base:
    """The base text cut into head, (block, gap) pairs and tail, with the two insertion slots."""

    def __init__(self, text):
        self.text = text
        self.blocks = top_blocks(text)
        if not self.blocks:
            raise ValueError("no top-level blocks in the base")
        b = self.blocks
        self.head = text[:b[0].start]
        self.gaps = [text[b[k].end:b[k + 1].start] for k in range(len(b) - 1)] + [text[b[-1].end:]]
        self.body = [text[x.start:x.end] for x in b]
        self.index = {}
        for k, x in enumerate(b):
            if x.kind in COPPER_KINDS:
                if x.uuid is None:
                    raise ValueError(f"base {x.kind} block at offset {x.start} has no uuid")
                if x.uuid in self.index:
                    raise ValueError(f"uuid {x.uuid} on two base blocks")
                self.index[x.uuid] = k
        self.uuids = {x.uuid for x in b if x.uuid}
        tracks = [k for k, x in enumerate(b) if x.kind in TRACK_KINDS]
        zones = [k for k, x in enumerate(b) if x.kind == "zone"]
        if tracks:
            self.slot_t = tracks[-1]
        elif zones:
            self.slot_t = zones[0] - 1
        else:
            tail = [k for k, x in enumerate(b) if x.kind in TAIL_KINDS]
            self.slot_t = (tail[0] if tail else len(b)) - 1
        self.slot_z = zones[-1] if zones else self.slot_t
        self.nets = set(_NET.findall(text)) | {""}

    def build(self, present, adds_t, adds_z):
        """Base blocks in `present` (indices), slot T and slot Z contents; every gap is kept."""
        out = [self.head]
        if self.slot_t < 0:
            out.extend(adds_t)
        if self.slot_z < 0:
            out.extend(adds_z)
        for k in range(len(self.blocks)):
            if k in present:
                out.append(self.body[k])
            out.append(self.gaps[k])
            if k == self.slot_t:
                out.extend(adds_t)
            if k == self.slot_z:
                out.extend(adds_z)
        return "".join(out)


def _check_entry(e, seen_ids):
    if not isinstance(e, dict) or any(f not in e for f in FIELDS):
        raise ValueError(f"adaptation needs the fields {FIELDS}: {e!r:.200}")
    if not isinstance(e["id"], str) or not e["id"] or e["id"] in seen_ids:
        raise ValueError(f"adaptation id must be a unique non-empty string: {e['id']!r}")
    w = e["where"]
    if not (isinstance(w, (list, tuple)) and len(w) == 2 and all(isinstance(v, (int, float)) for v in w)):
        raise ValueError(f"{e['id']}: where must be [x, y]")
    if not isinstance(e["reason"], str) or not e["reason"].strip():
        raise ValueError(f"{e['id']}: reason must be a non-empty string")
    if not all(isinstance(u, str) for u in e["remove"]) or not all(isinstance(b, str) for b in e["add"]):
        raise ValueError(f"{e['id']}: remove = [uuid], add = [block text]")
    seen_ids.add(e["id"])


def _check_block(base, eid, blk):
    """-> (kind, uuid) of one block to add, or ValueError."""
    if not (blk.startswith("\n\t(") and blk.endswith("\n\t)")):
        raise ValueError(f"{eid}: an added block must start with '\\n\\t(' and end with '\\n\\t)'")
    m = _TOP.match(blk)
    if not m or m.group(1) not in COPPER_KINDS:
        raise ValueError(f"{eid}: only {COPPER_KINDS} blocks can be added")
    if block_end(blk, 0) != len(blk):
        raise ValueError(f"{eid}: an added block must be exactly one top-level block")
    if blk.count("(") != blk.count(")"):
        raise ValueError(f"{eid}: unbalanced parentheses in an added block")
    u = _UUID.search(blk)
    if not u:
        raise ValueError(f"{eid}: an added block has no uuid")
    for n in _NET.findall(blk):
        if n not in base.nets:
            raise ValueError(f"{eid}: net {n!r} is not on the board")
    return m.group(1), u.group(1)


def _apply(base, adaptations):
    """-> (present base indices, slot T blocks, slot Z blocks, {uuid: owner id} of added blocks)."""
    present = set(range(len(base.blocks)))
    adds_t, adds_z, added, removed, ids = [], [], {}, {}, set()
    for e in adaptations:
        _check_entry(e, ids)
        for u in e["remove"]:
            if u in removed:
                raise KeyError(f"{e['id']}: uuid {u} already removed by {removed[u]}")
            if u not in base.index:
                kind = next((x.kind for x in base.blocks if x.uuid == u), None)
                if kind is not None:
                    raise ValueError(f"{e['id']}: {u} is a {kind} block; only {COPPER_KINDS} can be removed")
                raise KeyError(f"{e['id']}: no segment / arc / via / zone block with uuid {u}")
            present.discard(base.index[u])
            removed[u] = e["id"]
        for blk in e["add"]:
            kind, u = _check_block(base, e["id"], blk)
            live = u in added or (u in base.uuids and (u not in base.index or base.index[u] in present))
            if live:
                raise ValueError(f"{e['id']}: uuid {u} of an added block is already on the board")
            added[u] = e["id"]
            (adds_z if kind == "zone" else adds_t).append(blk)
    return present, adds_t, adds_z


def apply(text, adaptations):
    """The base text with every adaptation applied, in order."""
    base = _Base(text)
    return base.build(*_apply(base, adaptations))


def revert(text, adaptation, base_text):
    """Undo one adaptation of a text that apply(base_text, [...]) produced: its added blocks leave, the base
    blocks it removed come back; the result equals apply(base_text, the same list without that entry)."""
    base = _Base(base_text)
    present, adds_t, adds_z = set(), [], []
    k = 0                                    # base blocks appear in base order; anything else copper is an add
    for x in top_blocks(text):
        blk = text[x.start:x.end]
        if x.kind in COPPER_KINDS:
            j = base.index.get(x.uuid)
            if j is not None and j >= k and base.body[j] == blk:
                present.add(j)
                k = j + 1
            else:
                (adds_z if x.kind == "zone" else adds_t).append(blk)
            continue
        while k < len(base.blocks) and (base.blocks[k].kind in COPPER_KINDS or base.body[k] != blk):
            k += 1
        if k == len(base.blocks):
            raise ValueError(f"{x.kind} block at offset {x.start} is not in the base (or out of order)")
        present.add(k)
        k += 1
    if base.build(present, adds_t, adds_z) != text:
        raise ValueError("text was not produced by apply() on this base")
    gone = set()
    for blk in adaptation["add"]:
        for lst in (adds_t, adds_z):
            if blk in lst:
                lst.remove(blk)
                gone.add(blk)
                break
        else:
            raise KeyError(f"{adaptation['id']}: an added block is not in the text")
    for u in adaptation["remove"]:
        if u not in base.index:
            raise KeyError(f"{adaptation['id']}: uuid {u} is not a base copper block")
        present.add(base.index[u])
    return base.build(present, adds_t, adds_z)


def _ancestors():
    pids, pid = set(), os.getpid()
    while pid > 1 and pid not in pids:
        pids.add(pid)
        r = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True)
        pid = int(r.stdout.strip() or 1)
    return pids


def kicad_running():
    """CLAUDE.md check (pgrep -fl -i 'kicad|eeschema|pcbnew'), minus this process and its parents."""
    r = subprocess.run(["pgrep", "-fl", "-i", "kicad|eeschema|pcbnew"], capture_output=True, text=True)
    skip = _ancestors()
    return [ln for ln in r.stdout.splitlines()
            if (m := re.match(r"(\d+) (.*)", ln)) and int(m.group(1)) not in skip and "pgrep" not in m.group(2)]


def main(argv):
    if len(argv) != 3:
        raise SystemExit("usage: adapt.py <base.kicad_pcb> <adaptations.json> <out.kicad_pcb>")
    base_p, list_p, out_p = (pathlib.Path(a).resolve() for a in argv)
    if out_p == base_p:
        raise SystemExit("refusing to overwrite the base")
    if any(out_p == p or p in out_p.parents for p in PROTECTED) or out_p.parent == REPO:
        raise SystemExit(f"refusing to write {out_p}: working files are replaced only after verify.sh (Task 13), "
                         "backups in before/ are never written")
    data = base_p.read_bytes()
    sha_p = base_p.with_name(base_p.name + ".sha256")
    if not sha_p.exists():
        raise SystemExit(f"base not frozen: {sha_p.name} (its sha256) must sit next to it")
    want = sha_p.read_text().split()[0]
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise SystemExit(f"base sha256 {got} != {sha_p.name} {want}")
    if "candidate" in out_p.parts:
        running = kicad_running()
        if running:
            raise SystemExit("KiCad is running: " + "; ".join(running))
    adaptations = json.loads(list_p.read_text())
    if not isinstance(adaptations, list):
        raise SystemExit("adaptations.json must be a list")
    out = apply(data.decode(), adaptations)
    tmp = out_p.with_name(out_p.name + ".tmp")
    tmp.write_text(out)
    tmp.replace(out_p)
    print(json.dumps({"adaptations": len(adaptations),
                      "removed": sum(len(e["remove"]) for e in adaptations),
                      "added": sum(len(e["add"]) for e in adaptations),
                      "out": str(out_p), "sha256": hashlib.sha256(out.encode()).hexdigest()}))


if __name__ == "__main__":
    main(sys.argv[1:])
