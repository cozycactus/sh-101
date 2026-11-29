#!/usr/bin/env python3
"""Run the joined SH-101 audio circuit and check the high-impedance P111 tap."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from dataclasses import dataclass, replace
from math import log2
import subprocess
import sys
from time import monotonic
from xml.etree.ElementTree import ParseError

sys.dont_write_bytecode = True

import numpy as np

from circuit import (A4, C5, F4, HERE, WORK, Board, Case, Note, open_mixer,
                     trace_nodes, validate, write_noise_samples)
from synthsim import meas, plot
from transient import run
from vca.run_vca import comparison_models, selected_model

RESULTS, PLOTS = HERE / "results", HERE / "plots"
FS = 48_000
QUAL, ROLAND, EST = "качественно", "по цифре Roland", "порядок величины"
TONE_FLOOR = .001
OFF_LIMIT = -60
MAX_SECONDS = 420
NXP_COMPARISON_TIMEOUT = 660
FAST = (.005, .01, .5, .008)
A = Note("A4", A4, .08, .58)
KEYS = (("F4", F4), ("A4", A4), ("C5", C5), ("A4", A4))
SEQUENCE = tuple(Note(name, key, .075 + i * .135, .175 + i * .135)
                 for i, (name, key) in enumerate(KEYS))
BASE = Case("a4_open", (A,), .85)
NEGATIVE = replace(BASE, name="open_c45", stop=.635)
LONG_RELEASE = replace(BASE, name="a4_release_long", stop=8.8)
CASES = (
    BASE,
    Case("seq_gate", SEQUENCE, .82, adsr=FAST),
    Case("seq_gate_trig", SEQUENCE, .82, s7=1, adsr=FAST),
    Case("a4_closed", (A,), .81, freq=0.),
    Case("filter_resonance", (A,), .81, freq=.5748, res=1., keyfollow=1.,
         sources=(0., 0., 0., 0.)),
    Case("mixed_a4", (replace(A, off=.36),), .40, adsr=FAST,
         sources=(.30, 1., .10, .20), noise=True),
    NEGATIVE,
    LONG_RELEASE,
)


@dataclass
class Row:
    case: str
    note: str
    metric: str
    category: str
    value: float | None
    unit: str
    criterion: str
    status: str


def db(quotient):
    return 20 * np.log10(max(float(quotient), 1e-20))


def tone_spectrum(t, y, start, end):
    return meas.spectrum(t, y, start=start, stop=end, sample_rate=FS)


def peak_frequency(spec, low=100., high=12_000.):
    """Locate the FFT maximum, refining frequency on a zero-padded Hann FFT."""
    data = spec._weighted_samples
    size = 1 << (16 * len(data) - 1).bit_length()
    power = np.abs(np.fft.rfft(data, n=size))
    df = FS / size
    left = max(1, int(np.ceil(low / df)))
    right = min(len(power) - 2, int(np.floor(high / df)))
    index = int(left + np.argmax(power[left:right + 1]))
    if power[index] <= 1e-18:
        return None
    a, b, c = np.log(np.maximum(power[index - 1:index + 2], 1e-30))
    fraction = .5 * (a - c) / (a - 2 * b + c) if a + c != 2 * b else 0.
    return (index + np.clip(fraction, -.5, .5)) * df


def ac_rms(t, y, start, stop):
    # A linear detrend removes motion of the DC point during the slow ENV.
    grid = np.linspace(start, stop, max(3, round((stop - start) * FS)))
    values = np.interp(grid, t, y)
    x = grid - grid.mean()
    values -= values.mean()
    values -= x * (x @ values) / (x @ x)
    return float(np.sqrt(np.mean(values**2)))


def cents(frequency, reference):
    return 1200 * log2(frequency / reference) if frequency else None


def add(rows, case, note, metric, category, value, unit="", criterion="", passed=None):
    status = {None: "INFO", True: "OK", False: "FAIL"}.get(passed, passed)
    row = Row(case, note, metric, category, value, unit, criterion, status)
    rows.append(row)
    if status != "INFO":
        printable = "—" if value is None else f"{value:.6g}"
        print(f"{case} {note} · {metric} = {printable} {unit} [{status}]", flush=True)
    return row


def analyzable_window(note):
    return max(note.on + .03, note.off - .20), note.off - .008


def note_present(amplitude):
    return amplitude >= TONE_FLOOR


def analyze(board, case, t, y, *, comparison=False):
    rows, spectra = [], {}
    label = case.name
    first, last = case.notes[0], case.notes[-1]
    mute = label == "filter_resonance"
    closed = label == "a4_closed"
    broken = label == "open_c45"
    report_pitch = not (closed or mute or broken)
    for name, value in zip(("FREQ", "RES", "KYBD", "A", "D", "S", "R"),
                           (case.freq, case.res, case.keyfollow, *case.adsr)):
        add(rows, label, "", f"движок {name}", QUAL, 100 * value, "%")
    add(rows, label, "", "RANGE на U10.5", ROLAND, 2., "В", "8′")

    for index, note in enumerate(case.notes, 1):
        key = f"{index} · {note.label}"
        start, end = analyzable_window(note)
        spec = tone_spectrum(t, y["out"], start, end)
        spectra[key] = spec
        vco = meas.frequency(t, y["saw"], level=2.5, start=start, stop=end)
        add(rows, label, key, "ожидаемая высота", ROLAND, note.target, "Гц", "A4 = 442 Гц")
        add(rows, label, key, "KCV", ROLAND, note.key / 12, "В", "CV = код / 12 В")
        add(rows, label, key, "длительность гейта", QUAL, note.off - note.on, "с")
        add(rows, label, key, "основной тон VCO", QUAL, vco, "Гц")
        vco_error = cents(vco, note.target)
        add(rows, label, key, "высота VCO", ROLAND, vco_error, "цент", "±1 цент модели",
            (abs(vco_error) <= 1 if vco_error is not None else False) if not broken else None)
        peak = peak_frequency(spec)
        nominal_hz = vco or note.target
        vco_line = meas.harmonics(spec, nominal_hz, count=1)[0].amplitude if np.any(spec.amplitude) else 0.
        add(rows, label, key, "P111, составляющая VCO", QUAL, vco_line, "В пик")
        if broken:
            failed_as_expected = not note_present(vco_line)
            add(rows, label, key, "наличие ноты после обрыва C45.1", QUAL, vco_line, "В пик",
                f"штатный критерий ≥ {TONE_FLOOR:g} В пик",
                "XFAIL" if failed_as_expected else "FAIL")
        elif report_pitch:
            add(rows, label, key, "наличие ноты на P111", QUAL, vco_line, "В пик",
                f"≥ {TONE_FLOOR:g} В пик", note_present(vco_line))
        peak_is_note = peak is not None and note_present(vco_line) and not mute
        if peak_is_note or mute or (comparison and peak is not None):
            add(rows, label, key, "максимум FFT на P111", QUAL if peak_is_note else EST,
                peak, "Гц", "линия ниже порога обнаружения" if comparison and not peak_is_note else "")
        measured_tone = peak_is_note or (mute and peak)
        harmonic_reference = peak if measured_tone else nominal_hz
        if np.any(spec.amplitude):
            for harmonic in meas.harmonics(spec, harmonic_reference, count=8):
                meaning = f"{harmonic.dbc:.2f} дБ от H1" if measured_tone else "на частоте VCO"
                add(rows, label, key, f"H{harmonic.order}, {harmonic.frequency:.3f} Гц",
                    EST, harmonic.amplitude, "В пик", meaning)
        if report_pitch:
            error = cents(peak, note.target) if peak_is_note or comparison else None
            criterion = "±1 цент модели и линия VCO ≥ 1 мВ пик" if comparison else "±1 цент модели"
            add(rows, label, key, "высота P111 по FFT", ROLAND, error, "цент", criterion,
                peak_is_note and error is not None and abs(error) <= 1)
        if closed:
            add(rows, label, key, "высота P111 при закрытом FREQ", ROLAND,
                cents(peak, note.target) if peak_is_note else None, "цент",
                "сравнение при обнаруживаемой ноте")
        if mute:
            add(rows, label, key, "разность частот P111 и клавиши", EST,
                cents(peak, note.target), "цент", "при автономном VCF задаёт FREQ")

    add(rows, label, "", "ENV, покой", QUAL, meas.at(t, y["env"], .025), "В")
    env_peak = meas.stats(t, y["env"], first.on, last.off).peak
    add(rows, label, "", "ENV, максимум", QUAL, env_peak, "В")
    add(rows, label, "", "ENV, конец прогона", QUAL, float(y["env"][-1]), "В")
    start, end = analyzable_window(last)
    on_level = ac_rms(t, y["out"], start, end)
    add(rows, label, "", "P111, AC RMS на последней ноте", EST, on_level, "В RMS")
    for name, off_start, off_end, check in (
        ("до гейта", .02, first.on - .006, True),
        ("в конце расчёта", case.stop - .065, case.stop,
         label.startswith("seq_")),
    ):
        if off_start <= last.off <= off_end:
            continue
        off_level = ac_rms(t, y["out"], off_start, off_end)
        if comparison:
            add(rows, label, "", f"OFF, AC RMS {name}", EST, off_level, "В RMS")
        relative = db(off_level / max(on_level, 1e-20))
        observable = not (closed or broken) and on_level >= TONE_FLOOR
        add(rows, label, "", f"OFF/ON {name}", QUAL, relative, "дБ", "ниже −60 дБ",
            relative < OFF_LIMIT if check and observable else None)

    if not (closed or broken):
        times = np.linspace(first.on + .022, case.stop - .018, 82)
        level = np.array([ac_rms(t, y["out"], x - .012, x + .012) for x in times])
        env = np.interp(times, t, y["env"])
        correlation = float(np.corrcoef(env, level)[0, 1]) if np.ptp(level) else 0.
        add(rows, label, "", "корреляция ENV и AC RMS на P111", QUAL, correlation,
            "", "r > 0,85", correlation > .85)
        if mute:
            a, b = (ac_rms(t, y["vcf_out"], lo, hi) for lo, hi in
                    ((last.off - .20, last.off - .115), (last.off - .105, last.off - .02)))
            add(rows, label, "", "автономная генерация U14.15", QUAL, b, "В RMS",
                ">10 мВ RMS и в пределах ±10 % от предыдущего окна",
                b > .01 and a > 0 and abs(b / a - 1) <= .10)
            vcf_spec = tone_spectrum(t, y["vcf_out"], start, end)
            vcf_hz = peak_frequency(vcf_spec)
            delta = cents(peak, vcf_hz) if peak and vcf_hz else None
            add(rows, label, "", "частота самоколебания U14.15", EST, vcf_hz, "Гц")
            add(rows, label, "", "сдвиг U14.15 → P111", QUAL, delta, "цент",
                "±1 цент", delta is not None and abs(delta) <= 1)
    if label.startswith("seq_"):
        for index, note in enumerate(case.notes[1:], 2):
            # Test each KCV step 30 ms before the next gate rise.
            t0 = note.on - .03
            trig = meas.stats(t, y["trig"], t0, t0 + .005).peak
            applied = meas.stats(t, y["p84"], t0, t0 + .005).peak
            passes = trig > 2. and (applied > 2. if case.s7 == 1 else applied < 2.)
            add(rows, label, str(index), "импульс U5A/P7", QUAL, trig, "В")
            add(rows, label, str(index), "импульс на P84", QUAL, applied, "В",
                ">2 В в GATE+TRIG, <2 В в GATE", passes)
    if case.noise:
        noise = ac_rms(t, y["noise"], start, end)
        noise_mix = ac_rms(t, y["noise_mix"], start, end)
        sub_hz = meas.frequency(t, y["sub"], level=4., start=start, stop=end)
        add(rows, label, "A4", "шум P60", EST, noise, "В RMS")
        add(rows, label, "A4", "шум после RV16, P68", QUAL, noise_mix, "В RMS",
            ">1 мВ RMS", noise_mix > .001)
        add(rows, label, "A4", "SUB SW5.3", QUAL, sub_hz, "Гц", "VCO / 2 ±1 %",
            sub_hz is not None and vco is not None and abs(2 * sub_hz / vco - 1) < .01)

    nodes = trace_nodes(board)
    for name, vec in y.items():
        stats = meas.stats(t, vec, start, end)
        unit = "А" if name in ("cv_ua", "iabc") else "В"
        path = nodes.get(name, name)
        add(rows, label, "", f"{name} · {path} · DC", EST, stats.mean, unit)
        add(rows, label, "", f"{name} · {path} · пик-пик", EST, stats.peak_to_peak, unit)
    return rows, spectra


def draw(case, t, y, spectra, model):
    name = case.name
    stem = name if model == "beh" else f"{name}_{model}"
    grid = np.linspace(0, case.stop, 2001)
    env = np.interp(grid, t, y["env"])
    gate = np.interp(grid, t, y["gate"])
    # Show the min/max of each audio interval so subsampling cannot alias the carrier.
    boundaries = np.searchsorted(t, grid)
    low = np.array([y["out"][i:max(j, i + 1)].min() for i, j in zip(boundaries[:-1], boundaries[1:])])
    high = np.array([y["out"][i:max(j, i + 1)].max() for i, j in zip(boundaries[:-1], boundaries[1:])])
    plot.oscilloscope(PLOTS / f"{stem}.svg",
                      {"P85 ENV": (grid, env), "P111 максимум": (grid[:-1], high),
                       "P111 минимум": (grid[:-1], low), "P97 GATE IN": (grid, gate)},
                      title=f"SH-101 · {name} · огибающая и размах P111",
                      xlim=(0, case.stop), width=1080)
    end = case.notes[0].off - .008
    zoom = np.linspace(end - .018, end, 2016)
    audio = np.interp(zoom, t, y["out"])
    plot.chart(PLOTS / f"{stem}_audio.svg", {"P111": (zoom, 1000 * (audio - audio.mean()))},
               title=f"SH-101 · {name} · P111, 18 мс", xlabel="Время, с",
               ylabel="Отклонение от среднего, мВ", width=1080)
    ylim = (-210., -65.) if name in ("a4_closed", "open_c45") else (-160., 24.)
    plot.spectrum(PLOTS / f"{stem}_fft.svg", spectra, title=f"SH-101 · {stem} · FFT P111",
                  floor_db=ylim[0], xlim=(80., 12_000.), ylim=ylim, width=1080)


def store_results(rows, elapsed):
    keys = tuple(Row.__dataclass_fields__)
    with (RESULTS / "chain.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        writer.writerows(vars(row) for row in rows)
    counts = {flag: sum(row.status == flag for row in rows)
              for flag in ("OK", "FAIL", "XFAIL", "ERROR")}
    summary = ", ".join(f"{flag} {count}" for flag, count in counts.items())
    header = ("# SH-101 · сквозная проверка P111\n\n"
              f"Время прогона {elapsed:.1f} с. {summary}. [Полные данные CSV](chain.csv).\n\n")
    lines = [header, "| Сценарий | Нота | Измерение | Сверка | Значение | Ед. | Критерий | Итог |",
             "|---|---|---|---|---:|---|---|---|"]
    for row in rows:
        value = "—" if row.value is None else f"{row.value:.8g}"
        fields = (row.case, row.note, row.metric, row.category, value, row.unit,
                  row.criterion, row.status)
        lines.append("| " + " | ".join(field.replace("|", "\\|").replace("\n", " ")
                                        for field in fields) + " |")
    (RESULTS / "chain.md").write_text("\n".join(lines) + "\n")


def analyze_long_release(case, time, traces):
    rows = []
    start, end = analyzable_window(case.notes[0])
    on = ac_rms(time, traces["out"], start, end)
    off_start = case.stop - .18
    off = ac_rms(time, traces["out"], off_start, case.stop)
    ratio = db(off / max(on, 1e-20))
    spec = tone_spectrum(time, traces["out"], start, end)
    add(rows, case.name, "A4", "узел P111, AC RMS ON", EST, on, "В RMS")
    add(rows, case.name, "A4", "узел P111, AC RMS OFF", EST, off, "В RMS")
    add(rows, case.name, "A4", "поздний OFF/ON после R=50 %", QUAL, ratio,
        "дБ", "ниже −60 дБ", on >= TONE_FLOOR and ratio < OFF_LIMIT)
    add(rows, case.name, "A4", "ENV к концу расчёта", EST, float(traces["env"][-1]), "В")
    add(rows, case.name, "A4", "IABC к концу расчёта", EST, float(traces["iabc"][-1]), "А")
    previous = ac_rms(time, traces["out"], 6.52, 6.7)
    add(rows, case.name, "A4", "OFF/ON на 6,52–6,70 с", EST, db(previous / max(on, 1e-20)), "дБ")
    add(rows, case.name, "A4", "частота FFT в грубом прогоне", EST, peak_frequency(spec), "Гц",
        "прогон для измерения OFF/ON")
    return rows, {"A4 · грубый шаг": spec}


def simulate(board, case, deadline, *, model="beh", comparison=False):
    active = open_mixer(board) if case == NEGATIVE else board
    release_rate = case == LONG_RELEASE
    if release_rate:
        step = 160e-6
    elif case == BASE or case.name.startswith("seq_"):
        # Use the same time resolution for the reference A4 FFT and the sequence.
        step = 1e-6
    elif case.noise:
        step = 1.35e-6
    else:
        step = 5e-6 if case == NEGATIVE else 2e-6
    work = WORK / model if comparison else WORK
    t, y = run(active, case, step=step, timeout=max(1, deadline - monotonic()),
               release_rate=release_rate, model=model, work=work)
    print(f"{model}/{case.name} · ngspice завершён, {len(t)} отсчётов", flush=True)
    rows, spectra = (analyze_long_release(case, t, y) if release_rate
                     else analyze(active, case, t, y, comparison=comparison))
    if not comparison or model != "beh":
        draw(case, t, y, spectra, model)
    return rows


def run_cases(board, started, *, models=("beh",)):
    comparison = len(models) > 1
    cases = CASES[:3] if comparison else CASES
    if comparison:
        for model in models:
            (WORK / model).mkdir(exist_ok=True)
    rows = {model: {} for model in models}
    deadline = started + (NXP_COMPARISON_TIMEOUT if "clone_nxp" in models else MAX_SECONDS)
    with ThreadPoolExecutor(max_workers=len(cases) * len(models)) as pool:
        jobs = {pool.submit(simulate, board, case, deadline,
                            model=model, comparison=comparison): (model, case)
                for model in models for case in cases}
        for future in as_completed(jobs):
            model, case = jobs[future]
            try:
                rows[model][case.name] = future.result()
            except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
                print(f"{model}/{case.name} · {error}", file=sys.stderr, flush=True)
                rows[model][case.name] = [
                    Row(case.name, "", "ошибка моделирования", QUAL, None, "", str(error), "ERROR")
                ]
    return rows


def store_comparison(results, elapsed):
    def keyed(cases):
        return {(case.name, row.note, row.metric.partition(", ")[0] if
                 row.metric.startswith(tuple(f"H{i}, " for i in range(1, 9))) else row.metric): row
                for case in CASES[:3] for row in cases[case.name]}

    models = tuple(results)
    samples = [keyed(results[model]) for model in models]
    stem = f"chain_{models[-1]}"
    header = ("Сценарий", "Нота", "Измерение", "Сверка", "Ед.", *models,
              *(f"Критерий / детали {model}" for model in models),
              *(f"Итог {model}" for model in models))
    lines = ["# SH-101 · сравнение моделей BA662 на P111", "",
             f"Модели рассчитаны за {elapsed:.1f} с. [Полные данные CSV]({stem}.csv).", "",
             "В `a4_open` все колоды используют одинаковые начальные подсказки `.nodeset`.",
             "[Диагностика рабочей точки и запуск шин PWL](../../reports/chain.md#рабочая-точка-a4_open).", ""]
    if "clone_nxp" in models:
        lines += [
            "В `clone_nxp` C59 получает начальное напряжение по DC-точке двух опорных моделей.",
            "[Контроль обрыва R1 в изолированном U15](../../vca/results/ba662_clone_nxp_dc.md).", "",
        ]
    lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    with (RESULTS / f"{stem}.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("case", "note", "metric", "category", "unit", *models,
                         *(f"criterion_{model}" for model in models),
                         *(f"status_{model}" for model in models)))
        for key in dict.fromkeys(key for sample in samples for key in sample):
            matched = [sample.get(key) for sample in samples]
            row = next(sample for sample in matched if sample is not None)

            def detail(sample):
                if sample is None:
                    return ""
                suffix = sample.metric.partition(", ")[2] if key[2] != sample.metric else ""
                return " · ".join(item for item in (sample.criterion, suffix) if item)

            record = (*key, row.category, row.unit,
                      *(sample.value if sample else None for sample in matched),
                      *(detail(sample) for sample in matched),
                      *(sample.status if sample else "" for sample in matched))
            writer.writerow(record)
            fields = (f"{value:.8g}" if isinstance(value, float) else str(value) if value not in (None, "") else "—"
                      for value in record)
            lines.append("| " + " | ".join(field.replace("|", r"\|").replace("\n", " ")
                                            for field in fields) + " |")
    (RESULTS / f"{stem}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    started = monotonic()
    try:
        model = selected_model()
        for path in (WORK, RESULTS, PLOTS):
            path.mkdir(exist_ok=True)
        board = Board.load()
        validate(board)
        print("Сверка штатных XML пройдена", flush=True)
        if model != "beh":
            results = run_cases(board, started, models=comparison_models(model))
            store_comparison(results, monotonic() - started)
            flags = {row.status for cases in results.values() for rows in cases.values() for row in rows}
            return 2 if "ERROR" in flags else int("FAIL" in flags)
        try:
            validate(open_mixer(board))
        except SystemExit:
            print("Сверка выявила обрыв C45.1 в копии XML", flush=True)
        else:
            raise ValueError("сверка пропустила разрыв C45.1")
        write_noise_samples(next(case.stop for case in CASES if case.noise))
        rows = run_cases(board, started)["beh"]
        ordered = [row for case in CASES for row in rows[case.name]]
        reference, closed, broken = (
            next((row.value for row in rows[case] if row.metric == "P111, составляющая VCO"), None)
            for case in ("a4_open", "a4_closed", "open_c45"))
        if reference and closed is not None:
            ratio = db(closed / reference)
            add(ordered, "a4_closed", "A4", "закрытый/открытый FREQ, линия A4",
                QUAL, ratio, "дБ", "< −40 дБ", ratio < -40)
        if reference and broken is not None:
            ratio = db(broken / reference)
            add(ordered, "open_c45", "A4", "обрыв/штатный P111, линия A4",
                QUAL, ratio, "дБ", "< −60 дБ и штатная нота присутствует",
                ratio < -60 and note_present(reference))
        store_results(ordered, monotonic() - started)
        if (PLOTS / "a4_open.svg").is_file():
            for suffix in (".png", ".svg"):
                (PLOTS / f"chain{suffix}").write_bytes((PLOTS / f"a4_open{suffix}").read_bytes())
        flags = {row.status for row in ordered}
        return 2 if "ERROR" in flags else int("FAIL" in flags)
    except (SystemExit, OSError, ValueError, RuntimeError, KeyError, ParseError,
            subprocess.SubprocessError) as error:
        print(f"Узел chain не проверен · {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
