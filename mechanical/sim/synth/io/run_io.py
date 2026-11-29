#!/usr/bin/env python3
"""Verify the SH-101 gate, external clock and CV at their board boundaries."""

import csv
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
COMMON = HERE.parent / "common"
WORK = HERE / "work"
RESULTS = HERE / "results"
PLOTS = HERE / "plots"
sys.dont_write_bytecode = True
sys.path.insert(0, str(COMMON))

import numpy as np

from expected_parts import CV_IN, CV_OUT, ENV, ENV_POTS, EXT_CLOCK, GATE_OUT, HOLD, validate
from synthsim import Board, Deck, meas, ngrun, plot
from synthsim.netlist import SYNTH_XML


SYNTH = "synth"
GND = "GNDPWR"
ROLAND = "по цифре Roland"
QUALITATIVE = "качественно"
TIMING = "порядок величины"
GATE_HIGH_MIN = 10.0
INPUT_MIN = 2.5
SLOW_START = 0.010
SLOW_END = 0.410
STAGE_TIME = 0.020


@dataclass(frozen=True)
class Result:
    kind: str
    check: str
    measured: str
    criterion: str
    status: str


def check(kind, name, measured, criterion, passed):
    return Result(kind, name, measured, criterion, "прошло" if passed else "не прошло")


def observe(kind, name, measured, context):
    return Result(kind, name, measured, context, "измерено")


def net(board, ref, pin=1):
    return board.net_of(ref, pin, SYNTH)


def new_deck(board, name, supplies):
    deck = Deck(board, f"SH-101 IO: {name}")
    deck.stub_v("ground", GND, "0", 0, reason="опорный узел SPICE")
    for voltage in supplies:
        label = f"n{abs(voltage)}" if voltage < 0 else f"p{voltage}"
        rail = f"{voltage:+d}V"
        deck.stub_v(label, rail, GND, voltage, reason="идеальная шина питания")
    return deck


def simulate(deck, name, step, stop, nodes, currents=()):
    vectors = [f"v({node})" for node in dict.fromkeys(nodes)]
    vectors.extend(f"i({source})" for source in currents)
    return ngrun.run(deck.write(WORK / f"{name}.cir"), tran=(step, stop),
                     vectors=vectors, work_dir=WORK)


def level(wave, node, start, stop):
    return meas.stats(wave.time, wave.v(node), start, stop).mean


def transition(wave, node, value, edge, start, stop):
    hits = meas.crossings(wave.time, wave.v(node), value, edge=edge, start=start, stop=stop)
    return float(hits[0]) if hits.size else None


def crossing_input(wave, source, sink, midpoint, edge):
    time = transition(wave, sink, midpoint, edge, SLOW_START, SLOW_END)
    return None if time is None else meas.at(wave.time, wave.v(source), time)


def shown(value, unit, digits=3):
    return "пересечения нет" if value is None else f"{value:.{digits}f} {unit}"


def gate_out(board, name, *, short=False):
    deck = new_deck(board, name, (14,))
    source, output = net(board, "U6", 38), net(board, "P99")
    deck.add(GATE_OUT, SYNTH)
    deck.stub_pwl("cpu_p27", source, GND,
                  [(0, 5), (.001, 5), (.001001, 0), (.004, 0), (.004001, 5)],
                  reason="идеальный логический выход U6.P27")
    currents = ()
    if short:
        currents = (deck.stub_v("short", output, GND, 0, reason="короткое на землю и амперметр"),)
    else:
        deck.stub_r("gate_load", output, GND, "100k", reason="нагрузка из спецификации Roland")
    wave = simulate(deck, name, 2e-6, .006, (source, output), currents)
    return wave, source, output


def gate_high_result(value, name="GATE OUT ON, 100 кОм"):
    return check(ROLAND, name, shown(value, "В", 4), ">10 В при 100 кОм",
                 value > GATE_HIGH_MIN)


def measure_gate(board):
    wave, source, output = gate_out(board, "gate_100k")
    low = level(wave, output, .005, .0058)
    high = level(wave, output, .003, .0038)
    results = [
        check(ROLAND, "GATE OUT OFF, 100 кОм", shown(low, "В", 4),
              "0 В номинал, |V| ≤0,1 В на стенде", abs(low) <= .1),
        gate_high_result(high),
    ]
    rise = meas.rise_time(wave.time, wave.v(output), levels=(low, high), start=.001, stop=.003)
    fall = meas.rise_time(wave.time, -wave.v(output), levels=(-high, -low), start=.004, stop=.005)
    results.append(observe(TIMING, "GATE OUT, фронт / спад 10–90 %",
                           f"{shown(None if rise is None else rise * 1e6, 'мкс')} / "
                           f"{shown(None if fall is None else fall * 1e6, 'мкс')}",
                           "идеальный фронт U6 длительностью 1 мкс, 100 кОм"))
    short, _, short_node = gate_out(board, "gate_short", short=True)
    current = short["i(vshort)"]
    off, on = (meas.stats(short.time, current, a, b).mean * 1e3
               for a, b in ((.005, .0058), (.003, .0038)))
    short_v = level(short, short_node, .003, .0038)
    expected = 14 / 22  # mA, from the frozen 22 kΩ pull-up and the 14 V test rail
    results.append(check(QUALITATIVE, "GATE OUT, КЗ на GNDPWR",
                         f"OFF {off:.4f} мА, ON {on:.4f} мА, {short_v:.4f} В",
                         f"ON близок к +14 В / R47 = {expected:.4f} мА (±1 %)",
                         abs(on - expected) <= .01 * expected))
    return results, {"U6.P27": (wave.time * 1e3, wave.v(source)),
                     "P99, 100 кОм": (wave.time * 1e3, wave.v(output))}


def measure_inputs(board):
    deck = new_deck(board, "gate in and external clock", (5, 14))
    deck.add(ENV, SYNTH)
    for ref, position in zip(ENV_POTS, (.005, .01, .5, .05)):
        deck.add_part(ref, "control", position=position)
    deck.add(EXT_CLOCK, SYNTH)
    gate, clock = net(board, "P97"), net(board, "P101")
    p83, t1 = net(board, "P83"), net(board, "U6", 39)
    env, q29, q11b = net(board, "P85"), net(board, "Q29", 2), net(board, "Q11", 3)
    points = [(0, 0), (SLOW_START, 0), (SLOW_END, 4), (.430, 4), (.430001, 0),
              (.460, 0), (.460001, INPUT_MIN), (.530, INPUT_MIN), (.530001, 0)]
    deck.stub_pwl("gate_in", gate, GND, points, reason="P97 с внешним GATE, P99 отсоединена")
    deck.stub_pwl("ext_clk", clock, GND, points, reason="P101 с внешним CLK, P100 отсоединена")
    deck.stub_r("p83_load", p83, GND, "100k", reason="нагрузка стенда ENV на выходе GATE")
    deck.stub_r("p85_load", env, GND, "100k", reason="нагрузка стенда ENV на выходе огибающей")
    wave = simulate(deck, "gate_clock_inputs", 20e-6, .56, (gate, clock, p83, t1, env, q29, q11b))

    idle_gate, idle_clock = (level(wave, node, .002, .008) for node in (p83, t1))
    active_gate, active_clock = (level(wave, node, .422, .428) for node in (p83, t1))
    gate_mid = (idle_gate + active_gate) / 2
    clock_mid = 2.5  # 50% of the T1 pull-up rail. U6 logic thresholds are outside this bench.
    gate_threshold = crossing_input(wave, gate, p83, gate_mid, "rising")
    clock_threshold = crossing_input(wave, clock, t1, clock_mid, "falling")
    gate_at_min, clock_at_min, env_at_min = (
        level(wave, node, .520, .528) for node in (p83, t1, env))
    env_idle = level(wave, env, .002, .008)
    results = [
        check(ROLAND, "GATE IN, активен при +2,5 В",
              f"порог {shown(gate_threshold, 'В')}, P83 {idle_gate:.3f} → {gate_at_min:.3f} В",
              f"P83 пересекает середину {gate_mid:.3f} В к 2,5 В и остаётся выше на полке",
              gate_threshold is not None and gate_threshold <= INPUT_MIN and gate_at_min > gate_mid),
        check(ROLAND, "EXT CLK, активен при +2,5 В",
              f"порог {shown(clock_threshold, 'В')}, T1 {idle_clock:.3f} → {clock_at_min:.3f} В",
              "T1 пересекает 2,5 В вниз к 2,5 В на P101 и остаётся ниже 2,5 В",
              idle_clock > clock_mid and clock_threshold is not None and
              clock_threshold <= INPUT_MIN and clock_at_min < clock_mid),
        check(QUALITATIVE, "GATE IN → огибающая на +2,5 В",
              f"P85 {env_idle:.3f} → {env_at_min:.3f} В, Q29.C "
              f"{level(wave, q29, .520, .528):.3f} В",
              "P85 повышается от покоя минимум на 0,1 В", env_at_min - env_idle >= .1),
        observe(QUALITATIVE, "EXT CLK, уровни площадок",
                f"T1 при 0 / 2,5 / 4 В: {idle_clock:.3f} / {clock_at_min:.3f} / "
                f"{active_clock:.3f} В, Q11.B при 2,5 В: {level(wave, q11b, .520, .528):.3f} В",
                "P82 / U6.39; порог внутреннего входа U6 в стенде отсутствует"),
    ]
    clock_edge = transition(wave, t1, clock_mid, "falling", .460, .50)
    if clock_edge is not None:
        delay_us = (clock_edge - .4600005) * 1e6
        results.append(observe(TIMING, "EXT CLK, задержка до спада T1",
                               shown(delay_us, "мкс"), "от 50 % фронта P101 0 → 2,5 В за 1 мкс"))
    sweep = (wave.time >= SLOW_START) & (wave.time <= SLOW_END)
    curves = {"P83, GATE": (wave.v(gate)[sweep][::5], wave.v(p83)[sweep][::5]),
              "T1, EXT CLK": (wave.v(clock)[sweep][::5], wave.v(t1)[sweep][::5])}
    return results, curves


def measure_hold(board):
    deck = new_deck(board, "HOLD input", (5, 9))
    deck.add(HOLD, SYNTH)
    jack, t0 = net(board, "P102"), net(board, "U6", 1)
    deck.stub_pwl("hold_switch_ctl", "hold_switch_ctl", GND,
                  [(0, 0), (.003, 0), (.003001, 1)], reason="команда тестового замыкания HOLD")
    deck.stub_switch("hold_switch", jack, GND, "hold_switch_ctl",
                     reason="эквивалент открытого / замкнутого на землю входа HOLD")
    wave = simulate(deck, "hold", 1e-5, .008, (jack, t0))
    p_open, p_closed = (level(wave, jack, a, b) for a, b in ((.001, .002), (.006, .007)))
    low, high = (level(wave, t0, a, b) for a, b in ((.001, .002), (.006, .007)))
    return check(QUALITATIVE, "HOLD, P102 → U6.T0",
                 f"P102 {p_open:.3f} → {p_closed:.3f} В, T0 {low:.3f} → {high:.3f} В",
                 "открыто → низкий T0, заземлено → высокий T0 (середина 2,5 В)",
                 low < 2.5 < high)


def staircase(values):
    points = [(0, values[0])]
    for index, (previous, value) in enumerate(zip(values, values[1:]), 1):
        time = index * STAGE_TIME
        points.extend(((time, previous), (time + 1e-5, value)))
    return points


def plateaux(wave, node, count):
    return np.array([level(wave, node, (i + .65) * STAGE_TIME, (i + .9) * STAGE_TIME)
                     for i in range(count)])


def add_buffer(deck, table, ref, model, library, reason):
    deck.include(COMMON / "models" / library)
    deck.include(HERE / "model/cv_buffers.lib")
    deck.add((part for part in table if part != ref), SYNTH)
    deck.add_subckt(ref, model, SYNTH, pins=range(4, 9), reason=reason)


def measure_cv_in(board):
    deck = new_deck(board, "CV IN buffer", (-5, 9, 15))
    add_buffer(deck, CV_IN, "U4", "TL022_B_ADAPTER", "tl022.lib", "U4B, модель TI TL022C")
    source, clamped, output = net(board, "P98"), net(board, "U4", 5), net(board, "P18")
    values = np.arange(8, dtype=float)
    deck.stub_pwl("cv_in", source, GND, staircase(values), reason="идеальный CV, ступени 0…7 В")
    wave = simulate(deck, "cv_in", 10e-6, len(values) * STAGE_TIME, (source, clamped, output))
    readings = plateaux(wave, output, len(values))
    steps = np.diff(readings)
    error = np.max(np.abs(steps - 1))
    results = [
        check(ROLAND, "CV IN, 0–7 В и шаги 1 В до P18",
              f"P18 {readings[0]:.5f}…{readings[-1]:.5f} В, "
              f"шаги {steps.min():.6f}…{steps.max():.6f} В",
              "ошибка каждого шага ≤1 мВ (допуск стенда на приращение)",
              error <= .001),
        observe(QUALITATIVE, "CV IN, остаточная ошибка P18",
                f"при 0 В {readings[0] * 1e3:+.3f} мВ, "
                f"при 7 В {(readings[-1] - values[-1]) * 1e3:+.3f} мВ",
                "P18−P98, без паспортного критерия по смещению"),
        Result(ROLAND, "CV IN → частота VCO", "—",
               "1 В/окт, путь P18 → портаменто → P73 вне пары XML", "вне пары"),
    ]
    curves = {"P18 − P98": (values, (readings - values) * 1e3)}
    return results, curves


def measure_cv_out(board):
    deck = new_deck(board, "CV OUT buffer", (-5, 14))
    deck.add(CV_OUT, SYNTH)
    deck.stub_v("u9a_feedback", net(board, "U9", 1), net(board, "U9", 2), 0,
                reason="park unused U9A as a follower at its grounded non-inverting input")
    sample, output = net(board, "U9", 5), net(board, "P96")
    values = np.array([.415, 5 / 12, 17 / 12, 29 / 12, 3.75, 5])
    deck.stub_pwl("dac_hold", sample, GND, staircase(values),
                  reason="проверочные уровни на стыке C30 / U10.1, вместо узла DAC")
    wave = simulate(deck, "cv_out", 10e-6, len(values) * STAGE_TIME, (sample, output))
    readings = plateaux(wave, output, len(values))
    error = np.max(np.abs(readings - values))
    results = [
        check(ROLAND, "CV OUT, передача диапазона через U9B",
              f"P96 {readings[0]:.5f}…{readings[-1]:.5f} В, ошибка {error * 1e3:.3f} мВ",
              "0,415–5 В от входа U9B, |P96−U9.5| ≤1 мВ (допуск стенда)",
              error <= .001 and np.all(np.diff(readings) > 0)),
        Result(ROLAND, "CV OUT от кодов CPU", "—",
               "выходной диапазон из цифровых кодов относится к узлу dac", "смежный узел"),
    ]
    curves = {"P96 − U9.5": (values, (readings - values) * 1e3)}
    return results, curves


def negative_control():
    with TemporaryDirectory(prefix="r47-negative-", dir=WORK) as scratch:
        xml = ET.parse(SYNTH_XML)
        element = xml.find("./components/comp[@ref='R47']/value")
        element.text = "100k"
        mutated_path = Path(scratch) / "orig-netlist.xml"
        xml.write(mutated_path, encoding="utf-8")
        mutant = Board.load(synth_path=mutated_path)
        try:
            validate(mutant)
        except SystemExit as error:
            if "synth:R47: value expected '22k', found '100k'" not in str(error):
                raise ValueError(str(error)) from error
        else:
            raise ValueError("frozen XML table accepted the R47 mutation")
        # Bypass validation only here, so the same circuit check sees the defective value.
        wave, _, output = gate_out(mutant, "gate_negative_r47")
        high = level(wave, output, .003, .0038)
        failed = gate_high_result(high).status == "не прошло"
        return check(QUALITATIVE, "Отрицательный контроль, R47 22 → 100 кОм",
                     f"{high:.4f} В, критерий ON {gate_high_result(high).status}",
                     "таблица отвергает подмену, электрическая проверка ON также падает", failed)


def save_results(results):
    headers = ("Тип сверки", "Проверка", "Измерение", "Критерий / условия", "Статус")
    rows = [(r.kind, r.check, r.measured, r.criterion, r.status) for r in results]
    RESULTS.mkdir(exist_ok=True)
    with (RESULTS / "io.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)
    lines = ["# Результаты IO", "", "| " + " | ".join(headers) + " |",
             "| --- | --- | --- | --- | --- |"]
    lines.extend("| " + " | ".join(item.replace("|", r"\|") for item in row) + " |" for row in rows)
    (RESULTS / "io.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def save_plot(gate, inputs, cv_in, cv_out):
    panels = [
        ("gate", gate, "GATE OUT, нагрузка 100 кОм", "Время, мс", "Напряжение, В"),
        ("inputs", inputs, "Пороги GATE IN и EXT CLK", "Напряжение на входе, В", "Напряжение, В"),
        ("cv_in", cv_in, "CV IN, ошибка буфера U4B", "P98, В", "Отклонение, мВ"),
        ("cv_out", cv_out, "CV OUT, ошибка буфера U9B", "U9.5, В", "Отклонение, мВ"),
    ]
    width, height = 720, 354
    panel_height = height + 24
    graphs = []
    for index, (name, traces, title, xlabel, ylabel) in enumerate(panels):
        path = plot.chart(WORK / f"{name}.svg", traces, title=title, xlabel=xlabel,
                          ylabel=ylabel, width=width, height=height, png=False)
        svg = path.read_text(encoding="utf-8")
        x, y = index % 2 * width, index // 2 * panel_height
        svg = svg.replace("<svg ", f'<svg x="{x}" y="{y}" ', 1)
        svg = svg.replace('id="axes"', f'id="axes_{name}"')
        graphs.append(svg.replace("url(#axes)", f"url(#axes_{name})"))
    PLOTS.mkdir(exist_ok=True)
    output = PLOTS / "io.svg"
    output.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{2 * width}" '
                      f'height="{2 * panel_height}" role="img">\n'
                      '<title>Интерфейсы SH-101 по XML-нетлисту</title>\n'
                      + "".join(graphs) + "</svg>\n", encoding="utf-8")
    plot.to_png(output)


def main():
    try:
        board = Board.load()
        validate(board)
        WORK.mkdir(exist_ok=True)
        gate_rows, gate = measure_gate(board)
        input_rows, inputs = measure_inputs(board)
        hold = measure_hold(board)
        cv_in_rows, cv_in = measure_cv_in(board)
        cv_out_rows, cv_out = measure_cv_out(board)
        results = [*gate_rows, *input_rows, hold, *cv_in_rows, *cv_out_rows, negative_control()]
        save_results(results)
        save_plot(gate, inputs, cv_in, cv_out)
    except (SystemExit, OSError, ValueError, KeyError, ngrun.NgspiceError,
            subprocess.SubprocessError, ET.ParseError) as error:
        print(f"Стенд IO не удалось проверить. {error}", file=sys.stderr)
        return 2
    for row in results:
        print(f"{row.status:>12}  {row.check}  {row.measured}")
    return int(any(row.status == "не прошло" for row in results))


if __name__ == "__main__":
    sys.exit(main())
