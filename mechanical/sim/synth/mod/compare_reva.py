#!/usr/bin/env python3
"""Print the Rev-A indicator pin groups and the matching simulation XML groups."""
from collections import defaultdict
from pathlib import Path
import sys

from run_mod import Board

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "mechanical/schematic-fix/schematic"))
from inspect_schematic import child, children, parse_sexp, pins, ref

REFERENCES = {
    "synth": "U4 Q5 Q6 R18 R27 R31 R35 R37 R38 R56 R120 R12 D7 R169",
    "control": "R169 R188 S2 R198 Q38 D36 D37",
}


def schematic_groups(path):
    """Resolve pin geometry, wires and labels on a flat KiCad schematic."""
    sheet = parse_sexp(path)
    libraries = {s[1]: s for s in children(child(sheet, "lib_symbols"), "symbol")}
    points, values, endpoints = {}, {}, {}
    labels = defaultdict(list)

    def find(point):
        root = points.setdefault(point, point)
        while root != points[root]:
            points[root] = points[points[root]]
            root = points[root]
        points[point] = root
        return root

    def join(a, b):
        points[find(b)] = find(a)

    def point(xy):
        return tuple(round(float(value), 6) for value in xy[:2])

    for symbol in children(sheet, "symbol"):
        name = ref(symbol)
        value = next(p[2] for p in children(symbol, "property") if p[1] == "Value")
        for number, xy in pins(symbol, libraries):
            position = point(xy)
            find(position)
            if name.startswith("#PWR"):
                labels[value].append(position)
            else:
                endpoints[f"{name}.{number}"] = position
                values[name] = value
    for kind in ("label", "global_label", "hierarchical_label"):
        for label in children(sheet, kind):
            labels[label[1]].append(point(child(label, "at")[1:]))
    for positions in labels.values():
        for position in positions:
            join(positions[0], position)
    for junction in children(sheet, "junction"):
        find(point(child(junction, "at")[1:]))

    wires = []
    for wire in children(sheet, "wire"):
        a, b = (point(xy[1:]) for xy in children(child(wire, "pts"), "xy"))
        join(a, b)
        wires.append((a, b))
    # A crossing without a pin, wire endpoint, label or junction stays open.
    for (xa, ya), (xb, yb) in wires:
        for x, y in points:
            if (min(xa, xb) <= x <= max(xa, xb) and min(ya, yb) <= y <= max(ya, yb)
                    and abs((y - ya) * (xb - xa) - (x - xa) * (yb - ya)) < 1e-7):
                join((xa, ya), (x, y))

    groups = defaultdict(list)
    for pin, position in endpoints.items():
        groups[find(position)].append(pin)
    for name, positions in labels.items():
        groups[find(positions[0])].append(name)
    return values, {pin: groups[find(position)] for pin, position in endpoints.items()}


def main():
    board = Board.load()
    paths = {"synth": ROOT / "sh-101.kicad_sch",
             "control": ROOT / "sh101-control/sh-101_control_board.kicad_sch"}
    for side, path in paths.items():
        values, groups = schematic_groups(path)
        print(f"\n{path.relative_to(ROOT)}")
        for name in REFERENCES[side].split():
            if name not in values:
                print(f"{name}: absent")
                continue
            part = board.part(name, side)
            print(f"{name:4} Rev-A {values[name]:8} XML {part.value}")
            for pin, net in part.pins.items():
                if name == "U4" and pin not in ("1", "2", "3", "4", "8"):
                    continue
                key = f"{name}.{pin}"
                peers = sorted(set(groups[key]) - {key}) if key in groups else ["absent"]
                xml_peers = [f"{ref}.{number}" for group, ref, number in
                             board.pins_on(board.net_of(name, pin, side)) if group == side
                             and (ref, number) != (name, pin)]
                print(f"  {pin:2} Rev-A {', '.join(peers)}")
                print(f"     XML   {net}: {', '.join(sorted(xml_peers))}")


if __name__ == "__main__":
    main()
