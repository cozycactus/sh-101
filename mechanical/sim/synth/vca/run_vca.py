#!/usr/bin/env python3
"""Run the SH-101 VCA bench against the joined KiCad XML exports."""

import csv
from dataclasses import dataclass
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "common"))
from synthsim import Board, Deck, meas, ngrun, plot
from synthsim.deck import spice_value
from synthsim.netlist import SYNTH_XML

WORK = HERE / "work"
RESULTS = HERE / "results"
PLOTS = HERE / "plots"
MODELS = {name: (HERE / "model" / f"ba662_{name}.lib", f"BA662_{name.upper()}")
          for name in ("beh", "clone", "clone_nxp")}


def selected_model():
    model = os.environ.get("BA662_MODEL", "beh")
    if model not in MODELS:
        raise ValueError("BA662_MODEL допускает beh, clone или clone_nxp")
    return model


def comparison_models(model):
    if model == "clone_nxp":
        return ("beh", "clone", "clone_nxp")
    return ("beh", "clone") if model == "clone" else ("beh",)


# Expected raw XML values and complete physical pin maps, independent of the deck.
SYNTH = {
    "U15": ("BA662", {
        1: "Net-(Q28-C)", 2: "Net-(U15A--)", 3: "Net-(U15A-+)", 4: "+5V",
        5: "GNDPWR", 6: "Net-(R140-Pad2)", 7: "Net-(R140-Pad2)",
        8: "/VCA_OUT", 9: "+14V",
    }),
    "Q28": ("2SA1015", {1: "Net-(Q28-E)", 2: "Net-(Q28-C)", 3: "+5V"}),
    "C53": ("10u 16v BP", {1: "Net-(C53-Pad1)", 2: "Net-(U15A-+)"}),
    "R133": ("12k", {1: "Net-(Q28-E)", 2: "Net-(J2-Pin_7)"}),
    "R138": ("1k", {1: "+5V", 2: "Net-(U15A--)"}),
    "R139": ("1k", {1: "+5V", 2: "Net-(U15A-+)"}),
    "R140": ("47k", {1: "+5V", 2: "Net-(R140-Pad2)"}),
    "P80": ("P_wire", {1: "Net-(J2-Pin_7)"}),
    "P83": ("P_wire", {1: "Net-(J1-Pin_1)"}),
    "P85": ("P_wire", {1: "Net-(J1-Pin_3)"}),
    "P111": ("P_wire", {1: "/VCA_OUT"}),
}
CONTROL = {
    "S6": ("SPDT", {1: "Net-(J6-Pin_1)", 2: "Net-(J5-Pin_7)", 3: "Net-(R196-Pad2)"}),
    "R196": ("120k", {1: "+14V", 2: "Net-(R196-Pad2)"}),
    "R197": ("3k3", {1: "Net-(R196-Pad2)", 2: "Net-(J6-Pin_3)"}),
    "P80": ("P_wire", {1: "Net-(J5-Pin_7)"}),
    "P83": ("P_wire", {1: "Net-(J6-Pin_1)"}),
    "P85": ("P_wire", {1: "Net-(J6-Pin_3)"}),
}

VT = 25.865e-3  # The model's ideal pair at 27 C.
REF = 5.0
SUPPLY = 14.0
FREQ = 1000
LEVEL = 1e-3
FREQUENCIES = (5, 10, 20, 30, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000)
ENV_LEVELS = (5, 5.5, 6, 7, 8, 9, 10)
INPUT_LEVELS = (1, 2, 5, 10, 20, 50, 100)
GAIN_FLOOR = 1e-9  # A reported bound for vanishing signals, not a noise model.
CONTACTS = {"GATE": 1, "ENV": 3}

SIGNALS = {
    "input": ("synth", "C53", 1),
    "output": ("synth", "P111", 1),
    "cv": ("control", "S6", 2),
    "ep": ("synth", "Q28", 1),
    "bp": ("synth", "Q28", 3),
    "control_pin": ("synth", "U15", 1),
    "minus": ("synth", "U15", 2),
    "plus": ("synth", "U15", 3),
    "ota": ("synth", "U15", 6),
}
IABC = "i(v.xu15.vsense)"


@dataclass(frozen=True)
class Case:
    name: str
    mode: str = "GATE"
    level: float = 12.0
    hz: float = FREQ
    input_peak: float = LEVEL


@dataclass(frozen=True)
class Reading:
    case: Case
    gain: float
    out_peak: float
    thd: float | None
    dc: dict[str, float]
    iabc: float | None

    @property
    def gain_db(self):
        return float(20 * np.log10(max(abs(self.gain), GAIN_FLOOR)))


@dataclass(frozen=True)
class Check:
    description: str
    kind: str
    detail: str
    passed: bool | None


def verify_xml(board):
    board.expect(SYNTH, board="synth")
    board.expect(CONTROL, board="control")
    for pad, ref, pin, side in (
        ("P80", "R133", 2, "synth"), ("P80", "S6", 2, "control"),
        ("P83", "S6", 1, "control"), ("P85", "R197", 2, "control"),
    ):
        if board.pad_joins.get(pad) != board.net_of(ref, pin, side):
            raise ValueError(f"{pad}: expected joined net at {side}:{ref}.{pin}")


def nominal(board, ref, side="synth"):
    value = spice_value(board.part(ref, side).value)
    for suffix, factor in (("Meg", 1e6), ("k", 1e3), ("u", 1e-6)):
        if value.endswith(suffix):
            return float(value.removesuffix(suffix)) * factor
    return float(value)


def build_deck(board, case, model="beh"):
    nodes = {name: board.net_of(ref, pin, side) for name, (side, ref, pin) in SIGNALS.items()}
    gnd = board.net_of("U15", 5, "synth")
    deck = Deck(board, f"SH-101 VCA / {case.name}")
    library, subckt = MODELS[model]
    deck.include(library)
    deck.add("Q28 C53 R133 R138 R139 R140", board="synth")
    deck.add("R196 R197", board="control")
    deck.add_subckt("U15", subckt, board="synth", reason=f"BA662 {model} model")
    deck.stub_v("gnd", gnd, "0", 0, reason="SPICE reference")
    deck.stub_v("ref", board.net_of("U15", 4, "synth"), gnd, REF, reason="ideal +5 V")
    deck.stub_v("rail", board.net_of("U15", 9, "synth"), gnd, SUPPLY, reason="ideal +14 V")
    gate, env = (case.level, 10) if case.mode == "GATE" else (12, case.level)
    deck.stub_v("gate", board.pad_joins["P83"], gnd, gate, reason="GATE source at P83")
    deck.stub_v("env", board.pad_joins["P85"], gnd, env, reason="ENV source at P85")
    throw = board.net_of("S6", CONTACTS[case.mode], "control")
    deck.stub_v("S6", throw, nodes["cv"], 0, reason=f"S6 fixed {case.mode} contact")
    deck.directive(
        "* Stub: Vaudio ideal sine at the VCF/VCA boundary C53.1\n"
        f"Vaudio {nodes['input']} {gnd} SIN(0 {case.input_peak:.12g} {case.hz:.12g})\n"
        ".temp 27"
    )
    return deck, nodes


def measure(board, case, *, model="beh", bias=False, waveform=False):
    deck, nodes = build_deck(board, case, model)
    work = WORK if model == "beh" else WORK / model
    values = nodes.values() if bias else (nodes["input"], nodes["output"])
    vectors = [f"v({node})" for node in values]
    if bias:
        vectors.append(IABC)
    hz = case.hz
    tau = nominal(board, "R139") * nominal(board, "C53")
    start = max(8 / hz, 5 * tau)
    cycles = 8
    stop = start + cycles / hz
    wave = ngrun.run(deck.write(work / f"{case.name}.cir"), tran=(1 / (128 * hz), stop),
                     vectors=vectors, work_dir=work)

    time = start + np.arange(cycles * 128) / (128 * hz)
    x = np.interp(time, wave.time, wave.v(nodes["input"]))
    y = np.interp(time, wave.time, wave.v(nodes["output"]))
    xin = np.fft.rfft(x)[cycles]
    yout = np.fft.rfft(y)
    fundamental = yout[cycles]
    transfer = fundamental / xin
    gain = float(np.copysign(abs(transfer), transfer.real))
    out_peak = float(2 * abs(fundamental) / len(time))
    thd = (float(np.linalg.norm(yout[2 * cycles:11 * cycles:cycles]) / abs(fundamental))
           if abs(gain) >= GAIN_FLOOR else None)
    dc = {name: meas.stats(wave.time, wave.v(node), start, stop).mean
          for name, node in nodes.items() if name != "input"} if bias else {}
    iabc = meas.stats(wave.time, wave[IABC], start, stop).mean if bias else None
    reading = Reading(case, gain, out_peak, thd, dc, iabc)
    trace = ((time[:128] - start) * 1e3, y[:128] - np.mean(y)) if waveform else None
    return reading, trace


def relative_db(ratio):
    return float(20 * np.log10(max(abs(ratio), GAIN_FLOOR)))


def nominal_gate_gain(board, reading):
    # Independent bench estimate, using nominal R133 even for the broken circuit.
    ie = (reading.dc["cv"] - reading.dc["ep"]) / nominal(board, "R133")
    return ie * nominal(board, "R140") / (2 * VT)


def wrong_r133(board):
    tree = ET.parse(SYNTH_XML)
    value = tree.find("./components/comp[@ref='R133']/value")
    value.text = f"{nominal(board, 'R133') * 1000:.0f}"
    return Board.load(synth_path=BytesIO(ET.tostring(tree.getroot())))


def evaluate(board, off, on, env, frequencies, levels, broken, rejected):
    amp_ratio = abs(off.gain / on.gain) if on.gain else 1.0
    env_gain = [r.gain for r in env]
    env_cv = [r.dc["cv"] for r in env]
    active = slice(-4, None)
    slope, _ = np.polyfit(env_cv[active], env_gain[active], 1)
    env_source_slope, _ = np.polyfit(ENV_LEVELS[active], env_gain[active], 1)
    i_slope, _ = np.polyfit(env_cv[active], [r.iabc * 1e6 for r in env][active], 1)
    r196 = nominal(board, "R196", "control")
    r197 = nominal(board, "R197", "control")
    r133 = nominal(board, "R133")
    # KCL at the real ENV throw, including the Q28 emitter branch through R133.
    env_errors = [
        r.dc["cv"] - (SUPPLY / r196 + r.case.level / r197 + r.dc["ep"] / r133) /
        (1 / r196 + 1 / r197 + 1 / r133)
        for r in env
    ]
    env_error = max(map(abs, env_errors))
    gate_errors = [abs(r.dc["cv"] - r.case.level) for r in (off, on)]
    expected_gain = nominal_gate_gain(board, on)
    broken_expected = nominal_gate_gain(board, broken)
    gate_gain_ok = expected_gain > 0 and abs(on.gain / expected_gain - 1) < .10
    broken_gain_ok = broken_expected > 0 and abs(broken.gain / broken_expected - 1) < .10
    bias_cases = (off, on, *env)
    output_offset = max((r.dc["output"] - REF for r in bias_cases), key=abs)
    bias_error = max(abs(r.dc[pin] - REF) for r in bias_cases
                     for pin in ("bp", "minus", "plus", "ota", "output"))
    open_vbe = on.dc["ep"] - on.dc["bp"]
    ref_gain_db = on.gain_db
    audio_band = [r.gain_db - ref_gain_db for r in frequencies if 20 <= r.case.hz <= 20000]
    band_span = max(audio_band) - min(audio_band)
    fc = 1 / (2 * np.pi * nominal(board, "R139") * nominal(board, "C53"))
    rc_corner_db = relative_db(abs(frequencies[1].gain / on.gain)) if on.gain else 0.0
    overload_drop = levels[-1].gain_db - ref_gain_db
    thd_small = on.thd if on.thd is not None else float("inf")
    thd_large = levels[-1].thd if levels[-1].thd is not None else 0.0
    return (
        Check("Маршрут GATE через S6 и P80", "качественно",
              f"P80 = {off.dc['cv']:.6g} / {on.dc['cv']:.6g} В при входе 0 / 12 В",
              max(gate_errors) < 1e-3),
        Check("Маршрут ENV через R196/R197 и S6", "качественно",
              f"P80 = {env_cv[0]:.4f}…{env_cv[-1]:.4f} В при P85 = 5…10 В, "
              f"макс. невязка KCL {1e6*env_error:.3g} мкВ",
              env_error < 1e-3 and np.all(np.diff(env_cv) > 0)),
        Check("Закрытие VCA при GATE OFF", "качественно",
              f"остаток {off.out_peak:.3g} В пик, OFF/ON {relative_db(amp_ratio):.2f} дБ "
              f"(нижний числовой предел {relative_db(GAIN_FLOOR):.0f} дБ), "
              f"IABC {off.iabc:.3g} А",
              amp_ratio < .001 and abs(off.iabc) < 1e-9),
        Check("Открытие VCA при GATE ON и сквозное усиление", "качественно",
              f"{on.gain:.3f} В/В ({on.gain_db:+.2f} дБ), оценка из R133/R140 "
              f"и идеальной пары {expected_gain:.3f} В/В, IABC {on.iabc*1e6:.2f} мкА",
              gate_gain_ok),
        Check("Регулировка усиления в ENV", "качественно",
              f"наклон при P85 = 7…10 В: {env_source_slope:.2f} (В/В)/В по P85, "
              f"{slope:.2f} (В/В)/В и {i_slope:.2f} мкА/В по P80",
              np.all(np.diff(env_gain) > 0) and env_gain[0] < .01 * env_gain[-1]
              and 0 < env_gain[-1] < on.gain),
        Check("Смещения U15 и Q28 от +5 В", "качественно",
              f"макс. отклонение базы Q28 и U15.2/3/6/8 от +5 В {1e3*bias_error:.3g} мВ, "
              f"допуск 10 мВ, на P111 {1e3*output_offset:+.3f} мВ (макс. по модулю), "
              f"при ON {1e3*(on.dc['output'] - REF):+.3f} мВ, VEB при ON {open_vbe:.4f} В",
              bias_error < .010 and .4 < open_vbe < .9 and off.dc["ep"] < off.dc["bp"]),
        Check("Ровность в полосе 20 Гц–20 кГц", "качественно",
              f"от {min(audio_band):+.2f} до {max(audio_band):+.2f} дБ относительно 1 кГц, "
              f"размах {band_span:.2f} дБ (критерий стенда < 3 дБ)",
              band_span < 3),
        Check("Спад снизу из-за C53 и R139", "порядок величины",
              f"fRC ≈ {fc:.2f} Гц, на 10 Гц {rc_corner_db:+.2f} дБ относительно 1 кГц",
              True),
        Check("Компрессия и гармоники при перегрузке", "качественно",
              f"при 100 мВ пик усиление меняется на {overload_drop:+.2f} дБ, "
              f"КГИ гармоник 2–10: {100*thd_small:.3g} → {100*thd_large:.3g} %",
              overload_drop < -3 and thd_small < .01 and thd_large > .05),
        Check("Отрицательный контроль R133 (12 кОм → 12 МОм)", "качественно",
              f"XML-сверка {'отвергла' if rejected else 'пропустила'} копию, "
              f"штатная проверка открытия VCA {'прошла' if broken_gain_ok else 'провалена'}: "
              f"{broken.gain:.3f} В/В вместо ожидаемых {broken_expected:.3f} В/В",
              rejected and not broken_gain_ok and gate_gain_ok),
        Check("Выход SH-101 0 дБм max", "по цифре Roland",
              "Вне границы узла: измерение на P111 перед регулятором громкости и усилителем.", None),
    )


def write_results(readings, checks, *, model, references=None, dc_checks=()):
    RESULTS.mkdir(parents=True, exist_ok=True)
    columns = (
        ("p80_v", "cv"), ("q28_e_v", "ep"), ("q28_b_v", "bp"), ("u15_1_v", "control_pin"),
        ("u15_2_v", "minus"), ("u15_3_v", "plus"), ("u15_6_v", "ota"), ("u15_8_dc_v", "output"),
    )
    stem = "vca" if model == "beh" else f"vca_{model}"
    with (RESULTS / f"{stem}.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(("case", "s6", "stimulus_v", "frequency_hz", "input_peak_v",
                         "gain_v_v", "gain_db", "output_fundamental_peak_v", "thd_ratio",
                         "iabc_a", *(label for label, _ in columns)))
        for r in readings:
            c = r.case
            writer.writerow((c.name, c.mode, c.level, c.hz, c.input_peak, r.gain,
                             r.gain_db, r.out_peak, r.thd, r.iabc,
                             *(r.dc.get(node) for _, node in columns)))

    def status_for(check):
        status = "вне узла" if check.passed is None else "да" if check.passed else "нет"
        if check.kind == "порядок величины":
            status = "измерено"
        return status

    models = (*references, model) if references else (model,)
    csv_links = " · ".join(
        f"[{name}]({'vca' if name == 'beh' else f'vca_{name}'}.csv)" for name in models
    )
    lines = ["# Проверки VCA", "", "Усиление измерено от C53.1 до P111.",
             f"Измерения CSV. {csv_links}", ""]
    if references is None:
        lines += ["| Проверка | Сверка | Результат | Статус |", "|---|---|---|---|"]
    else:
        header = ("Проверка", "Сверка", *references, model)
        lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for index, check in enumerate(checks):
        status = status_for(check)
        if references is None:
            fields = (check.description, check.kind, check.detail, status)
        else:
            samples = [baseline[index] for baseline in references.values()] + [check]
            fields = (check.description, check.kind,
                      *(f"{status_for(sample)}: {sample.detail}" for sample in samples))
        lines.append("| " + " | ".join(fields) + " |")
        print(f"{model} · {status}: {check.description} — {check.detail}")
    if dc_checks:
        dc_stem = f"ba662_{model}_dc"
        lines += ["", "## Изолированная подсхема", "", f"[Результаты DC]({dc_stem}.md).", ""]
        lines.extend(f"- {status_for(check)} — {check.description}. {check.detail}" for check in dc_checks)
    (RESULTS / f"{stem}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def draw_plots(off, on, env, frequencies, levels, small_trace, large_trace, model):
    work = WORK if model == "beh" else WORK / model

    def panel(name, curves, **options):
        return plot.chart(work / f"{name}.svg", curves, width=610, height=350, png=False, **options)

    panels = (
        panel("control", {
            "ENV (P85)": (ENV_LEVELS, [r.gain for r in env]),
            "GATE (P83)": ([off.case.level, np.nan, on.case.level], [off.gain, np.nan, on.gain]),
        }, title="Усиление при GATE и ENV", xlabel="Напряжение источника, В",
           ylabel="Усиление, В/В", xlim=(-0.5, 12.5), ylim=(-25, 500)),
        panel("frequency", {
            "GATE ON": ([r.case.hz for r in frequencies],
                        [r.gain_db - on.gain_db for r in frequencies]),
        }, title="Малосигнальная АЧХ", xlabel="Частота, Гц", ylabel="Относительно 1 кГц, дБ",
           xscale="log", ylim=(-12, .5)),
        panel("overload", {
            "GATE ON, 1 кГц": ([r.case.input_peak * 1e3 for r in levels],
                               [r.gain_db - on.gain_db for r in levels]),
        }, title="Компрессия при увеличении входа", xlabel="Входная амплитуда, мВ пик",
           ylabel="Относительно 1 мВ, дБ", xscale="log"),
        panel("waveforms", {"1 мВ пик": small_trace, "100 мВ пик": large_trace},
              title="Выход при перегрузке", xlabel="Время, мс", ylabel="Выход без DC, В"),
    )
    sheet = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width="1220", height="748",
                       viewBox="0 0 1220 748")
    for index, path in enumerate(panels):
        root = ET.parse(path).getroot()
        # Scope the common chart's axes clip path to its panel.
        for element in root.iter():
            element.tag = element.tag.split("}")[-1]
            if element.get("id") == "axes":
                element.set("id", f"axes{index}")
            if element.get("clip-path") == "url(#axes)":
                element.set("clip-path", f"url(#axes{index})")
        root.set("x", str(index % 2 * 610))
        root.set("y", str(index // 2 * 374))
        sheet.append(root)
    PLOTS.mkdir(parents=True, exist_ok=True)
    svg = PLOTS / ("vca.svg" if model == "beh" else f"vca_{model}.svg")
    ET.ElementTree(sheet).write(svg, encoding="utf-8", xml_declaration=True)
    plot.to_png(svg)


def run_bench(board, model, broken_board, rejected):
    work = WORK if model == "beh" else WORK / model
    work.mkdir(parents=True, exist_ok=True)
    off, _ = measure(board, Case("gate_off", level=0), model=model, bias=True)
    on, small_trace = measure(board, Case("gate_on"), model=model, bias=True, waveform=True)
    env = [
        measure(board, Case(f"env_{level:g}", "ENV", level), model=model, bias=True)[0]
        for level in ENV_LEVELS
    ]
    frequencies = [
        on if hz == FREQ else measure(board, Case(f"freq_{hz}", hz=hz), model=model)[0]
        for hz in FREQUENCIES
    ]
    levels = [on]
    for peak in INPUT_LEVELS[1:]:
        r, large_trace = measure(board, Case(f"overload_{peak}mv", input_peak=peak * 1e-3),
                                 model=model, waveform=peak == INPUT_LEVELS[-1])
        levels.append(r)
    broken, _ = measure(broken_board, Case("negative_r133"), model=model, bias=True)
    checks = evaluate(board, off, on, env, frequencies, levels, broken, rejected)
    readings = [off, on, *env, *(r for r in frequencies if r is not on), *levels[1:], broken]
    draw_plots(off, on, env, frequencies, levels, small_trace, large_trace, model)
    return readings, checks


def main():
    try:
        model = selected_model()
        board = Board.load()
        verify_xml(board)
        broken_board = wrong_r133(board)
        try:
            verify_xml(broken_board)
            rejected = False
        except SystemExit as error:
            rejected = "synth:R133: value expected '12k'" in str(error)
            print(error)
        readings, reference = run_bench(board, "beh", broken_board, rejected)
        write_results(readings, reference, model="beh")
        checks = list(reference)
        references = {"beh": reference}
        if model != "beh":
            from clone_dc import run_dc, run_nxp_bias_control

            for name in comparison_models(model)[1:]:
                dc_checks = run_dc() if name == "clone" else run_nxp_bias_control()
                readings, bench_checks = run_bench(board, name, broken_board, rejected)
                write_results(readings, bench_checks, model=name, references=references,
                              dc_checks=dc_checks)
                references[name] = bench_checks
                checks.extend((*bench_checks, *dc_checks))
    except (SystemExit, OSError, ValueError, KeyError, ET.ParseError, ngrun.NgspiceError,
            subprocess.SubprocessError) as error:
        print(f"VCA: проверка не выполнена: {error}", file=sys.stderr)
        return 2
    return int(any(not check.passed for check in checks if check.passed is not None))


if __name__ == "__main__":
    sys.exit(main())
