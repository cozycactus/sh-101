#!/usr/bin/env python3
"""Run the XML-derived SH-101 sub-oscillator and write its batch results."""

import csv
from dataclasses import astuple, dataclass, replace
from math import tanh
from pathlib import Path
import subprocess
import sys
from xml.etree.ElementTree import ParseError

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
sys.path.insert(0, str(HERE.parent / "common"))

from synthsim import Board, Deck, meas, ngrun, plot
from synthsim.deck import spice_value

from expected import verify

MODES = {1: "−1 окт", 2: "−2 окт, меандр", 4: "−2 окт, диоды"}
DIRECT = "качественно"
APPROX = "порядок величины"


@dataclass(frozen=True)
class Check:
    case: str
    kind: str
    metric: str
    actual: str
    expected: str
    status: str


def check(case, metric, actual, expected, passed=None, kind=DIRECT):
    status = "замер" if passed is None else ("да" if passed else "нет")
    return Check(case, kind, metric, str(actual), expected, status)


def modified_control(board, ref, **changes):
    """Override one reviewed XML part in a copy kept in memory."""
    parts = {side: {p.ref: p for p in board.parts(board=side)}
             for side in ("control", "synth")}
    parts["control"][ref] = replace(parts["control"][ref], **changes)
    nets = {side: {net for part in group.values() for net in part.pins.values()}
            for side, group in parts.items()}
    return Board(parts, nets)


def nodes(board):
    control = {
        "base": ("Q41", 3), "clock": ("U17", 11), "div2": ("U17", 13),
        "div4": ("U17", 1), "out": ("SW5", 3), "wiper": ("RV15", 2),
        "rail5": ("C63", 1), "rail14": ("C64", 1),
    }
    return {
        **{name: board.net_of(*pin, "control") for name, pin in control.items()},
        "input": board.pad_joins["P57"],
        "mix": board.net_of("C45", 1, "synth"),
        "vcf_in": board.net_of("C45", 2, "synth"),
    }


def periodic_points(rate, high, stop, *, bias=0, shape="square"):
    edge = 2e-6
    period = 1 / rate
    points = [(0, bias)]
    for cycle in range(int(stop * rate) + 1):
        start = (cycle + 0.25) * period
        if shape == "saw":
            end = start + period
            points.extend(((start, bias), (end - edge, bias + high)))
        else:
            fall = start + period / 2
            points.extend(((start, bias), (start + edge, bias + high),
                           (fall, bias + high), (fall + edge, bias)))
    return points


def simulate(board, case, *, rate=220, throw=4, high=10, supply=14,
             shape="square", coupling=False, ripple=False):
    n = nodes(board)
    ground = board.net_of("U17", 7, "control")
    end = 0.012 if ripple else (9.0 if coupling else 40 / rate)
    step = 2e-6 if ripple else 1 / (rate * (40 if coupling else 200))
    deck = Deck(board, f"SH-101 sub: {case}")
    deck.add("Q41 D38 D39 R179 R180 R181 R182 R183 C63 C64", "control")
    deck.add_part("RV15", "control", position=1)
    deck.add("R109 R110 R111 R112 C45 R115", "synth")
    deck.include(HERE / "model/4013.lib")
    deck.include(HERE / "model/sw5.lib")
    deck.add_subckt("U17", "4013_BEH", "control",
                    reason="generic rail-referenced XSPICE D flip-flops")
    switch_pins = (board.net_of("SW5", pin, "control") for pin in range(1, 5))
    deck.directive(f"* SW5: static ideal contact for physical throw {throw}\n"
                   f"XSW5 {' '.join(switch_pins)} SP3T_BEH sel={throw}")
    deck.stub_v("gnd", ground, "0", 0, reason="SPICE reference")
    if ripple:
        for label, voltage in (("rail5", 5), ("rail14", 14)):
            source = f"fixture_{label}"
            deck.stub_pwl(label, source, ground, periodic_points(5000, 0.2, end, bias=voltage),
                          reason="5 kHz supply ripple stimulus, 0.2 Vpp")
            deck.stub_r(f"source_{label}", source, n[label], 100,
                        reason="supply ripple fixture impedance")
        deck.stub_v("vco", n["input"], ground, 0, reason="hold VCO low during rail measurement")
    else:
        deck.stub_v("rail5", n["rail5"], ground, 5, reason="ideal +5 V supply")
        deck.stub_v("rail14", n["rail14"], ground, supply,
                    reason="nominal +14 V rail or explicit +5 V CMOS bench case")
        deck.stub_pwl("vco", n["input"], ground, periodic_points(rate, high, end, shape=shape),
                      reason=f"ideal {shape} source on P57 in place of CEM3340")
    for ref in ("R109", "R110", "R111"):
        deck.stub_v(f"mute_{ref.lower()}", board.net_of(ref, 2, "synth"), ground, 0,
                    reason="other VCF mixer slider at its lower stop")
    path = deck.write(WORK / f"{case}.cir")
    vectors = tuple(dict.fromkeys(f"v({net})" for net in n.values()))
    wave = ngrun.run(path, tran=(step, end), vectors=vectors, work_dir=WORK, timeout=20)
    return wave.time, {name: wave.v(net) for name, net in n.items()}


def fmt(number, precision=4):
    return "—" if number is None else f"{number:.{precision}g}"


def matches(actual, expected):
    return actual is not None and abs(actual / expected - 1) < 0.005


def high_fraction(t, values, level, start, stop):
    crossings = meas.crossings(t, values, level, start=start, stop=stop)
    bounds = np.r_[start, crossings, stop]
    mids = (bounds[:-1] + bounds[1:]) / 2
    return float(np.diff(bounds)[np.interp(mids, t, values) > level].sum() / (stop - start))


def output_diagnostics(case, t, voltage, level, rate, start, stop):
    spectrum = meas.spectrum(t, voltage, window_name="rect", start=start, stop=stop)
    peak_bin = 1 + np.argmax(spectrum.amplitude[1:])
    frequency = float(spectrum.frequency[peak_bin]) if spectrum.amplitude[peak_bin] >= 0.01 else None
    raw_frequency = meas.frequency(t, voltage, level=level, start=start, stop=stop)
    crossings = meas.crossings(t, voltage, level, start=start, stop=stop)
    widths = np.diff(crossings)
    narrow = widths[widths < 0.01 / rate]
    detail = f"{len(narrow)}; макс. {fmt(narrow.max() * 1e6)} мкс" if len(narrow) else "0"
    diagnostics = [
        check(case, "SW5, частота по всем фронтам порога, Гц", fmt(raw_frequency),
              "включая фронты коротких выбросов", kind=APPROX),
        check(case, "SW5, интервалы между пересечениями короче 1 % периода VCO",
              detail, "быстрые выбросы при переключении", kind=APPROX),
    ]
    return frequency, diagnostics


def nominal_checks(case, trace, rate, throw, supply, *, square=True):
    t, v = trace
    start, stop = 12 / rate, 36 / rate
    center = supply / 2
    mid = (np.arange(12, 36) + 0.5) / rate
    q2, q4 = [np.interp(mid, t, v[key]) > center for key in ("div2", "div4")]
    rows = []
    if square:
        off = (np.arange(12, 36) + 0.9) / rate
        clock_on = np.interp(mid, t, v["clock"])
        clock_off = np.interp(off, t, v["clock"])
        rows.append(check(case, "Q41, коллектор при высоком / низком входе, В",
                          f"{fmt(np.median(clock_on))} / {fmt(np.median(clock_off))}",
                          "инверсия импульса",
                          np.all(clock_on < center) and np.all(clock_off > center)))
    for key, label, divisor in (("clock", "CLK Q41", 1), ("div2", "÷2 U17.13", 2),
                                ("div4", "÷4 U17.1", 4)):
        observed = meas.frequency(t, v[key], level=center, start=start, stop=stop)
        stats = meas.stats(t, v[key], start, stop)
        rows.append(check(case, f"{label}, Гц", fmt(observed), fmt(rate / divisor),
                          matches(observed, rate / divisor)))
        levels_ok = stats.minimum < supply * 0.1 and stats.peak > supply * 0.9
        rows.append(check(case, f"{label}, минимум / максимум, В",
                          f"{fmt(stats.minimum)} / {fmt(stats.peak)}", f"около 0 / {supply}", levels_ok))
        if divisor != 1:
            duty = high_fraction(t, v[key], center, start, stop)
            rows.append(check(case, f"{label}, доля высокого уровня", fmt(duty), "0.5",
                              abs(duty - 0.5) < 0.005))

    out = meas.stats(t, v["out"], start, stop)
    vout = np.interp(mid, t, v["out"])
    expected_high = {1: q2, 2: q4, 4: q2 | q4}[throw]
    level = supply * 0.25
    high = vout > level
    output_rate, diagnostics = output_diagnostics(case, t, v["out"], level, rate, start, stop)
    expected_rate = rate / (2 if throw == 1 else 4)
    rows.append(check(case, "SW5, основная частота, Гц", fmt(output_rate), fmt(expected_rate),
                      matches(output_rate, expected_rate)))
    rows.extend(diagnostics)
    target_duty = 0.75 if throw == 4 else 0.5
    duty = high_fraction(t, v["out"], level, start, stop)
    rows.append(check(case, "SW5, доля высокого уровня", fmt(duty),
                      fmt(target_duty), np.array_equal(high, expected_high)
                      and abs(duty - target_duty) < 0.005))
    rows.append(check(case, "SW5, минимум / максимум / среднее, В",
                      " / ".join(fmt(x) for x in (out.minimum, out.peak, out.mean)),
                      "размах и постоянное смещение при RV15 на максимуме", kind=APPROX))
    slider_error = np.max(np.abs(np.interp(mid, t, v["wiper"]) - vout))
    rows.append(check(case, "RV15, разница P65 и SW5.3 на полках, В", fmt(slider_error),
                      "меньше 1 мВ на максимуме", slider_error < 0.001))
    if throw == 4:
        masks = (q2 & ~q4, ~q2 & q4, q2 & q4)
        levels = [float(np.median(vout[mask])) if np.any(mask) else float("nan")
                  for mask in masks]
        rows.append(check(case, "SW5, D38 / D39 / оба, В", " / ".join(map(fmt, levels)),
                          "две ветви проводят, вместе дают более высокий уровень",
                          all(level > supply * 0.25 for level in levels[:2])
                          and levels[2] > max(levels[:2])))
    else:
        low = float(np.median(vout[~expected_high])) if np.any(~expected_high) else float("nan")
        high = float(np.median(vout[expected_high])) if np.any(expected_high) else float("nan")
        rows.append(check(case, "SW5, полки меандра, В", f"{fmt(low)} / {fmt(high)}",
                          "низкая около нуля, высокая между половиной VDD и VDD",
                          abs(low) < 0.03 and center < high <= supply))
    return rows


def sensitivity(board):
    rate = 220
    nominal_value = spice_value(board.part("R183", "control").value)
    nominal_kohm = float(nominal_value.removesuffix("k"))
    rows = []
    for factor in (0.5, 1, 2):
        kohm = factor * nominal_kohm
        variant = modified_control(board, "R183", value=f"{kohm:g}k")
        observed = []
        for high in (3, 4, 4.5, 5, 5.5, 6, 8, 10):
            case = f"trigger_{kohm:g}k_{high:g}v"
            t, v = simulate(variant, case, high=high)
            start, stop = 12 / rate, 36 / rate
            ck = meas.stats(t, v["clock"], start, stop)
            base = meas.stats(t, v["base"], start, stop)
            f2 = meas.frequency(t, v["div2"], level=7, start=start, stop=stop)
            f4 = meas.frequency(t, v["div4"], level=7, start=start, stop=stop)
            works = matches(f2, rate / 2) and matches(f4, rate / 4)
            observed.append((high, works))
            rows.append(check(case, "Q41 Bmax / Cmin / Cmax, В", " / ".join(
                fmt(x) for x in (base.peak, ck.minimum, ck.peak)),
                "порог CLK модели 7 В", kind=APPROX))
            rows.append(check(case, "÷2 / ÷4, Гц", f"{fmt(f2)} / {fmt(f4)}",
                              "деление есть" if works else "деления нет", kind=APPROX))
        first = next((i for i, (_, works) in enumerate(observed) if works), None)
        span = "выше диапазона прогона"
        if first is not None:
            high = observed[first][0]
            span = f"{observed[first - 1][0]:g}–{high:g}" if first else f"≤{high:g}"
        label = f"R183 {kohm:g} кОм"
        rows.append(check(label, "переход к устойчивому делению, VCO В",
                          span, "граница на сетке амплитуд", kind=APPROX))
        if factor == 1:
            low_works, high_works = observed[0][1], observed[-1][1]
            rows.append(check(label, "амплитуда влияет на Q41",
                              f"3 В: {'есть' if low_works else 'нет'}, "
                              f"10 В: {'есть' if high_works else 'нет'}",
                              "при 3 В деления нет, при 10 В есть", not low_works and high_works))
    return rows


def decoupling(board):
    t, v = simulate(board, "rail_ripple", ripple=True)
    rows = []
    for ref, key in (("C63", "rail5"), ("C64", "rail14")):
        cap = float(spice_value(board.part(ref, "control").value).removesuffix("u")) * 1e-6
        expected = 0.2 * tanh(1 / (4 * 5000 * 100 * cap))
        rail = meas.stats(t, v[key], 0.008, 0.012)
        rows.append(check("rail_ripple", f"{ref}, пульсация шины, Вpp",
                          fmt(rail.peak_to_peak), f"около {fmt(expected)} при входе 0.2 Вpp",
                          abs(rail.peak_to_peak / expected - 1) < 0.04))

    t, v = simulate(board, "output_coupling", rate=110, coupling=True)
    before = meas.stats(t, v["mix"], 8, 8.8)
    after = meas.stats(t, v["vcf_in"], 8, 8.8)
    rows.append(check("output_coupling", "C45, среднее до / после, В",
                      f"{fmt(before.mean)} / {fmt(after.mean)}",
                      "выходная сторона возвращается к +5 В через R115",
                      before.mean > 0.1 and abs(after.mean - 5) < 0.002))
    rows.append(check("output_coupling", "C45, размах до / после, В",
                      f"{fmt(before.peak_to_peak)} / {fmt(after.peak_to_peak)}",
                      "AC достигает обеих сторон C45",
                      min(before.peak_to_peak, after.peak_to_peak) > 0.003))
    return rows


def negative_control(board):
    pinmap = dict(board.part("U17", "control").pins)
    pinmap["3"] = pinmap["7"]
    broken = modified_control(board, "U17", pins=pinmap)
    case = "negative_u17a_clock"
    rows = nominal_checks(case, simulate(broken, case, throw=2), 220, 2, 14)
    metrics = ("CLK Q41, Гц", "÷2 U17.13, Гц", "÷4 U17.1, Гц",
               "SW5, основная частота, Гц", "SW5, доля высокого уровня")
    result = {row.metric: row for row in rows}
    checks = [result[key] for key in metrics[:2]]
    for key in metrics[2:]:
        row = result[key]
        checks.append(replace(row, status="обнаружено" if row.status == "нет" else "нет"))
    return checks


def save(rows):
    results = HERE / "results"
    results.mkdir(exist_ok=True)
    with (results / "sub.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(Check.__dataclass_fields__)
        writer.writerows(astuple(row) for row in rows)
    title = ("# Результаты sub\n\n"
             "Схема Roland задаёт октавы и формы. Паспортных уровней и порогов для узла нет. "
             "«Обнаружено» означает, что отрицательный контроль выявил внесённый разрыв.\n\n")
    header = ("| Прогон | Основание | Измерение | Получено | Ожидание | Итог |\n"
              "| --- | --- | --- | --- | --- | --- |\n")
    body = "".join("| " + " | ".join(astuple(row)) + " |\n" for row in rows)
    (results / "sub.md").write_text(title + header + body, encoding="utf-8")


def run():
    board = Board.load()
    verify(board)
    WORK.mkdir(exist_ok=True)
    rows = []
    curves = {}
    for supply in (14, 5):
        for rate in (110, 220, 440):
            for throw in MODES:
                case = f"vdd{supply}_{rate}hz_sw{throw}"
                trace = simulate(board, case, rate=rate, throw=throw, supply=supply)
                rows.extend(nominal_checks(case, trace, rate, throw, supply))
                if supply == 14 and rate == 220:
                    t, v = trace
                    start, stop = 12 / rate, 20 / rate
                    x, y = meas.window(t, v["out"], start, stop)
                    curves[MODES[throw]] = ((x - start) * 1e3, y)
    case = "saw_220hz"
    rows.extend(nominal_checks(case, simulate(board, case, shape="saw"), 220, 4, 14,
                               square=False))
    rows.extend(sensitivity(board))
    rows.extend(decoupling(board))

    controls = negative_control(board)
    rows.extend(controls)
    save(rows)
    plot.chart(HERE / "plots/sub.svg", curves, title="SH-101 SUB — выход SW5 при VCO 220 Гц",
               xlabel="Время, мс", ylabel="Напряжение, В")
    failed = [row for row in rows if row.status == "нет"]
    for row in failed:
        print(f"FAIL {row.case}: {row.metric} = {row.actual}, expected {row.expected}")
    for row in controls:
        print(f"Negative control: {row.metric} = {row.actual}, expected {row.expected} ({row.status})")
    print(f"{len(rows)} result rows, {len(failed)} failed checks; results/sub.md")
    return int(bool(failed))


if __name__ == "__main__":
    try:
        code = run()
    except (SystemExit, ngrun.NgspiceError, OSError, ValueError, KeyError, ParseError,
            subprocess.SubprocessError) as error:
        print(f"Не удалось проверить sub: {error}", file=sys.stderr)
        code = 2
    sys.exit(code)
