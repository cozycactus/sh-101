"""Check the orig pair from exported copper islands and schematic netlists."""
import argparse
import json
from collections import defaultdict
from itertools import product
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

import numpy as np
from shapely.geometry import Polygon
from shapely.errors import ShapelyError

SYNTH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYNTH))
from sc import fold, register  # noqa: E402
from sc.nets import off_board_refs  # noqa: E402

BOARDS = ("synth", "control")
GROUPS = tuple((r["first"], r["last"]) for r in fold.RIBBONS)
WIRE_NUMBERS = tuple(n for first, last in GROUPS for n in range(first, last + 1))
SCAN_PATHS = {
    "synth": SYNTH / "data/wire_pads_mm.json",
    "control": SYNTH / "data/control/wire_pads.json",
}
OUTLINE_PATHS = {board: fold.P[f"{board}_outline"] for board in BOARDS}
P95_LIMIT_MM = 0.15
MAX_LIMIT_MM = 0.25


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_netlist(path):
    """{(ref, pin): net} of the board: parts with (on_board no), as D207 on the legs of C39, have no copper."""
    root = ET.parse(path).getroot()
    nets = root.find("nets")
    if nets is None:
        raise ValueError(f"{path}: missing <nets>")
    off = off_board_refs(root) if root.find("components") is not None else set()
    return {(node.attrib["ref"], node.attrib["pin"]): net.attrib["name"]
            for net in nets for node in net.findall("node") if node.attrib["ref"] not in off}


def attempt(function, *args):
    """Keep an input or measurement error local to the checks that need it."""
    for arg in args:
        if isinstance(arg, Exception):
            return arg
    try:
        return function(*args)
    except (OSError, ET.ParseError, KeyError, TypeError, ValueError, IndexError, ShapelyError) as error:
        return error


def row(status, note, **facts):
    return {"status": status, "note": note, **facts}


def index_pads(synth, control):
    membership, xy = {}, {}
    for board, doc in zip(BOARDS, (synth, control)):
        membership[board], xy[board] = defaultdict(set), {}
        for island in doc["islands"]:
            for ref, pin, x, y in island["pads"]:
                if not np.isfinite([x, y]).all():
                    raise ValueError(f"{board}: invalid coordinates for {ref}.{pin}")
                membership[board][ref, pin].add(island["id"])
                xy[board][ref, pin] = (x, y)
    return membership, xy


def wire_pin(number):
    return f"P{number}", "1"


def check_numbers(xy):
    wire_refs = {b: {ref for ref, _ in xy[b] if re.fullmatch(r"P\d+", ref)} for b in BOARDS}
    have = {b: {ref for ref in wire_refs[b] if (ref, "1") in xy[b]} for b in BOARDS}
    expected = {"synth": {f"P{n}" for n in range(1, 112)}, "control": {f"P{n}" for n in WIRE_NUMBERS}}
    missing = {b: sorted(expected[b] - have[b], key=lambda ref: int(ref[1:])) for b in BOARDS}
    extra = {b: sorted(wire_refs[b] - expected[b], key=lambda ref: int(ref[1:])) for b in BOARDS}
    common = have["synth"] & have["control"]
    note = f"Общих номеров {len(common)}, synth {len(have['synth'])}, control {len(have['control'])}"
    for b in BOARDS:
        if missing[b]:
            note += f"; {b} отсутствуют {', '.join(missing[b])}"
        if extra[b]:
            note += f"; {b} лишние {', '.join(extra[b])}"
    return row(int(any(missing.values()) or any(extra.values())), note, common_numbers=len(common),
               common_refs=sorted(common, key=lambda ref: int(ref[1:])), missing=missing, extra=extra)


def check_shorts(synth, control):
    shorts = {b: [{"id": i["id"], "nets": i["nets"]} for i in doc["islands"] if len(i["nets"]) > 1]
              for b, doc in zip(BOARDS, (synth, control))}
    return row(int(any(shorts.values())), f"Островов с двумя или более цепями: synth {len(shorts['synth'])}, "
               f"control {len(shorts['control'])}", shorts=shorts)


class Conductors:
    """Disjoint sets of board-local islands or nets joined by wires."""

    def __init__(self):
        self.parent = {}

    def find(self, item):
        self.parent.setdefault(item, item)
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def join(self, left, right):
        self.parent[self.find(left)] = self.find(right)


def check_lvs(membership, synth_netlist, control_netlist, wire_numbers=WIRE_NUMBERS):
    """Compare both partitions on the schematic pins present in the copper export."""
    netlists = dict(zip(BOARDS, (synth_netlist, control_netlist)))
    copper, schematic = Conductors(), Conductors()

    def net_key(board, pin):
        net = netlists[board][pin]
        return (board, net, pin) if net.startswith("unconnected-(") else (board, net)

    missing_wire_nets = defaultdict(list)
    for number in wire_numbers:
        pin = wire_pin(number)
        for s, c in product(membership["synth"].get(pin, ()), membership["control"].get(pin, ())):
            copper.join(("synth", s), ("control", c))
        for b in BOARDS:
            if pin not in netlists[b]:
                missing_wire_nets[b].append(pin[0])
        if all(pin in netlists[b] for b in BOARDS):
            schematic.join(net_key("synth", pin), net_key("control", pin))

    copper_by_net, nets_by_copper = defaultdict(set), defaultdict(set)
    local_nets = defaultdict(lambda: defaultdict(set))
    for b in BOARDS:
        for pin, name in netlists[b].items():
            key = schematic.find(net_key(b, pin))
            if not name.startswith("unconnected-("):
                local_nets[key][b].add(name)
            for island in membership[b].get(pin, ()):
                conductor = copper.find((b, island))
                copper_by_net[key].add(conductor)
                nets_by_copper[conductor].add(key)

    opens = sum(len(conductors) > 1 for conductors in copper_by_net.values())
    merges = sum(len(nets) > 1 for nets in nets_by_copper.values())
    aliases = [{"board": b, "nets": sorted(names)} for nets in local_nets.values()
               for b, names in nets.items() if len(names) > 1]
    note = f"Разрывов {opens}, слияний {merges}"
    if aliases:
        note += "; общие проводники схемы: " + "; ".join(
            f"{a['board']} " + " и ".join(a["nets"]) for a in aliases)
    if missing_wire_nets:
        note += "; без цепи в нетлисте: " + "; ".join(
            f"{b} {', '.join(refs)}" for b, refs in missing_wire_nets.items())
    return row(int(bool(opens or merges or missing_wire_nets)), note, opens=opens, merges=merges,
               schematic_conductors_with_multiple_local_nets=aliases, missing_wire_nets=dict(missing_wire_nets))


def check_rows(xy):
    def span(values, digits):
        return [round(float(values.min()), digits), round(float(values.max()), digits)]

    groups, notes = [], []
    complete = True
    for first, last in GROUPS:
        pins = [wire_pin(n) for n in range(first, last + 1)]
        points = {b: np.array([xy[b][pin] for pin in pins if pin in xy[b]]) for b in BOARDS}
        paired = [pin for pin in pins if all(pin in xy[b] for b in BOARDS)]
        counts = {b: len(points[b]) for b in BOARDS}
        complete &= len(paired) == len(pins)
        pitches = {b: span(np.hypot(*np.diff(points[b], axis=0).T), 3) if counts[b] >= 2 else None
                   for b in BOARDS}
        delta = np.array([np.subtract(xy["synth"][pin], xy["control"][pin]) for pin in paired])
        gap = span(delta[:, 1], 2) if paired else None
        dx = span(delta[:, 0], 2) if paired else None
        group = f"{first}-{last}"
        groups.append(dict(group=group, n=len(paired), pad_counts=counts, pitch_synth_mm=pitches["synth"],
                           pitch_control_mm=pitches["control"], row_gap_mm=gap, dx_mm=dx))
        notes.append(f"{group}: {counts['synth']}/{counts['control']}, шаг {pitches['synth']}/{pitches['control']}, "
                     f"зазор {gap}, Δx {dx}")
    base = {b: round(float(np.hypot(*np.subtract(xy[b][wire_pin(92)], xy[b][wire_pin(1)]))), 2)
            if all(wire_pin(n) in xy[b] for n in (1, 92)) else None for b in BOARDS}
    return row(int(not complete), f"База 1 → 92, synth/control {base['synth']}/{base['control']} мм; "
               "число и шаг synth/control, размеры в мм: " + "; ".join(notes), groups=groups, base_1_92_mm=base)


def scan_stats(values):
    values = np.sort(np.asarray(values, float))
    return {"n": len(values), "median": round(float(np.median(values)), 3),
            "p95": round(float(np.percentile(values, 95)), 3), "max": round(float(values.max()), 3)}


def check_scan(xy, synth_scan, control_scan, warp):
    distances, legacy, missing = defaultdict(list), defaultdict(list), defaultdict(list)
    ring_numbers = []
    for board, scan in zip(BOARDS, (synth_scan, control_scan)):
        for pad in scan["pads"]:
            kind = pad["coordinate_status"] if board == "synth" else pad["src_xy_type"]
            pin = wire_pin(pad["roland_no"])
            if pin not in xy[board]:
                missing[board].append(pin[0])
                continue
            point = warp.apply(np.array([pad["src_xy"]], float))[0]
            distance = float(np.hypot(*(point - xy[board][pin])))
            if not np.isfinite(distance):
                raise ValueError(f"{board}: invalid scan coordinates for {pin[0]}")
            distances[board, kind].append(distance)
            if board == "synth":
                legacy[pad.get("status", kind)].append(distance)
            elif kind == "ring_center":
                ring_numbers.append(pad["roland_no"])
    synth_stats = {kind: scan_stats(values) for (board, kind), values in distances.items() if board == "synth"}
    control_stats = {kind: scan_stats(values) for (board, kind), values in distances.items() if board == "control"}
    ambiguous = synth_stats.get("ambiguous")
    if ambiguous:
        del ambiguous["p95"]
        ambiguous["min"] = round(min(distances["synth", "ambiguous"]), 3)

    status, notes = 0, []
    for board, kind, stats in (("synth", "scan", synth_stats.get("scan")),
                               ("control", "ring_center", control_stats.get("ring_center"))):
        if stats:
            values = distances[board, kind]
            status = max(status, int(np.percentile(values, 95) > P95_LIMIT_MM or max(values) > MAX_LIMIT_MM))
            notes.append(f"{board} {kind}, n={stats['n']}, p95/max {stats['p95']:.3f}/{stats['max']:.3f} мм")
        else:
            status = 2
            notes.append(f"{board} {kind}: нет точек")
    if sorted(ring_numbers) != list(WIRE_NUMBERS) or missing:
        status = 2
        notes.append("Неполный набор точек")
    if ambiguous:
        notes.append(f"synth ambiguous, n={ambiguous['n']}, min/медиана/max "
                     f"{ambiguous['min']:.3f}/{ambiguous['median']:.3f}/{ambiguous['max']:.3f} мм")
    reference_stats = {kind: scan_stats(values) for kind, values in legacy.items()}
    if "estimate" in reference_stats:
        stats = reference_stats["estimate"]
        notes.append(f"synth по полю status, n={stats['n']}, p95/max {stats['p95']:.3f}/{stats['max']:.3f} мм")
    return row(status, "; ".join(notes), synth_by_coordinate_status=synth_stats,
               synth_wire_pads_vs_scan_point=reference_stats, control_wire_pads_vs_scan_point=control_stats,
               missing=dict(missing))


def check_ribbons(xy, fold_doc, synth_outline, control_outline):
    settings = fold_doc["fold"]
    polys = tuple(Polygon(doc["edge"]["polygon_mm"]).buffer(0) for doc in (synth_outline, control_outline))
    # Use the fold.contacts() schema, with positions from the finished boards.
    contacts = {n: {"synth": xy["synth"][wire_pin(n)], "control": xy["control"][wire_pin(n)],
                    "synth_status": "board", "control_status": "board"} for n in WIRE_NUMBERS}
    ribbons = fold.ribbons(settings["K_mm"], settings["g_mm"], polys, contacts)
    facts = [{k: r[k] for k in ("group", "pads", "fits", "bend_radius_mm", "length_min_mm", "spare_mm")}
             for r in ribbons]
    shortest = min(r["spare_mm"]["low"] for r in facts)
    failed = [r["group"] for r in facts if not (r["fits"] and r["bend_radius_mm"]["ok"])]
    note = f"Групп прошло {len(facts) - len(failed)} из {len(facts)}; минимальный запас {shortest:.3f} мм"
    if failed:
        note += f"; не прошли {', '.join(failed)}"
    return row(int(bool(failed)), note, K_mm=settings["K_mm"], g_mm=settings["g_mm"],
               groups=facts, minimum_spare_mm=shortest)


def check_mounting(xy):
    required = {"synth": [f"MH{n}" for n in range(1, 8)], "control": [f"CMH{n}" for n in range(1, 19)]}
    present = {b: {ref for ref, _ in xy[b]} for b in BOARDS}
    missing = {b: [ref for ref in required[b] if ref not in present[b]] for b in BOARDS}
    counts = {b: len(required[b]) - len(missing[b]) for b in BOARDS}
    return row(int(any(missing.values())), f"synth {counts['synth']}/7, control {counts['control']}/18",
               counts=counts, missing=missing)


def check_pair(islands, netlists, scan, warp, fold_doc, outlines):
    """Evaluate all seven checks from loaded inputs."""
    synth, control = (islands[b] for b in BOARDS)
    indexed = attempt(index_pads, synth, control)
    membership, xy = (indexed, indexed) if isinstance(indexed, Exception) else indexed
    checks = {
        "numbers": attempt(check_numbers, xy),
        "shorts": attempt(check_shorts, synth, control),
        "pair_lvs": attempt(check_lvs, membership, netlists["synth"], netlists["control"]),
        "pads_vs_scan": attempt(check_scan, xy, scan["synth"], scan["control"], warp),
        "rows": attempt(check_rows, xy),
        "ribbons": attempt(check_ribbons, xy, fold_doc, outlines["synth"], outlines["control"]),
        "mounting": attempt(check_mounting, xy),
    }
    checks = {key: row(2, str(value)) if isinstance(value, Exception) else value for key, value in checks.items()}
    return {"exit_code": max(r["status"] for r in checks.values()), "checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for board in BOARDS:
        parser.add_argument(f"--{board}-islands", type=Path, required=True)
        parser.add_argument(f"--{board}-netlist", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    result = check_pair(
        {b: attempt(read_json, getattr(args, f"{b}_islands")) for b in BOARDS},
        {b: attempt(read_netlist, getattr(args, f"{b}_netlist")) for b in BOARDS},
        {b: attempt(read_json, p) for b, p in SCAN_PATHS.items()},
        attempt(register.Warp.load),
        attempt(read_json, fold.OUT_FOLD),
        {b: attempt(read_json, p) for b, p in OUTLINE_PATHS.items()},
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "pair-check.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("| Проверка | Состояние | Результат |")
    print("|---|---:|---|")
    for key, check in result["checks"].items():
        note = check["note"].replace("|", r"\|").replace("\n", " ")
        print(f"| {key} | {check['status']} | {note} |")
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
