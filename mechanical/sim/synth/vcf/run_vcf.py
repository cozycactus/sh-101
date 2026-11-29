#!/usr/bin/env python3
"""Exercise the XML-derived SH-101 filter using ngspice batch analyses."""

import csv
from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
sys.path.insert(0, str(HERE.parent / "common"))

import numpy as np
from synthsim import Board, Deck, meas, ngrun, plot
from synthsim.deck import spice_value


SYNTH = "synth"
CONTROL = "control"
REF = "+5V"
GROUND = "GNDPWR"
F4 = 2 + 5 / 12
A4 = 2 + 9 / 12
F5 = F4 + 1
FREQUENCY_MIN = 10
FREQUENCY_MAX = 20_000


@dataclass(frozen=True)
class Settings:
    freq: float = 0.5
    res: float = 0.0
    kbd: float = 0.0
    width: float = 0.5
    pitch: float = A4
    env_depth: float = 0.0
    env: float = 5.0
    mod_depth: float = 0.0
    lfo: float = 5.0
    bender: float = 5.0
    bender_lfo: float = 5.0
    th_ohms: float = 1_000


def validated_board():
    board = Board.load()
    expected = json.loads((HERE / "expected_parts.json").read_text())
    for name, entries in expected.items():
        try:
            board.expect(entries, board=name)
        except SystemExit as error:
            raise ValueError(str(error)) from None
    return board


def n(board, ref, pin, side=SYNTH):
    return board.net_of(ref, pin, board=side)


def with_value(board, ref, value):
    """Return a new Board for a deliberate fault without writing an XML export."""
    parts = {side: {part.ref: part for part in board.parts(board=side)}
             for side in (SYNTH, CONTROL)}
    parts[SYNTH][ref] = replace(parts[SYNTH][ref], value=value)
    nets = {side: {net for part in items.values() for net in part.pins.values()}
            for side, items in parts.items()}
    return Board(parts, nets)


def make_deck(board, name, settings, *, seed=False):
    deck = Deck(board, f"SH-101 VCF: {name}")
    deck.include(HERE / "model/ir3109_beh.lib")
    deck.include(HERE / "model/sdt1000_beh.lib")
    deck.directive(".temp 25")
    deck.add_subckt("U14", "IR3109_BEH", SYNTH,
                   reason="generic BJT exponential control and four current-driven OTAs")
    th_model = "SDT1000_BEH"
    if settings.th_ohms != 1_000:
        th_model = "TH1_SENSITIVITY"
        deck.directive(f".subckt {th_model} p1 p2\n"
                       f"Xth p1 p2 SDT1000_BEH rth={settings.th_ohms:g}\n"
                       f".ends {th_model}")
    deck.add_subckt("TH1", th_model, SYNTH, reason="fixed-temperature TH1 resistance")
    deck.add([*(f"R{i}" for i in range(109, 138) if i not in (133, 134)),
              *(f"C{i}" for i in range(45, 55)), "R139", "Q26", "Q27", "D30", "D31"], SYNTH)
    deck.add_part("RV8", SYNTH, position=settings.width)
    deck.add("U18 C64 Q42 R184 R185 R186 R187 R188 R189 R191 R192 R193 R195",
             CONTROL)
    for ref, pos in {"RV11": 0, "RV13": 1, "RV14": 0, "RV15": 0, "RV16": 0,
                     "RV17": settings.freq, "RV18": settings.res,
                     "RV19": settings.env_depth, "RV20": settings.mod_depth,
                     "RV21": settings.kbd}.items():
        deck.add_part(ref, CONTROL, position=pos)

    deck.stub_v("gnd", GROUND, "0", 0, reason="SPICE ground reference")
    for supply in (5, 9, 14, 15):
        deck.stub_v(f"supply{supply}", f"+{supply}V", GROUND, supply,
                    reason="ideal board supply")
    boundaries = (
        ("pitch", n(board, "RV8", 1), settings.pitch, "post-portamento KCV at P73"),
        ("env", board.pad_joins["P85"], settings.env, "envelope generator at P85"),
        ("lfo", board.pad_joins["P11"], settings.lfo, "LFO level at P11"),
        ("bender", board.pad_joins["P63"], settings.bender, "bender VCF input at P70/P63"),
        ("benderlfo", board.pad_joins["P64"], settings.bender_lfo, "bender LFO at P71/P64"),
        ("pulse", n(board, "RV14", 3, CONTROL), 5, "inactive pulse audio source"),
        ("sub", n(board, "RV15", 3, CONTROL), 0, "inactive sub audio source"),
        ("noise", n(board, "RV16", 3, CONTROL), 5, "inactive noise audio source"),
    )
    for label, terminal, value, reason in boundaries:
        deck.stub_v(label, terminal, GROUND, value, reason=reason)
    deck.stub_v("s2_triangle", n(board, "S2", 10, CONTROL),
                n(board, "S2", 8, CONTROL), 0, reason="S2 LFO contact 8–10")
    saw = n(board, "RV13", 3, CONTROL)
    if seed:
        deck.stub_pwl("saw", saw, GROUND,
                      ((0, 5), (.001, 5), (.00101, 5.1), (.00111, 5.1), (.00112, 5)),
                      reason="100 mV startup impulse at saw source, then zero AC drive")
    else:
        deck.directive(f"* Stub: ideal upstream saw source, 5 V DC and 1 V AC\n"
                       f"Vsaw {saw} {GROUND} DC 5 AC 1")
    return deck.write(WORK / f"{name}.cir")


def run_points(path, vectors, *, ac=False):
    """Run OP or AC; ngspice wrdata yields one scale and real[/imag] per vector."""
    output = path.with_suffix(".dat")
    log = path.with_suffix(".log")
    batch = path.with_name(f"{path.stem}.batch.cir")
    lines = path.read_text().splitlines()
    commands = [".control", "set wr_singlescale", "set numdgt=15",
                "ac dec 100 0.001 4e6" if ac else "op",
                f"wrdata {output.name} {' '.join(vectors)}", "quit", ".endc", ".end"]
    batch.write_text("\n".join([*lines[:-1], *commands, ""]))
    output.unlink(missing_ok=True)
    with log.open("w") as log_file:
        result = subprocess.run([str(ngrun.HOMEBREW_NGSPICE), "-n", "-b", batch.name],
                                cwd=WORK, stdout=log_file, stderr=subprocess.STDOUT,
                                timeout=30, check=False)
    failure = re.search(r"^(?:\s*(?:error|fatal|panic)\b)|simulation aborted",
                        log.read_text(errors="replace"), re.MULTILINE | re.IGNORECASE)
    if result.returncode or failure or not output.is_file():
        raise ngrun.NgspiceError(f"{path.name}: see {log}")
    data = np.loadtxt(output, ndmin=2)
    if not np.isfinite(data).all() or data.shape[1] != 1 + len(vectors) * (2 if ac else 1):
        raise ValueError(f"{output}: invalid data")
    if not ac:
        if len(data) != 1:
            raise ValueError(f"{output}: expected exactly one OP row")
        return dict(zip(vectors, data[0, 1:]))
    f = data[:, 0]
    if (len(f) < 900 or not np.all(np.diff(f) > 0)
            or not math.isclose(f[0], .001) or f[-1] < 3.9e6):
        raise ValueError(f"{output}: incomplete AC sweep")
    return f, dict(zip(vectors, (data[:, 1::2] + 1j * data[:, 2::2]).T))


def voltage(node):
    return f"v({node})"


def pin_voltage(board, ref, pin, side=SYNTH):
    return voltage(n(board, ref, pin, side))


IBIAS = "v(xu14.ibias)"


def passive_value(board, ref, side=SYNTH):
    nominal = spice_value(board.part(ref, side).value)
    suffix = re.fullmatch(r"([0-9.]+)(Meg|[kunp]?)", nominal)
    if suffix is None:
        raise ValueError(f"{ref}: unsupported measurement nominal {nominal}")
    multipliers = {"": 1, "k": 1e3, "Meg": 1e6, "u": 1e-6, "n": 1e-9, "p": 1e-12}
    return float(suffix[1]) * multipliers[suffix[2]]


def point(board, name, settings):
    probes = (
        ("u18_out_v", "control", "U18", 7),
        ("u18_sum_v", "control", "U18", 6),
        ("freq_w_v", "control", "RV17", 2),
        ("env_w_v", "control", "RV19", 2),
        ("mod_w_v", "control", "RV20", 2),
        ("kbd_w_v", "control", "RV21", 2),
        ("q42_e_v", "control", "Q42", 1),
        ("r128_junction_v", "synth", "R128", 1),
        ("th_upper_v", "synth", "TH1", 1),
        ("pin9_v", "synth", "U14", 9),
        ("pin15_v", "synth", "U14", 15),
        ("q26_e_v", "synth", "Q26", 1),
        ("q26_c_v", "synth", "Q26", 2),
        ("q27_e_v", "synth", "Q27", 1),
        ("q27_c_v", "synth", "Q27", 2),
    )
    named = {label: pin_voltage(board, ref, pin, side) for label, side, ref, pin in probes}
    refs = {SYNTH: "R125 R126 R127 R128", CONTROL: "R184 R185 R186 R187 R189 R191 R192 R193"}
    resistors = {}
    for side, group in refs.items():
        for ref in group.split():
            first, second = (pin_voltage(board, ref, pin, side) for pin in (1, 2))
            resistance = passive_value(board, ref, side)
            resistors[f"{ref.lower()}_ua"] = (first, second, resistance)
    vectors = dict.fromkeys([*named.values(), IBIAS,
                             *(probe for first, second, _ in resistors.values()
                               for probe in (first, second))])
    values = run_points(make_deck(board, name, settings), vectors)
    row = {key: values[vector] for key, vector in named.items()}
    row["ota_ua"] = values[IBIAS] * 1e6
    row["th1_ua"] = (row["th_upper_v"] - row["pin9_v"]) / settings.th_ohms * 1e6
    for key, (first, second, resistance) in resistors.items():
        row[key] = (values[first] - values[second]) / resistance * 1e6
    return row


def db(ratio):
    return 20 * np.log10(np.maximum(np.abs(ratio), 1e-150))


def db_at(frequency, gain_db, target):
    if not frequency[0] <= target <= frequency[-1]:
        raise ValueError(f"{target:g} Hz falls outside AC sweep")
    return float(np.interp(math.log10(target), np.log10(frequency), gain_db))


def falling_cutoff(frequency, gain_db, reference_index):
    target = gain_db[reference_index] - 10 * math.log10(2)
    candidates = np.flatnonzero(gain_db[reference_index + 1:] <= target)
    if not len(candidates):
        raise ValueError("the AC sweep never reaches the falling -3 dB point")
    stop = reference_index + candidates[0] + 1
    f = np.interp(target, gain_db[stop - 1:stop + 1][::-1],
                  np.log10(frequency[stop - 1:stop + 1][::-1]))
    return float(10**f)


def response(board, name, settings):
    out = pin_voltage(board, "U14", 15)
    in1 = pin_voltage(board, "U14", 2)
    audio_sum = pin_voltage(board, "C45", 1)
    diodes = pin_voltage(board, "R113", 1)
    to_vca = pin_voltage(board, "C53", 2)
    stage1 = pin_voltage(board, "U14", 4)
    stage2 = pin_voltage(board, "U14", 7)
    frequency, values = run_points(make_deck(board, name, settings),
                                   (out, in1, audio_sum, diodes, to_vca, stage1, stage2), ac=True)
    c45, r113, r114 = (passive_value(board, ref) for ref in ("C45", "R113", "R114"))
    # Refer the two AC currents entering U14.2 to its own 68k feedback arm.
    # This removes external coupling and the global loop from the LP measurement.
    i_audio = 2j * np.pi * frequency * c45 * (values[audio_sum] - values[in1])
    i_res = (values[diodes] - values[in1]) / r113
    core = db(values[out] / ((i_audio + i_res) * r114))
    audio = db(values[to_vca])
    pole2 = db(values[stage2] / values[stage1])
    peak = int(np.argmax(audio))
    return frequency, core, audio, {
        "cutoff_hz": falling_cutoff(frequency, core, 0),
        "pole2_hz": falling_cutoff(frequency, pole2, 0),
        "audio_peak_hz": frequency[peak],
        "audio_peak_db": audio[peak],
        "audio_upper_hz": falling_cutoff(frequency, audio, peak),
        "audio_0p1_db": db_at(frequency, audio, .1),
        "pin15_0p1_db": db_at(frequency, db(values[out]), .1),
        "pin15_10_db": db_at(frequency, db(values[out]), 10),
        "audio_1_db": db_at(frequency, audio, 1),
        "audio_10_db": db_at(frequency, audio, 10),
        "audio_100_db": db_at(frequency, audio, 100),
    }


def oscillation(board, name, settings, duration=.08):
    out = n(board, "U14", 15)
    vca = n(board, "C53", 2)
    path = make_deck(board, name, settings, seed=True)
    wave = ngrun.run(path, tran=(5e-6, duration), vectors=[voltage(out), voltage(vca)],
                     work_dir=WORK)
    signal = wave.v(out)
    late = meas.stats(wave.time, signal, duration * .8, duration)
    earlier = meas.stats(wave.time, signal, duration * .6, duration * .8)
    frequency = meas.frequency(wave.time, signal, level=late.mean, start=duration * .8)
    sustained = (late.peak_to_peak > .01 and frequency is not None
                 and earlier.peak_to_peak > 0
                 and .9 <= late.peak_to_peak / earlier.peak_to_peak <= 1.1)
    return wave, {"sustained": sustained, "osc_hz": frequency if sustained else None,
                  "osc_vpp": late.peak_to_peak, "osc_previous_vpp": earlier.peak_to_peak}


@dataclass(frozen=True)
class Check:
    label: str
    category: str
    actual: float
    unit: str
    target: str
    passed: bool | None


def bisect_setting(function, target, lower=0.0, upper=1.0, iterations=12):
    """Locate a target between tested electrical end stops without extrapolating."""
    lo, hi = function(lower) - target, function(upper) - target
    if lo * hi > 0:
        return None
    if lo == 0 or hi == 0:
        return lower if lo == 0 else upper
    for _ in range(iterations):
        middle = (lower + upper) / 2
        value = function(middle) - target
        if lo * value <= 0:
            upper = middle
        else:
            lower, lo = middle, value
    return (lower + upper) / 2


def summarize(board):
    rows, checks = [], []

    def record(name, settings, values):
        rows.append({"case": name, **vars(settings), **values})
        return values

    def ac(name, settings):
        data = response(board, f"{name}_ac", settings)
        record(name, settings, {**point(board, f"{name}_op", settings), **data[3]})
        return data

    def check(label, category, value, unit, target, passed):
        result = Check(label, category, value, unit, target,
                       None if passed is None else bool(passed))
        checks.append(result)
        status = {True: "OK", False: "FAIL", None: "INFO"}[result.passed]
        print(f"{status}  {label}: {value:.6g} {unit} ({target})", flush=True)

    roland = "по цифре Roland"
    qualitative = "качественно"
    approximate = "порядок величины"
    ranges = [ac(name, Settings(freq=position)) for name, position in (
        ("freq_min", 0), ("freq_quarter", .25), ("freq_mid", .5),
        ("freq_three_quarters", .75), ("freq_max", 1))]
    min_hz, max_hz = (data[3]["cutoff_hz"] for data in (ranges[0], ranges[-1]))
    freq_positions = [data[3]["cutoff_hz"] for data in ranges]
    check("Нижний упор FREQ", roland, min_hz, "Гц", "10 Гц ±20 %",
          .8 * FREQUENCY_MIN <= min_hz <= 1.2 * FREQUENCY_MIN)
    check("Верхний упор FREQ", roland, max_hz, "Гц", "20 кГц ±20 %",
          .8 * FREQUENCY_MAX <= max_hz <= 1.2 * FREQUENCY_MAX)
    check("Монотонность FREQ", qualitative, min(np.diff(np.log2(freq_positions))), "окт",
          "каждый шаг вверх", all(np.diff(freq_positions) > 0))

    def cutoff_at(position):
        return response(board, "freq_10_search", Settings(freq=position))[3]["cutoff_hz"]

    freq_10 = bisect_setting(cutoff_at, FREQUENCY_MIN)
    if freq_10 is not None:
        ac("freq_10", Settings(freq=freq_10))

    for resistance in (500, 2_000):
        for name, pos in (("min", 0), ("max", 1)):
            ac(f"th_{resistance}_{name}", Settings(freq=pos, th_ohms=resistance))
    ac("freq_max_kbd_on", Settings(freq=1, kbd=1))

    midband = ac("audio_reference", Settings(freq=.85))
    x, core, _, reference = midband
    pole = reference["pole2_hz"]
    slope = db_at(x, core, pole * 16) - db_at(x, core, pole * 8)
    check("Спад НЧ-каскада", qualitative, slope, "дБ/окт", "−24 ±1 дБ/окт",
          -25 <= slope <= -23)
    low_shelf = reference["audio_0p1_db"] - reference["audio_10_db"]
    record("audio_metrics", Settings(freq=.85), {
        "slope_db_oct": slope, "audio_lf_loss_db": low_shelf,
        "pin15_lf_loss_db": reference["pin15_0p1_db"] - reference["pin15_10_db"],
    })
    check("Ослабление 0,1 Гц относительно 10 Гц", qualitative, low_shelf, "дБ",
          "ниже −6 дБ после C53", low_shelf < -6)

    pitch_reference = Settings(freq=.6, kbd=1)

    def track(settings, name, keep=False):
        if keep:
            low, high = (ac(f"{name}_{note}", replace(settings, pitch=cv))[3]["cutoff_hz"]
                         for note, cv in (("f4", F4), ("f5", F5)))
            return math.log2(high / low)
        low, high = (point(board, f"{name}_{note}", replace(settings, pitch=cv))["ota_ua"]
                     for note, cv in (("f4", F4), ("f5", F5)))
        return math.log2(high / low)

    for width in (0, .25, .5, .75, 1):
        config = replace(pitch_reference, width=width)
        tracking = track(config, f"width_{width:g}", keep=True)
        record(f"width_{width:g}", config, {"tracking_oct_per_v": tracking})

    width = bisect_setting(lambda pos: track(replace(pitch_reference, width=pos), "width_search"), 1)
    trim = replace(pitch_reference, width=width if width is not None else .5)

    def middle_pole(position):
        settings = replace(trim, freq=position)
        return response(board, "osc_search", settings)[3]["pole2_hz"]

    osc_freq_pos = bisect_setting(middle_pole, 1000)
    tune = replace(trim, freq=osc_freq_pos if osc_freq_pos is not None else .6)

    tracking_curve = []
    for follow in (0, .25, .5, .75, 1):
        config = replace(tune, kbd=follow)
        tracking = track(config, f"kbd_{follow:g}", keep=True)
        tracking_curve.append(tracking)
        record(f"kbd_{follow:g}", config, {"tracking_oct_per_v": tracking})
    check("Key Follow 0 %", roland, tracking_curve[0], "окт/В", "|отклонение| ≤0,02",
          abs(tracking_curve[0]) <= .02)
    check("Key Follow 100 % после RV8", roland, tracking_curve[-1], "окт/В", "1 ±0,02",
          width is not None and abs(tracking_curve[-1] - 1) <= .02)
    check("Ход Key Follow", qualitative, min(np.diff(tracking_curve)), "окт/В за шаг",
          "монотонный", min(np.diff(tracking_curve)) > 0)

    for name, changes, lo, hi in (
        ("env", "env", 5, 10),
        ("mod", "lfo", 4, 6),
    ):
        gains = []
        for position in (0, .5, 1):
            config = replace(pitch_reference, kbd=0, **{f"{name}_depth": position})
            lo_hz, hi_hz = (ac(f"{name}_{position:g}_{level:g}", replace(config, **{changes: level}))
                            [3]["cutoff_hz"] for level in (lo, hi))
            gains.append(math.log2(hi_hz / lo_hz))
            record(f"{name}_{position:g}", config, {"modulation_octaves": gains[-1]})
        check(f"{name.upper()} при нуле", qualitative, gains[0], "окт",
              "|изменение| ≤0,02", abs(gains[0]) <= .02)
        check(f"{name.upper()} при максимуме", qualitative, gains[-1], "окт",
              "положительный отклик, растёт с движком", all(np.diff(gains) > 0))

    osc_waves, osc_results = {}, {}
    for name, pos, cv in (("res_min_a4", 0, A4), ("res_75_a4", .75, A4),
                          ("res_90_a4", .9, A4), ("res_max_a4", 1, A4),
                          ("res_max_f4", 1, F4), ("res_max_f5", 1, F5)):
        config = replace(tune, res=pos, pitch=cv)
        wave, metrics = oscillation(board, name, config)
        osc_waves[name] = wave
        osc_results[name] = metrics
        record(name, config, metrics)
    start = osc_results["res_min_a4"]
    top = osc_results["res_max_a4"]
    check("Малый RES после стартового импульса", qualitative, start["osc_vpp"], "В пик-пик",
          "сигнал затух до <10 мВ", not start["sustained"] and start["osc_vpp"] < .01)
    check("Высокий RES после стартового импульса", qualitative, top["osc_vpp"], "В пик-пик",
          "устойчивая амплитуда >10 мВ", top["sustained"])
    a4_hz = top["osc_hz"] or 0
    check("Генерация A4 в настройке Roland", approximate, a4_hz, "Гц", "около 1 кГц", None)
    low_res = ac("res_min_a4_small_signal", tune)
    moderate_res = ac("res_75_a4_small_signal", replace(tune, res=.75))
    bass_loss = moderate_res[3]["audio_100_db"] - low_res[3]["audio_100_db"]
    record("res_bass_loss", replace(tune, res=.75), {"res_bass_loss_db": bass_loss})
    check("Ослабление баса при RES 75 %", qualitative, bass_loss, "дБ",
          "ослабление на 100 Гц до самоколебания",
          not osc_results["res_75_a4"]["sustained"] and bass_loss < -1)
    f4_hz, f5_hz = (osc_results[f"res_max_{note}"]["osc_hz"] for note in ("f4", "f5"))
    ratio = f5_hz / f4_hz if f4_hz and f5_hz else 0
    check("F5/F4 при самоколебании", roland, ratio, "раза", "2 ±0,04",
          1.96 <= ratio <= 2.04)

    # Reduce existing feedback current by 100,000x by changing R129 in a Board copy.
    fault = with_value(board, "R129", "560M")
    config = replace(tune, res=1)
    wave, broken = oscillation(fault, "negative_r129", config)
    osc_waves["negative_r129"] = wave
    record("negative_r129", config, broken)
    check("Отрицательный контроль R129", qualitative, broken["osc_vpp"], "В пик-пик",
          "нарушает критерий устойчивой генерации >10 мВ",
          top["sustained"] and not broken["sustained"] and broken["osc_vpp"] < .01)
    return rows, checks, ranges, midband, (low_res, moderate_res), osc_waves


def render(board, rows, checks, ranges, reference, res_curves, waves):
    results = HERE / "results"
    results.mkdir(exist_ok=True)
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with (results / "vcf.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        for row in rows:
            writer.writerow([row.get(key) if key != "sustained" else
                             {True: 1, False: 0}.get(row.get(key)) for key in fields])
    statuses = {True: "Прошло", False: "Расхождение", None: "Оценка"}
    table = [
        "# Результаты VCF",
        "",
        "| Проверка | Тип | Измерено | Критерий | Итог |",
        "| --- | --- | ---: | --- | --- |",
        *(f"| {c.label} | {c.category} | {c.actual:.6g} {c.unit} | "
          f"{c.target.replace('|', '∣')} | {statuses[c.passed]} |" for c in checks),
        "",
        "См. [отчёт](../../reports/vcf.md) для условий прогона и границ модели.",
    ]
    (results / "vcf.md").write_text("\n".join(table) + "\n", encoding="utf-8")

    root = HERE / "plots"
    curves = {"FREQ минимум": (ranges[0][0], ranges[0][2]),
              "FREQ середина": (ranges[2][0], ranges[2][2]),
              "FREQ максимум": (ranges[-1][0], ranges[-1][2]),
              "FREQ 85 %": (reference[0], reference[2])}
    plot.chart(root / "vcf.svg", curves, title="АЧХ SH-101 VCF от входа пилы до входа VCA",
               xlabel="Частота, Гц", ylabel="Усиление, дБ", xscale="log",
               xlim=(.01, 200_000), ylim=(-165, -57))
    plot.chart(root / "vcf_core.svg",
               {"Каскад ОТА": (reference[0], reference[1]),
                "Полный тракт, отн. полосы": (reference[0], reference[2] - reference[3]["audio_peak_db"])},
               title="Четыре полюса и влияние разделительных конденсаторов",
               xlabel="Частота, Гц", ylabel="Относительное усиление, дБ",
               xscale="log", xlim=(.01, 100_000), ylim=(-145, 5))
    low_res, moderate_res = res_curves
    plot.chart(root / "vcf_res_ac.svg",
               {"RES минимум": (low_res[0], low_res[2]),
                "RES 75 %": (moderate_res[0], moderate_res[2])},
               title="Как резонанс меняет АЧХ до начала генерации",
               xlabel="Частота, Гц", ylabel="Усиление, дБ", xscale="log",
               xlim=(10, 10_000), ylim=(-145, -39))

    out = n(board, "U14", 15)
    osc = {}
    for name, label in (("res_min_a4", "RES минимум"), ("res_max_a4", "RES максимум"),
                        ("negative_r129", "RES максимум, R129 560 МОм")):
        wave = waves[name]
        tail = wave.time >= .070
        osc[label] = (wave.time[tail] * 1000, wave.v(out)[tail] - 5)
    plot.chart(root / "vcf_res.svg", osc, title="Самоколебание после стартового импульса",
               xlabel="Время, мс", ylabel="Отклонение U14.15 от +5 В, В",
               ylim=(-.65, .65))


def main():
    try:
        board = validated_board()
        WORK.mkdir(exist_ok=True)
        results = summarize(board)
        render(board, *results)
    except (ngrun.NgspiceError, ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        print(f"VCF: проверка не завершена: {error}", file=sys.stderr)
        return 2
    return int(any(check.passed is False for check in results[1]))


if __name__ == "__main__":
    raise SystemExit(main())
