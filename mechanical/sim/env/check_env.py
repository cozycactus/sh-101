#!/usr/bin/env python3
"""Check the KiCad-exported parts, pin nets and ERC against the source boards."""

import argparse
from collections import Counter, defaultdict
import json
import subprocess
import sys

sys.dont_write_bytecode = True
from make_env_sch import (GATE_NET, OUT_NET, POTS, WORK, board_circuit,
                          kicad, read_netlist, staged_project)


def partition(nets, refs):
    groups = defaultdict(set)
    for ref in refs:
        for pin, net in nets.get(ref, {}).items():
            groups[net].add(f"{ref}.{pin}")
    return {frozenset(pins) for pins in groups.values()}


def check(name, xml):
    values, nets, joins, gate_resistance = board_circuit()
    actual_values, actual_nets = read_netlist(xml)
    print("Ribbon joins (control net -> synth/schematic net)")
    for pad, control, synth in joins:
        print(f"  {pad}: {control} -> {synth}")

    if name.endswith("-r"):
        for ref in ("RV22", "RV23", "RV25"):
            if values[ref] != "1MA":
                raise ValueError(f"Unexpected fallback pot value: {ref} {values[ref]}")
            values[ref] = f"{1000 * POTS[ref]:g}k"
            pins = nets[ref]
            nets[ref] = {"1": pins["1"], "2": pins["3"]}

    # Check the explicit boundary components and that the open pads end there.
    fixtures = {
        "P20": ("Open pad", {"1": GATE_NET}),
        "P84": ("Open pad", {"1": "Net-(J1-Pin_2)"}),
        "R1": (gate_resistance, {"1": None, "2": GATE_NET}),
        "R2": ("100k", {"1": "Net-(J1-Pin_1)", "2": "GNDPWR"}),
        "R3": ("100k", {"1": OUT_NET, "2": "GNDPWR"}),
        "V1": ("14", {"1": "+14V", "2": "GNDPWR"}),
        "V2": ("5", {"1": "+5V", "2": "GNDPWR"}),
        "V3": ("0", {"1": "GNDPWR", "2": "GND"}),
        "V4": ("0–12 V", {"1": None, "2": "GNDPWR"}),
    }
    expected = values.keys() | fixtures.keys()
    issues = []
    for ref in sorted(actual_values.keys() - expected):
        issues.append(f"Unexpected component {ref}")
    for ref in sorted(expected):
        value, pins = (values[ref], nets[ref]) if ref in values else fixtures[ref]
        if actual_values.get(ref) != value:
            issues.append(f"{ref} value: expected {value!r}, got {actual_values.get(ref)!r}")
        observed = actual_nets.get(ref, {})
        for pin in sorted(pins.keys() | observed.keys()):
            if pin not in pins or pin not in observed or pins[pin] not in (None, observed[pin]):
                issues.append(f"{ref}.{pin}: expected {pins.get(pin)!r}, got {observed.get(pin)!r}")
    if partition(nets, values) != partition(actual_nets, values):
        issues.append("Source and exported board-pin partitions differ")
    gate_source = actual_nets.get("V4", {}).get("1")
    expected_fixture_nets = {"R1.1", "V4.1"}
    actual_fixture_nets = {f"{ref}.{pin}" for ref, pins in actual_nets.items()
                           for pin, net in pins.items() if net == gate_source}
    if gate_source is None or actual_fixture_nets != expected_fixture_nets:
        issues.append(f"Unexpected gate source net: {sorted(actual_fixture_nets)}")
    if issues:
        print("\n".join(issues), file=sys.stderr)
    else:
        print(f"Verified {len(values)} board parts, "
              f"{sum(map(len, nets.values()))} pins and {len(fixtures)} fixture symbols.")
    return not issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pots-as-resistors", action="store_true",
                        help="check the generated rheostat fallback project")
    args = parser.parse_args()
    name = "sh101-env-r" if args.pots_as_resistors else "sh101-env"
    xml, report = WORK / f"{name}.xml", WORK / f"{name}-erc.json"
    try:
        with staged_project(name) as sheet:
            kicad("sch", "export", "netlist", "--format", "kicadxml", "-o", xml, sheet)
            matches = check(name, xml)
            kicad("sch", "erc", "--severity-all", "--format", "json", "-o", report, sheet)
        data = json.loads(report.read_text(encoding="utf-8"))
        counts = Counter(v["severity"] for sheet in data["sheets"] for v in sheet["violations"])
        print(f"ERC: {counts['error']} errors, {counts['warning']} warnings, "
              f"{counts['exclusion']} exclusions. Report: {report.relative_to(WORK.parent)}")
        return 0 if matches and not counts["error"] else 1
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Check failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
