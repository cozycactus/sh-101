#!/usr/bin/env python3
"""Simulate the SH-101 envelope with the XML-derived TRIG and CLK circuits."""

import csv
import math
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from html import escape

# Reuse the existing deck and interpolation without writing an import cache.
sys.dont_write_bytecode = True
from manual_check import (BASE, C59, FAIL, HERE, NGSPICE, POTS, R_POT, WORK,
                          at, base_netlist, cross, deck)

XML = HERE.parents[2] / "mechanical/roland-copper/synth/work/task-13b/v-12/orig-netlist.xml"
# Values and nets in physical pin order. Used only to validate the XML.
EXPECTED = {
    "TRIG": {
        "U5": ("TL022", "Net-(J15-Pin_7) Net-(U5A--) Net-(D12-K) -5V "
                        "Net-(U5B-+) Net-(U5B--) Net-(D11-K) +9V"),
        "C13": ("4n7", "Net-(U5B-+) Net-(J14-Pin_6)"),
        "R21": ("68k", "GNDPWR Net-(U5B-+)"),
        "R22": ("15k", "GNDPWR Net-(U5B--)"),
        "R23": ("470k", "Net-(U5B--) Net-(D11-K)"),
        "D12": ("1N4148", "Net-(D12-K) Net-(D11-K)"),
        "R11": ("22k", "Net-(D12-K) GNDPWR"),
        "D11": ("1N4148", "Net-(D11-K) Net-(D11-A)"),
        "R20": ("22k", "Net-(D11-A) Net-(U5A--)"),
        "R10": ("22k", "Net-(U5A--) GNDPWR"),
        "R19": ("100k", "Net-(J15-Pin_7) Net-(U5A--)"),
    },
    "CLK": {
        "R33": ("100k", "+9V /CLK"),
        "C15": ("10n", "/CLK GNDPWR"),
        "R45": ("100k", "/CLK_IN Net-(Q11-B)"),
        "R46": ("33k", "GNDPWR Net-(Q11-B)"),
        "Q11": ("2SC1815", "GNDPWR /CPU_T1 Net-(Q11-B)"),
        "R134": ("100k", "/CPU_T1 +5V"),
    },
}

PITCH_TIME = 0.350
GATE_EDGE = 1e-3
CLOCK_EDGE = 1e-6
REST_TOLERANCE = 0.10  # V
PEAK_SWING = 0.10      # V
SMALL_PEAK_SWING = 1e-3  # V
GATE_CONTROL_TOLERANCE = 1e-3  # V


@dataclass(frozen=True)
class Part:
    group: str
    ref: str
    value: str
    pins: dict


@dataclass(frozen=True)
class Run:
    mode: str
    pos: tuple
    on: float
    off: float
    stop: float
    step: float
    pitch_delta: float = 0
    pitch_edge: float = 0.1e-3
    rate: float = 0
    starts_high: bool = False


REGRESSION = Run("GATE", (.2, .2, .5, .2), .01, .511, 1.5, 1e-3)
SEMITONE = Run("GATE+TRIG", (.005, .01, .5, .05), .01, .7, .9, 1e-5, 1 / 12)
TRIG_RUNS = {
    "gt_semitone_up": SEMITONE,
    "gt_semitone_down": replace(SEMITONE, pitch_delta=-1 / 12),
    "gt_octave_up": replace(SEMITONE, pitch_delta=1),
    "gate_semitone_up": replace(SEMITONE, mode="GATE"),
    "gt_edge_1ms": replace(SEMITONE, pitch_edge=1e-3),
    "gt_edge_5ms": replace(SEMITONE, pitch_edge=5e-3),
    "gt_dip_r0": replace(SEMITONE, pos=(*SEMITONE.pos[:3], 0)),
    "gt_dip_r1M": replace(SEMITONE, pos=(*SEMITONE.pos[:3], 1)),
}
LFO_RUNS = {
    f"lfo_{rate:g}hz_{phase}": Run("LFO", pos, on, off, stop, step,
                                   rate=rate, starts_high=(phase == "high"))
    for rate, pos, on, off, stop, step in (
        (.1, (.2, .2, .5, .2), .1, 22, 30, 2e-4),
        (2, (.01, .02, .5, .02), .1, 2.1, 3, 5e-5),
        (30, (0, .001, .5, .001), .05, .35, .5, 1e-5),
    )
    for phase in ("high", "low")
}


def read_parts(path):
    root = ET.parse(path).getroot()
    specs = {ref: (group, value, nets.split())
             for group, parts in EXPECTED.items() for ref, (value, nets) in parts.items()}
    values = {}
    pins = {ref: {} for ref in specs}
    for comp in root.findall("./components/comp"):
        ref = comp.get("ref")
        if ref in specs:
            if ref in values:
                raise ValueError(f"{path}: duplicate component {ref}")
            values[ref] = comp.findtext("value")
    for net in root.findall("./nets/net"):
        for node in net.findall("node"):
            ref = node.get("ref")
            if ref in specs:
                pin = int(node.get("pin"))
                if pin in pins[ref]:
                    raise ValueError(f"{path}: duplicate pin {ref}.{pin}")
                pins[ref][pin] = net.get("name")

    for ref, (group, value, nets) in specs.items():
        expected_pins = dict(enumerate(nets, 1))
        if values.get(ref) != value or pins[ref] != expected_pins:
            raise ValueError(f"{path}: {group} {ref} expected {value} {expected_pins}, "
                             f"found {values.get(ref)!r} {pins[ref]}")
    return {ref: Part(specs[ref][0], ref, values[ref], dict(sorted(pins[ref].items())))
            for ref in specs}


def spice_net(name):
    return name.replace("(", "_").replace(")", "_")


def spice_part(part):
    kind = part.ref[0]
    pins = tuple(spice_net(net) for net in part.pins.values())
    if kind in ("R", "C"):
        # Convert embedded unit notation such as KiCad's 4n7 to 4.7n.
        value = re.sub(r"^(\d+)([a-zA-Z]+)(\d+)$", r"\1.\3\2", part.value)
        return " ".join((part.ref, *pins, value))
    if kind == "D":
        cathode, anode = pins
        return f"{part.ref} {anode} {cathode} D{part.value}"
    if kind == "Q":
        emitter, collector, base = pins
        return f"{part.ref} {collector} {base} {emitter} Q{part.value}"
    return " ".join((f"X{part.ref}", *pins, f"{part.value}_DUAL"))


def additions(parts, run):
    p7 = spice_net(parts["U5"].pins[1])
    pitch = spice_net(parts["C13"].pins[2])
    clk = spice_net(parts["C15"].pins[1])
    clk_in = spice_net(parts["R45"].pins[1])
    t1 = spice_net(parts["Q11"].pins[2])
    cv = "DC 2"
    if run.pitch_delta:
        cv = f"PWL(0 2 {PITCH_TIME:g} 2 {PITCH_TIME + run.pitch_edge:g} {2 + run.pitch_delta:.12g})"
    clock = "DC 0"
    if run.rate:
        initial = int(run.starts_high)  # Switch closed before a high-first run.
        period = 1 / run.rate
        clock = (f"PULSE({initial} {1 - initial} {run.on - CLOCK_EDGE / 2:.12g} "
                 f"{CLOCK_EDGE:g} {CLOCK_EDGE:g} {period / 2 - CLOCK_EDGE:.12g} {period:.12g})")
    lines = [*(spice_part(part) for part in parts.values()),
             f"V9 {spice_net(parts['U5'].pins[8])} GNDPWR DC 9",
             f"Vminus5 {spice_net(parts['U5'].pins[4])} GNDPWR DC -5",
             f"Vpitch {pitch} GNDPWR {cv}",
             f"Vnormal {clk} {clk_in} DC 0",
             f"Vclock clock_ctl GNDPWR {clock}",
             f"Sclock {clk} GNDPWR clock_ctl GNDPWR ClockSwitch",
             ".model ClockSwitch SW(Ron=1m Roff=1e12 Vt=0.5 Vh=0)"]
    s7 = {"GATE+TRIG": p7, "LFO": t1}.get(run.mode)
    if s7 is not None:
        lines.append(f"RS7 Net-_J1-Pin_2_ {s7} 1m")
    return "\n".join(lines)


def simulate(base, parts, name, run):
    nodes = {
        "env": "Net-_J1-Pin_3_", "gate": "/GATE_IN", "q32": "Net-_D33-K_",
        "q32_base": "Net-_Q32-B_", "p7": spice_net(parts["U5"].pins[1]),
        "u5b": spice_net(parts["U5"].pins[7]), "u5a_plus": spice_net(parts["U5"].pins[3]),
        "clk": spice_net(parts["C15"].pins[1]), "t1": spice_net(parts["Q11"].pins[2]),
    }
    cir, log, dat = (WORK / f"tl-{name}.{ext}" for ext in ("cir", "log", "dat"))
    dat.unlink(missing_ok=True)
    circuit = deck(base, dict(edge=GATE_EDGE, gates=[(run.on, run.off)],
                              step=run.step, tmax=run.step, stop=run.stop))
    alter = [f"altermod @{pot}[position]={max(pos, 1e-9):g}"
             for pot, pos in zip(POTS, run.pos)]
    vectors = [f"v({node})" for node in nodes.values()]
    control = [".control", *alter, "run", "set wr_singlescale", "set wr_vecnames",
               "set numdgt=15", f"wrdata {dat.name} " + " ".join(vectors),
               "quit", ".endc", ".end"]
    cir.write_text(circuit + additions(parts, run) + "\n" + "\n".join(control) + "\n",
                   encoding="utf-8")
    with log.open("w", encoding="utf-8") as output:
        status = subprocess.run([NGSPICE, "-n", "-b", cir.name], cwd=WORK, stdout=output,
                                stderr=subprocess.STDOUT, check=False).returncode
    errors = [line for line in log.read_text(errors="replace").splitlines() if FAIL.search(line)]
    if status or errors or not dat.is_file():
        raise ValueError(f"{name}: ngspice failed (exit {status}, see {log})\n" + "\n".join(errors[:5]))

    with dat.open(encoding="utf-8") as data:
        if data.readline().lower().split() != ["time", *(vector.lower() for vector in vectors)]:
            raise ValueError(f"{dat}: missing or unexpected data columns")
        columns = {key: [] for key in ("time", *nodes)}
        last = -math.inf
        for number, line in enumerate(data, start=2):
            row = tuple(map(float, line.split()))
            if (len(row) != len(columns) or not all(map(math.isfinite, row))
                    or row[0] <= last):
                raise ValueError(f"{dat}:{number}: invalid transient sample")
            for series, value in zip(columns.values(), row):
                series.append(value)
            last = row[0]
    if len(columns["time"]) < 10 or columns["time"][0] != 0 or abs(last - run.stop) > 1e-9:
        raise ValueError(f"{dat}: incomplete transient data (see {log})")
    return columns


def samples(t, v, start, end):
    """Samples strictly inside a window plus interpolated endpoints."""
    yield start, at(t, v, start)
    lo, hi = bisect_right(t, start), bisect_left(t, end)
    yield from zip(t[lo:hi], v[lo:hi])
    yield end, at(t, v, end)


def extremum(t, v, start, end, select=max):
    return select(samples(t, v, start, end), key=lambda point: point[1])


def turning_peaks(points, swing):
    """Yield (rise time, peak time, voltage) for rises and falls of at least swing volts."""
    trough = peak = None
    for time, value in points:
        if peak is None:
            trough = value if trough is None else min(value, trough)
            if value >= trough + swing:
                peak = (time, time, value)
        elif value > peak[2]:
            peak = (peak[0], time, value)
        elif value <= peak[2] - swing:
            yield peak
            trough, peak = value, None


def settings(name, run):
    return dict(run=name, mode=run.mode, attack=run.pos[0], decay=run.pos[1],
                sustain=run.pos[2], release=run.pos[3], gate_on_s=run.on, gate_off_s=run.off,
                stop_s=run.stop, max_step_s=run.step)


def measure_trig(name, run, wave):
    t, p7, env = (wave[key] for key in ("time", "p7", "env"))
    start = PITCH_TIME
    end = start + .005
    base = at(t, p7, start)
    time_peak, peak = extremum(t, p7, start, run.off)
    pulse_lo, pulse_hi = start, end
    width = None
    if peak - base >= .010:
        half = (peak + base) / 2
        left = cross(t, p7, start, half, True, time_peak)
        right = cross(t, p7, time_peak, half, False, run.off)
        if left is not None and right is not None:
            width = right - left
        pulse_level = base + .01 * (peak - base)
        pulse_lo = cross(t, p7, start, pulse_level, True, time_peak)
        pulse_hi = cross(t, p7, time_peak, pulse_level, False, run.off)
        pulse_lo = start if pulse_lo is None else pulse_lo
        pulse_hi = run.off if pulse_hi is None else pulse_hi

    sustain = at(t, env, start)
    first_peak = extremum(t, env, run.on, start)[1]
    threshold = sustain + (first_peak - sustain) / 2
    post_time, post_max = extremum(t, env, start, run.off)
    second = max(turning_peaks(samples(t, env, start, run.off), SMALL_PEAK_SWING),
                 key=lambda point: point[2], default=None)
    _, q32_min = extremum(t, wave["q32"], pulse_lo, pulse_hi, min)
    return dict(settings(name, run), pitch_delta_v=run.pitch_delta, pitch_edge_s=run.pitch_edge,
                p7_base_v=base, p7_peak_v=peak, p7_half_width_s=width,
                p7_min_v=extremum(t, p7, start, end, min)[1],
                q32_before_step_v=at(t, wave["q32"], start), q32_min_v=q32_min,
                q32_base_max_v=extremum(t, wave["q32_base"], pulse_lo, pulse_hi)[1],
                u5b_before_step_v=at(t, wave["u5b"], start),
                u5b_max_v=extremum(t, wave["u5b"], pulse_lo, pulse_hi)[1],
                u5a_plus_max_v=extremum(t, wave["u5a_plus"], pulse_lo, pulse_hi)[1],
                env_before_step_v=sustain, env_min_5ms_v=extremum(t, env, start, end, min)[1],
                first_peak_v=first_peak, reattack_threshold_v=threshold, reattack=post_max > threshold,
                second_peak_v=None if second is None else second[2],
                second_peak_delay_s=None if second is None else second[1] - start,
                post_step_max_v=post_max, post_step_max_delay_s=post_time - start,
                env_before_gate_off_v=at(t, env, run.off))


def measure_lfo(name, run, wave):
    t, env, clk, t1 = (wave[key] for key in ("time", "env", "clk", "t1"))
    period = 1 / run.rate
    # Sample at the middle of both half-cycles, with S7 wired to T1 throughout.
    first, second = run.on + period / 4, run.on + 3 * period / 4
    clk_high_t, clk_low_t = (first, second) if run.starts_high else (second, first)
    clk_high, clk_low = at(t, clk, clk_high_t), at(t, clk, clk_low_t)
    clk_mid = (clk_high + clk_low) / 2

    def clock_state(when):
        return "high" if at(t, clk, when) >= clk_mid else "low"

    rest = at(t, env, run.on)
    peaks = list(turning_peaks(samples(t, env, run.on, run.off), PEAK_SWING))
    states = sorted({clock_state(rise) for rise, _, _ in peaks})
    first_rise = cross(t, env, run.on, rest + PEAK_SWING, True, run.off)
    # Follow the release from the end of the falling gate edge.
    release_start = run.off + GATE_EDGE
    nominal_tau = (run.pos[3] * R_POT + 220) * C59  # R148 in series with the release pot.
    release_level = at(t, env, release_start)
    e_fold = None
    if release_level > rest:
        e_fold = cross(t, env, release_start, rest + (release_level - rest) / math.e, False)
    measured_tau = None if e_fold is None else e_fold - release_start
    tau = measured_tau if measured_tau is not None else nominal_tau
    late_start = release_start + 5 * tau
    if late_start >= run.stop:
        tau = nominal_tau
        late_start = release_start + 5 * tau
    if late_start >= run.stop:
        raise ValueError(f"{name}: no release data after five nominal time constants")
    release = list(samples(t, env, release_start, run.stop))
    after = list(turning_peaks(release, SMALL_PEAK_SWING))
    running_min, rebound = release[0][1], 0
    for _, value in release:
        running_min = min(running_min, value)
        rebound = max(rebound, value - running_min)
    late = extremum(t, env, late_start, run.stop)[1]
    late_min = extremum(t, env, late_start, run.stop, min)[1]
    result = dict(settings(name, run), rate_hz=run.rate, clock_start="high" if run.starts_high else "low",
                  clk_high_v=clk_high, clk_low_v=clk_low,
                  t1_high_v=at(t, t1, clk_low_t), t1_low_v=at(t, t1, clk_high_t),
                  first_rise_clk=None if first_rise is None else clock_state(first_rise),
                  peak_rise_clk_states="/".join(states),
                  first_rise_delay_s=None if first_rise is None else first_rise - run.on,
                  envelope_peaks=len(peaks), clock_periods=(run.off - run.on) / period,
                  rest_v=rest, nominal_release_tau_s=nominal_tau, measured_release_tau_s=measured_tau,
                  release_tau_s=tau, late_start_s=late_start, late_max_v=late,
                  late_min_v=late_min, final_v=env[-1], post_gate_peaks=len(after), post_gate_rebound_v=rebound,
                  returns_to_rest=max(abs(late - rest), abs(late_min - rest)) <= REST_TOLERANCE)
    for cycle in range(1, 4):
        start = run.on + (cycle - 1) * period
        end = min(start + period, run.off)
        present = end - start > 1e-9
        result[f"cycle_{cycle}_peak_v"] = extremum(t, env, start, end)[1] if present else None
        result[f"cycle_{cycle}_trough_v"] = extremum(t, env, start, end, min)[1] if present else None
    return result


def gate_control_delta(wave, reference, gate_off):
    # Linear interpolation makes the maximum occur at a sample of either run.
    t, env = wave["time"], wave["env"]
    rt, ref = reference["time"], reference["env"]
    return max(
        max(abs(value - at(rt, ref, when)) for when, value in samples(t, env, PITCH_TIME, gate_off)),
        max(abs(value - at(t, env, when)) for when, value in samples(rt, ref, PITCH_TIME, gate_off)),
    )


def fmt(value, digits=3):
    if value is None:
        return "–"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return f"{value:.{digits}f}" if isinstance(value, float) else str(value)


def ms(seconds):
    return fmt(None if seconds is None else seconds * 1e3)


def table(out, headers, rows):
    out.extend(("| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"))
    out.extend("| " + " | ".join(row) + " |" for row in rows)
    out.append("")


def write_results(parts, regression, trig, lfo):
    results = HERE / "results"
    records = [regression, *trig, *lfo]
    fields = list(dict.fromkeys(key for row in records for key in row))
    with (results / "trig_lfo_check.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in records:
            writer.writerow({key: f"{value:.12g}" if isinstance(value, float) else value
                             for key, value in row.items()})

    by_name = {row["run"]: row for row in trig}
    control, slow = by_name["gate_semitone_up"], by_name["gt_edge_5ms"]
    out = [
        "# SH-101 envelope with S7 in GATE+TRIG and LFO", "",
        "## Circuit and stand-ins", "",
        f"Envelope and device models from `work/{BASE.name}` and its library. Both XML groups are present "
        "in every deck. The source of the part table is `orig-netlist.xml` under synth revision v-12.", "",
        "- Ideal +9 V and −5 V supplies, referenced to GNDPWR.",
        "- U4B is represented by an ideal 2.000 V pitch source at `Net-(J14-Pin_6)` with the specified single step. "
        "The voltage stays at 2.000 V in runs without a pitch step.",
        "- A 0 V source connects /CLK and /CLK_IN, representing the P100 to P101 normal contact. "
        "Q8 is represented by a voltage-controlled switch from /CLK to GNDPWR "
        "(closed = clock low, 1 mΩ on and 1 TΩ off).",
        "- In LFO runs, Q8's switch changes state at key-down, then alternates at 50% duty cycle "
        "through the end of the run. The opposite initial state is held from the DC operating point "
        "until key-down for 100 ms at 0.1 and 2 Hz and for 50 ms at 30 Hz. "
        "Switch control edges are 1 µs wide and centered on the transition.",
        "- The CPU is assumed to hold the gate high during both a legato pitch change and LFO cycles. "
        "The ideal gate source has 1 ms edges, timed from their starts.",
        "- S7 is a 1 mΩ link from P84 to P7 in GATE+TRIG and from P84 to /CPU_T1 in LFO. "
        "P84 is open in GATE. The clock switch is held open in runs without LFO.",
        "- As in manual_check.py, a slider at zero is represented by position 10⁻⁹ "
        "(1 mΩ for a 1 MΩ slider).", "",
    ]
    table(out, ["Group", "Reference", "Value", "Pin → XML net"],
          ((part.group, part.ref, part.value, ", ".join(f"{pin} → `{net}`" for pin, net in part.pins.items()))
           for part in parts.values()))

    out.extend(["## GATE regression", "",
                f"ENVELOPE at 0.600 s = **{fmt(regression['env_at_600ms_v'], 6)} V** "
                "(expected 8.411 ± 0.005 V). **PASS**.", "",
                "## Pitch step at 0.350 s", "",
                "P7 width uses half the positive excursion above its pre-step level. The Q32 collector minimum "
                "is measured over the pulse at 1% of that excursion. For a P7 excursion below 10 mV, "
                "the width is blank and Q32 is measured across the first 5 ms after the step. "
                "ENV measurements before the step and gate-off use interpolated levels at the start of their edges. "
                "The re-attack threshold is sustain plus half the initial peak-to-sustain difference. "
                "The second peak is the highest post-step maximum with a rise and fall of at least 1 mV.", "",
                f"The open-P84 GATE control differs from a matched constant-pitch run by at most "
                f"**{control['gate_control_delta_v']:.3g} V** from the step to gate-off "
                f"(1 mV comparison tolerance, {'PASS' if control['gate_control_pass'] else 'FAIL'}).", ""])
    table(out, ["Run", "Pitch step (V)", "Edge (ms)", "P7 base (V)", "P7 peak (V)", "Half width (ms)",
                "Q32 collector min (V)", "ENV before (V)", "ENV min in 5 ms (V)", "Re-attack",
                "Second peak (V)", "Delay (ms)", "ENV before gate-off (V)"],
          ((row["run"], fmt(row["pitch_delta_v"], 6), ms(row["pitch_edge_s"]), fmt(row["p7_base_v"], 6),
            fmt(row["p7_peak_v"], 6), ms(row["p7_half_width_s"]), fmt(row["q32_min_v"], 6),
            fmt(row["env_before_step_v"], 6), fmt(row["env_min_5ms_v"], 6), fmt(row["reattack"]),
            fmt(row["second_peak_v"], 6), ms(row["second_peak_delay_s"]), fmt(row["env_before_gate_off_v"], 6))
           for row in trig))

    if not slow["reattack"]:
        out.extend([
            f"With a 5 ms semitone edge, P7 peaks at {fmt(slow['p7_peak_v'])} V and the Q32 base "
            f"reaches {fmt(slow['q32_base_max_v'])} V. Its collector stays near "
            f"{fmt(slow['q32_min_v'], 4)} V, consistent with insufficient base drive through R147. "
            "C13 couples the pitch change into U5B and the slower edge yields a smaller excursion.", "",
        ])

    out.extend(["## LFO with the gate held high", "",
                "Clock and loaded T1 levels are sampled at the centers of the two half-cycles. T1 is high "
                "during /CLK low. First rise is "
                "the crossing 0.10 V above the pre-key rest level. Its /CLK state uses the midpoint of the "
                "measured clock levels. Key-down peak counts require a rise and a subsequent fall of at least 0.10 V. "
                "The /CLK state is also checked at the start of each counted rise.",
                "The first three period windows start at key-down and are clipped at gate-off. "
                "Peak/trough entries are the voltage extrema in each available window, including a partial window.", "",
                "Post-gate peaks use a 1 mV rise and fall threshold and are counted from the end of the "
                "falling gate edge. The rebound column gives the largest rise above any earlier release "
                "sample. The late window starts 5τ after that edge. The measured τ is the time for the "
                "output above rest to fall to 1/e of its value at the end of the edge. "
                "The nominal C59 × (release pot + R148) is used if the measured late window is unavailable. "
                "Rest is the pre-key level. Returning to rest means the entire late window is within 0.10 V "
                "of that level.", ""])

    def cycle_pair(row, cycle):
        peak, trough = (row[f"cycle_{cycle}_{kind}_v"] for kind in ("peak", "trough"))
        return "–" if peak is None else f"{fmt(peak)} / {fmt(trough)}"

    table(out, ["Run", "/CLK high / low (V)", "T1 high / low (V)", "/CLK at peak rises", "First rise (ms)",
                "ENV peaks / clock periods", "Cycle 1 peak / trough (V)", "Cycle 2 peak / trough (V)",
                "Cycle 3 peak / trough (V)", "Rest (V)", "τ (ms)", "Max after 5τ (V)", "Post-gate peaks",
                "Post-gate rebound (µV)",
                "Returns to rest"],
          ((row["run"], f"{fmt(row['clk_high_v'])} / {fmt(row['clk_low_v'])}",
            f"{fmt(row['t1_high_v'])} / {fmt(row['t1_low_v'])}", row["peak_rise_clk_states"] or "–",
            ms(row["first_rise_delay_s"]), f"{row['envelope_peaks']} / {fmt(row['clock_periods'], 2)}",
            *(cycle_pair(row, cycle) for cycle in range(1, 4)), fmt(row["rest_v"]), ms(row["release_tau_s"]),
            fmt(row["late_max_v"]), fmt(row["post_gate_peaks"]), fmt(row["post_gate_rebound_v"] * 1e6, 2),
            fmt(row["returns_to_rest"]))
           for row in lfo))
    (results / "trig_lfo_check.md").write_text("\n".join(out), encoding="utf-8")


def plot_samples(t, v, start, stop, pixels):
    """Keep both extrema per pixel bucket so narrow spikes survive rasterization."""
    points = iter(samples(t, v, start, stop))
    first = next(points)
    yield first
    low = high = first
    bucket = 0
    for point in points:
        next_bucket = int(pixels * (point[0] - start) / (stop - start))
        if next_bucket != bucket:
            yield from sorted({low, high})
            low = high = point
            bucket = next_bucket
        elif point[1] < low[1]:
            low = point
        elif point[1] > high[1]:
            high = point
    yield from sorted({low, high})


def plot(waves):
    width, height = 1560, 860
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}"><rect width="{width}" height="{height}" fill="#f4f7fa"/>']

    def label(x, y, value, size=14, color="#22303f", anchor="start"):
        svg.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="Helvetica,Arial,sans-serif" '
                   f'font-size="{size}" fill="{color}" text-anchor="{anchor}">{escape(value)}</text>')

    def line(x1, y1, x2, y2, color, extra=""):
        svg.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                   f'stroke="{color}" {extra}/>')

    label(34, 45, "SH-101 envelope · S7 trigger and LFO", 24)
    trig_names = ("gate_semitone_up", "gt_semitone_up", "gt_octave_up")
    colors = {"env": "#1f6fb5", "p7": "#ad3f23", "clk": "#14745d", "gate": "#664392"}
    ticks = {"env": (5, 7.5, 10), "p7": (0, 4, 8), "clk": (0, 2.5, 5), "gate": (0, 5, 10)}
    node_labels = {"env": "ENV", "p7": "P7", "clk": "/CLK", "gate": "Gate"}
    panels = [
        (name, title, .3, .5, (("env", (name,)), ("p7", (name,))), (PITCH_TIME,))
        for name, title in zip(trig_names, ("GATE · semitone up", "GATE+TRIG · semitone up",
                                           "GATE+TRIG · octave up"))
    ]
    panels.append(("zoom", "P7 pulse detail", .3495, .352, (("p7", trig_names),), (PITCH_TIME,)))
    for phase in ("high", "low"):
        name = f"lfo_2hz_{phase}"
        panels.append((name, f"LFO · 2 Hz · starts {phase}", 0, 3,
                       tuple((node, (name,)) for node in ("env", "clk", "gate")), (.1, 2.1)))
    zoom_colors = ("#556679", "#ad3f23", "#006f88")
    zoom_labels = ("GATE", "TRIG +1 semitone", "TRIG +1 octave")
    for index, (name, title, start, stop, lanes, markers) in enumerate(panels):
        x = 93 + (index % 3) * 510
        y = 110 + (index // 3) * 390
        w, h = 407, 278
        span = stop - start
        label(x, y - 14, title, 18)
        lane_height = (h - 27 * (len(lanes) - 1)) / len(lanes)
        if len(lanes) == 1:
            lane_height -= 29
        for lane, (node, names) in enumerate(lanes):
            top = y + lane * (lane_height + 27)
            bottom = top + lane_height
            values = [extremum(waves[trace]["time"], waves[trace][node], start, stop, select)[1]
                      for trace in names for select in (min, max)]
            lo, hi = min(*values, ticks[node][0]), max(*values, ticks[node][-1])
            padding = (hi - lo) * .08
            lo, hi = lo - padding, hi + padding

            def y_at(value):
                return bottom - (value - lo) * lane_height / (hi - lo)

            svg.append(f'<rect x="{x}" y="{top:.2f}" width="{w}" height="{lane_height:.2f}" '
                       'fill="#fff" stroke="#b7c2cc"/>')
            label(x - 10, top - 2, node_labels[node], 12, colors[node], "end")
            for volt in ticks[node]:
                line(x, y_at(volt), x + w, y_at(volt), "#e1e8ee")
                label(x - 8, y_at(volt) + 4, f"{volt:g} V", 11, "#4d6071", "end")
            for tick in range(6):
                tx = x + w * tick / 5
                moment = start + span * tick / 5
                line(tx, top, tx, bottom, "#e1e8ee")
                if lane == len(lanes) - 1:
                    caption = f"{moment * 1e3:.1f} ms" if name == "zoom" else f"{moment:.2f} s"
                    label(tx, bottom + 19, caption, 11, "#4d6071", "middle")
            for mark in markers:
                tx = x + w * (mark - start) / span
                line(tx, top, tx, bottom, "#8392a0", 'stroke-dasharray="4 4"')
            for trace_index, trace in enumerate(names):
                wave = waves[trace]
                color = zoom_colors[trace_index] if name == "zoom" else colors[node]
                points = " ".join(f"{x + w * (time - start) / span:.2f},{y_at(value):.2f}"
                                  for time, value in plot_samples(wave["time"], wave[node], start, stop, w))
                svg.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="1.8"/>')
                if name == "zoom":
                    lx = x + trace_index * 136
                    line(lx, bottom + 49, lx + 16, bottom + 49, color, 'stroke-width="2"')
                    label(lx + 22, bottom + 53, zoom_labels[trace_index], 11)
    svg.append("</svg>")
    source = WORK / "tl-trig_lfo_check.svg"
    source.write_text("\n".join(svg), encoding="utf-8")
    rsvg = shutil.which("rsvg-convert")
    if rsvg is None:
        raise ValueError("rsvg-convert is required to render plots/trig_lfo_check.png")
    subprocess.run([rsvg, str(source), "-o", str(HERE / "plots/trig_lfo_check.png")], check=True)


def main():
    parts = read_parts(XML)
    base = base_netlist()
    wave = simulate(base, parts, "regression", REGRESSION)
    value = at(wave["time"], wave["env"], .600)
    if abs(value - 8.411) > .005:
        raise ValueError(f"GATE regression: ENV at 0.600 s = {value:.6f} V, expected 8.411 ± 0.005 V")
    regression = dict(settings("regression", REGRESSION), env_at_600ms_v=value, regression_pass=True)
    print(f"GATE regression at 0.600 s: {value:.6f} V (PASS)", flush=True)

    waves = {}
    trig, lfo = [], []
    for runs, measure, rows in ((TRIG_RUNS, measure_trig, trig), (LFO_RUNS, measure_lfo, lfo)):
        for name, run in runs.items():
            print(f"Simulating {name}", flush=True)
            wave = simulate(base, parts, name, run)
            row = measure(name, run, wave)
            rows.append(row)
            if name in ("gate_semitone_up", "gt_semitone_up", "gt_octave_up", "lfo_2hz_high", "lfo_2hz_low"):
                waves[name] = wave

    control_run = TRIG_RUNS["gate_semitone_up"]
    reference = simulate(base, parts, "gate_no_step", replace(control_run, pitch_delta=0))
    control_delta = gate_control_delta(waves["gate_semitone_up"], reference, control_run.off)
    control = next(row for row in trig if row["run"] == "gate_semitone_up")
    control.update(gate_control_delta_v=control_delta,
                   gate_control_pass=control_delta <= GATE_CONTROL_TOLERANCE)
    plot(waves)
    write_results(parts, regression, trig, lfo)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
