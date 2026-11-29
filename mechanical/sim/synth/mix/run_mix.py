#!/usr/bin/env python3
"""Run the SH-101 mixer, selector and PWM checks in ngspice."""

import csv
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

# Imports must leave the shared simulation directory read-only.
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "common"))

import numpy as np
from synthsim import Board, meas, ngrun, plot
from synthsim.netlist import CONTROL_XML, SYNTH_XML

from bench import (
    CHANNELS, CONTROL, PWM_LABELS, ROTARY_LABELS, SYNTH, audio_deck,
    input_load, nominal, pilot_gain, pwm_deck, switch_deck,
)

WORK = HERE / "work"
START = .04
STOP = .12
QUAL = "качественно"
NOM = "качественно / по номиналам XML"
ROLAND = "по цифре Roland"
ORDER = "порядок величины"


class Results:
    headings = ("Проверка", "Сверка", "Результат", "Измерено", "Ожидание")

    def __init__(self):
        self.rows = []

    def add(self, name, kind, passed, observed, expected):
        status = "INFO" if passed is None else "PASS" if passed else "FAIL"
        self.rows.append((name, kind, status, observed, expected))
        if status == "FAIL":
            print(f"FAIL {name}: {observed} vs {expected}")

    def write(self):
        folder = HERE / "results"
        folder.mkdir(exist_ok=True)
        with (folder / "mix.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(self.headings)
            writer.writerows(self.rows)
        table = ["# SH-101 mix", "", "| " + " | ".join(self.headings) + " |",
                 "| " + " | ".join("---" for _ in self.headings) + " |"]
        table.extend("| " + " | ".join(row) + " |" for row in self.rows)
        (folder / "mix.md").write_text("\n".join(table) + "\n", encoding="utf-8")
        return any(row[2] == "FAIL" for row in self.rows)


def run(deck, name, nodes, step=20e-6, stop=STOP, currents=()):
    return ngrun.run(deck.write(WORK / f"{name}.cir"), tran=(step, stop),
                     vectors=[*(f"v({node})" for node in dict.fromkeys(nodes)), *currents],
                     work_dir=WORK)


def voltage(board, ref, pin, side=SYNTH):
    return board.net_of(ref, pin, side)


def pp(wave, node, start=START, stop=STOP):
    return meas.stats(wave.time, wave.v(node), start, stop).peak_to_peak


def pilot_amplitudes(wave, out):
    samples = (wave.time >= START) & (wave.time < STOP)
    t = wave.time[samples]
    basis = [np.ones_like(t)]
    for _, _, _, frequency, _, _ in CHANNELS:
        angle = 2 * np.pi * frequency * t
        basis.extend([np.sin(angle), np.cos(angle)])
    fit = np.linalg.lstsq(np.column_stack(basis), wave.v(out)[samples],
                          rcond=None)[0]
    return np.hypot(fit[1::2], fit[2::2])


def db(ratio):
    return 20 * np.log10(max(ratio, 1e-15))


def test_pilots(board, results):
    corners = list(product((0, 1), repeat=4))
    half = [tuple(.5 if index == channel else 0 for index in range(4)) for channel in range(4)]
    out = voltage(board, "U14", 2)
    for positions in (*corners, *half, (.5, .5, .5, .5)):
        label = "".join(str(int(pos * 2)) for pos in positions)
        wave = run(audio_deck(board, positions, "tones", STOP), f"pilots_{label}", [out])
        amplitudes = pilot_amplitudes(wave, out)
        for index, (name, _, _, _, _, peak) in enumerate(CHANNELS):
            expected = abs(pilot_gain(board, positions, index))
            actual = amplitudes[index] / peak
            acceptable = abs(actual - expected) <= max(.025 * expected, 1e-7)
            results.add(f"{name}, упоры {label}", NOM, acceptable,
                        f"{actual:.7f} В/В; {db(actual):.2f} дБ",
                        f"{expected:.7f} В/В; {db(expected):.2f} дБ" if expected else "≤ 0,1 мкВ/В")


def linear_audio(board, wave, wipers):
    """Apply the independent linear R-C combination to the measured wipers."""
    r = [nominal(board, channel[2]) for channel in CHANNELS]
    conductance = 1 / np.array(r)
    req = 1 / sum(conductance)
    load = input_load(board)
    tau = (req + load) * nominal(board, "C45")
    signal = req * (conductance @ np.array([wave.v(node) for node in wipers]))
    delta_t = np.diff(wave.time)
    change = np.diff(signal)
    weight = -np.expm1(-delta_t / tau)
    highpass = np.zeros_like(signal)
    for index, (a, drive) in enumerate(zip(weight, change * weight * tau / delta_t), 1):
        highpass[index] = (1 - a) * highpass[index - 1] + drive
    return 5 + highpass * load / (req + load)


def test_clipping_and_tracking(board, results):
    out = voltage(board, "U14", 2)
    limiter = voltage(board, "D30", 2)
    noise = voltage(board, "RV16", 3, CONTROL)
    wipers = [voltage(board, ref, 2, CONTROL) for _, ref, _, _, _, _ in CHANNELS]
    vcf_cv = voltage(board, "U18", 7, CONTROL)
    maximum = (1,) * 4
    nodes = [out, noise, limiter, *wipers, vcf_cv]
    for kind, tracking in (("waveforms", 0), ("corners", 1)):
        wave = run(audio_deck(board, maximum, kind, STOP, tracking),
                   f"{kind}_kybd{tracking}", nodes, currents=("i(VVCOsum)",))
        linear = linear_audio(board, wave, wipers)
        window = wave.time >= START
        actual = wave.v(out)
        error = np.max(np.abs((actual - linear)[window]))
        peak = np.max(np.abs(actual[window] - 5))
        diode_peak = np.max(np.abs(wave.v(limiter)[window] - 5))
        results.add(f"Клиппинг U14.2, {kind}, KYBD {tracking}", QUAL,
                    error <= .01 * peak and diode_peak < .05,
                    f"{actual[window].min():.6f}…{actual[window].max():.6f} В; "
                    f"ошибка {1e6 * error:.2f} мкВ; на D30/D31 ≤ {1e3 * diode_peak:.3f} мВ",
                    "ошибка ≤ 1 % пика; на D30/D31 < 50 мВ")
        if kind == "waveforms":
            audio = wave
        else:
            stress = wave
    current_pp = np.ptp(stress["i(VVCOsum)"][stress.time >= START])
    sub_pp = pp(stress, wipers[2])
    results.add("Развязка SUB и входа высоты U13.15", QUAL, current_pp < 1e-9,
                f"RV15.2 {sub_pp:.4f} Вpp; через R104 {1e6 * current_pp:.3f} мкАpp",
                "переменная составляющая тока < 1 нАpp")
    cutoff_pp = pp(stress, vcf_cv)
    results.add("Развязка аудио и среза на P78 при KYBD=1", QUAL, cutoff_pp < .005,
                f"P78 {cutoff_pp:.6f} Вpp при изменении всех аудиовходов", "< 5 мВpp на выходе")
    t, n = meas.window(audio.time, audio.v(noise), START, STOP)
    n -= meas.stats(t, n).mean
    rms = np.sqrt(meas.stats(t, n**2).mean)
    results.add("Амплитуда заглушки шума P60", ORDER, None,
                f"{rms * 1e3:.1f} мВ RMS; {np.ptp(n) * 1e3:.0f} мВpp",
                "модель noise: около 47 мВ RMS и 369 мВpp в своём окне")
    return audio, stress


def test_kybd(board, results):
    kcv = voltage(board, "P73", 1)
    vcf_cv = voltage(board, "U18", 7, CONTROL)
    qbase = voltage(board, "Q42", 3, CONTROL)
    qemit = voltage(board, "Q42", 1, CONTROL)
    inverting = voltage(board, "U18", 6, CONTROL)
    measurements = []
    for position in (0, 1):
        deck = audio_deck(board, (0,) * 4, "tones", STOP, position, sweep_kcv=True)
        wave = run(deck, f"kcv_{position}", [kcv, vcf_cv, qbase, qemit, inverting])
        changes = [meas.at(wave.time, wave.v(node), .11) - meas.at(wave.time, wave.v(node), START)
                   for node in (vcf_cv, qbase, qemit)]
        measurements.append(changes)
    off, on = measurements
    feedback_ratio = nominal(board, "R192", CONTROL) / nominal(board, "R193", CONTROL)
    r21 = nominal(board, "RV21", CONTROL)
    unloaded_base = 4 * r21 / (r21 + .5 * nominal(board, "RV8"))
    bias = meas.stats(wave.time, wave.v(inverting), START, STOP).mean
    results.add("P73 → RV8 → RV21 → Q42 → U18B", QUAL,
                abs(off[0]) < .005 and abs(on[1] - unloaded_base) < .05
                and abs(on[2] - on[1]) < .05
                and abs(on[0] + feedback_ratio * on[2]) < .015 and abs(bias - 5) < .015,
                f"ΔP78 {off[0]:+.4f} / {on[0]:+.4f} В при KYBD 0 / 1; "
                f"ΔQ42.B {on[1]:+.4f} В; ΔQ42.E {on[2]:+.4f} В; U18.6 {bias:.4f} В",
                f"P73 +4 В; база ≈ {unloaded_base:.3f} В без тока базы; "
                f"ΔP78/ΔQ42.E ≈ −{feedback_ratio:.3f}")
    return wave


def test_selectors(board, results):
    inp = voltage(board, "U18", 3, CONTROL)
    buf = voltage(board, "U18", 1, CONTROL)
    s2_pullup = voltage(board, "R169", 2, CONTROL)
    pads = [board.pad_joins[pad] for pad in ("P44", "P45", "P46")]
    contact_pairs = ("1↔5 / 10↔9", "1↔4 / 10↔8", "1↔3 / 10↔7", "1↔2 / 10↔6")
    r188 = nominal(board, "R188", CONTROL)
    selected = ((8, nominal(board, "R170", CONTROL)), (3, nominal(board, "R31")),
                (2, nominal(board, "R175", CONTROL)))
    expected_mean = [(source / series + 5 / r188) / (1 / series + 1 / r188)
                     for source, series in selected]
    r172, r173, r174 = [nominal(board, ref, CONTROL) for ref in ("R172", "R173", "R174")]
    b = (5 / r173 + 5 / (r172 + r188)) / (1 / r173 + 1 / r174 + 1 / (r172 + r188))
    expected_mean.append((b * r188 + 5 * r172) / (r188 + r172))
    r169 = nominal(board, "R169", CONTROL)
    r31 = nominal(board, "R31")
    s2_pulled = (3 / r31 + 5 / r169) / (1 / r31 + 1 / r169)
    for index in range(4):
        wave = run(switch_deck(board, index + 1, index + 1), f"selectors_{index + 1}",
                   [inp, buf, s2_pullup, *pads], step=40e-6)
        contact = contact_pairs[index]
        mean = meas.stats(wave.time, wave.v(inp), START, STOP).mean
        buffer_error = np.max(np.abs(wave.v(buf) - wave.v(inp)))
        noise = pp(wave, inp)
        pullup = meas.at(wave.time, wave.v(s2_pullup), STOP)
        pullup_expected = 5 if index == 1 else s2_pulled
        results.add(f"S2 {ROTARY_LABELS['S2'][index]}", QUAL,
                    abs(mean - expected_mean[index]) < .03 and buffer_error < .03
                    and abs(pullup - pullup_expected) < .01
                    and (noise > 1.8 if index == 3 else noise < .001),
                    f"{contact}; U18.3 {mean:.4f} В DC / {noise:.4f} Вpp; "
                    f"Δ U18.1–U18.3 {buffer_error * 1e3:.2f} мВ; R169.2 {pullup:.3f} В",
                    f"{expected_mean[index]:.4f} В DC; повторитель; R169.2 {pullup_expected:.3f} В; "
                    + ("проходит пилот шума" if index == 3 else "пилот шума подавлен"))
        p44, p45, common = (meas.at(wave.time, wave.v(node), STOP) for node in pads)
        expected_closed = ((True, True), (True, False), (False, True), (False, False))[index]
        actual_closed = (abs(p44 - common) < .001, abs(p45 - common) < .001)
        active = ", ".join(pad for pad, closed in zip(("P44", "P45"), expected_closed) if closed)
        results.add(f"S3 {ROTARY_LABELS['S3'][index]}", QUAL,
                    actual_closed == expected_closed and common < .2
                    and all(closed or value > 3 for closed, value in zip(actual_closed, (p44, p45))),
                    f"{contact}; P44/P45/P46 {p44:.3f}/{p45:.3f}/{common:.3f} В",
                    f"на P46 замкнуты {active or '0 входов'}")


def test_pwm(board, results):
    base = voltage(board, "Q25", 3)
    emitter = voltage(board, "Q25", 1)
    pwm = voltage(board, "U13", 5)
    ratio = ((nominal(board, "R94") + .5 * nominal(board, "RV4")) /
             (nominal(board, "R94") + .5 * nominal(board, "RV4") + nominal(board, "R96")))
    for position, label in enumerate(PWM_LABELS, 1):
        for depth in (0, 1):
            wave = run(pwm_deck(board, position, depth), f"pwm_{label}_{depth}",
                       [base, emitter, pwm], step=40e-6)
            times = (.015, .05, .11)
            levels = np.array([meas.at(wave.time, wave.v(pwm), t) for t in times])
            sources = np.array([meas.at(wave.time, wave.v(emitter), t) for t in times])
            base_levels = np.array([meas.at(wave.time, wave.v(base), t) for t in times])
            expected_active = (label == "LFO" and depth, label == "ENV" and depth)
            delta = np.diff(levels)
            passed = all(change > .15 if active else abs(change) < .008
                         for change, active in zip(delta, expected_active))
            passed &= np.max(np.abs(levels - sources * ratio)) < .002
            if label == "MAN":
                passed &= 3.5 < levels[-1] < 5 if depth else 2 < levels[-1] < 3
            results.add(f"SW4 {label}, RV12={depth}", QUAL, passed,
                        f"P59 {' / '.join(f'{v:.3f}' for v in base_levels)} В; "
                        f"U13.5 {' / '.join(f'{v:.3f}' for v in levels)} В",
                        f"Δ от LFO/ENV {' / '.join('есть' if x else '< 8 мВ' for x in expected_active)}; "
                        "делитель R96 и (R94 + RV4)")
    results.add("Скважность импульса VCO", ROLAND, None, "измерено только напряжение U13.5",
                "50 % → 0 %; настройка 1:1 относится к модели CEM3340")


def negative_control(board, results):
    tree = ET.parse(SYNTH_XML)
    value = tree.find("./components/comp[@ref='R109']/value")
    value.text = "1M5"
    altered = WORK / "negative-synth.xml"
    tree.write(altered, encoding="utf-8", xml_declaration=True)
    mutant = Board.load(synth_path=altered, control_path=CONTROL_XML)
    out = voltage(mutant, "U14", 2)
    positions = (1,) * 4
    wave = run(audio_deck(mutant, positions, "tones", STOP), "negative_r109", [out])
    actual = pilot_amplitudes(wave, out)[3] / CHANNELS[3][5]
    expected = abs(pilot_gain(board, positions, 3))
    rejected = abs(actual - expected) > .025 * expected
    results.add("Отрицательный контроль R109 150k → 1M5", NOM, rejected,
                f"NOISE {db(actual):.2f} дБ; проверка {'отклонила' if rejected else 'приняла'} подмену",
                f"{db(expected):.2f} дБ, допуск 2,5 % по В/В")


def make_plot(board, audio, stress, kybd):
    time = np.linspace(.045, .073, 1200)
    out = voltage(board, "U14", 2)
    cutoff = voltage(board, "U18", 7, CONTROL)

    folder = HERE / "plots"
    plot.chart(folder / "mix.svg", {
        "Четыре источника": (time * 1e3, (np.interp(time, audio.time, audio.v(out)) - 5) * 1e3),
        "Синхронные максимумы": (time * 1e3, (np.interp(time, stress.time, stress.v(out)) - 5) * 1e3),
    }, title="Все уровни на максимуме — вход VCF", xlabel="Время, мс", ylabel="U14.2 − 5 В, мВ")
    kcv = voltage(board, "P73", 1)
    t = kybd.time[::4] * 1e3
    plot.chart(folder / "mix_cv.svg", {
        "P73 (CV с бендера)": (t, kybd.v(kcv)[::4]),
        "P78 (выход U18B)": (t, kybd.v(cutoff)[::4]),
    }, title="Управление срезом при KYBD = 100 %", xlabel="Время, мс", ylabel="Напряжение, В")


def main():
    WORK.mkdir(exist_ok=True)
    board = Board.load()
    tables = json.loads((HERE / "expected_parts.json").read_text(encoding="utf-8"))
    for side, table in tables.items():
        board.expect(table, board=side)
    results = Results()
    results.add("Сверка XML", NOM, True, f"{sum(map(len, tables.values()))} деталей и площадок",
                "совпадение номиналов и всех XML-выводов")
    test_pilots(board, results)
    audio, stress = test_clipping_and_tracking(board, results)
    kybd = test_kybd(board, results)
    test_selectors(board, results)
    test_pwm(board, results)
    negative_control(board, results)
    failed = results.write()
    make_plot(board, audio, stress, kybd)
    print(f"mix: {len(results.rows)} строк; {'есть FAIL' if failed else 'все проверки прошли'}")
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, ET.ParseError, ngrun.NgspiceError,
            subprocess.SubprocessError, SystemExit) as error:
        if isinstance(error, SystemExit) and isinstance(error.code, int):
            raise
        print(error, file=sys.stderr)
        sys.exit(2)
