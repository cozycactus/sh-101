"""Task 12 local fitting (.venv): an editable copper model of the frozen base whose every change is logged as an
adaptations.json entry for tools/adapt.py, plus the generators the fitting rules are written with.

  parse_copper(text)            segment / via / zone blocks of a KiCad 10 board -> {uuid: Item}
  Editor(base_text, pads)       live copper; with ed.op(id, reason, where): remove / add_seg / add_via / renet /
                                cut_at / narrow ...; ed.adaptations() -> [{"id", "where", "reason", "remove", "add"}]
  cut_outside, narrow_parts     the geometry of the cut and narrowing rules
  Router                        grid router on B.Cu + F.Cu with vias (scipy Dijkstra, then string pulling against
                                the exact keep-outs); B.Cu is preferred by cost, F.Cu and vias cost more
  components(ed, net)           copper + pads of one net grouped by contact (zones by their approximate fill)

Determinism: new uuids are uuid5(seed, "<op id>/<n>"), so the same rules on the same base give the same file.
Base blocks that an op does not touch keep their exact bytes (adapt.py); an item that one op added and a later op
changes leaves the first op's "add" list and appears in the later op's.
"""
import collections
import contextlib
import math
import re
import sys
import uuid as uuidlib
from dataclasses import dataclass, field, replace

import numpy as np
from shapely import STRtree
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union
from shapely.prepared import prep

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from adapt import COPPER_KINDS, top_blocks  # noqa: E402

CLEAR = 0.4             # board rule (min_clearance); spec section 6
HOLE_CLEAR = 0.25       # min_hole_clearance
EDGE_CLEAR = 0.5        # min_copper_edge_clearance
MIN_W = 0.3             # tracks are never narrowed below this (brief 12b)
VIA_SIZE, VIA_DRILL = 0.6, 0.3   # Default netclass via
SAFE = 0.01             # added to every keep-out a generator builds (polygonised circles, 5-decimal coordinates)
LAYERS = ("B.Cu", "F.Cu")
_NUM = r"(-?[\d.]+)"
_SEG = re.compile(r"\(start " + _NUM + " " + _NUM + r"\)\s*\(end " + _NUM + " " + _NUM + r"\)\s*\(width " + _NUM
                  + r'\)\s*\(layer "([^"]+)"\)\s*\(net "((?:[^"\\]|\\.)*)"\)')
_VIA = re.compile(r"\(at " + _NUM + " " + _NUM + r"\)\s*\(size " + _NUM + r"\)\s*\(drill " + _NUM
                  + r'\)\s*\(layers "F.Cu" "B.Cu"\)\s*\(net "((?:[^"\\]|\\.)*)"\)')
_ZNET = re.compile(r'\n\t\t\(net "((?:[^"\\]|\\.)*)"\)')
_ZLAYER = re.compile(r'\n\t\t\(layer "([^"]+)"\)')
_PTS = re.compile(r"\(polygon\n\t\t\t\(pts\n(.*?)\n\t\t\t\)", re.S)
_XY = re.compile(r"\(xy " + _NUM + " " + _NUM + r"\)")


@dataclass
class Item:
    kind: str                     # segment | via | zone
    uuid: str
    net: str
    layer: str = ""               # segment / zone layer; vias are on both
    a: tuple = None
    b: tuple = None
    w: float = 0.0
    at: tuple = None
    size: float = 0.0
    drill: float = 0.0
    outline: list = None          # zone: first polygon's points
    text: str = None              # exact block text (base items, zones)

    @property
    def layers(self):
        return LAYERS if self.kind == "via" else (self.layer,)

    def shape(self):
        if self.kind == "segment":
            if self.a == self.b:
                return Point(self.a).buffer(self.w / 2, 16)
            return LineString([self.a, self.b]).buffer(self.w / 2, 16)
        if self.kind == "via":
            return Point(self.at).buffer(self.size / 2, 16)
        p = Polygon(self.outline)
        return p if p.is_valid else p.buffer(0)


@dataclass
class Pad:
    uuid: str
    ref: str
    num: str
    net: str
    at: tuple
    shapes: dict                  # layer -> shapely geometry of the copper
    drill: float = 0.0
    npth: bool = False

    @property
    def layers(self):
        return tuple(self.shapes)


def fmt(v):
    s = f"{v:.5f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def parse_copper(text):
    out = {}
    for b in top_blocks(text):
        if b.kind not in COPPER_KINDS:
            continue
        t = text[b.start:b.end]
        if b.kind == "segment":
            m = _SEG.search(t)
            out[b.uuid] = Item("segment", b.uuid, m.group(7), m.group(6), (float(m.group(1)), float(m.group(2))),
                               (float(m.group(3)), float(m.group(4))), float(m.group(5)), text=t)
        elif b.kind == "via":
            m = _VIA.search(t)
            out[b.uuid] = Item("via", b.uuid, m.group(5), at=(float(m.group(1)), float(m.group(2))),
                               size=float(m.group(3)), drill=float(m.group(4)), text=t)
        elif b.kind == "zone":
            n = _ZNET.search(t)
            pts = _PTS.search(t)
            outline = [(float(x), float(y)) for x, y in _XY.findall(pts.group(1))] if pts else []
            out[b.uuid] = Item("zone", b.uuid, n.group(1) if n else "", _ZLAYER.search(t).group(1),
                               outline=outline, text=t)
        else:
            raise ValueError(f"arc blocks are not handled: {b.uuid}")
    return out


def block_text(it):
    if it.text is not None:
        return it.text
    if it.kind == "segment":
        return (f"\n\t(segment\n\t\t(start {fmt(it.a[0])} {fmt(it.a[1])})\n\t\t(end {fmt(it.b[0])} {fmt(it.b[1])})\n"
                f'\t\t(width {fmt(it.w)})\n\t\t(layer "{it.layer}")\n\t\t(net "{it.net}")\n\t\t(uuid "{it.uuid}")\n\t)')
    if it.kind == "via":
        return (f"\n\t(via\n\t\t(at {fmt(it.at[0])} {fmt(it.at[1])})\n\t\t(size {fmt(it.size)})\n"
                f'\t\t(drill {fmt(it.drill)})\n\t\t(layers "F.Cu" "B.Cu")\n\t\t(net "{it.net}")\n'
                f'\t\t(uuid "{it.uuid}")\n\t)')
    raise ValueError("zones keep their text")


def renet_text(text, net):
    """A segment / via block with another net (same uuid, every other byte kept)."""
    return re.sub(r'\(net "((?:[^"\\]|\\.)*)"\)', lambda m: f'(net "{net}")', text, count=1)


def renet_zone_text(text, net):
    """The zone with net `net`.  A net-less zone has no (net ...) line at all (KiCad leaves it out): it is put in
    as the zone's first line, where KiCad writes it (Task 12c: re-netting a net-less zone used to change nothing in
    the text - union 60's zone at 381, 177 kept no net); net "" takes the line out again."""
    if _ZNET.search(text):
        if not net:
            return _ZNET.sub("", text, count=1)
        return _ZNET.sub(lambda m: f'\n\t\t(net "{net}")', text, count=1)
    if not net:
        return text
    head = "\n\t(zone"
    if not text.startswith(head):
        raise ValueError("not a zone block")
    return head + f'\n\t\t(net "{net}")' + text[len(head):]


# --- pure geometry -----------------------------------------------------------------------------------------------

def cut_outside(a, b, keep):
    """Pieces [(start, end)] of the segment a -> b that lie outside `keep`, in order along a -> b."""
    line = LineString([a, b])
    if not line.intersects(keep):
        return [(a, b)]
    rest = line.difference(keep)
    pieces = [g for g in getattr(rest, "geoms", [rest]) if not g.is_empty and g.length > 1e-3]
    out = []
    d = (b[0] - a[0], b[1] - a[1])
    for g in pieces:
        p, q = g.coords[0], g.coords[-1]
        if (q[0] - p[0]) * d[0] + (q[1] - p[1]) * d[1] < 0:
            p, q = q, p
        out.append(((p[0], p[1]), (q[0], q[1])))
    out.sort(key=lambda s: (s[0][0] - a[0]) * d[0] + (s[0][1] - a[1]) * d[1])
    snap = lambda p: a if math.dist(p, a) < 1e-9 else (b if math.dist(p, b) < 1e-9 else p)  # noqa: E731
    return [(snap(p), snap(q)) for p, q in out]


def point_at(a, b, d):
    L = math.dist(a, b)
    t = 0 if L == 0 else d / L
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def narrow_parts(a, b, w0, d0, d1, w):
    """The segment a -> b (width w0) split so that the stretch [d0, d1] (distances from a) has width w."""
    L = math.dist(a, b)
    d0, d1 = max(0.0, d0), min(L, d1)
    out = []
    if d0 > 1e-3:
        out.append((a, point_at(a, b, d0), w0))
    out.append((point_at(a, b, d0) if d0 > 1e-3 else a, point_at(a, b, d1) if L - d1 > 1e-3 else b, w))
    if L - d1 > 1e-3:
        out.append((point_at(a, b, d1), b, w0))
    return out


# --- editor ------------------------------------------------------------------------------------------------------

class Frozen(ValueError):
    """An edit touched copper that an earlier window's adaptation owns."""


class Editor:
    """Live copper of the base; every change is logged against the op that made it."""

    def __init__(self, base_text, pads=(), seed="t12", footprints=()):
        self.base_text = base_text
        self.items = parse_copper(base_text)
        self.base_items = {u: replace(it) for u, it in self.items.items()}   # copies: rules may set .net tentatively
        self.base_ids = set(self.items)
        self._replaying = False
        self.window = seed
        self.pads = {p.uuid: p for p in pads}
        self.footprints = list(footprints)
        self.ns = uuidlib.uuid5(uuidlib.NAMESPACE_URL, f"sh-101/task12/{seed}")
        self.ops = collections.OrderedDict()
        self.cur = None
        self.creator = {}
        self.count = collections.Counter()
        self.nets = set(re.findall(r'\(net (?:\d+ )?"((?:[^"\\]|\\.)*)"\)', base_text)) | {""}
        self._tree = None
        self.frozen = set()

    @contextlib.contextmanager
    def op(self, oid, reason, where):
        if oid in self.ops and not self._replaying and \
                ("replayed" in self.ops[oid] or self.ops[oid].get("win", self.window) != self.window):
            oid = f"{oid}#{self.window}"                # an earlier window used this id: this window's own entry
        if oid not in self.ops:
            self.ops[oid] = {"id": oid, "where": [round(where[0], 3), round(where[1], 3)], "reason": reason,
                             "remove": [], "add": [], "win": self.window}
        prev, self.cur = self.cur, oid
        try:
            yield self.ops[oid]
        finally:
            self.cur = prev

    def _need_op(self):
        if self.cur is None:
            raise ValueError("edits must happen inside ed.op(...)")
        return self.ops[self.cur]

    def _new_uuid(self):
        self.count[self.cur] += 1
        return str(uuidlib.uuid5(self.ns, f"{self.cur}/{self.count[self.cur]}"))

    def remove(self, u):
        """Remove a live item.  A base block goes into this op's remove list.  An item an earlier op added leaves
        that op's add list; when it is a base block that the earlier op re-netted (same uuid), the base uuid
        moves to this op's remove list too, so the deletion is this op's entry and can be reverted on its own."""
        op = self._need_op()
        if u not in self.items:
            raise KeyError(f"{self.cur}: no live copper item {u}")
        if u in self.frozen:
            raise Frozen(f"{self.cur}: {u} belongs to an earlier window's adaptation")
        del self.items[u]
        self._tree = None
        if u in self.creator:
            cop = self.creator.pop(u)
            self.ops[cop]["add"].remove(u)
            if u in self.base_ids and cop != self.cur:
                self.ops[cop]["remove"].remove(u)
                op["remove"].append(u)
            elif cop != self.cur:                       # new copper of an earlier op taken out: noted there
                also = self.ops[cop].setdefault("also", [])
                if self.cur not in also:
                    also.append(self.cur)
        else:
            op["remove"].append(u)

    def replay(self, entries):
        """Apply the adaptations of earlier windows as they are; everything they add is frozen (a later window's
        rules cannot change it, Frozen), and adaptations() writes them back byte for byte, first."""
        self._replaying = True
        try:
            for e in entries:
                if e["id"] in self.ops:
                    raise ValueError(f"replayed id {e['id']} is used twice")
                with self.op(e["id"], e["reason"], e["where"]) as o:
                    for u in e["remove"]:
                        self.remove(u)
                    for blk in e["add"]:
                        (it,) = parse_copper("(kicad_pcb" + blk + "\n)").values()
                        self._put(it)
                        self.frozen.add(it.uuid)
                    o["replayed"] = e
        finally:
            self._replaying = False

    def restore_base(self, u):
        """Take back every edit of base block u (it must be live as the base block re-netted, same uuid): the base
        text comes back and the op that re-netted it loses both the remove and the add."""
        if u in self.frozen:
            raise Frozen(f"{u} belongs to an earlier window's adaptation")
        cop = self.creator.get(u)
        if u not in self.base_ids or cop is None:
            raise ValueError(f"{u} is not an edited base block")
        if "replayed" in self.ops[cop]:
            raise Frozen(f"{u} belongs to an earlier window's adaptation")
        self.ops[cop]["add"].remove(u)
        self.ops[cop]["remove"].remove(u)
        del self.creator[u]
        self.items[u] = replace(self.base_items[u])
        self._tree = None

    def _put(self, it):
        op = self._need_op()
        if "replayed" in op and not self._replaying:
            raise Frozen(f"{self.cur} is an earlier window's entry: no new edits go there")
        if it.net not in self.nets:
            raise ValueError(f"{self.cur}: net {it.net!r} is not on the board")
        self.items[it.uuid] = it
        self.creator[it.uuid] = self.cur
        op["add"].append(it.uuid)
        self._tree = None
        return it.uuid

    def add_seg(self, a, b, w, layer, net):
        a, b = (round(a[0], 5), round(a[1], 5)), (round(b[0], 5), round(b[1], 5))
        return self._put(Item("segment", self._new_uuid(), net, layer, a, b, round(w, 4)))

    def add_via(self, at, net, size=VIA_SIZE, drill=VIA_DRILL):
        at = (round(at[0], 5), round(at[1], 5))
        return self._put(Item("via", self._new_uuid(), net, at=at, size=size, drill=drill))

    def renet(self, u, net):
        it = self.items[u]
        if it.net == net:
            return u
        if it.kind == "zone":
            new = replace(it, net=net, text=renet_zone_text(it.text, net))
        elif it.text is not None:
            new = replace(it, net=net, text=renet_text(it.text, net))
        else:
            new = replace(it, net=net)
        with self._as_owner(u):
            self.remove(u)
            return self._put(new)

    @contextlib.contextmanager
    def _as_owner(self, u):
        """Copper derived from an item that an earlier op added (new copper, not a base block) stays with that op:
        its entry keeps 'base blocks removed -> all copper derived from them', so it reverts on its own; the later
        op is noted in the entry's 'also'."""
        owner = self.creator.get(u)
        if owner is None or owner == self.cur or u in self.base_ids:
            yield
            return
        if u in self.frozen or "replayed" in self.ops[owner]:
            raise Frozen(f"{self.cur}: {u} belongs to an earlier window's adaptation")
        later, self.cur = self.cur, owner
        also = self.ops[owner].setdefault("also", [])
        if later not in also:
            also.append(later)
        try:
            yield
        finally:
            self.cur = later

    def replace_seg(self, u, pieces):
        """Replace segment u by [(a, b, w)] on its layer and net; -> new uuids."""
        it = self.items[u]
        with self._as_owner(u):
            self.remove(u)
            return [self.add_seg(a, b, w, it.layer, it.net) for a, b, w in pieces if math.dist(a, b) > 1e-3]

    def cut_at(self, u, keep):
        """Cut segment u where its centre line enters `keep` (a keep-out already widened by clearance + w / 2)."""
        it = self.items[u]
        parts = cut_outside(it.a, it.b, keep)
        if parts == [(it.a, it.b)]:
            return [u]
        return self.replace_seg(u, [(a, b, it.w) for a, b in parts])

    def narrow(self, u, t0, t1, w):
        """Narrow segment u to width w between the fractions t0 and t1 of its length."""
        it = self.items[u]
        L = math.dist(it.a, it.b)
        return self.replace_seg(u, narrow_parts(it.a, it.b, it.w, t0 * L, t1 * L, w))

    def adaptations(self, own_only=False):
        """The entries in op order: replayed (earlier windows) ones unchanged, then this run's non-empty ones."""
        out = []
        for e in self.ops.values():
            if "replayed" in e:
                if not own_only:
                    out.append(e["replayed"])
                continue
            if not e["remove"] and not e["add"]:
                continue
            d = {"id": e["id"], "where": e["where"], "reason": e["reason"], "remove": list(e["remove"]),
                 "add": [block_text(self.items[u]) for u in e["add"]]}
            if e.get("also"):
                d["also"] = list(e["also"])
            out.append(d)
        return out

    def window_entries(self, window):
        """The non-empty entries of the ops one window opened (Task 12c sequential build), in op order; copper a
        later window derived from them (cut, narrowed) stays in them, as in one window ('also' names the later op)."""
        out = []
        for e in self.ops.values():
            if e.get("win") != window or "replayed" in e or not (e["remove"] or e["add"]):
                continue
            d = {"id": e["id"], "where": e["where"], "reason": e["reason"], "remove": list(e["remove"]),
                 "add": [block_text(self.items[u]) for u in e["add"]]}
            if e.get("also"):
                d["also"] = list(e["also"])
            out.append(d)
        return out

    # spatial queries over live copper and pads
    def tree(self):
        if self._tree is None:
            keys, geoms = [], []
            for u, it in self.items.items():
                keys.append(("item", u))
                geoms.append(it.shape())
            for u, p in self.pads.items():
                for ly, g in p.shapes.items():
                    keys.append(("pad", u, ly))
                    geoms.append(g)
            self._tree = (STRtree(geoms), keys, geoms)
        return self._tree

    def near(self, geom, dist=0.0):
        tr, keys, geoms = self.tree()
        q = geom.buffer(dist) if dist > 0 else geom
        return [(keys[k], geoms[k]) for k in tr.query(q) if geoms[k].distance(geom) <= dist + 1e-9]


# --- connectivity --------------------------------------------------------------------------------------------------

def zone_fill(ed, z, clearance=CLEAR, min_thick=0.25):
    """Approximate fill of zone z: its outline minus other-net copper (and holes) widened by the clearance,
    opened by min_thickness / 2 (KiCad's fill keeps islands: island removal never)."""
    out = z.shape()
    cut = []
    for key, g in ed.near(out, clearance + 1.0):
        if key[0] == "item":
            it = ed.items[key[1]]
            if it.uuid == z.uuid or z.layer not in it.layers or it.kind == "zone" or it.net == z.net:
                continue
            cut.append(g.buffer(clearance))
        else:
            p = ed.pads[key[1]]
            if key[2] != z.layer:
                continue
            if p.net != z.net or not p.net:
                cut.append(g.buffer(clearance))
    for p in ed.pads.values():
        if p.drill > 0 and Point(p.at).distance(out) < 2:
            cut.append(Point(p.at).buffer(p.drill / 2 + HOLE_CLEAR))
    fill = out.difference(unary_union(cut)) if cut else out
    fill = fill.buffer(-min_thick / 2).buffer(min_thick / 2)
    # Task 12c: islands under 0.5 mm2 are left out - KiCad's own fill does not keep such slivers (J6-Pin_6's zone
    # at 499.3, 204.8: a link into a 0.23 mm2 model island stayed unconnected for KiCad)
    return [g for g in getattr(fill, "geoms", [fill]) if not g.is_empty and g.area > 0.5]


def components(ed, net, region=None):
    """[set of uuids] of the copper (segments, vias, zone islands as '<zone uuid>#k') and pads of one net, grouped
    by contact on a shared layer.  region (shapely) limits the items considered."""
    nodes = []
    for u, it in ed.items.items():
        if it.net != net:
            continue
        if it.kind == "zone":
            for k, isl in enumerate(zone_fill(ed, it)):
                if region is None or isl.intersects(region):
                    nodes.append((u if k == 0 else f"{u}#{k}", (it.layer,), isl))
        else:
            g = it.shape()
            if region is None or g.intersects(region):
                nodes.append((u, it.layers, g))
    for u, p in ed.pads.items():
        if p.net == net and (region is None or Point(p.at).intersects(region.buffer(2) if region else None)):
            for ly, g in p.shapes.items():
                nodes.append((u, (ly,), g))
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for n in nodes:
        find(n[0])
    by_layer = collections.defaultdict(list)
    for n in nodes:
        for ly in n[1]:
            by_layer[ly].append(n)
    for ly, ns in by_layer.items():
        tr = STRtree([n[2] for n in ns])
        for i, n in enumerate(ns):
            for j in tr.query(n[2]):
                if j > i and ns[j][2].distance(n[2]) < 1e-6:
                    a, b = find(n[0]), find(ns[j][0])
                    if a != b:
                        parent[a] = b
    groups = collections.defaultdict(set)
    for n in nodes:
        groups[find(n[0])].add(n[0])
    return sorted(groups.values(), key=lambda s: sorted(s))


# --- router ------------------------------------------------------------------------------------------------------

class Router:
    """Grid router in a box: track centres on cells free of every keep-out widened by w / 2 (+ half a cell
    diagonal, so that any straight step between free cells holds the clearance), vias where both layers and the
    via keep-outs allow.  Cost: length x layer factor (B.Cu 1, F.Cu f_cost) + via_cost per via."""

    def __init__(self, bbox, res=0.05, f_cost=3.0, via_cost=3.0, layers=LAYERS):
        self.box = bbox
        self.x0, self.y0, x1, y1 = bbox.bounds
        self.res = res
        self.nx = int(math.floor((x1 - self.x0) / res)) + 1
        self.ny = int(math.floor((y1 - self.y0) / res)) + 1
        self.layers = layers
        self.cost = {"B.Cu": 1.0, "F.Cu": f_cost}
        self.via_cost = via_cost
        self.blocks = {ly: [] for ly in layers}        # (geom, clearance) per layer
        self.via_blocks = []                            # (geom, clearance): via copper keeps this far away
        self.src = {ly: [] for ly in layers}            # (geom or point, exact point or None)
        self.dst = {ly: [] for ly in layers}

    def block(self, layer, geom, clearance):
        if geom is not None and not geom.is_empty:
            self.blocks[layer].append((geom, clearance))

    def block_via(self, geom, clearance):
        if geom is not None and not geom.is_empty:
            self.via_blocks.append((geom, clearance))

    def source_point(self, layer, p):
        self.src[layer].append((Point(p), tuple(p)))

    def target_point(self, layer, p):
        self.dst[layer].append((Point(p), tuple(p)))

    def source_geom(self, layer, g):
        self.src[layer].append((g, None))

    def target_geom(self, layer, g):
        self.dst[layer].append((g, None))

    def _raster(self, geoms):
        import cv2
        m = np.zeros((self.ny, self.nx), np.uint8)
        for g in geoms:
            for p in getattr(g, "geoms", [g]):
                if p.is_empty or p.geom_type != "Polygon":
                    continue
                ext = np.round((np.asarray(p.exterior.coords) - (self.x0, self.y0)) / self.res * 16).astype(np.int32)
                cv2.fillPoly(m, [ext], 1, shift=4)
                for h in p.interiors:
                    hh = np.round((np.asarray(h.coords) - (self.x0, self.y0)) / self.res * 16).astype(np.int32)
                    cv2.fillPoly(m, [hh], 0, shift=4)
        return m.astype(bool)

    def _cells(self, g):
        if g.geom_type == "Point":
            ix = int(round((g.x - self.x0) / self.res))
            iy = int(round((g.y - self.y0) / self.res))
            if 0 <= ix < self.nx and 0 <= iy < self.ny:
                return [(iy, ix)]
            return []
        m = self._raster([g.buffer(self.res * 0.5)]) & self._raster([g.buffer(0)])
        if not m.any():
            m = self._raster([g.buffer(self.res)])
        ys, xs = np.nonzero(m)
        return list(zip(ys.tolist(), xs.tolist()))

    def keepout(self, layer, w):
        return unary_union([g.buffer(c + w / 2, 16) for g, c in self.blocks[layer]]) if self.blocks[layer] else None

    def solve(self, w, via_size=VIA_SIZE):
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import dijkstra
        pad = self.res * 0.75
        free, keep = {}, {}
        for ly in self.layers:
            keep[ly] = self.keepout(ly, w)
            free[ly] = ~self._raster([g.buffer(c + w / 2 + pad, 8) for g, c in self.blocks[ly]])
        vr = via_size / 2
        via_ok = ~self._raster([g.buffer(c + vr + pad, 8) for ly in self.layers for g, c in self.blocks[ly]]
                               + [g.buffer(c + vr + pad, 8) for g, c in self.via_blocks])
        N = self.nx * self.ny
        L = len(self.layers)
        rows, cols, ws = [], [], []
        idx = np.arange(N).reshape(self.ny, self.nx)
        for li, ly in enumerate(self.layers):
            f = free[ly]
            for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
                ya, yb = (0, self.ny - dy)
                xa, xb = (max(0, -dx), self.nx - max(0, dx))
                A = f[ya:yb, xa:xb] & f[ya + dy:yb + dy, xa + dx:xb + dx]
                ia = idx[ya:yb, xa:xb][A] + li * N
                ib = idx[ya + dy:yb + dy, xa + dx:xb + dx][A] + li * N
                wt = math.hypot(dx, dy) * self.res * self.cost[ly]
                rows += [ia, ib]
                cols += [ib, ia]
                ws += [np.full(ia.size, wt), np.full(ia.size, wt)]
        if L == 2:
            V = via_ok & free[self.layers[0]] & free[self.layers[1]]
            iv = idx[V]
            rows += [iv, iv + N]
            cols += [iv + N, iv]
            ws += [np.full(iv.size, self.via_cost)] * 2
        G = coo_matrix((np.concatenate(ws), (np.concatenate(rows), np.concatenate(cols))), shape=(L * N, L * N)).tocsr()
        srcs, exact = [], {}
        for li, ly in enumerate(self.layers):
            for g, p in self.src[ly]:
                for iy, ix in self._cells(g):
                    if free[ly][iy, ix]:
                        n = li * N + iy * self.nx + ix
                        srcs.append(n)
                        if p is not None:
                            exact[n] = p
        tgts, texact = [], {}
        for li, ly in enumerate(self.layers):
            for g, p in self.dst[ly]:
                for iy, ix in self._cells(g):
                    if free[ly][iy, ix]:
                        n = li * N + iy * self.nx + ix
                        tgts.append(n)
                        if p is not None:
                            texact[n] = p
        if not srcs or not tgts:
            return None
        srcs = sorted(set(srcs))
        dist, pred, _ = dijkstra(G, indices=srcs, min_only=True, return_predecessors=True)
        tg = np.array(sorted(set(tgts)))
        best = tg[np.argmin(dist[tg])]
        if not np.isfinite(dist[best]):
            return None
        path = [int(best)]
        while pred[path[-1]] >= 0:
            path.append(int(pred[path[-1]]))
        path.reverse()
        pts = []
        for n in path:
            li, r = divmod(n, N)
            iy, ix = divmod(r, self.nx)
            pts.append((self.layers[li], (round(self.x0 + ix * self.res, 5), round(self.y0 + iy * self.res, 5))))
        if path[0] in exact:
            pts[0] = (pts[0][0], exact[path[0]])
        if path[-1] in texact:
            pts[-1] = (pts[-1][0], texact[path[-1]])
        runs, vias = [[pts[0]]], []
        for q in pts[1:]:
            if q[0] != runs[-1][-1][0]:
                vias.append(runs[-1][-1][1])
                runs.append([(q[0], runs[-1][-1][1])])
                continue
            runs[-1].append(q)
        segs = []
        for run in runs:
            ly = run[0][0]
            ps = [p for _, p in run]
            segs += [(a, b, w, ly) for a, b in self._pull(ps, keep[ly])]
        return {"segs": segs, "vias": vias, "cost": float(dist[best])}

    def _pull(self, ps, keep):
        if len(ps) < 2:
            return []
        pk = prep(keep) if keep is not None else None
        out, i = [], 0
        while i < len(ps) - 1:
            j = len(ps) - 1
            while j > i + 1:
                seg = LineString([ps[i], ps[j]])
                if pk is None or not pk.intersects(seg):
                    break
                j -= 1
            if math.dist(ps[i], ps[j]) > 1e-6:
                out.append((ps[i], ps[j]))
            i = j
        return out
