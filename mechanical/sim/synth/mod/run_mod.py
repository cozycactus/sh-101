#!/usr/bin/env python3
"""Verify the SH-101 modulation and pitch-buffer routes with ngspice."""
import csv
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import numpy as np

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
COMMON = HERE.parent / "common"
sys.dont_write_bytecode = True
sys.path.insert(0, str(COMMON))
from synthsim import Board, Deck, meas, ngrun, plot
from synthsim.netlist import CONTROL_XML

CONTROL_PARTS = """C60 C61 C63 C64 C162 R169 R170 R172 R173 R174 R175
    R176 R177 R178 R184 R185 R186 R187 R188 R189 R190 R191 R192 R193
    R195 R196 R197 R198 Q38 Q39 Q42 R13 R14 R167"""
SYNTH_PARTS = """D7 D11 D12 D13 D14 D26 D27 D28 D29 C13 C35 C37 C57
    R10 R11 R18 R19 R20 R21 R22 R23 R27 R31 R37 R38 R39 R66 R89 R90
    R91 R96 R103 R104 R128 R133 R142 R143 R144 R145 R147 R149 R150 R151 R152
    Q25 Q28 Q29 Q30 Q32 D33 R45 R46 Q11 R134"""
LFO_SYNTH = "C9 C10 C15 D9 D10 Q4 Q5 Q6 Q7 Q8 R15 R16 R17 R24 R25 R26 R28 R29 R30 R32 R33 R34 R35 R36"
LFO_CONTROL = "D35 D36 D37 Q40 R168 R171"

WAVES = ("TRI", "SQR", "RANDOM", "NOISE")
RANGES = ("16'", "8'", "4'", "2'")
PWM = ("LFO", "MAN", "ENV")
TRIG = ("GATE+TRIG", "GATE", "LFO")
CATEGORIES = {"qual": "качественно", "roland": "по цифре Roland", "order": "порядок величины"}

# One perturbation per time slot. Both signs are applied around the same baseline.
SIGNALS = ("tri", "sqr", "random", "noise", "env", "bend_vcf", "grip_vcf",
           "bend_vco", "gate", "clock")
SLOT = 0.06
EXCITATION = {"tri": 5, "sqr": 5, "random": 5, "noise": 5, "env": 5,
              "bend_vcf": 5, "grip_vcf": 5, "bend_vco": 0, "gate": 0, "clock": 0}
PITCH_LEVELS = (0.415, 1.415, 2.415, 3.415, 4.415, 5.0, 7.0, 0.0)
PITCH_START = 0.67
PITCH_DWELL = 0.025
STOP = 0.845
RATE_TRAVEL = ((.1, 16, .001), (.5, 4, .0005), (.9, 1, .0002))
INDICATOR_VOLTAGES = {"sqr": "Q5/Q6.C", "u4a_plus": "U4.3", "u4a_minus": "U4.2", "u4a": "U4.1"}
# R198 is listed base-to-P4 in XML. Positive reported current enters Q38.B.
INDICATOR_CURRENTS = {"r198": ("@r198[i]", -1e6), "d36": ("@d36[id]", 1e6), "d37": ("@d37[id]", 1e6)}
LED_ON_UA = 100


@dataclass(frozen=True)
class Case:
    name: str
    waveform: int = 1
    octave: int = 1
    pwm: int = 1
    trig: int = 1
    vca: int = 1
    depth: float = 1.0
    keyfollow: float = 0.0
    pitch_load: bool = False
    real_lfo: bool = False
    rate_resistance: float = .5
    comparator_test: bool = False
    rv11: float | None = None
    rv20: float | None = None


def expected_parts():
    tables = {"control": {}, "synth": {}}
    for line in (HERE / "expected.txt").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        side, ref, value, *pins = line.split(" | ")
        tables[side][ref] = value, dict(pin.split("=", 1) for pin in pins)
    return tables


def validate(board, tables):
    for side, table in tables.items():
        board.expect(table, board=side)
    joins = (4, 7, 8, 9, 10, 11, 12, 42, 43, 44, 45, 46, 47, 48, 59, 60,
             62, 63, 64, 78, 79, 80, 82, 83, 84, 85)
    for pin in joins:
        ref = f"P{pin}"
        if not board.net_of(ref, 1, "synth") == board.pad_joins.get(ref) == board.net_of(ref, 1, "control"):
            raise ValueError(f"{ref}: synth/control pad join missing")


def event_time(signal):
    return 0.035 + SLOT * SIGNALS.index(signal)


def stimulus(signal, high_override=None):
    base = EXCITATION[signal]
    start = event_time(signal)
    high, low = (12, 0) if signal == "gate" else (9, 0) if signal == "clock" else (base + 1, base - 1)
    high = high if high_override is None else high_override
    return [(0, base), (start, base), (start + 0.0001, high),
            (start + 0.012, high), (start + 0.0121, base),
            (start + 0.024, base), (start + 0.0241, low),
            (start + 0.036, low), (start + 0.0361, base)]


def pitch_staircase():
    points = [(0, PITCH_LEVELS[0])]
    for index, (low, high) in enumerate(zip(PITCH_LEVELS, PITCH_LEVELS[1:])):
        edge = PITCH_START + PITCH_DWELL * index
        points.extend(((edge, low), (edge + 0.0001, high)))
    return points


def make_deck(board, case, *, indicator_only=False):
    deck = Deck(board, f"SH-101 mod: {case.name}")
    deck.include(HERE / "model/contacts.lib")
    deck.include(COMMON / "models/tl022.lib")
    deck.include(HERE / "model/tl022.lib")
    gnd = "GNDPWR"
    deck.stub_v("reference", gnd, "0", 0, reason="SPICE ground reference")
    for rail, volts in (("+5V", 5), ("+9V", 9), ("+14V", 14), ("+15V", 15), ("-5V", -5)):
        deck.stub_v(f"rail_{rail.replace('+', 'p').replace('-', 'n')}", rail, gnd, volts,
                    reason="ideal board supply")

    def s(ref, pin=1):
        return board.net_of(ref, pin, "synth")

    def c(ref, pin=1):
        return board.net_of(ref, pin, "control")

    for ref in ("U4", "U5"):
        deck.add_subckt(ref, "TL022_BEH", board="synth")
    deck.add_subckt("U18", "TL022_BEH", board="control")
    deck.subckt("U12B", "TL022_SECTION_BEH", [s("U12", pin) for pin in range(4, 9)],
                reason="physical U12B from XML pins 4–8; U12A is the NOISE boundary")
    deck.add(CONTROL_PARTS, "control")
    deck.add(SYNTH_PARTS, "synth")
    rv11 = case.depth if case.rv11 is None else case.rv11
    rv20 = case.depth if case.rv20 is None else case.rv20
    for ref, position in (("RV9", 0.5), ("RV11", rv11), ("RV12", case.depth),
                          ("RV17", 0.5), ("RV19", case.depth), ("RV20", rv20),
                          ("RV21", case.keyfollow)):
        deck.add_part(ref, "control", position=position)
    deck.add_part("RV8", "synth", position=.5)

    for ref, position, pins in (("S2", case.waveform, range(1, 11)),
                                ("S3", case.octave, range(1, 11)),
                                ("S6", case.vca, (1, 2, 3)),
                                ("S7", case.trig, (2, 3, 4, 6, 7, 8)),
                                ("SW4", case.pwm, (1, 2, 3, 4))):
        nodes = " ".join(c(ref, pin) for pin in pins)
        deck.directive(f"* Behavioral XML-ordered contacts, fixed position\n"
                       f"X{ref} {nodes} {ref}_BEH POS={position}")

    nodes = {
        "tri": s("P14"), "sqr": s("R31"), "random": s("P48"), "noise": s("P60"),
        "env": s("P85"), "bend_vcf": s("P70"), "grip_vcf": s("P71"),
        "bend_vco": "bend_vco_delta", "gate": s("P97"), "clock": s("P101"),
        "cv_in": s("P98"), "pitch": s("P18"),
        "pitch_clamp": s("U4", 5), "porta": s("P73"), "pitch_mod": s("P72"),
        "vco_mod": s("U12", 7), "vco_i": s("U13", 15), "keyboard_vco": s("R104"),
        "selected": c("U18", 1), "vco_send": s("P13"), "vcf_cv": c("U18", 7),
        "vcf_i": s("R128"), "pwm_wiper": s("P59"), "pwm_emitter": s("Q25", 1),
        "pwm_i": s("U13", 5), "pwm_top": c("RV12", 3),
        "vca_select": s("P80"), "vca_i": s("U15", 1), "gate_branch": s("P83"),
        "trig_out": s("P7"), "clock_inverted": s("P82"), "env_trig": s("P84"),
        "u4a": s("U4"), "u4a_minus": s("U4", 2), "u4a_plus": s("U4", 3),
        "led_drive": s("P4"), "led_base": c("R198"),
        "db4": s("R66", 2),
        **{f"scan{ref}": s(f"D{ref}", 1) for ref in range(26, 30)},
    }
    for signal in SIGNALS:
        if case.real_lfo:
            if signal not in ("tri", "sqr", "clock"):
                deck.stub_v(signal, nodes[signal], gnd, EXCITATION[signal], reason="quiet boundary during LFO run")
            continue
        high = 14.2 if case.comparator_test and signal == "sqr" else None
        deck.stub_pwl(signal, nodes[signal], gnd, stimulus(signal, high),
                      reason=f"isolated boundary stimulus, {signal}")

    if case.real_lfo:
        nodes["u3b"] = s("U3", 7)
        deck.add(LFO_SYNTH, "synth")
        deck.add(LFO_CONTROL, "control")
        deck.add_subckt("U3", "TL022_BEH", board="synth")
        deck.add_part("RV10", "control", position=case.rate_resistance)
        deck.stub_pwl("cpu_p24", s("R36"), gnd, [(0, 0), (.01, 0), (.0101, 5)],
                      reason="CPU LFO reset released after power-up")
        deck.stub_v("clock_normal", s("P100"), s("P101"), 0, reason="external clock jack normal contact")
    else:
        deck.add_part("D36", "control")
        deck.add_part("D37", "control")
    deck.stub_v("led_return", s("P47"), gnd, 0, reason="active LED scan return fixture")
    deck.stub_v("db4", nodes["db4"], gnd, 0, reason="active-low CPU scan output behind R66")
    for diode in range(26, 30):
        deck.stub_r(f"scan{diode}", s(f"D{diode}", 2), "+5V", "100k",
                    reason="weak pull-up on isolated CPU sense input")
        nodes[f"sense{diode}"] = s(f"D{diode}", 2)

    if indicator_only:
        deck.stub_v("cv_in", nodes["cv_in"], gnd, PITCH_LEVELS[0], reason="fixed CV for LED measurement")
    else:
        deck.stub_pwl("cv_in", nodes["cv_in"], gnd, pitch_staircase(), reason="external CV jack")
    if case.pitch_load:
        deck.stub_r("porta_load", nodes["pitch"], gnd, "100k", reason="P18 buffer stress load")
    deck.directive(
        f"* Bender board OPH178-1 test fixture, centered and normalized\n"
        f"Bbend_sum {nodes['pitch_mod']} {gnd} "
        f"V=15-v({nodes['vco_send']})-v({nodes['grip_vcf']})+v(bend_vco_delta)\n"
        f"Eporta {nodes['porta']} {gnd} {nodes['pitch']} {gnd} 1"
    )
    deck.stub_v("vco_sum", nodes["vco_i"], gnd, 0, reason="virtual summing node for R103 and R104 measurements")
    deck.stub_v("vcf_interface", nodes["vcf_i"], gnd, 5, reason="fixed load reference beyond R128")
    deck.stub_v("pwm_interface", nodes["pwm_i"], gnd, 2.5, reason="fixed PWM input voltage for R96 current")
    deck.stub_v("vca_interface", nodes["vca_i"], gnd, 0, reason="BA662 control-current sense")
    deck.stub_v("envelope_d33", s("D33", 2), gnd, 5, reason="idle ENV output beyond trigger diode")
    deck.stub_v("envelope_q33_bias", s("R152", 2), gnd, 0, reason="fixed Q33 base reference beyond trigger circuit")
    deck.directive(".options method=gear reltol=1e-4")
    if indicator_only:
        nodes = {signal: nodes[signal] for signal in ("tri", "u3b", *INDICATOR_VOLTAGES)}
        saves = [f"v({node})" for node in nodes.values()]
        saves.extend(vector for vector, _ in INDICATOR_CURRENTS.values())
        deck.directive(".save " + " ".join(saves))
    return deck.write(WORK / f"{case.name}.cir"), nodes


def run_case(board, case, *, indicator_tran=None):
    path, nodes = make_deck(board, case, indicator_only=indicator_tran is not None)
    vectors = [f"v({node})" for node in dict.fromkeys(nodes.values())]
    if indicator_tran is None:
        vectors.append("i(Vvca_interface)")
    else:
        vectors.extend(vector for vector, _ in INDICATOR_CURRENTS.values())
    wave = ngrun.run(path, tran=indicator_tran or (.0001, STOP),
                     vectors=vectors, timeout=45 if indicator_tran else 30, work_dir=WORK)
    return wave, nodes


@dataclass(frozen=True)
class Result:
    case: str
    criterion: str
    category: str
    value: float
    units: str
    bounds: tuple | None
    status: str


class Results(list):
    def record(self, case, criterion, value, units="V", bounds=None, category="qual",
               *, expect_failure=False):
        if bounds is None:
            status = "INFO"
        else:
            passed = bounds[0] <= value <= bounds[1]
            status = ("XPASS" if passed else "XFAIL") if expect_failure else ("PASS" if passed else "FAIL")
        self.append(Result(case.name, criterion, category, value, units, bounds, status))
        return status


def approx(center, tolerance):
    return center - tolerance, center + tolerance


class Probe:
    def __init__(self, run):
        self.wave, self.nodes = run
        self.times = self.wave.time

    def trace(self, signal):
        if signal == "vca_current":
            return self.wave["i(Vvca_interface)"] * 1e6
        return self.wave.v(self.nodes[signal])

    def at(self, signal, time):
        return meas.at(self.times, self.trace(signal), time)

    def delta(self, output, source, *, delay=0.002, negative=False):
        edge = event_time(source) + (0.024 if negative else 0)
        return self.at(output, edge + delay) - self.at(output, edge - 0.001)

    def stats(self, signal, start, stop):
        return meas.stats(self.times, self.trace(signal), start=start, stop=stop)


def inspect_routes(r, case, p, *, negative_control=False):
    source = SIGNALS[case.waveform - 1]
    waveform_gain = (0.5, 0.5, 47 / 80, 0.972)[case.waveform - 1]
    depth = case.depth
    # Independent nodal result from 33k feedback and a 100k trimmer with a
    # 100k summing resistor, including the wiper's Thevenin resistance.
    vcf_gain = -0.33 * depth / (1 + depth * (1 - depth))

    def gain(label, sink, src, target, tolerance):
        for negative in (False, True):
            value = p.delta(sink, src, negative=negative) * (-1 if negative else 1)
            r.record(case, f"{label} ({'−' if negative else '+'})", value,
                     "V/V", approx(target, tolerance), expect_failure=negative_control)

    if negative_control:
        gain("P85 → U18B", "vcf_cv", "env", vcf_gain, .003)
        return

    gain(f"{WAVES[case.waveform - 1]} → U18A", "selected", source, waveform_gain, .015)
    gain("Выбранная форма → P13 (RV11)", "vco_send", source, depth * waveform_gain, .015)
    gain("Выбранная форма → U12B через P13/P72", "vco_mod", source, depth * waveform_gain, .015)
    gain("Выбранная форма → U18B (RV20)", "vcf_cv", source, waveform_gain * vcf_gain, .006)
    gain("P85 → U18B (RV19)", "vcf_cv", "env", vcf_gain, .003)
    gain("P70 → U18B", "vcf_cv", "bend_vcf", -.33, .003)
    gain("P71 → U18B", "vcf_cv", "grip_vcf", -.15, .003)
    gain("P72 → U12B", "vco_mod", "bend_vco", -1, .003)
    gain("P71 → U12B через внешний сумматор", "vco_mod", "grip_vcf", 1, .003)
    if case.waveform == 4:
        r.record(case, "NOISE → U18A через C61 на 10 мс",
                 p.delta("selected", "noise", delay=.010), "V/V", (.93, .96))

    for src, output, scale, label in (
        (source, "vco_mod", 10, "RV11 → R103"),
        (source, "vcf_cv", 1000 / 4.7, "RV20 → R128"),
        ("env", "vcf_cv", 1000 / 4.7, "RV19 → R128"),
        ("bend_vco", "vco_mod", 10, "P72 → R103"),
        ("bend_vcf", "vcf_cv", 1000 / 4.7, "P70 → R128"),
        ("grip_vcf", "vcf_cv", 1000 / 4.7, "P71 → R128"),
        ("grip_vcf", "vco_mod", 10, "P71 → R103 через внешний сумматор"),
    ):
        r.record(case, label, p.delta(output, src) * scale, "µA/V")

    # Each outlet is checked against independent waveforms, including the
    # separate triangle feed at SW4 even when S2 is on another position.
    pwm_source = {1: "tri", 2: "", 3: "env"}[case.pwm]
    for sink, sources in (
        ("selected", set(SIGNALS[:8]) - {source}),
        ("vco_mod", set(SIGNALS[:8]) - {source, "bend_vco", "grip_vcf"}),
        ("vcf_cv", set(SIGNALS[:8]) - {source, "env", "bend_vcf", "grip_vcf"}),
        ("vca_current", set(SIGNALS[:8]) - {"env"}),
        ("pwm_wiper", set(SIGNALS[:8]) - {pwm_source}),
    ):
        limit = .12 if sink == "vca_current" else .002
        worst = max(abs(p.delta(sink, src, negative=negative))
                    for src in sources for negative in (False, True))
        r.record(case, f"Развязка входов → {sink}", worst * 1000 if sink != "vca_current" else worst,
                 "mV" if sink != "vca_current" else "µA", (0, limit * (1000 if sink != "vca_current" else 1)))

    if case.pwm != 2:
        pwm_src = {1: "tri", 3: "env"}[case.pwm]
        unloaded_gain = {1: 150 / (82 + 150 + 82 * 150 / 100), 3: 100 / 118}[case.pwm]
        gain(f"SW4 {PWM[case.pwm - 1]} → RV12.2", "pwm_wiper", pwm_src, depth * unloaded_gain, .012)
        r.record(case, "PWM → R96", 10 * p.delta("pwm_emitter", pwm_src), "µA/V",
                 approx(10 * depth * unloaded_gain, .23))
    else:
        # In MAN, 120k loads the 100k track. Q25 draws a small base current.
        r.record(case, "SW4 MAN → RV12.2 (DC)", p.at("pwm_wiper", .02), "V",
                 approx(5 + depth * 9 * 100 / 220, .05))
    for sink, label in (("vco_send", "P13"), ("vco_mod", "U12B"), ("vcf_cv", "U18B"),
                        ("pwm_wiper", "RV12.2"), ("vca_select", "P80")):
        window = p.stats(sink, .02, PITCH_START - .003)
        r.record(case, f"{label} минимум в стенде", window.minimum)
        r.record(case, f"{label} максимум в стенде", window.peak)


def inspect_independent_sliders(r, case, p):
    r.record(case, "TRI → U12B при развязанных RV11/RV20",
             p.delta("vco_mod", "tri"), "V/V", approx(.5 * case.rv11, .003))
    r.record(case, "TRI → U18B при развязанных RV11/RV20",
             p.delta("vcf_cv", "tri"), "V/V", approx(-.165 * case.rv20, .003))


def inspect_switches(r, case, p):
    active_range = ({28, 29}, {28}, {29}, set())[case.octave - 1]
    active_trig = ({26}, set(), {27})[case.trig - 1]
    for diode in range(26, 30):
        selected = diode in active_range | active_trig
        r.record(case, f"CPU sense D{diode} ({'замкнут' if selected else 'открыт'})",
                 p.at(f"sense{diode}", .02), "V", (0, .8) if selected else (4.95, 5.05))

    clock = event_time("clock")
    if case.trig == 1:
        difference = np.max(np.abs(p.trace("trig_out") - p.trace("env_trig")))
        r.record(case, "S7 GATE+TRIG: P84 следует P7", difference * 1000, "mV", (0, .01))
    elif case.trig == 2:
        r.record(case, "S7 GATE: чувствительность P84 к /CPU_T1",
                 abs(p.delta("env_trig", "clock")) * 1000, "mV", (0, .01))
    else:
        difference = np.max(np.abs(p.trace("clock_inverted") - p.trace("env_trig")))
        r.record(case, "S7 LFO: P84 следует /CPU_T1", difference * 1000, "mV", (0, .01))
        r.record(case, "S7 LFO: размах P84 от CLK", p.stats("env_trig", clock - .001, clock + .011).peak_to_peak,
                 "V", (3, 5.2))
    r.record(case, "Отклик P84 на ступень CV (первая октава)",
             p.stats("env_trig", PITCH_START - .001, PITCH_START + .012).peak_to_peak, "V",
             (5, 8) if case.trig == 1 else (0, .005))

    if case.vca == 1:
        source, alternate = "env", "gate"
    else:
        source, alternate = "gate", "env"
    input_delta = p.delta(source, source, delay=.010)
    r.record(case, f"S6 {source.upper()} → P80", p.delta("vca_select", source, delay=.010) / input_delta,
             "V/V", (.8, .88) if source == "env" else (.32, .37))
    r.record(case, f"S6 {source.upper()} → BA662.1",
             p.delta("vca_current", source, delay=.010) / input_delta, "µA/V", (10, 70))
    r.record(case, "S6 подавляет альтернативный вход",
             abs(p.delta("vca_select", alternate, delay=.010)) * 1000, "mV", (0, .01))


def inspect_pitch(r, case, p):
    times = (.02, *(PITCH_START + PITCH_DWELL * i + .018 for i in range(len(PITCH_LEVELS) - 1)))
    levels = [p.at("pitch", time) for time in times]
    for target, value in zip(PITCH_LEVELS, levels):
        r.record(case, f"CV IN {target:g} В → P18", value, "V", approx(target, .002), "roland")
    for index, (a, b) in enumerate(zip(levels[:4], levels[1:5]), start=1):
        r.record(case, f"Ступень U4B №{index}", b - a, "V/oct", approx(1, .001), "roland")
    r.record(case, "Развязка модуляции → P18",
             1000 * p.stats("pitch", .02, PITCH_START - .003).peak_to_peak, "mV", (0, .1))
    before, after = times[:2]
    r.record(case, "P18 → P73 → R104", 10 * (p.at("keyboard_vco", after) - p.at("keyboard_vco", before)),
             "µA/oct", approx(10, .02))
    r.record(case, "KYBD: первая октава → U18B", p.at("vcf_cv", after) - p.at("vcf_cv", before),
             "V/oct", (-.25, -.10) if case.keyfollow else approx(0, .002))
    return np.array(levels)


def inspect_comparator(r, case, p):
    edge = event_time("sqr")
    for signal in ("sqr", "u4a_plus", "u4a_minus", "u4a", "led_drive", "led_base"):
        for name, t in (("низ", edge - .001), ("верх", edge + .01)):
            r.record(case, f"{signal} ({name})", p.at(signal, t))
    r.record(case, "U4A переключается при пересечении порога",
             p.delta("u4a", "sqr", delay=.01), "V", (10, 20))
    r.record(case, "D7/R198 подают ток базы Q38",
             (p.delta("led_drive", "sqr", delay=.01) - p.delta("led_base", "sqr", delay=.01)) / .12,
             "µA", (5, 110))


def inspect_lfo(r, case, p):
    start, stop = .08, .60
    for signal in ("tri", "sqr", "selected", "vco_send", "vco_mod", "vcf_cv", "pwm_wiper",
                   "clock_inverted", "u4a_plus", "u4a_minus", "u4a", "led_drive"):
        window = p.stats(signal, start, stop)
        r.record(case, f"{signal}: минимум", window.minimum)
        r.record(case, f"{signal}: максимум", window.peak)
    tri = p.stats("tri", start, stop)
    vcf = p.stats("vcf_cv", start, stop)
    frequency = meas.frequency(p.times, p.trace("tri"), level=5, start=start, stop=stop)
    if frequency is not None:
        r.record(case, "U3A при RV10=0.5", frequency, "Hz", category="order")
    r.record(case, "U3A → U18B: отношение размахов", vcf.peak_to_peak / tri.peak_to_peak,
             "V/V", (.14, .19))
    r.record(case, "Развязка работающего U3 → P18",
             p.stats("pitch", start, stop).peak_to_peak * 1000, "mV", (0, .1))


def inspect_indicators(r, case, p, travel, stop):
    start = stop / 4
    r.record(case, "Ход RATE", travel, "доля")
    r.record(case, "Доля сопротивления RV10 между 1 и 2", case.rate_resistance, "доля")
    for signal, label in INDICATOR_VOLTAGES.items():
        window = p.stats(signal, start, stop)
        r.record(case, f"{label}: минимум", window.minimum)
        r.record(case, f"{label}: максимум", window.peak)
    diff = p.trace("u4a_plus") - p.trace("u4a_minus")
    r.record(case, "U4.3 − U4.2: максимум", meas.stats(p.times, diff, start, stop).peak)
    r.record(case, "Пересечения порога U4A", len(meas.crossings(p.times, diff, start=start, stop=stop)), "")

    tri_edges = meas.crossings(p.times, p.trace("tri"), level=5, edge="rising", start=start, stop=stop)
    frequency = (len(tri_edges) - 1) / (tri_edges[-1] - tri_edges[0]) if len(tri_edges) >= 2 else 0
    r.record(case, "Частота U3A", frequency, "Hz", category="order")
    r.record(case, "Периоды U3A в окне", max(0, len(tri_edges) - 1), "", (2, np.inf))

    currents = {name: p.wave[vector] * scale for name, (vector, scale) in INDICATOR_CURRENTS.items()}
    for name, current in currents.items():
        window = meas.stats(p.times, current, start, stop)
        r.record(case, f"I({name.upper()}): минимум", window.minimum, "µA")
        r.record(case, f"I({name.upper()}): максимум", window.peak, "µA")

    led_edges = meas.crossings(p.times, currents["d36"], level=LED_ON_UA,
                               edge="rising", start=start, stop=stop)
    r.record(case, "Импульсы D36 RATE", len(led_edges), "", (max(2, len(tri_edges) - 1), len(tri_edges) + 1))
    u3b = p.trace("u3b")
    edges = meas.crossings(p.times, u3b, level=5, start=start, stop=stop)
    midpoints = (edges[:-1] + edges[1:]) / 2
    expected_on = np.interp(midpoints, p.times, u3b) < 5  # Q40 is open when U3.7 is low.
    d36_steady = np.interp(midpoints, p.times, currents["d36"])
    phase_ok = (expected_on.any() and (~expected_on).any()
                and np.all(d36_steady[expected_on] > LED_ON_UA)
                and np.all(np.abs(d36_steady[~expected_on]) < LED_ON_UA / 10))
    r.record(case, "Фаза и выключение D36 RATE относительно U3.7", float(phase_ok), "", (1, 1))
    if midpoints.size:
        r198_steady = np.interp(midpoints, p.times, currents["r198"])
        r.record(case, "I(R198) между фронтами U3.7: минимум", r198_steady.min(), "µA")
        r.record(case, "I(R198) между фронтами U3.7: максимум", r198_steady.max(), "µA")
    r.record(case, "D37 POWER проводит весь цикл",
             meas.stats(p.times, currents["d37"], start, stop).minimum, "µA", (LED_ON_UA, np.inf))


def sweep_indicators(r, board):
    for wave, pwm, (travel, stop, step) in product(range(1, 5), range(1, 4), RATE_TRAVEL):
        # Normalized audio taper through the LFO bench's 10% resistance at half travel.
        resistance = (81 ** travel - 1) / 80
        name = f"led_{WAVES[wave - 1].lower()}_{PWM[pwm - 1].lower()}_rate_{int(100 * travel)}"
        case = Case(name, waveform=wave, pwm=pwm, real_lfo=True, rate_resistance=resistance)
        print(f"ngspice {case.name}", flush=True)
        probe = Probe(run_case(board, case, indicator_tran=(step, stop)))
        inspect_indicators(r, case, probe, travel, stop)


def negative_control(r, original, tables):
    path = WORK / "control-r192-mutated.xml"
    xml = ET.parse(CONTROL_XML)
    xml.find("./components/comp[@ref='R192']/value").text = "22k"
    xml.write(path, encoding="utf-8", xml_declaration=True)
    board = Board.load(control_path=path)
    case = replace(original, name="negative_r192_22k")
    try:
        validate(board, tables)
    except SystemExit as error:
        r.record(case, "Копия XML с R192=22k отклонена", float("control:R192" in str(error)),
                 "", (1, 1))
    else:
        r.record(case, "Копия XML с R192=22k отклонена", 0, "", (1, 1))
    # The XML guard is deliberately bypassed only here to also prove the
    # independent circuit criterion catches the wrong feedback gain.
    inspect_routes(r, case, Probe(run_case(board, case)), negative_control=True)


def write_results(results):
    folder = HERE / "results"
    folder.mkdir(exist_ok=True)
    columns = ("case", "criterion", "category", "value", "units", "min", "max", "status")
    with (folder / "mod.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        for row in results:
            writer.writerow((row.case, row.criterion, CATEGORIES[row.category], f"{row.value:.10g}",
                             row.units, *(row.bounds or ("", "")), row.status))
    lines = ["# Результаты mod", "",
             "| Прогон | Измерение | Сверка | Значение | Допуск стенда | Итог |",
             "| --- | --- | --- | ---: | ---: | --- |"]
    for row in results:
        bounds = "…".join(f"{v:g}" for v in row.bounds) if row.bounds else "—"
        lines.append(f"| {row.case} | {row.criterion} | {CATEGORIES[row.category]} | "
                     f"{row.value:.7g} {row.units} | {bounds} | {row.status} |")
    (folder / "mod.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    WORK.mkdir(exist_ok=True)
    results = Results()
    try:
        board = Board.load()
        tables = expected_parts()
        validate(board, tables)
        for wave in range(1, 5):
            for index, depth in enumerate((0.0, 0.5, 1.0)):
                mode = (wave - 1 + index) % 3 + 1
                case = Case(f"{WAVES[wave - 1].lower()}_{int(depth * 100)}", wave, wave, mode, index + 1,
                            (wave + index) % 2 + 1, depth)
                print(f"ngspice {case.name}", flush=True)
                probe = Probe(run_case(board, case))
                inspect_routes(results, case, probe)
                inspect_switches(results, case, probe)
                if case.name == "tri_100":
                    pitch_case = case
                    unloaded = inspect_pitch(results, case, probe)

        case = replace(pitch_case, name="pitch_100k", pitch_load=True)
        loaded = inspect_pitch(results, case, Probe(run_case(board, case)))
        results.record(case, "Влияние нагрузки 100 кОм на P18", np.max(abs(loaded - unloaded)) * 1000,
                       "mV", (0, .5))
        case = replace(pitch_case, name="keyfollow_max", keyfollow=1)
        inspect_pitch(results, case, Probe(run_case(board, case)))

        for rv11, rv20 in ((1, 0), (0, 1)):
            case = Case(f"rv11_{rv11}_rv20_{rv20}", depth=0, rv11=rv11, rv20=rv20)
            inspect_independent_sliders(results, case, Probe(run_case(board, case)))

        case = Case("u4a_threshold", comparator_test=True)
        inspect_comparator(results, case, Probe(run_case(board, case)))
        case = Case("u3_lfo_integration", real_lfo=True)
        plot_probe = Probe(run_case(board, case))
        inspect_lfo(results, case, plot_probe)
        sweep_indicators(results, board)
        negative_control(results, Case("nominal_r192"), tables)
        write_results(results)
        plot.chart(HERE / "plots/mod.svg",
                   {"P14 U3A": (plot_probe.times, plot_probe.trace("tri")),
                    "P18 U4B": (plot_probe.times, plot_probe.trace("pitch")),
                    "P78 U18B": (plot_probe.times, plot_probe.trace("vcf_cv")),
                    "P13 RV11": (plot_probe.times, plot_probe.trace("vco_send"))},
                   title="SH-101 · модуляция и буфер высоты", xlabel="Время, с", ylabel="Напряжение, В")
    except SystemExit as error:
        print(error, file=sys.stderr)
        return 2
    except (KeyError, OSError, ValueError, ngrun.NgspiceError) as error:
        print(error, file=sys.stderr)
        return 2

    for row in results:
        if row.status in ("FAIL", "XFAIL", "XPASS"):
            print(f"{row.status} {row.case}: {row.criterion} = {row.value:.7g} {row.units}, "
                  f"expected {row.bounds}")
    for status in ("PASS", "FAIL", "XFAIL", "XPASS", "INFO"):
        print(f"{status}: {sum(row.status == status for row in results)}")
    return int(any(row.status in ("FAIL", "XPASS") for row in results))


if __name__ == "__main__":
    sys.exit(main())
