#!/usr/bin/env python3
"""Simulate the KiCad SPICE export and measure the ADSR response."""

from bisect import bisect_left
import csv
from dataclasses import dataclass
from html import escape
from math import isfinite
from pathlib import Path
from typing import NamedTuple
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
from make_env_sch import (CAP_NET, GATE_DELAY, GATE_EDGE, GATE_NET, GATE_WIDTH, HERE,
                          OUT_NET, POTS, STOP, WORK, kicad, staged_project)

NGSPICE = Path("/opt/homebrew/opt/ngspice/bin/ngspice")
GATE_ON = GATE_DELAY + GATE_EDGE / 2
GATE_OFF = GATE_DELAY + GATE_EDGE + GATE_WIDTH + GATE_EDGE / 2
SHORT = 0.001
RUNS = {
    "all_short": (SHORT, SHORT, 0.5, SHORT),
    "long_attack": (0.065, SHORT, 0.5, SHORT),
    "short_decay_s0": (SHORT, SHORT, 0.0, SHORT),
    "long_decay_s0": (SHORT, 0.12, 0.0, SHORT),
    "long_decay_s50": (SHORT, 0.12, 0.5, SHORT),
    "short_decay_s100": (SHORT, SHORT, 1.0, SHORT),
    "long_decay_s100": (SHORT, 0.12, 1.0, SHORT),
    "long_release": (SHORT, SHORT, 0.5, 0.05),
    "default": tuple(POTS.values()),
}
TRACES = (GATE_NET.lower(), CAP_NET.lower(), OUT_NET.lower().replace("(", "_").replace(")", "_"))
LOG_FAILURE = re.compile(
    r"\b(error|fatal|panic|aborted)\b|timestep too small|singular matrix|"
    r"(?:convergence|stepping|iteration).*\b(?:fail(?:ed|ure)?|limit reached)\b", re.I)


@dataclass
class Waves:
    time: list
    gate: list
    capacitor: list
    output: list

    def at(self, t):
        i = bisect_left(self.time, t)
        if i <= 0:
            return self.output[0]
        if i == len(self.time):
            return self.output[-1]
        return interpolate(self.time[i - 1], self.output[i - 1],
                           self.time[i], self.output[i], t)


def interpolate(a, x, b, y, target):
    return x + (y - x) * (target - a) / (b - a)


def pot_instances(netlist):
    instances = {}
    for ref in POTS:
        match = re.search(rf"^A{ref}\s+\S+\s+\S+\s+\S+\s+(\S+)\s*$",
                          netlist, re.M | re.I)
        if not match:
            raise ValueError(f"KiCad did not export {ref} as a three-pin potentiometer")
        model = re.search(rf"^\.model\s+{re.escape(match[1])}\s+potentiometer\("
                          r"\s*r=\S+\s+position=([\d.]+)\s*\)", netlist, re.M | re.I)
        if not model or float(model[1]) != POTS[ref]:
            raise ValueError(f"KiCad did not export the default wiper position for {ref}")
        instances[ref] = f"A{ref}".lower()
    return instances


def simulate(netlist, instances, name, positions):
    deck = WORK / f"{name}.cir"
    log = WORK / f"{name}.log"
    data = WORK / f"{name}.dat"
    data.unlink(missing_ok=True)
    alter = [
        f"altermod @{instances[ref]}[position]={position:g}"
        for ref, position in zip(POTS, positions) if position != POTS[ref]
    ]
    # Use the native potentiometer adjustment command employed by KiCad's tuner.
    control = [
        ".control", *alter, "run", "set wr_singlescale", "set wr_vecnames", "set numdgt=12",
        f"wrdata {data.name} " + " ".join(f"v({trace})" for trace in TRACES),
        "quit", ".endc", ".end",
    ]
    deck.write_text(netlist + "\n".join(control) + "\n", encoding="utf-8")
    with log.open("w", encoding="utf-8") as stdout:
        result = subprocess.run([NGSPICE, "-n", "-b", deck.name], cwd=WORK,
                                stdout=stdout, stderr=subprocess.STDOUT)
    report = log.read_text(encoding="utf-8", errors="replace")
    failures = [line for line in report.splitlines() if LOG_FAILURE.search(line)]
    if result.returncode or failures:
        raise RuntimeError(f"{name}: ngspice failed (see {log})\n" + "\n".join(failures))
    if not data.is_file() or not data.stat().st_size:
        raise RuntimeError(f"{name}: ngspice returned no data (see {log})")
    with data.open(encoding="utf-8") as stream:
        header = next(stream, "").lower().split()
        if header != ["time", *(f"v({trace})" for trace in TRACES)]:
            raise RuntimeError(f"{name}: unexpected trace columns {header} (see {log})")
        rows = [tuple(map(float, line.split())) for line in stream if line.strip()]
    if (len(rows) < 2 or any(len(row) != 4 or not all(map(isfinite, row)) for row in rows)
            or rows[0][0] != 0 or rows[-1][0] < STOP - 1e-9
            or any(b[0] <= a[0] for a, b in zip(rows, rows[1:]))):
        raise RuntimeError(f"{name}: incomplete or invalid transient data (see {log})")
    return Waves(*(list(col) for col in zip(*rows)))


class Metrics(NamedTuple):
    peak: float
    attack: float
    level: float
    release: float | None
    rest: float
    decay_half: float | None


def measure(waves, sustain):
    rest = waves.output[0]
    gate_hold = [(GATE_ON, waves.at(GATE_ON)),
                 *((t, v) for t, v in zip(waves.time, waves.output) if GATE_ON < t < GATE_OFF),
                 (GATE_OFF, waves.at(GATE_OFF))]
    peak_time, peak = max(gate_hold, key=lambda p: p[1])
    decay = None
    halfway = (peak + sustain) / 2
    after_peak = [(t, v) for t, v in gate_hold if t >= peak_time]
    for (t0, v0), (t1, v1) in zip(after_peak, after_peak[1:]):
        if v1 <= halfway < v0:
            decay = interpolate(v0, t0, v1, t1, halfway) - peak_time
            break
    release = None
    band = abs(rest) * 0.05
    post_gate = [(GATE_OFF, waves.at(GATE_OFF)),
                 *((t, v) for t, v in zip(waves.time, waves.output) if t > GATE_OFF)]
    if abs(post_gate[-1][1] - rest) <= band:
        release = 0.0
        for (t0, v0), (t1, v1) in reversed(list(zip(post_gate, post_gate[1:]))):
            if abs(v0 - rest) > band:
                limit = rest + band if v0 > rest else rest - band
                release = interpolate(v0, t0, v1, t1, limit) - GATE_OFF
                break
    return Metrics(peak, peak_time - GATE_ON, waves.at(GATE_ON + 0.4), release, rest, decay)


def summarize(runs):
    sustain = {s: runs[ref].at(GATE_ON + 0.4) for s, ref in
               ((0.0, "short_decay_s0"), (0.5, "all_short"), (1.0, "short_decay_s100"))}
    return {name: measure(waves, sustain[RUNS[name][2]]) for name, waves in runs.items()}


def verify_response(metrics):
    short = metrics["all_short"]
    if not (short.rest < short.level < short.peak and short.release is not None):
        raise RuntimeError("All-short run did not rise, sustain and return to rest")
    if not metrics["long_attack"].attack > short.attack:
        raise RuntimeError("Increasing the attack setting did not delay the peak")
    for quick, slow in (("short_decay_s0", "long_decay_s0"), ("all_short", "long_decay_s50"),
                        ("short_decay_s100", "long_decay_s100")):
        a, b = metrics[quick].decay_half, metrics[slow].decay_half
        # With the vendor op-amp model the peak stops at the comparator threshold (about 9.9 V), so at 100 %
        # sustain the fall from peak to plateau is under 0.1 V and its halfway point cannot be timed: skip it.
        if metrics[quick].peak - metrics[quick].level < 0.3:
            print(f"{slow}: decay not timed, peak - plateau = "
                  f"{metrics[quick].peak - metrics[quick].level:.3f} V")
            continue
        if a is None or b is None or b <= a:
            raise RuntimeError(f"{slow}: increasing decay did not delay the halfway crossing")
    if not metrics["short_decay_s0"].level < short.level < metrics["short_decay_s100"].level:
        raise RuntimeError("Increasing sustain did not increase the settled output level")
    release = metrics["long_release"].release
    if release is None or release <= short.release:
        raise RuntimeError("Increasing release did not delay the return to rest within the run")


def write_csv(runs, summary):
    results = HERE / "results"
    results.mkdir(exist_ok=True)
    with (results / "env_runs.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("run", "time_s", "gate_v", "capacitor_v", "output_v"))
        for name, waves in runs.items():
            writer.writerows((name, *(f"{v:.12g}" for v in row))
                             for row in zip(waves.time, waves.gate, waves.capacitor, waves.output))

    with (results / "env_summary.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("run", "attack_pct", "decay_pct", "sustain_pct", "release_pct",
                         "peak_v", "gate_on_to_peak_s", "level_at_gate_on_plus_0_4s_v",
                         "gate_off_to_5pct_rest_s", "rest_v", "peak_to_half_sustain_s"))
        for name, positions in RUNS.items():
            writer.writerow([name, *(f"{100 * p:g}" for p in positions),
                             *("" if v is None else f"{v:.6f}" for v in summary[name])])


def plot(runs):
    # Like mechanical/sim/plot_svg.py, draw the traces as SVG and rasterize once.
    width, height = 1530, 1007
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}">',
           f'<rect width="{width}" height="{height}" fill="#f4f7fa"/>']

    def line(x1, y1, x2, y2, color, width=1, dash=None):
        dashed = f' stroke-dasharray="{dash}"' if dash else ""
        svg.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                   f'stroke="{color}" stroke-width="{width}"{dashed}/>')

    def text(x, y, content, size=13, color="#344257"):
        svg.append(f'<text x="{x}" y="{y}" font-family="Helvetica,Arial,sans-serif" '
                   f'font-size="{size}" fill="{color}">{escape(str(content))}</text>')

    svg.append('<rect x="0" y="0" width="1530" height="83" fill="#172536"/>')
    text(35, 39, "SH-101 Envelope Generator", 28, "#ffffff")
    text(36, 65, "KiCad SPICE export  |  ngspice transient  |  A / D / S / R in %", 15, "#d4e0ed")
    traces = (("Gate", "#4d596c", "5 5"), ("Capacitor", "#efaa3c", "5 3"),
              ("Output", "#087e71", None))
    for x, (name, color, dash) in zip((1110, 1222, 1367), traces):
        line(x, 43, x + 25, 43, color if name != "Gate" else "#aebdce", 3, dash)
        text(x + 34, 48, name, 15, "#ffffff")

    for i, (name, waves) in enumerate(runs.items()):
        left, top = 30 + (i % 3) * 495, 103 + (i // 3) * 300
        svg.append(f'<rect x="{left}" y="{top}" width="480" height="281" rx="9" fill="#ffffff"/>')
        text(left + 17, top + 27, name.replace("_", " ").capitalize(), 19, "#172536")
        text(left + 17, top + 50, " / ".join(f"{100 * p:g}%" for p in RUNS[name]), 14)
        x0, y0, w, h = left + 50, top + 66, 409, 168

        for value in (0, 5, 10, 14):
            y = y0 + h * (1 - value / 14)
            line(x0, y, x0 + w, y, "#dce4ec")
            text(left + 20, y + 4, value, 12)
        for time in (0, 0.5, 1.0, 1.5):
            x = x0 + w * time / STOP
            line(x, y0, x, y0 + h, "#dce4ec")
            text(x - 8, y0 + h + 20, f"{time:g}", 12)
        text(left + 19, y0 + 20, "V", 12)
        text(x0 + w - 9, y0 + h + 37, "s", 12)
        for time in (GATE_ON, GATE_OFF):
            x = x0 + w * time / STOP
            line(x, y0, x, y0 + h, "#b8c3d0", dash="2 3")

        # Put the capacitor on top so its dashes are visible over the buffer trace.
        for values, (_, color, dash) in zip((waves.gate, waves.output, waves.capacitor),
                                           (traces[0], traces[2], traces[1])):
            points = " ".join(f"{x0 + w * t / STOP:.2f},{y0 + h * (1 - v / 14):.2f}"
                              for t, v in zip(waves.time, values))
            dashed = f' stroke-dasharray="{dash}"' if dash else ""
            svg.append(f'<polyline points="{points}" fill="none" stroke="{color}" '
                       f'stroke-width="2.2" stroke-linejoin="round"{dashed}/>')
    svg.append("</svg>")
    source = WORK / "env_runs.svg"
    source.write_text("\n".join(svg), encoding="utf-8")
    target = HERE / "plots/env_runs.png"
    target.parent.mkdir(exist_ok=True)
    rsvg = shutil.which("rsvg-convert")
    if not rsvg:
        raise RuntimeError("rsvg-convert is needed to rasterize the SVG plot")
    rendered = WORK / target.name
    subprocess.run([rsvg, str(source), "-o", str(rendered)], check=True)
    rendered.replace(target)


def main():
    try:
        with staged_project("sh101-env") as sheet:
            export = WORK / "sh101-env.cir"
            kicad("sch", "export", "netlist", "--format", "spice", "-o", export, sheet)
            netlist = export.read_text(encoding="utf-8")
            instances = pot_instances(netlist)
            netlist, end = re.subn(r"(?mi)^\.end\s*\Z", "", netlist)
            if end != 1:
                raise ValueError("KiCad SPICE export is missing its final .end directive")
            runs = {}
            for name, positions in RUNS.items():
                runs[name] = simulate(netlist, instances, name, positions)
                print(f"{name}: {len(runs[name].time)} points")
        summary = summarize(runs)
        plot(runs)
        write_csv(runs, summary)
        verify_response(summary)
        print("Verified attack, decay, sustain and release directions.")
        return 0
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Simulation failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
