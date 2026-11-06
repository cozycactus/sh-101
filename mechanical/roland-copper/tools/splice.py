"""Remove / insert top-level blocks of a KiCad PCB file at text level, keeping every other byte.

A block is a top-level item as KiCad writes it: it starts with "\\n\\t(<kind>" (followed by a space
or a newline) and ends at the first following "\\n\\t)".  The returned / expected block strings
include that leading newline, so  text.replace(block, "")  removes the item cleanly.

pcbnew's board.Save() rewrites thousands of unrelated lines; this module lets a tool build new
footprints in a scratch copy and move only the affected blocks into the original text.
Stdlib only (also imported by KiCad's Python 3.9).
"""
import re

_REF = re.compile(r'\n\t\t\(property "Reference" "([^"]*)"')
_UUID = re.compile(r'\n\t\t\(uuid "([^"]*)"\)')


def iter_blocks(text, kind):
    """Yield (start, end) of every top-level block of the given kind; text[start:end] is the block."""
    head = "\n\t(" + kind
    pos = 0
    while True:
        i = text.find(head, pos)
        if i < 0:
            return
        nxt = text[i + len(head):i + len(head) + 1]
        if nxt not in (" ", "\n"):
            pos = i + len(head)
            continue
        j = text.find("\n\t)", i + 1)
        if j < 0:
            raise ValueError(f"unterminated {kind} block at offset {i}")
        yield i, j + 3
        pos = j + 3


def block_uuid(block):
    """The block's own uuid (the first uuid at depth 2)."""
    m = _UUID.search(block)
    if not m:
        raise ValueError("block has no uuid")
    return m.group(1)


def blocks_by_ref(text, refs):
    """{reference: footprint block} for the footprints whose Reference is in refs."""
    out = {}
    for i, j in iter_blocks(text, "footprint"):
        blk = text[i:j]
        m = _REF.search(blk)
        if m and m.group(1) in refs:
            if m.group(1) in out:
                raise ValueError(f"duplicate footprint reference {m.group(1)}")
            out[m.group(1)] = blk
    return out


def remove_blocks(text, uuids):
    """Remove the top-level blocks (any kind) whose own uuid is in uuids.  Every uuid must exist."""
    uuids = set(uuids)
    spans = []
    for m in re.finditer(r"\n\t\(([a-z_]+)[ \n]", text):
        i = m.start()
        j = text.find("\n\t)", i + 1)
        if j < 0:
            continue
        blk = text[i:j + 3]
        u = _UUID.search(blk)
        if u and u.group(1) in uuids:
            spans.append((i, j + 3, u.group(1)))
    found = {s[2] for s in spans}
    missing = uuids - found
    if missing:
        raise KeyError(f"blocks not found for uuids: {sorted(missing)}")
    if len(spans) != len(found):
        raise ValueError("a uuid matched more than one block")
    out, pos = [], 0
    for i, j, _ in sorted(spans):
        out.append(text[pos:i])
        pos = j
    out.append(text[pos:])
    return "".join(out)


def insert_after_last(text, kind, blocks):
    """Insert the blocks right after the last top-level block of the given kind."""
    last = None
    for _, j in iter_blocks(text, kind):
        last = j
    if last is None:
        raise ValueError(f"no top-level {kind} block to insert after")
    for b in blocks:
        if not (b.startswith("\n\t(") and b.endswith("\n\t)")):
            raise ValueError("a block must start with '\\n\\t(' and end with '\\n\\t)'")
    return text[:last] + "".join(blocks) + text[last:]
