"""Check the SH-101 noise circuit using the two reference XML netlists."""

import csv
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

import numpy as np

HERE = Path(__file__).resolve().parent
COMMON = HERE.parent / "common"
WORK = HERE / "work"
sys.path.insert(0, str(COMMON))
sys.dont_write_bytecode = True
from synthsim import Board, Deck, meas, ngrun, plot
from synthsim.deck import spice_value

SENSE_PINS = {
    "e23": ("Q23", 1), "e22": ("Q22", 1), "b22": ("Q22", 3), "c22": ("Q22", 2),
    "plus": ("U12", 3), "minus": ("U12", 2), "out": ("U12", 1),
}
AC_START, AC_STOP = 0.1, 100_000
REFERENCE_HZ = 100
SETTLED_START, STOP = 1.2, 2.8
NOISE_SEED = 2317
NOISE_SIGMA = 245e-6
NOISE_STEP = 5e-6
TRAN_MAX_STEP = NOISE_STEP / 4
NOISE_FILE = "noise_samples.dat"
SAMPLE_RATE = 400_000
BANDS = [(30, 100), (100, 300), (300, 1000), (1000, 3000), (3000, 10000), (10000, 20000)]
ROLAND = "по цифре Roland"
QUALITATIVE = "качественно"
ESTIMATE = "порядок величины"


def verify_xml(board):
    expected = json.loads((HERE / "expected_parts.json").read_text(encoding="utf-8"))
    for name, parts in expected.items():
        board.expect(parts, board=name)
    if board.net_of("U12", 1, "synth") != board.net_of("RV16", 3, "control"):
        raise SystemExit("P60: U12.1 and RV16.3 do not share the joined net")
    return tuple(expected["synth"]), sum(map(len, expected.values()))


def build_deck(board, refs, *, transient=False):
    deck = Deck(board, "SH-101 noise generator, synth v-12")
    deck.add((ref for ref in refs if ref.startswith(("R", "C")) or ref == "Q22"), "synth")
    for path in (
        COMMON / "models/tl022.lib",
        HERE / "model/tl022_a.lib",
        HERE / "model/2sc945_noise.lib",
    ):
        deck.include(path)
    q23_model = "2SC945_NOISE_FIXED" if transient else "2SC945_NOISE_BEH"
    deck.add_subckt("Q23", q23_model, "synth", reason="assumed reverse E-B breakdown and white noise")
    if transient:
        deck.directive(f"""
.subckt 2SC945_NOISE_FIXED e c b
Aav [%vd(e avalanche)] fixed_noise
.model fixed_noise filesource(file="{NOISE_FILE}" amplstep=false amploffset=[0] amplscale=[1])
Xjunction e c b avalanche 2SC945_AVALANCHE
.ends 2SC945_NOISE_FIXED""")
        deck.directive(".options method=gear")
    deck.add_subckt(
        "U12", "TL022_A_BEH", "synth", pins=(1, 2, 3, 4, 8),
        reason="single channel of the TI TL022C macromodel; U12B belongs to VCO",
    )
    deck.stub_v("ground", "GNDPWR", "0", 0, reason="SPICE reference")
    deck.stub_v("rail14", "+14V", "GNDPWR", 14, reason="ideal synth rail")
    deck.stub_v("rail5", "+5V", "GNDPWR", 5, reason="ideal synth rail and bias reference")
    return deck


def write_noise_samples(work):
    # ngspice 46 initializes its TRNOISE Gaussian pool from the process ID.
    # Keep its white-noise sample grid and linear interpolation with a fixed RNG.
    rng = np.random.Generator(np.random.PCG64(NOISE_SEED))
    count = round(STOP / NOISE_STEP) + 1
    time = np.arange(count) * NOISE_STEP
    samples = rng.normal(0, NOISE_SIGMA, count)
    samples[0] = 0
    np.savetxt(work / NOISE_FILE, np.column_stack((time, samples)), fmt="%.16e")


def sweep_ac(deck, sense, work):
    """ngrun covers transient runs. Use batch wrdata for complex AC and real OP."""
    executable = ngrun.HOMEBREW_NGSPICE
    if not executable.is_file():
        executable = shutil.which("ngspice")
    if not executable:
        raise ngrun.NgspiceError("ngspice not found")

    op_file, ac_file, bad_file = ("operating.dat", "ac.dat", "ac_negative.dat")
    op_vectors = " ".join(f"v({node})" for node in sense.values())
    ac_command = f"ac dec 80 {AC_START} {AC_STOP}"
    out, plus, collector, emitter = (sense[name] for name in ("out", "plus", "c22", "e23"))
    ac_vectors = " ".join(f"v({node})" for node in (out, plus, collector, emitter))
    deck_text = deck.render().rsplit(".end", 1)[0]
    path = work / "noise_ac.cir"
    path.write_text(deck_text + f"""
.control
set wr_singlescale
set numdgt=15
op
wrdata {op_file} {op_vectors} @q22[ic] @q22[gm] @q22[go]
alter @v.xq23.vav[acmag] = 1
{ac_command}
wrdata {ac_file} {ac_vectors}
* Change the XML-derived R86 instance only in the simulator's copy.
alter R86 = 22k
{ac_command}
wrdata {bad_file} v({out}) v({plus})
quit
.endc
.end
""")
    result = subprocess.run(
        [executable, "-n", "-b", path.name], cwd=work,
        capture_output=True, text=True, timeout=60, check=False,
    )
    log = result.stdout + result.stderr
    (work / "noise_ac.log").write_text(log)
    if result.returncode or re.search(r"^\s*(error|fatal)\b", log, re.I | re.M):
        raise ngrun.NgspiceError(f"Ошибка .op/.ac\n{log}")
    op_data = np.loadtxt(work / op_file, ndmin=2)
    ac = np.loadtxt(work / ac_file, ndmin=2)
    bad = np.loadtxt(work / bad_file, ndmin=2)
    if (
        op_data.shape != (1, len(sense) + 4)
        or ac.shape[1] != 9 or bad.shape != (len(ac), 5)
        or not np.isfinite(op_data).all() or not np.isfinite(ac).all() or not np.isfinite(bad).all()
        or not np.allclose(ac[[0, -1], 0], [AC_START, AC_STOP])
        or np.any(np.diff(ac[:, 0]) <= 0) or not np.array_equal(ac[:, 0], bad[:, 0])
    ):
        raise ValueError("Неполные данные .op/.ac")
    op = dict(zip((*sense, "ic22", "gm22", "go22"), op_data[0, 1:]))
    out, plus, collector, emitter = np.hypot(ac[:, 1::2], ac[:, 2::2]).T
    bad_out, bad_plus = np.hypot(bad[:, 1::2], bad[:, 2::2]).T
    if not all(np.all(vector > 0) for vector in (out, plus, collector, emitter, bad_out, bad_plus)):
        raise ValueError("Отсутствует отклик на AC-пробу Q23")
    return op, (ac[:, 0], out / plus, collector / emitter, out), (bad[:, 0], bad_out / bad_plus, bad_out)


def cutoff_band(frequency, gain):
    peak = np.argmax(gain)
    threshold = gain[peak] / np.sqrt(2)
    lo, hi = np.flatnonzero(gain >= threshold)[[0, -1]]
    if lo == 0 or hi == len(gain) - 1:
        raise ValueError("Диапазон AC не охватывает обе границы −3 дБ")
    log_f = np.log10(frequency)
    low = np.interp(threshold, gain[lo - 1:lo + 1], log_f[lo - 1:lo + 1])
    high = np.interp(threshold, gain[hi:hi + 2][::-1], log_f[hi:hi + 2][::-1])
    return 10**low, 10**high


def transient_rms(time, values):
    """AC RMS using exact integration of linear segments on the adaptive grid."""
    t, y = meas.window(time, values, SETTLED_START, STOP)
    dt = np.diff(t)
    mean = np.dot(dt, (y[:-1] + y[1:]) / 2) / dt.sum()
    a, b = y[:-1] - mean, y[1:] - mean
    return np.sqrt(np.dot(dt, (a*a + a*b + b*b) / 3) / dt.sum())


def welch(time, values):
    """One-sided PSD in V²/Hz, from 50%-overlapped Hann windows."""
    count = round((STOP - SETTLED_START) * SAMPLE_RATE)
    grid = SETTLED_START + np.arange(count) / SAMPLE_RATE
    samples = np.interp(grid, time, values)
    length = 65536
    window = np.hanning(length)
    frames = np.lib.stride_tricks.sliding_window_view(samples, length)[::length//2]
    frames = frames - frames.mean(axis=1, keepdims=True)
    power = np.mean(np.abs(np.fft.rfft(frames * window, axis=1))**2, axis=0)
    power /= SAMPLE_RATE * np.sum(window**2)
    power[1:-1] *= 2
    return np.fft.rfftfreq(length, d=1/SAMPLE_RATE), power


def logarithmic_bins(f, power):
    bins = np.geomspace(24, 45_000, 64)
    centers, density = [], []
    for low, high in zip(bins[:-1], bins[1:]):
        mask = (f >= low) & (f < high)
        if mask.any():
            centers.append(np.sqrt(low * high))
            density.append(np.mean(power[mask]))
    return np.array(centers), 10 * np.log10(density)


def write_results(rows, directory):
    directory.mkdir(exist_ok=True)
    headings = ("Тип сверки", "Измерение", "Значение", "Ед.", "Основание / результат")
    with (directory / "noise.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(headings)
        writer.writerows(rows)
    with (directory / "noise.md").open("w", encoding="utf-8") as file:
        file.write("# Генератор шума SH-101 · результаты ngspice\n\n")
        file.write("| " + " | ".join(headings) + " |\n")
        file.write("| --- | --- | ---: | --- | --- |\n")
        for row in rows:
            file.write("| " + " | ".join(map(str, row)) + " |\n")


def make_plots(ac, bad, f_psd, source_psd, output_psd, path):
    f_ac, oa, q22, total = ac
    plot.chart(
        path / "noise.svg",
        {
            "Q22.C / Q23.E": (f_ac, 20 * np.log10(q22)),
            "U12A OUT / IN+": (f_ac, 20 * np.log10(oa)),
            "P60 / Vav": (f_ac, 20 * np.log10(total)),
            "P60 / Vav, R86 22 кОм": (bad[0], 20 * np.log10(bad[2])),
        },
        title="SH-101 · АЧХ генератора шума", xlabel="Частота, Гц",
        ylabel="Коэффициент передачи, дБ", xscale="log", ylim=(-10, 65), width=1080,
    )
    plot.chart(
        path / "noise_psd.svg",
        {
            "Vav · источник шума": logarithmic_bins(f_psd, source_psd),
            "P60 · выход": logarithmic_bins(f_psd, output_psd),
        },
        title="SH-101 · спектральная плотность шума", xlabel="Частота, Гц",
        ylabel="Плотность мощности, дБ от 1 В²/Гц", xscale="log", ylim=(-125, -50), width=1080,
    )


def main():
    try:
        board = Board.load()
        refs, checked_parts = verify_xml(board)
        WORK.mkdir(exist_ok=True)
        sense = {name: board.net_of(ref, pin, "synth") for name, (ref, pin) in SENSE_PINS.items()}
        with TemporaryDirectory(prefix="run-", dir=WORK) as temp:
            work = Path(temp)
            op, ac, bad = sweep_ac(build_deck(board, refs), sense, work)
            write_noise_samples(work)
            deck = build_deck(board, refs, transient=True)
            wave = ngrun.run(
                deck.write(work / "noise_tran.cir"), tran=(NOISE_STEP, STOP, TRAN_MAX_STEP),
                vectors=[f"v({sense['out']})", f"v({sense['e23']})", "v(xq23.avalanche)"],
                timeout=90, work_dir=work,
            )
            return analyze(board, checked_parts, op, ac, bad, wave, sense, work)
    except SystemExit as error:
        print(error, file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, ET.ParseError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Узел noise не проверен: {error}", file=sys.stderr)
        return 2


def analyze(board, checked_parts, op, ac, bad, wave, sense, work):
    r83, r84, r85, r86, r87, r88 = (
        resistance(board.part(f"R{number}", "synth").value) for number in range(83, 89)
    )
    frequency, oa, q22, total = ac
    measured = np.interp(REFERENCE_HZ, frequency, oa)
    negative = np.interp(REFERENCE_HZ, bad[0], bad[1])
    expected = 1 + r86 / r88
    gain_ok = np.isclose(measured, expected, rtol=0.05, atol=0)
    negative_caught = not np.isclose(negative, expected, rtol=0.05, atol=0)
    low, high = cutoff_band(frequency, total)
    t, output = wave.time, wave.v(sense["out"])
    emitter = wave.v(sense["e23"])
    source = emitter - wave.v("xq23.avalanche")
    f_psd, source_psd = welch(t, source)
    _, output_psd = welch(t, output)
    stats = meas.stats(t, output, SETTLED_START, STOP)
    time_window = f"{SETTLED_START:g}–{STOP:g} с".replace(".", ",")
    output_rms = transient_rms(t, output)
    psd_band = (f_psd >= AC_START) & (f_psd <= AC_STOP)
    transfer = np.interp(np.log10(f_psd[psd_band]), np.log10(frequency), total)
    rms_from_ac = np.sqrt(np.sum(source_psd[psd_band] * transfer**2) * f_psd[1])

    rows = [
        (ROLAND, "Внутренний уровень и полоса P60", "—", "—", "В Service Notes цифр для P60 нет"),
        (QUALITATIVE, "Номиналы и выводы", checked_parts, "позиций XML", "synth v-12 и control pub-12 совпали"),
        (QUALITATIVE, "U12A OUT / IN+ при 100 Гц", f"{measured:.5g}", "В/В",
         f"1 + R86/R88 = {expected:g}, допуск сравнения 5 % · " + ("совпало" if gain_ok else "расхождение")),
        (QUALITATIVE, "Контроль: R86 → 22 кОм", f"{negative:.5g}", "В/В",
         "Та же проверка номинальной схемы · " + ("выявила поломку" if negative_caught else "пропустила поломку")),
    ]

    def estimate(label, value, unit, basis):
        rows.append((ESTIMATE, label, f"{value:.5g}", unit, basis))

    for key, label in (("e23", "Q23.1 (E)"), ("e22", "Q22.1 (E)"), ("b22", "Q22.3 (B)"), ("c22", "Q22.2 (C)"),
                       ("plus", "U12A.3 (+)"), ("minus", "U12A.2 (−)"), ("out", "U12A.1 (P60)")):
        estimate(f".op {label}", op[key], "В", "Относительно GNDPWR")
    estimate(".op ток R84", (14 - op["e23"]) / r84 * 1e6, "мкА", "Смещение перехода Q23")
    estimate(".op ток коллектора Q22", op["ic22"] * 1e6, "мкА", "Модель Q2SC1815")
    estimate("Q22 C / Q23 E при 100 Гц", np.interp(REFERENCE_HZ, frequency, q22), "В/В",
             "AC, модуль инвертирующего каскада")
    q22_midband = (op["gm22"] - 1 / r85) / (1 / r83 + 1 / r85 + 1 / r87 + op["go22"])
    estimate("Расчёт модуля усиления Q22", q22_midband, "В/В",
             "C33/C34 как связь по AC, C31 открыт, gm и go из .op")
    estimate("P60 / Vav при 100 Гц", np.interp(REFERENCE_HZ, frequency, total), "В/В", "От источника пробоя до P60")
    estimate("P60 / Vav · максимум", total.max(), "В/В", f"При {frequency[total.argmax()]:.4g} Гц")
    estimate("P60 / Vav · нижняя граница", low, "Гц", "−3 дБ от максимума")
    estimate("P60 / Vav · верхняя граница", high, "Гц", "−3 дБ от максимума")
    estimate("Vav · AC RMS", transient_rms(t, source) * 1e6, "мкВ", "Фиксированная реализация белого шума")
    estimate("Q23.1 · AC RMS", transient_rms(t, emitter) * 1e6, "мкВ", "После нагрузки перехода Q23")
    estimate("P60 · AC RMS", output_rms, "В", "Без постоянной составляющей")
    estimate("P60 · RMS по АЧХ", rms_from_ac, "В", "Из PSD источника и малосигнальной передачи")
    estimate("P60 · размах", stats.peak_to_peak, "В", f"Один шумовой отрезок {time_window}")
    estimate("P60 · среднее", stats.mean, "В", f"Переходный анализ {time_window}")
    for lo, hi in BANDS:
        mask = (f_psd >= lo) & (f_psd < hi)
        for name, density in (("Vav", source_psd), ("P60", output_psd)):
            estimate(f"{name} · PSD {lo}–{hi} Гц", 10 * np.log10(np.mean(density[mask])),
                     "дБ от 1 В²/Гц", "Средняя плотность в полосе, Welch")

    write_results(rows, work / "results")
    make_plots(ac, bad, f_psd, source_psd, output_psd, work / "plots")
    for directory in ("results", "plots"):
        destination = HERE / directory
        destination.mkdir(exist_ok=True)
        for artifact in (work / directory).iterdir():
            artifact.replace(destination / artifact.name)
    print(f"U12A при 100 Гц: {measured:.5g} В/В (расчёт {expected:g})")
    status = "проверка усиления выявила поломку" if negative_caught else "поломка пропущена"
    print(f"Отрицательный контроль R86 = 22 кОм: {negative:.5g} В/В · {status}")
    print(f"Полоса P60: {low:.4g}–{high:.4g} Гц, AC RMS: {output_rms:.5g} В")
    return 0 if gain_ok and negative_caught else 1


def resistance(value):
    nominal = spice_value(value)
    for suffix, multiplier in (("Meg", 1e6), ("k", 1e3)):
        if nominal.endswith(suffix):
            return float(nominal.removesuffix(suffix)) * multiplier
    return float(nominal)


if __name__ == "__main__":
    sys.exit(main())
