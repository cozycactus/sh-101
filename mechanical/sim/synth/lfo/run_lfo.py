#!/usr/bin/env python3
"""Run the SH-101 LFO, CLK, waveform selector and PWM branch from the XML."""
import csv
from dataclasses import dataclass, replace
from math import sqrt
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import numpy as np

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
MODEL = HERE / "model"
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "common"))
from synthsim import Board, Deck, meas, ngrun, plot

S = "synth"
C = "control"
GND = "GNDPWR"
RUN_START = 0.01
RESET_AT = 0.73
RESET_DURATION = 0.012
EDGE = 10e-6
CLOCK_THRESHOLD = 2.4
ROLAND_MIN = 0.1
ROLAND_MAX = 30.0
CLK_EXPECTED = (0.0, 4.80)
CLK_TOLERANCE = 0.05
SHARED_PADS = "P4 P8 P9 P10 P11 P47 P48 P59 P60 P82 P85"
DAC_DELAY = 0.002
DAC_APERTURE = 100e-6
LOG_MID = 0.1  # Assumed 10% audio taper at half physical travel.
TAPS = {
    "triangle": (S, "U3", 1), "integrator": (S, "U3", 2),
    "threshold": (S, "U3", 6), "comparator": (S, "U3", 7),
    "reset": (S, "R36", 1), "reset_bus": (S, "R24", 2),
    "wiper": (C, "RV10", 2), "square": (S, "P11", 1),
    "clock": (S, "Q8", 2), "t1": (S, "Q11", 2),
    "mod": (C, "S2", 10), "noise": (S, "P60", 1),
    "dac_bus": (S, "R72", 2), "dac_a": (S, "U10", 10),
    "dac_b": (S, "U10", 9), "hold": (S, "C29", 2),
    "random": (S, "U11", 1), "pwm": (C, "RV12", 2),
    "pwm_source": (C, "SW4", 3), "led_driver": (C, "D36", 2),
    "power_driver": (C, "D37", 2), "led_return": (C, "D36", 1),
    "power_shunt": (C, "Q38", 3), "env": (S, "P85", 1),
}
OSC_SIGNALS = ("triangle", "integrator", "threshold", "comparator", "wiper",
               "square", "clock", "t1", "mod", "reset", "reset_bus", "pwm",
               "pwm_source", "led_driver", "power_driver", "power_shunt")


@dataclass(frozen=True)
class Case:
    name: str
    position: float
    stop: float
    step: float
    waveform: str = "TRIANGLE"
    pwm: str = "LFO"
    pwm_position: float = 0.5
    reset: bool = False


def validate_xml(board):
    parts = {S: {}, C: {}}
    for line in (HERE / "expected.tsv").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        side, ref, value, *pin_fields = line.split("\t")
        parts[side][ref] = (value, dict(field.split("=", 1) for field in pin_fields))
    for side, table in parts.items():
        board.expect(table, board=side)
    for ref in SHARED_PADS.split():
        if not board.net_of(ref, 1, S) == board.pad_joins.get(ref) == board.net_of(ref, 1, C):
            raise ValueError(f"{ref}: synth/control pad join missing")


def nodes_for(board):
    return {name: board.net_of(ref, pin, side) for name, (side, ref, pin) in TAPS.items()}


def stimulus_noise(stop):
    rng = np.random.default_rng(101)
    times = np.arange(0, stop + 0.002, 0.001)
    return tuple(zip(times, 5.0 + rng.uniform(-1.0, 1.0, len(times))))


def add_lfo_core(deck, case):
    """Add the core and panel circuitry. The caller provides boundary signals."""
    deck.include(MODEL / "lfo_switches.lib")
    deck.add("U3 C9 C10 C15 D9 D10 Q4 Q5 Q6 Q7 Q8 R15 R16 R17 R24 R25 R26 "
             "R28 R29 R30 R31 R32 R33 R34 R35 R36", S)
    deck.add("D35 D36 D37 Q38 Q39 Q40 R13 R14 R167 R168 R171 R198 "
             "R169 R170 R175 R188 C60 C61 R172 R173 R174 R176 R177 R178 R190", C)
    rate = deck.add_part("RV10", C, position=case.position)
    pwm = deck.add_part("RV12", C, position=case.pwm_position)
    deck.add_subckt("S2", f"S2_{case.waveform}_BEH", C, pins=range(1, 11))
    deck.add_subckt("SW4", f"SW4_{case.pwm}_BEH", C)
    return rate, pwm


def make_deck(board, case, *, dac_schedule=None):
    nodes = nodes_for(board)
    deck = Deck(board, f"SH-101 LFO {case.name}")
    add_lfo_core(deck, case)
    deck.add("U4 R18 R27 R37 R38 D7 D13 D14 R39", S)
    deck.add("Q11 R45 R46 R134", S)
    deck.stub_v("gnd", GND, "0", 0, reason="SPICE reference")
    for name, volts in (("p5", 5), ("m5", -5), ("p9", 9), ("p14", 14), ("p15", 15)):
        deck.stub_v(name, f"{volts:+}V", GND, volts, reason="power node boundary")
    deck.stub_v("normal", nodes["clock"], board.net_of("P101", 1, S), 0,
                reason="P100-P101 closed jack normal")
    deck.stub_v("led_return", nodes["led_return"], GND, 0,
                reason="P47 return fixed to ground for the LED fixture")
    deck.stub_v("cv", board.net_of("P98", 1, S), GND, 2,
                reason="fixed external CV for U4B in the dual package")
    if case.pwm == "ENV":
        deck.stub_pwl("env_step", nodes["env"], GND, [(0, 5), (.149, 5), (.15, 9)],
                      reason="test step at the ENV boundary for SW4")
    else:
        deck.stub_v("env_bias", nodes["env"], GND, 5, reason="ENV boundary at rest for SW4")
    reset = [(0, 0), (RUN_START-EDGE, 0), (RUN_START, 5)]
    if case.reset:
        reset.extend([(RESET_AT-EDGE, 5), (RESET_AT, 0),
                      (RESET_AT + RESET_DURATION-EDGE, 0), (RESET_AT + RESET_DURATION, 5)])
    deck.stub_pwl("cpu_p24", nodes["reset"], GND, reset,
                  reason="CPU reset stimulus, active low at Q7 base drive boundary")
    if case.waveform in ("NOISE", "RANDOM"):
        deck.stub_pwl("noise", nodes["noise"], GND, stimulus_noise(case.stop),
                      reason="seeded noise at U12A output boundary")
    else:
        deck.stub_v("noise_bias", nodes["noise"], GND, 5, reason="quiescent U12A output")

    if dac_schedule is not None:
        deck.include(MODEL / "random_dac.lib")
        deck.add("U11 R72 R74 R75 R81 R82 C27 C28 C29 C30", S)
        deck.add_subckt("U10", "CD4052_LFO_BEH", S, reason="generic bilateral mux for C29 sample/hold")
        data, address = dac_schedule
        deck.stub_pwl("dac_data", nodes["dac_bus"], GND, data,
                      reason="analog DAC data on CPU clock edges, scheduled from a baseline pass")
        deck.stub_v("cpu_db6", nodes["dac_a"], GND, 0, reason="DB6 fixed low during fixture")
        deck.stub_pwl("cpu_db7", nodes["dac_b"], GND, address,
                      reason="DB7 selects 2Y to acquire and 0Y to hold C29")
    else:
        deck.stub_v("random_bias", nodes["random"], GND, 5, reason="inactive branch, U11A quiescent")
    return deck


def simulate(b, case, *, signals=OSC_SIGNALS, dac_schedule=None):
    nodes = nodes_for(b)
    deck = make_deck(b, case, dac_schedule=dac_schedule)
    path = deck.write(WORK / f"{case.name}.cir")
    wave = ngrun.run(path, tran=(case.step, case.stop), work_dir=WORK,
                     vectors=[f"v({nodes[key]})" for key in signals])
    return {"time": wave.time, **{key: wave.v(nodes[key]) for key in signals}}


def edges(wave, signal="clock", edge="rising", start=RUN_START):
    return meas.crossings(wave["time"], wave[signal], level=CLOCK_THRESHOLD,
                          edge=edge, start=start)


def frequency(wave, signal):
    hits = edges(wave, signal)
    return float(1 / np.median(np.diff(hits))) if len(hits) >= 4 else None


def at(wave, signal, time):
    return np.interp(time, wave["time"], wave[signal])


def span(wave, signal, start=None, stop=None):
    stats = meas.stats(wave["time"], wave[signal], start, stop)
    return stats.minimum, stats.peak


def kohms(board, side, ref):
    return float(board.part(ref, side).value.removesuffix("k"))


def clock_levels(wave):
    rise = edges(wave)
    if len(rise) < 4:
        return (None,) * 4
    fall = edges(wave, edge="falling", start=rise[-2])
    if not len(fall) or fall[0] >= rise[-1]:
        return (None,) * 4
    high = (rise[-2] + fall[0]) / 2
    low = (fall[0] + rise[-1]) / 2
    return (at(wave, "clock", low), at(wave, "clock", high),
            at(wave, "t1", high), at(wave, "t1", low))


def periodic_window(wave):
    hit = edges(wave, "comparator")
    if len(hit) >= 4:
        return hit[-3], hit[-1]
    end = wave["time"][-1]
    return 0.9 * end, end


def oscillator_row(case, wave):
    bounds = periodic_window(wave)
    clk_lo, clk_hi, t1_lo, t1_hi = clock_levels(wave)
    tri_lo, tri_hi = span(wave, "triangle", *bounds)
    sq_lo, sq_hi = span(wave, "square", *bounds)
    pwm_lo, pwm_hi = span(wave, "pwm", *bounds)
    return dict(run=case.name, waveform=case.waveform, rate_position=case.position,
                pwm_mode=case.pwm, pwm_position=case.pwm_position, clock_rises=len(edges(wave)),
                osc_hz=frequency(wave, "comparator"), clock_hz=frequency(wave, "clock"),
                clk_low_v=clk_lo, clk_high_v=clk_hi, t1_low_v=t1_lo, t1_high_v=t1_hi,
                tri_low_v=tri_lo, tri_high_v=tri_hi, square_low_v=sq_lo, square_high_v=sq_hi,
                pwm_low_v=pwm_lo, pwm_high_v=pwm_hi)


def clock_ok(row):
    if row["clk_low_v"] is None or row["osc_hz"] is None:
        return False
    return (abs(row["clk_low_v"] - CLK_EXPECTED[0]) < CLK_TOLERANCE
            and abs(row["clk_high_v"] - CLK_EXPECTED[1]) < CLK_TOLERANCE
            and row["t1_low_v"] < 0.1 and row["t1_high_v"] > 4.5
            and abs(row["clock_hz"] / row["osc_hz"] - 1) < 0.01)


def triangle_linearity(wave):
    rising_edges = edges(wave, "comparator")
    if len(rising_edges) < 4:
        return None
    start, end = rising_edges[-2:]
    falling = edges(wave, "comparator", "falling", start)
    if not len(falling) or falling[0] >= end:
        return None
    middle = falling[0]
    errors = []
    for left, right in ((start, middle), (middle, end)):
        samples = at(wave, "triangle", left + (right - left) * np.linspace(.1, .9, 19))
        ideal = np.linspace(samples[0], samples[-1], len(samples))
        errors.append(float(np.max(np.abs(samples - ideal))))
    return max(errors)


def random_schedule(wave, stop):
    rng = np.random.default_rng(101)
    clocks = edges(wave, "t1", edge="falling")
    updates = []
    data, address = [(0, .5)], [(0, 0)]
    idle = .5
    for time in clocks:
        start = time + DAC_DELAY
        end = start + DAC_APERTURE
        if end + .001 >= stop:
            break
        level = rng.integers(4, 20) / 8
        if updates and level == updates[-1][2]:
            level = .5 if level != .5 else 2.375
        data.extend([(start - 3*EDGE, idle), (start - 2*EDGE, level),
                     (end + EDGE, level), (end + 2*EDGE, idle)])
        address.extend([(start - EDGE, 0), (start, 5),
                        (end - EDGE, 5), (end, 0)])
        updates.append((start, end, level))
    return (data, address), updates


def measure_random(board, wave, updates):
    falls = edges(wave, "t1", edge="falling")
    if len(updates) < 4 or len(falls) != len(updates):
        return dict(random_samples=len(updates)), False
    r81, r82, r175, r188 = (kohms(board, side, ref)
                            for side, ref in ((S, "R81"), (S, "R82"),
                                              (C, "R175"), (C, "R188")))
    gain = 1 + r82/r81
    hold_error, output_error, droop = [], [], []
    for index, (_start, end, level) in enumerate(updates):
        stop = updates[index+1][0] - EDGE if index+1 < len(updates) else wave["time"][-1]
        begin = end + .001
        hold_error.append(abs(at(wave, "hold", begin) - level))
        selected = (gain*level*r188 + 5*r175)/(r175 + r188)
        output_error.append(abs(at(wave, "mod", begin) - selected))
        low, high = span(wave, "hold", begin, stop)
        droop.append(high - low)
    delays = np.array([start for start, _, _ in updates]) - falls
    m = dict(random_samples=len(updates), random_delay_ms=float(np.median(delays)*1000),
             hold_error_v=float(max(hold_error)), hold_droop_v=max(droop),
             random_mod_error_v=float(max(output_error)))
    passed = (np.max(np.abs(delays-DAC_DELAY)) < 1e-4 and m["hold_error_v"] < .02
              and m["hold_droop_v"] < .02 and m["random_mod_error_v"] < .02)
    return m, bool(passed)


def measure_noise(wave):
    time = np.arange(.3, wave["time"][-1], .001)
    noise, mod = at(wave, "noise", time), at(wave, "mod", time)
    return dict(noise_mod_std_v=float(np.std(mod)),
                noise_correlation=float(np.corrcoef(noise, mod)[0, 1]))


def break_clock_drive(board):
    """Open the XML-derived R32 pin 1 only in a new in-memory Board."""
    parts = {side: {p.ref: p for p in board.parts(board=side)} for side in (S, C)}
    r32 = parts[S]["R32"]
    parts[S]["R32"] = replace(r32, pins={**r32.pins, "1": "NC_LFO_NEGATIVE_CONTROL"})
    nets = {side: {net for p in group.values() for net in p.pins.values()}
            for side, group in parts.items()}
    return Board(parts, nets)


def fmt(value, digits=5):
    return "—" if value is None else f"{value:.{digits}g}"


def write_results(rows, checks, negative_reason):
    results = HERE / "results"
    results.mkdir(exist_ok=True)
    fields = dict.fromkeys(key for row in rows.values() for key in row)
    with (results / "lfo.csv").open("w", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows.values())
    lines = ["# SH-101 LFO и CLK", "",
             "В таблице RV10 — доля сопротивления от вывода 1 до движка. "
             "Пустые уровни клока означают отсутствие измеримого полного цикла.", "",
             "| Прогон | RV10 | RV12 | S2 / SW4 | LFO, Гц | /CLK низ / верх, В | T1 низ / верх, В | "
             "Треугольник, В | Меандр P11, В | P59, В |",
             "|---|---:|---:|---|---:|---:|---:|---:|---:|---:|"]
    for name, r in rows.items():
        pairs = [f"{fmt(r[lo])} / {fmt(r[hi])}" for lo, hi in (
            ("clk_low_v", "clk_high_v"), ("t1_low_v", "t1_high_v"),
            ("tri_low_v", "tri_high_v"), ("square_low_v", "square_high_v"),
            ("pwm_low_v", "pwm_high_v"))]
        lines.append(f"| {name} | {r['rate_position']:g} | {r['pwm_position']:g} | "
                     f"{r['waveform']} / {r['pwm_mode']} | "
                     f"{fmt(r['osc_hz'])} | " + " | ".join(pairs) + " |")
    slow = rows["slow"]
    lines += ["", "## Проверки", "",
              "| Тип | Что измерено | Результат |", "|---|---|---|",
              f"| По цифре Roland | 0,1–30 Гц, Service Notes, PDF стр. 2 | "
              f"Медленный упор без периодов, быстрый {fmt(rows['fast']['osc_hz'])} Гц |",
              f"| Порядок величины | Вблизи медленного упора, быстрый упор | "
              f"{fmt(rows['near_0p1pct']['osc_hz'])} и {fmt(rows['near_0p2pct']['osc_hz'])} Гц "
              f"вблизи 0,1 Гц, {fmt(rows['fast']['osc_hz'])} Гц вблизи 30 Гц |",
              f"| Порядок величины | Половина хода по условной A-кривой, "
              f"геометрическая середина паспортного диапазона | {fmt(rows['log_mid']['osc_hz'])} Гц, "
              f"ориентир {sqrt(ROLAND_MIN*ROLAND_MAX):.3f} Гц |"]
    for name, passed, detail in checks:
        lines.append(f"| Качественно | {name} | {'Да' if passed else '**Нет**'}. {detail} |")
    lines += ["", "## Диагностика медленного упора", "",
              "| Прогон | Фронтов /CLK | U3.1, В | U3.2, В | U3.6, В | U3.7, В | RV10.2, В | /CLK, В |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for run in (slow, rows["slow_halfstep"]):
        values = " | ".join(fmt(run[f"final_{signal}_v"], 7) for signal in
                            ("triangle", "integrator", "threshold", "comparator", "wiper", "clock"))
        lines.append(f"| {run['run']} | {run['clock_rises']} | {values} |")
    lines += ["", f"Текст проверки XML при отрицательном контроле: `{negative_reason}`.",
              "", f"Код результата: **{int(not all(item[1] for item in checks))}**."]
    (results / "lfo.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def trace_curves(wave, left, right, signals, count=1601):
    t = np.linspace(left, right, count)
    curves = {label: (t, at(wave, signal, t)) for label, signal in signals}
    for label, signal in signals:
        if signal == "dac_bus":
            native = wave["time"]
            times = np.union1d(t, native[(native > left) & (native < right)])
            curves[label] = times, at(wave, signal, times)
    return curves


def write_plot(waves, rows):
    figures = [
        ("RATE на медленном упоре", waves["slow"], (0, 65),
         [("Треугольник", "triangle"), ("/CLK", "clock"), ("U3.7", "comparator")]),
        ("RATE в середине хода", waves["log_mid"], (.4, 1.36),
         [("Треугольник", "triangle"), ("Меандр P11", "square"), ("/CLK", "clock")]),
        ("Сброс LFO входом P24", waves["reset"], (.65, 1.32),
         [("Треугольник", "triangle"), ("P24", "reset"), ("/CLK", "clock")]),
        ("RANDOM, выборка и удержание", waves["random"], (.30, 1.42),
         [("/CLK", "clock"), ("Шина ЦАП", "dac_bus"), ("C29", "hold"), ("S2.10", "mod")]),
        ("NOISE, тракт от P60 до S2", waves["noise"], (.40, .425),
         [("P60", "noise"), ("S2.10", "mod")]),
    ]
    panels = []
    for i, (title, wave, bounds, signals) in enumerate(figures):
        path = plot.oscilloscope(WORK / f"panel_{i}.svg",
                                 trace_curves(wave, *bounds, signals), title=title,
                                 width=730, height=370, png=False)
        panels.append(path)
    points = [rows[name] for name in ("near_0p1pct", "near_0p2pct", "log_mid", "linear_mid", "fast")
              if rows[name]["osc_hz"] is not None]
    if points:
        panels.append(plot.chart(WORK / "panel_5.svg",
                                 {"ngspice": ([p["rate_position"]*100 for p in points],
                                              [p["osc_hz"] for p in points]),
                                  "Roland, упоры": ([0, np.nan, 100], [ROLAND_MIN, np.nan, ROLAND_MAX])},
                                 title="Частота и положение RV10", xlabel="Сопротивление 1–2, %",
                                 ylabel="Частота, Гц", yscale="log", width=730, height=370,
                                 png=False))
    out = HERE / "plots/lfo.svg"
    out.parent.mkdir(exist_ok=True)
    fragments = []
    for i, path in enumerate(panels):
        svg = path.read_text(encoding="utf-8").replace('"axes"', f'"axes{i}"')
        svg = svg.replace("url(#axes)", f"url(#axes{i})")
        svg = re.sub(r"^<svg ", f'<svg x="{i%2*730}" y="{i//2*425}" ', svg)
        fragments.append(svg)
    out.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1460" height="1275" '
                   'viewBox="0 0 1460 1275" role="img">\n'
                   '<title>SH-101 LFO, CLK, RANDOM и NOISE</title>\n'
                   '<rect width="1460" height="1275" fill="#fff"/>\n'
                   + "".join(fragments) + "</svg>\n", encoding="utf-8")
    plot.to_png(out)


def main():
    board = Board.load()
    validate_xml(board)
    base = Case("log_mid", LOG_MID, 4, .001)
    fast = Case("fast", 1, .4, .0002)
    cases = (
        Case("slow", 0, 65, .005), Case("slow_halfstep", 0, 65, .0025),
        Case("near_0p1pct", .001, 100, .01), Case("near_0p2pct", .002, 90, .005),
        base, Case("linear_mid", .5, 1, .0005), fast,
        replace(base, name="square", waveform="SQUARE"),
        replace(base, name="reset", reset=True),
        replace(fast, name="pwm_p1", pwm_position=0),
        replace(fast, name="pwm_p3", pwm_position=1),
        replace(fast, name="pwm_man", pwm="MAN"),
        replace(fast, name="pwm_env", pwm="ENV"),
    )
    waves = {case.name: simulate(board, case) for case in cases}
    rows = {case.name: oscillator_row(case, waves[case.name]) for case in cases}
    for name in ("slow", "slow_halfstep"):
        for signal in ("triangle", "integrator", "threshold", "comparator", "wiper", "clock"):
            rows[name][f"final_{signal}_v"] = float(waves[name][signal][-1])

    noise_case = Case("noise", LOG_MID, 2, .0001, waveform="NOISE")
    wave = waves["noise"] = simulate(board, noise_case, signals=(*OSC_SIGNALS, "noise"))
    noise = measure_noise(wave)
    rows["noise"] = {**oscillator_row(noise_case, wave), **noise}

    random_case = replace(base, name="random", waveform="RANDOM")
    pilot = simulate(board, replace(random_case, name="random_pilot"))
    schedule, updates = random_schedule(pilot, random_case.stop)
    wave = waves["random"] = simulate(board, random_case,
                                     signals=(*OSC_SIGNALS, "noise", "dac_bus", "hold", "random"),
                                     dac_schedule=schedule)
    random, random_ok = measure_random(board, wave, updates)
    rows["random"] = {**oscillator_row(random_case, wave), **random}

    broken_board = break_clock_drive(board)
    negative_reason = "ожидалось расхождение R32.1"
    detected = False
    try:
        validate_xml(broken_board)
    except SystemExit as error:
        negative_reason = str(error).splitlines()[-1].strip()
        detected = "R32" in negative_reason
    broken_case = replace(base, name="broken_r32")
    broken_wave = simulate(broken_board, broken_case)
    rows["broken_r32"] = {**oscillator_row(broken_case, broken_wave),
                          "final_clock_v": float(broken_wave["clock"][-1])}
    broken = rows["broken_r32"]
    negative_ok = detected and broken["osc_hz"] is not None and not clock_ok(broken)

    mid = rows["log_mid"]
    tri_error = triangle_linearity(waves["log_mid"])
    sq = waves["square"]
    square_error = float(np.max(np.abs(sq["mod"] - sq["square"])))
    tri = waves["log_mid"]
    r170, r188 = (kohms(board, C, ref) for ref in ("R170", "R188"))
    triangle_expected = (tri["triangle"]*r188 + 5*r170)/(r170 + r188)
    triangle_route_error = float(np.max(np.abs(tri["mod"] - triangle_expected)))
    led_lo, led_hi = span(tri, "led_driver", *periodic_window(tri))
    reset_wave = waves["reset"]
    clamped = float(at(reset_wave, "threshold", RESET_AT + RESET_DURATION/2))
    reset_bus = float(at(reset_wave, "reset_bus", RESET_AT + RESET_DURATION/2))
    post_edges = edges(reset_wave, start=RESET_AT + RESET_DURATION)
    base_edges = edges(tri, start=RESET_AT + RESET_DURATION)
    phase_shift = float(post_edges[0] - base_edges[0]) if len(post_edges) and len(base_edges) else None
    rows["reset"].update(reset_threshold_v=clamped, reset_bus_v=reset_bus,
                         reset_phase_shift_ms=None if phase_shift is None else phase_shift*1e3)
    pwm = waves["pwm_env"]
    env_step = float(at(pwm, "pwm", .3) - at(pwm, "pwm", .1))
    rows["pwm_env"].update(pwm_step_v=env_step)
    rate_fixed = all(rows[name]["osc_hz"] is not None and rows["fast"]["osc_hz"] is not None
                     and abs(rows[name]["osc_hz"]/rows["fast"]["osc_hz"] - 1) < .01
                     for name in ("pwm_p1", "pwm_p3", "pwm_man", "pwm_env"))
    pwm_endpoints = all(np.max(np.abs(waves[name]["pwm"] - expected)) < 1e-3
                        for name, expected in (("pwm_p1", 5), ("pwm_p3", waves["pwm_p3"]["pwm_source"])))

    names = ("near_0p1pct", "near_0p2pct", "log_mid", "linear_mid", "fast", "square", "random", "noise")
    slow_ok = all(rows[name]["osc_hz"] is not None for name in ("slow", "slow_halfstep"))
    rates = [rows[name]["osc_hz"] for name in names[:5]]
    checks = [
        ("Устойчивые колебания на точном медленном упоре", slow_ok,
         f"{rows['slow']['clock_rises']} фронтов /CLK за 65 с, столько же при половинном шаге."
         if not slow_ok else "Колебания видны при обоих шагах."),
        ("Частота растёт с положением RV10",
         None not in rates and all(a < b for a, b in zip(rates, rates[1:])),
         "Сравнены 0,1%, 0,2%, 10%, 50% и 100% дорожки."),
        ("/CLK и инверсия T1 в прогонах с генерацией", all(clock_ok(rows[name]) for name in names),
         f"На середине {fmt(mid['clk_high_v'])} / {fmt(mid['clk_low_v'])} В. "
         "Допуск стенда ±0,05 В от верхнего и нижнего уровня env."),
        ("Треугольник, меандр и положение S2", tri_error is not None and tri_error < .1
         and mid["tri_high_v"] - mid["tri_low_v"] > 1
         and rows["square"]["square_high_v"] - rows["square"]["square_low_v"] > 1
         and triangle_route_error < .01 and square_error < .01,
         f"Отклонение наклонов от прямой {fmt(tri_error)} В, ошибки S2.10 "
         f"на TRIANGLE и SQUARE {triangle_route_error:.3g} и {square_error:.3g} В."),
        ("RANDOM, C29 и выход S2.10", random_ok,
         f"{random['random_samples']} выборок, макс. отклонение C29 "
         f"{fmt(random.get('hold_error_v'))} В, дрейф {fmt(random.get('hold_droop_v'))} В."),
        ("NOISE, вход P60 → S2.10", noise["noise_correlation"] > .95 and noise["noise_mod_std_v"] > .1,
         f"Корреляция {noise['noise_correlation']:.5f}, σ на S2.10 {noise['noise_mod_std_v']:.3f} В."),
        ("Сброс и повторный запуск", clamped < .2 and reset_bus > 1
         and phase_shift is not None and abs(phase_shift) > .002 and clock_ok(rows["reset"]),
         f"U3.6 в импульсе {clamped:.4f} В, сдвиг первого фронта {fmt(rows['reset']['reset_phase_shift_ms'])} мс."),
        ("SW4 и RV12 меняют P59", rate_fixed and pwm_endpoints and env_step > 1
         and rows["pwm_man"]["pwm_high_v"] - rows["pwm_man"]["pwm_low_v"] < .001,
         f"ENV-ступень на P59 {env_step:.4f} В, частота LFO сохраняется в пределах 1%."),
        ("Q40 шунтирует D36 по состоянию LFO", led_lo < .2 and led_hi > 1,
         f"Напряжение D36 {led_lo:.3f}–{led_hi:.3f} В при фиксированном возврате P47."),
        ("Отрицательный контроль R32.1", negative_ok,
         f"XML отклонён, LFO {fmt(broken['osc_hz'])} Гц, фронтов /CLK {broken['clock_rises']}, "
         f"постоянный /CLK {fmt(broken['final_clock_v'])} В."),
    ]
    write_results(rows, checks, negative_reason)
    write_plot(waves, rows)
    for name, passed, detail in checks:
        print(f"{'OK' if passed else 'FAIL'} | {name} | {detail}")
    return int(not all(item[1] for item in checks))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ngrun.NgspiceError, OSError, ValueError, KeyError, ET.ParseError,
            subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
