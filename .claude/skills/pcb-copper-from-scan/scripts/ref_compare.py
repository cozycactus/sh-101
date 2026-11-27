#!/usr/bin/env python3
"""Compare a board rebuilt from a scan with a reference board of the same layout (both dumped by board_dump.py).

The reference is a manufactured or otherwise trusted board that keeps the original part and jumper positions: an
earlier redraw, a clone, the next revision.  Its nets are the truth; its routing is a strong hint about where the
original copper runs.  Plain python3, no dependencies.

  ref_compare.py nets    REF.json NEW.json [--pinmap MAP.json]
      every pin present on both boards: reference net against the copper island of the rebuilt board.
      A reference net on several islands = open; an island with several reference nets = merged (short).
  ref_compare.py jumpers REF.json NEW.json [--pinmap MAP.json] [--layer F.Cu] [--tol 2.0]
      every chain of tracks on the jumper layer of the reference against the jumpers of the rebuilt board:
      same place and same net?  A reference jumper with no partner, or with a partner on another net or of another
      length, marks a jumper that was read wrong (cut short at its letter, given the wrong net, or missed).
  ref_compare.py route   REF.json NEW.json NET [NET ...] [--pinmap MAP.json]
      how the reference routes a net, in the coordinates of the rebuilt board: pads, track points, length, layers.
      Use it before proposing a wire for an open net.
  ref_compare.py at      REF.json NEW.json X Y [R]
      what the reference has within R mm (default 1.5) of a point given in rebuilt-board coordinates.

--pinmap: JSON {"NEWREF.PIN": "REFREF.PIN", ...} for pins whose names differ (wire pads against connector pins).
Coordinates: the two boards rarely share an origin and the offset drifts across the board, so a reference point is
moved by the median offset of the 8 nearest pads present on both boards.  Far from common pads this is +-1 mm.
"""
import collections
import json
import math
import sys


def load(path):
    d = json.load(open(path))
    d["pin"] = {}
    for p in d["pads"]:
        if p["ref"]:
            d["pin"].setdefault((p["ref"], str(p["num"])), p)
    return d


def med(v):
    v = sorted(v)
    return v[len(v) // 2]


class Pair:
    def __init__(self, ref, new, pinmap):
        self.ref, self.new = ref, new
        self.map = {tuple(k.split(".", 1)): tuple(v.split(".", 1)) for k, v in pinmap.items()}
        self.common = []                      # (new pin key, ref pin key)
        for k in new["pin"]:
            rk = self.map.get(k, k)
            if rk in ref["pin"]:
                self.common.append((k, rk))
        # anchors for coordinates: pads at the same place relative to their neighbours (drop single parts moved on purpose)
        raw = [(ref["pin"][rk]["x"], ref["pin"][rk]["y"], new["pin"][k]["x"] - ref["pin"][rk]["x"], new["pin"][k]["y"] - ref["pin"][rk]["y"])
               for k, rk in self.common]
        self.anchors = []
        for a in raw:
            near = sorted(raw, key=lambda c: (c[0] - a[0]) ** 2 + (c[1] - a[1]) ** 2)[:9]
            if abs(a[2] - med([c[2] for c in near])) < 1.5 and abs(a[3] - med([c[3] for c in near])) < 1.5:
                self.anchors.append(a)
        if len(self.anchors) < 8:
            sys.exit("fewer than 8 pads are common to both boards: check reference designators or give --pinmap")

    def to_new(self, x, y):
        near = sorted(self.anchors, key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2)[:8]
        return x + med([c[2] for c in near]), y + med([c[3] for c in near])

    def to_ref(self, x, y):
        near = sorted(self.anchors, key=lambda c: (c[0] + c[2] - x) ** 2 + (c[1] + c[3] - y) ** 2)[:8]
        return x - med([c[2] for c in near]), y - med([c[3] for c in near])


def no_net(n):
    return n == "" or n.startswith("unconnected-")


def cmd_nets(P):
    by_net, by_isl = {}, {}
    pins = skipped = 0
    for k, rk in P.common:
        net = P.ref["pin"][rk]["net"]
        if no_net(net):
            skipped += 1
            continue
        pins += 1
        isl = P.new["pin"][k]["island"]
        name = "%s.%s" % k
        by_net.setdefault(net, {}).setdefault(isl, []).append(name)
        by_isl.setdefault(isl, {}).setdefault(net, []).append(name)
    opens = {n: v for n, v in by_net.items() if len(v) > 1}
    merged = {i: v for i, v in by_isl.items() if len(v) > 1}
    used = {rk for _, rk in P.common}
    only_new = sorted({k[0] for k in P.new["pin"] if P.map.get(k, k) not in P.ref["pin"]})
    only_ref = sorted({k[0] for k in P.ref["pin"] if k not in used})
    print("pins on both boards: %d (no net on the reference: %d); reference nets: %d" % (pins, skipped, len(by_net)))
    print("reference nets split over several copper islands (open): %d" % len(opens))
    for n, v in sorted(opens.items()):
        print("  OPEN   %s: %s" % (n, "; ".join("island %s: %s" % (i, ", ".join(x[:6])) for i, x in sorted(v.items()))))
    print("copper islands holding several reference nets (merged): %d" % len(merged))
    for i, v in sorted(merged.items()):
        print("  MERGED island %s: %s" % (i, "; ".join("%s: %s" % (n, ", ".join(x[:6])) for n, x in sorted(v.items()))))
    print("parts only on the rebuilt board: %d  %s" % (len(only_new), " ".join(only_new[:40]) + (" ..." if len(only_new) > 40 else "")))
    print("parts only on the reference: %d  %s" % (len(only_ref), " ".join(only_ref[:40]) + (" ..." if len(only_ref) > 40 else "")))
    return 1 if opens or merged else 0


def chains(board, layer):
    """chains of tracks on one layer joined end to end -> (net, [end points], length, pieces)"""
    T = [t for t in board["tracks"] if t["layer"] == layer]
    key = lambda x, y: (round(x, 2), round(y, 2))
    at = collections.defaultdict(list)
    for i, t in enumerate(T):
        at[key(t["x1"], t["y1"])].append(i)
        at[key(t["x2"], t["y2"])].append(i)
    seen, out = set(), []
    for i in range(len(T)):
        if i in seen:
            continue
        comp, stack = [], [i]
        seen.add(i)
        while stack:
            j = stack.pop()
            comp.append(j)
            for k in (key(T[j]["x1"], T[j]["y1"]), key(T[j]["x2"], T[j]["y2"])):
                for m in at[k]:
                    if m not in seen:
                        seen.add(m)
                        stack.append(m)
        cnt = collections.Counter()
        length = 0.0
        for j in comp:
            cnt[key(T[j]["x1"], T[j]["y1"])] += 1
            cnt[key(T[j]["x2"], T[j]["y2"])] += 1
            length += math.hypot(T[j]["x2"] - T[j]["x1"], T[j]["y2"] - T[j]["y1"])
        ends = [p for p, c in cnt.items() if c == 1]
        out.append((T[comp[0]]["net"], ends, round(length, 2), len(comp)))
    return out


def cmd_jumpers(P, layer, tol):
    jr, jn = chains(P.ref, layer), chains(P.new, layer)
    d = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1])
    used, same, rows = set(), 0, []
    for net, ends, length, n in jr:
        if len(ends) != 2:
            continue
        a, b = P.to_new(*ends[0]), P.to_new(*ends[1])
        both = one = None
        for k, (nnet, nends, nlen, nn) in enumerate(jn):
            if len(nends) != 2:
                continue
            s = min(max(d(a, nends[0]), d(b, nends[1])), max(d(a, nends[1]), d(b, nends[0])))
            o = min(d(a, nends[0]), d(a, nends[1]), d(b, nends[0]), d(b, nends[1]))
            if both is None or s < both[0]:
                both = (s, k)
            if one is None or o < one[0]:
                one = (o, k)
        where = "(%.1f, %.1f) - (%.1f, %.1f)" % (a[0], a[1], b[0], b[1])
        if both and both[0] <= tol:
            j = jn[both[1]]
            used.add(both[1])
            if j[0] == net:
                same += 1
            else:
                rows.append("NET DIFFERS   ref %s %.1f mm at %s | rebuilt %s %.1f mm" % (net, length, where, j[0], j[2]))
        elif one and one[0] <= tol:
            j = jn[one[1]]
            used.add(one[1])
            rows.append("ONE END ONLY  ref %s %.1f mm at %s | rebuilt %s %.1f mm shares one end (%.2f mm), far end %.1f mm off"
                        % (net, length, where, j[0], j[2], one[0], both[0]))
        else:
            rows.append("NO PARTNER    ref %s %.1f mm at %s | nearest rebuilt jumper end %.1f mm away"
                        % (net, length, where, one[0] if one else float("nan")))
    print("reference jumpers on %s: %d; same place and net on the rebuilt board: %d" % (layer, sum(1 for j in jr if len(j[1]) == 2), same))
    for r in sorted(rows):
        print("  " + r)
    extra = [j for k, j in enumerate(jn) if k not in used and len(j[1]) == 2]
    print("rebuilt jumpers with no reference partner: %d" % len(extra))
    for net, ends, length, n in sorted(extra, key=lambda j: -j[2]):
        print("  %s %.1f mm (%.1f, %.1f) - (%.1f, %.1f)" % (net, length, ends[0][0], ends[0][1], ends[1][0], ends[1][1]))
    print("short reference pieces (2-5 mm) are usually links inside a footprint, not jumpers; a rebuilt jumper drawn in several"
          " pieces shows as ONE END ONLY -- read the list, do not count it")


def cmd_route(P, nets):
    for net in nets:
        T = [t for t in P.ref["tracks"] if t["net"] == net]
        if not T:
            print("%s: no tracks on the reference (zone fill only, or the net name differs)" % net)
            continue
        length = sum(math.hypot(t["x2"] - t["x1"], t["y2"] - t["y1"]) for t in T)
        print("%s: %d tracks, %.1f mm, layers %s, widths %s" % (net, len(T), length, sorted({t["layer"] for t in T}), sorted({t["w"] for t in T})))
        back = {rk: k for k, rk in P.common}
        for p in P.ref["pads"]:
            if p["net"] == net and p["ref"]:
                rk = (p["ref"], str(p["num"]))
                x, y = P.to_new(p["x"], p["y"])
                k = back.get(rk)
                here = P.new["pin"][k] if k else None
                print("  pad %s.%s -> (%.2f, %.2f)%s" % (rk[0], rk[1], x, y,
                      "  rebuilt %s.%s at (%.2f, %.2f) island %s" % (k[0], k[1], here["x"], here["y"], here["island"]) if here else "  (not on the rebuilt board)"))
        for t in sorted(T, key=lambda t: (t["layer"], t["y1"], t["x1"])):
            a, b = P.to_new(t["x1"], t["y1"]), P.to_new(t["x2"], t["y2"])
            print("  %s w%.2f (%.2f, %.2f) -> (%.2f, %.2f)" % (t["layer"], t["w"], a[0], a[1], b[0], b[1]))


def cmd_at(P, x, y, r):
    rx, ry = P.to_ref(x, y)
    print("rebuilt (%.2f, %.2f) = reference (%.2f, %.2f); within %.1f mm on the reference:" % (x, y, rx, ry, r))
    for p in P.ref["pads"]:
        if math.hypot(p["x"] - rx, p["y"] - ry) <= r:
            print("  pad %s.%s %s" % (p["ref"], p["num"], p["net"]))

    def seg(px, py, t):
        dx, dy = t["x2"] - t["x1"], t["y2"] - t["y1"]
        L = dx * dx + dy * dy
        u = 0 if L == 0 else max(0, min(1, ((px - t["x1"]) * dx + (py - t["y1"]) * dy) / L))
        return math.hypot(px - (t["x1"] + u * dx), py - (t["y1"] + u * dy))
    seen = collections.Counter()
    for t in P.ref["tracks"]:
        if seg(rx, ry, t) <= r:
            seen[(t["net"], t["layer"], t["w"])] += 1
    for (net, layer, w), n in sorted(seen.items()):
        print("  track %s on %s, width %.2f (%d pieces)" % (net, layer, w, n))
    for v in P.ref["vias"]:
        if math.hypot(v["x"] - rx, v["y"] - ry) <= r:
            print("  via %s" % v["net"])


def main():
    a = sys.argv[1:]
    if len(a) < 3 or a[0] not in ("nets", "jumpers", "route", "at"):
        sys.exit(__doc__)

    def opt(name, default=None):
        if name in a:
            i = a.index(name)
            v = a[i + 1]
            del a[i:i + 2]
            return v
        return default
    pinmap = json.load(open(opt("--pinmap"))) if "--pinmap" in a else {}
    layer, tol = opt("--layer", "F.Cu"), float(opt("--tol", "2.0"))
    P = Pair(load(a[1]), load(a[2]), pinmap)
    if a[0] == "nets":
        sys.exit(cmd_nets(P))
    if a[0] == "jumpers":
        cmd_jumpers(P, layer, tol)
    elif a[0] == "route":
        cmd_route(P, a[3:])
    else:
        cmd_at(P, float(a[3]), float(a[4]), float(a[5]) if len(a) > 5 else 1.5)


if __name__ == "__main__":
    main()
