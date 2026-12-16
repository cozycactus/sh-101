#!/usr/bin/env python3
"""Run the XML-based SH-101 power bench and write its evidence."""

import csv
import json
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
COMMON = HERE.parent / "common"
sys.path.insert(0, str(COMMON))
from synthsim import Board, Deck, meas, ngrun, plot
from synthsim.deck import spice_value
from synthsim.netlist import CONTROL_XML

WORK = HERE / "work"
INPUTS = (9.0, 10.5, 12.0)
CAL_ADAPTER = 10.5
TARGET_5V = 5.0
TRIM_TOL = 0.001
ZENER_VOLTAGES = tuple(i / 10 for i in range(56, 73, 2))
U202_VREF = 1.185  # mechanical/roland-copper/synth/data/power-orig.json
U203_VREF = -1.179  # mechanical/power/sim/models/TPS7A3001_TRANS.lib
SCHEME = "по схеме"
D4_DEPENDENT = "зависит от D4"
MODEL = "артефакт модели"
D4_NOTE = "D4 — неизвестная деталь: Vz подобран по требованию схемы, не по паспорту."
RAILS = {
    "+9V": 9,
    "+18V": 18,
    "-18V": -18,
    "+15V": 15,
    "+14V": 14,
    "+5V": 5,
    "-5V": -5,
    "CPU_Vcc": 5,
}
CIRCUIT = """
Q3 D6 D8 D13 D14 D15 R2 R3 R4 R5 R6 R7 R12 R39 R62
C1 C2 C3 C4 C7 C8 C10 C11 C12 C16 C17 C18 C23 C24 C25 C26
C36 C39 C40 C46 C49 C55 C56 D204 D205 D207 C201 C202 C213 C214 C217 C218
C220 C221 R210 R211 R212 R213 R214 R215 R216 R217
"""
# These real load paths stay attached to the two-board nets.
PASSIVE_LOADS = {"synth": "R33 R47 R74 R75 RV7", "control": "C63 C64 RV9 RV17"}
RAMP_START = 0.001
RAMP_END = 0.002
LOAD_EDGE = 0.0001
STEP_UP = 2.4
STEP_DOWN = 3.2
STOP = 4.0
LOAD_KNEE = 0.25
WINDOWS = {
    "R": (1.50, 1.60),
    "10mA": (2.25, 2.40),
    "30mA": (3.05, 3.20),
    "return10mA": (3.85, 4.00),
}
COLD_WINDOWS = {"cold10mA": WINDOWS["R"]}
FULL_LOAD = ((0, 0), (1.6, 0), (1.6 + LOAD_EDGE, 0.01),
             (STEP_UP, 0.01), (STEP_UP + LOAD_EDGE, 0.03),
             (STEP_DOWN, 0.03), (STEP_DOWN + LOAD_EDGE, 0.01))


@dataclass(frozen=True)
class Result:
    category: str
    case: str
    subject: str
    metric: str
    value: float | None
    unit: str
    reference: str
    status: str
    comparison: str = "качественно"


@dataclass(frozen=True)
class RailFixture:
    name: str
    positive: float
    negative: float

    def setpoint(self, rail):
        return {"+18V": self.positive, "-18V": self.negative}.get(rail)


@dataclass(frozen=True)
class Trim:
    vz: float
    position: float
    band: tuple[float, float] | None
    endpoints: tuple[dict, dict]
    center: dict
    adjusted: dict

    @property
    def error(self):
        return abs(self.adjusted["+5V"] - TARGET_5V)

    @property
    def margin(self):
        return min(self.position, 1 - self.position)


def expect_board(board):
    table = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    for side, parts in table.items():
        board.expect({ref: tuple(details) for ref, details in parts.items()}, board=side)


def ldo_setpoints(board):
    def gain(top, bottom):
        # Both divider resistors are in kΩ, as checked in expected.json.
        rtop, rbottom = (float(spice_value(board.part(ref, "synth").value).removesuffix("k"))
                         for ref in (top, bottom))
        return 1 + rtop / rbottom

    return U202_VREF * gain("R210", "R211"), U203_VREF * gain("R212", "R213")


def make_deck(board, adapter, rv1, vz, fixture, case, *, load=None, dc=False):
    deck = Deck(board, f"SH-101 power {case}, {adapter:g} V")

    def xml(ref, pin):
        return board.net_of(ref, pin, "synth")

    ground = xml("D4", 2)
    vin = board.net_of("S1", 5, "control")
    rails = {
        "+9V": xml("F201", 1), "+18V": xml("U202", 1), "-18V": xml("U203", 1),
        "+15V": xml("U1", 7), "+14V": xml("Q3", 1), "+5V": xml("U2", 1), "-5V": xml("U2", 7),
        "CPU_Vcc": board.net_of("S1", 3, "control"),
    }
    deck.include(COMMON / "models/generic_opamp.lib")
    deck.include(HERE / "model/m5218l.lib")
    deck.include(HERE / "model/fixtures.lib")
    if dc:
        deck.stub_v("adapter", vin, ground, adapter, reason="ideal adapter at DC operating point")
        # Seed Newton iteration on the forward-biased D6 branch of the powered CPU regulator.
        deck.directive(f".nodeset V({rails['CPU_Vcc']})=5 V({xml('U1', 1)})=5.6")
    else:
        deck.stub_pwl("adapter", vin, ground, [(0, 0), (RAMP_START, 0), (RAMP_END, adapter)],
                      reason="ideal DC adapter, 1 ms bench ramp")
    deck.stub_v("gnd", ground, "0", 0, reason="SPICE reference")
    deck.add(CIRCUIT, "synth")
    deck.add_part("D4", "synth", model="D4_SWEEP")
    deck.directive("* D4: hypothetical breakdown voltage at IBV=1 mA, near operating current.")
    deck.directive(f".model D4_SWEEP D(IS=1n N=1.5 RS=5 CJO=100p BV={vz:g} IBV=1m)")
    deck.add_part("RV1", "synth", position=rv1)
    deck.add_part("RV2", "synth", position=0.5)
    for side, refs in PASSIVE_LOADS.items():
        deck.add(refs, side)
    deck.stub_v("clk_low", xml("R33", 2), ground, 0, reason="R33 pulling up an asserted low CLK")
    deck.stub_v("gate_low", xml("R47", 1), ground, 0,
                reason="R47 pulling up an asserted low GATE_OUT")
    deck.stub_v("dac_sum", xml("R62", 2), ground, 0,
                reason="U9A virtual ground; RV2/R62 DAC offset current only")
    deck.stub_r("backup_open", xml("D15", 2), ground, "1T",
                reason="numerical reference for unconnected external battery backup")
    for ref in ("U1", "U2"):
        deck.add_subckt(ref, "M5218L_BEH", "synth", reason="generic non-vendor dual op amp")

    deck.add_subckt("S1", "S1_ON_BEH", "control", reason="closed power switch, both poles")
    deck.add_subckt("F201", "F201_CLOSED_BEH", "synth", reason="PTC ideal closed below trip")
    deck.add_subckt("D206", "SMAJ24CA_BEH", "synth", reason="generic symmetric TVS")
    deck.add_subckt("U204", "TPS26600_BEH", "synth", reason="ideal closed eFuse input/return")
    inductance = spice_value(board.part("L204", "synth").value)
    deck.directive(f"L204 {xml('L204', 1)} {xml('L204', 2)} {inductance}")
    deck.directive("* Ideal sources at U202/U203 outputs, replacing LT3471 + both LDOs.")
    deck.directive(f"Xrevb_rails {xml('U201', 8)} {ground} {rails['+18V']} {rails['-18V']} "
                   f"REVB_RAILS_BEH vpos={fixture.positive:.9g} vneg={fixture.negative:.9g}")
    deck.directive("* JP1 open in XML. Converter internals and its raw-side components are outside the ideal fixture.")
    if load is not None:
        deck.stub_pwl("load_command", "bench_load_amp", ground, load,
                      reason="common electronic load command, 1 V = 1 A per rail")
        deck.directive("* Bload_*: independent electronic loads for the omitted consumers.")
        for label, node in rails.items():
            sign = -1 if RAILS[label] < 0 else 1
            name = label.replace("+", "p").replace("-", "n")
            deck.directive(f"Bload_{name} {node} {ground} "
                           f"I={sign}*V(bench_load_amp,{ground})"
                           f"*max(0,min(1,{sign}*V({node},{ground})/{LOAD_KNEE}))")
    probes = {
        **rails,
        "adapter": vin,
        "DC_VIN": xml("U201", 8),
        "D4_K": xml("D4", 1),
        "U1B_inverting": xml("U1", 6),
        "U2A_reference": xml("U2", 3),
        "U2B_inverting": xml("U2", 6),
        "U2B_driver": "xu2.xgeneric.xb.drv",
        "U1A_output": xml("U1", 1),
        "D6_cathode": xml("D6", 1),
        "CV_clamp": xml("D13", 1),
    }
    return deck, probes


def simulate(board, adapter, rv1, vz, fixture, case, *, load=None, stop=STOP, step=1e-4):
    deck, probes = make_deck(board, adapter, rv1, vz, fixture, case, load=load)
    path = deck.write(WORK / f"{case}.cir")
    vectors = list(dict.fromkeys(f"v({node})" for node in probes.values()))
    wave = ngrun.run(path, tran=(step, stop), vectors=vectors, work_dir=WORK, timeout=45)
    return wave.time, {label: wave.v(node) for label, node in probes.items()}


def operating_point(board, rv1, vz, fixture, case):
    deck, probes = make_deck(board, CAL_ADAPTER, rv1, vz, fixture, case, dc=True)
    executable = (ngrun.HOMEBREW_NGSPICE if ngrun.HOMEBREW_NGSPICE.is_file()
                  else shutil.which("ngspice"))
    if executable is None:
        raise ngrun.NgspiceError("ngspice not found")
    scale = f"v({probes['adapter']})"
    vectors = tuple(dict.fromkeys(f"v({node})" for node in probes.values() if node != probes["adapter"]))
    with tempfile.TemporaryDirectory(prefix="op-", dir=WORK) as temp:
        raw = Path(temp) / "op.raw"
        path = deck.write(WORK / f"{case}.cir")
        deck.directive(f'.control\nset filetype=ascii\nset numdgt=15\nop\nsetscale {scale}\n'
                       f'cd "{temp}"\nwrite op.raw {" ".join(vectors)}\nquit\n.endc')
        batch = deck.write(Path(temp) / "batch.cir")
        run = subprocess.run([executable, "-n", "-b", batch], cwd=WORK,
                             capture_output=True, text=True, timeout=15)
        if run.returncode or not raw.is_file() or "Error:" in run.stderr:
            raise ngrun.NgspiceError(f"{path}: operating point failed\n{run.stdout}\n{run.stderr}")
        wave = ngrun.read_raw(raw)
        return {label: float(wave.v(node)[0]) for label, node in probes.items()}


def calibrate(board, vz, fixture):
    """Find the RV1 band and its 5 V setting at the passive-load DC operating point."""
    readings = {}

    def evaluate(position):
        if position not in readings:
            case = f"trim_{fixture.name}_{vz:.1f}_{position:.8f}"
            readings[position] = operating_point(board, position, vz, fixture, case)
        return readings[position]["+5V"]

    maximum, minimum = evaluate(0.0), evaluate(1.0)
    center = evaluate(0.5)
    if not minimum <= center <= maximum:
        raise ValueError(f"unexpected RV1 response for {fixture.name}, Vz={vz:g}: "
                         f"{maximum:g}, {center:g}, {minimum:g} V")

    def crossing(target):
        if target >= maximum:
            return 0.0
        if target <= minimum:
            return 1.0
        lo, hi = 0.0, 1.0
        for _ in range(20):
            vlo, vhi = evaluate(lo), evaluate(hi)
            fraction = (vlo - target) / (vlo - vhi)
            mid = lo + (hi - lo) * max(0.1, min(0.9, fraction))
            vmid = evaluate(mid)
            if abs(vmid - target) <= 1e-6:
                return mid
            if vmid > target:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2

    lower, upper = TARGET_5V - TRIM_TOL, TARGET_5V + TRIM_TOL
    position = crossing(TARGET_5V)
    band = (crossing(upper), crossing(lower)) if maximum >= lower and minimum <= upper else None
    evaluate(position)
    return Trim(vz, position, band, (readings[0.0], readings[1.0]), readings[0.5], readings[position])


def limits(rail, fixture):
    if rail == "+9V":
        return 9 - 1e-6, 12 + 1e-6
    setpoint = fixture.setpoint(rail)
    if setpoint is not None:
        return setpoint - 1e-6, setpoint + 1e-6
    target = RAILS[rail]
    tolerance = abs(target) * 0.05
    return target - tolerance, target + tolerance


def settle_time(t, values, start, stop, reference, tolerance):
    wt, wy = meas.window(t, values, start, stop)
    outside = np.flatnonzero(np.abs(wy - reference) > tolerance)
    if not len(outside):
        return 0.0
    last = outside[-1]
    if last == len(wt) - 1:
        return None
    return float(wt[last + 1] - start)


def measure_case(case, t, signals, windows, fixture, *, trimmed):
    rows = []
    plateau = {}
    command = {"10mA": 10, "30mA": 30, "return10mA": 10, "cold10mA": 10}
    for level, window in windows.items():
        for rail in RAILS:
            stats = meas.stats(t, signals[rail], *window)
            plateau[level, rail] = stats.mean
            low, high = limits(rail, fixture)
            setpoint = fixture.setpoint(rail)
            category = SCHEME if trimmed or rail == "+9V" else D4_DEPENDENT
            status = "PASS" if low <= stats.minimum <= stats.peak <= high else "FAIL"
            reference = f"{low:.2f}…{high:.2f}, по минимуму и максимуму полки"
            if rail == "+9V":
                tracking = meas.stats(t, signals[rail] - signals["adapter"], *window)
                if max(abs(tracking.minimum), abs(tracking.peak)) > 1e-6:
                    status = "FAIL"
                reference = "9…12 В и совпадение с адаптером до 1 мкВ"
            if setpoint is not None:
                category, status = MODEL, "INFO"
                reference = f"{setpoint:+.6f} В задано заглушкой"
            rows.append(Result(category, f"{case}/{level}", rail, "среднее", stats.mean, "В",
                               reference, status))
            rows.append(Result(category, f"{case}/{level}", rail, "размах на полке",
                               1000 * stats.peak_to_peak, "мВ", "< 1, порог стенда",
                               "PASS" if stats.peak_to_peak < 0.001 else "FAIL"))
            if level in command:
                available = stats.minimum if RAILS[rail] > 0 else -stats.peak
                actual = command[level] * max(0, min(1, available / LOAD_KNEE))
                rows.append(Result(MODEL, f"{case}/{level}", rail, "минимум тока заглушки",
                                   actual, "мА", f"{command[level]} мА запрошено", "INFO"))
        gap = meas.stats(t, signals["-5V"] - signals["-18V"], *window).minimum
        driver_gap = meas.stats(t, signals["U2B_driver"] - signals["-18V"], *window).minimum - 0.5
        rows.append(Result(SCHEME, f"{case}/{level}", "U2B", "запас выхода до V−", gap,
                           "В", "минимум на полке, V(U2.7) − V(U2.4)", "INFO"))
        rows.append(Result(MODEL, f"{case}/{level}", "U2B", "запас драйвера до нижнего ограничения",
                           driver_gap, "В", "минимум на полке, порог V− + 0,5 В в модели ОУ", "INFO"))
        cap_voltage = -meas.stats(t, signals["-18V"], *window).minimum
        rows.append(Result(SCHEME if fixture.name == "ldo" else MODEL, f"{case}/{level}", "C8",
                           "|U| на отрицательной шине", cap_voltage, "В", "≤ 16 В по XML",
                           "PASS" if cap_voltage <= 16 else "FAIL"))
        if level == "R" or level == "cold10mA":
            for name in sorted(signals.keys() - RAILS.keys()):
                value = meas.stats(t, signals[name], *window).mean
                category = D4_DEPENDENT if name in {"D4_K", "U1B_inverting"} else MODEL
                rows.append(Result(category, f"{case}/{level}", name, "среднее", value,
                                   "В", "", "INFO"))
            lc = meas.stats(t, signals["DC_VIN"], *window)
            freq = meas.frequency(t, signals["DC_VIN"], level=lc.mean, start=window[0], stop=window[1])
            rows.append(Result(MODEL, f"{case}/{level}", "DC_VIN", "размах на полке",
                               1000 * lc.peak_to_peak, "мВ", "L204/C201/C202, потери исключены", "INFO"))
            rows.append(Result(MODEL, f"{case}/{level}", "DC_VIN", "частота звона",
                               freq, "Гц", "L204/C201/C202", "INFO", "порядок величины"))

    first = next(iter(windows))
    for rail in RAILS:
        value = plateau[first, rail]
        turn_on = meas.stats(t, signals[rail], 0, windows[first][1])
        startup_ref = ("артефакт общей модели M5218L"
                       if rail in {"+15V", "+14V", "+5V", "-5V", "CPU_Vcc"} else "фронт заглушки")
        for metric, extreme in (("минимум при запуске", turn_on.minimum), ("максимум при запуске", turn_on.peak)):
            rows.append(Result(MODEL, f"{case}/{first}", rail, metric, extreme, "В", startup_ref, "INFO"))
        nominal = fixture.setpoint(rail) or RAILS[rail]
        tol = max(0.01, abs(nominal) * 0.01)
        if abs(value) < 0.1:
            delay = None
        else:
            delay = settle_time(t, signals[rail], RAMP_START, windows[first][1], value, tol)
        rows.append(Result(MODEL, f"{case}/{first}", rail, "запуск до полосы 1%",
                           None if delay is None else 1000 * delay, "мс",
                           "от фронта адаптера, к своей полке", "INFO", "порядок величины"))

    if "30mA" in windows:
        for start, before, after in [(STEP_UP, "10mA", "30mA"),
                                     (STEP_DOWN, "30mA", "return10mA")]:
            stop = windows[after][1]
            tag = f"{case}/{before}→{after}"
            for rail in RAILS:
                stats = meas.stats(t, signals[rail], start, stop)
                delta = plateau[after, rail] - plateau[before, rail]
                rows.append(Result(MODEL, tag, rail, "сдвиг полки", 1000 * delta, "мВ", "", "INFO"))
                rows.append(Result(MODEL, tag, rail, "полный размах ступени",
                                   1000 * stats.peak_to_peak, "мВ", "включает сдвиг полки", "INFO"))
                excursion = max(0, stats.peak - max(plateau[before, rail], plateau[after, rail]),
                                min(plateau[before, rail], plateau[after, rail]) - stats.minimum)
                rows.append(Result(MODEL, tag, rail, "выброс за пределы полок",
                                   1000 * excursion, "мВ", "", "INFO"))
                delay = settle_time(t, signals[rail], start, stop, plateau[after, rail], 0.01)
                rows.append(Result(MODEL, tag, rail, "возврат в полосу ±10 мВ",
                                   None if delay is None else 1000 * delay, "мс",
                                   "от начала ступени", "INFO", "порядок величины"))
    return rows


def negative_control(trim, fixture, reference):
    """Move one pin in a scratch XML so the common board join sees the open contact."""
    source = ET.parse(CONTROL_XML)
    nets = source.getroot().find("nets")
    existing = nets.find("./net[@name='/POWER_9V_ON']")
    contact = existing.find("./node[@ref='S1'][@pin='6']")
    existing.remove(contact)
    code = max(int(net.get("code")) for net in nets) + 1
    isolated = ET.SubElement(nets, "net", name="/POWER_S1_FAULT_OPEN", code=str(code))
    isolated.append(contact)
    with tempfile.TemporaryDirectory(prefix="negative-", dir=WORK) as temp:
        path = Path(temp) / "control.xml"
        source.write(path, encoding="utf-8")
        faulty = Board.load(control_path=path)
        t, signals = simulate(faulty, CAL_ADAPTER, trim.position, trim.vz, fixture,
                              "negative_open_S1_6", stop=1.6)
    value = meas.stats(t, signals["+9V"], *WINDOWS["R"]).mean
    low, high = limits("+9V", fixture)
    ok = low <= reference <= high and not low <= value <= high
    return Result(SCHEME, "обрыв S1.6", "+9V", "среднее", value, "В",
                  f"исправный {reference:.3f} В, при обрыве вне 9…12 В", "PASS" if ok else "FAIL")


def measure_trim(trim, fixture):
    case = f"{fixture.name}/DC/Vz={trim.vz:g}"
    readings = (("упор 0", trim.endpoints[0]), ("середина", trim.center),
                ("упор 1", trim.endpoints[1]), (f"ближайшая к 5 В позиция {trim.position:.6f}", trim.adjusted))
    rows = []
    for position, signals in readings:
        for rail in RAILS:
            low, high = limits(rail, fixture)
            setpoint = fixture.setpoint(rail)
            category = MODEL if setpoint is not None else SCHEME if rail == "+9V" else D4_DEPENDENT
            reference = (f"{setpoint:+.6f} В задано заглушкой" if setpoint is not None else f"{low:.2f}…{high:.2f} В")
            rows.append(Result(category, f"{case}/{position}", rail, "напряжение DC", signals[rail],
                               "В", reference, "INFO"))
        rows.append(Result(D4_DEPENDENT, f"{case}/{position}", "D4.K", "напряжение DC",
                           signals["D4_K"], "В", "фактическое напряжение на модели D4", "INFO"))
    rows.append(Result(D4_DEPENDENT, case, "+5V", "ошибка подстройки RV1", 1000 * trim.error, "мВ",
                       "≤ 1 мВ на шине +5 В", "PASS" if trim.error <= TRIM_TOL else "FAIL"))
    if trim.band is not None:
        low, high = trim.band
        rows.extend(Result(D4_DEPENDENT, case, "RV1", metric, 100 * value, "%", "доля хода RV1", "INFO")
                    for metric, value in (("начало диапазона 5 В ±1 мВ", low),
                                          ("конец диапазона 5 В ±1 мВ", high),
                                          ("запас до ближайшего упора", trim.margin)))
    return rows


def result_summary(rows):
    return {category: {status: sum(row.category == category and row.status == status for row in rows)
                       for status in ("PASS", "FAIL", "INFO")}
            for category in (SCHEME, D4_DEPENDENT, MODEL)}


def save_results(rows, sweeps, selected, summary):
    header = ("Класс", "Сверка", "Прогон", "Узел", "Измерение", "Значение", "Ед.", "Цель / примечание", "Итог")
    directory = HERE / "results"
    directory.mkdir(exist_ok=True)
    records = [(row.category, row.comparison, row.case, row.subject, row.metric,
                "—" if row.value is None else f"{row.value:.9g}", row.unit, row.reference, row.status)
               for row in rows]
    with (directory / "power.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(records)
    lines = ["# Питание SH-101", "", D4_NOTE, "",
             f"Стресс-прогоны при Vz = {selected.vz:g} В, RV1 = {selected.position:.7f}, RV2 = 0,5.", "",
             "| Класс | PASS | FAIL | INFO |", "| --- | ---: | ---: | ---: |"]
    lines.extend(f"| {category} | {counts['PASS']} | {counts['FAIL']} | {counts['INFO']} |"
                 for category, counts in summary.items())
    lines.extend(["", "## Развёртка D4", "",
                  "Адаптер 10,5 В, пассивная нагрузка. Напряжения в вольтах между упорами RV1."
                  " В последнем столбце указаны участки хода, где +5 В входит в 4,999…5,001 В.", "",
                  "Пределы стенда в вольтах: +9V — 9…12, +15V — 14,25…15,75, +14V — 13,30…14,70,"
                  " +5V и CPU_Vcc — 4,75…5,25, −5V — −5,25…−4,75."
                  " Уровни шин U202 и U203 задаются сценарием.", ""])
    labels = ["Сценарий Rev-B", "Vz, В", *RAILS, "+5V при RV1 = 50%, В", "RV1 для 5 В ±1 мВ, %"]
    lines.extend(["| " + " | ".join(labels) + " |", "|" + " --- |" * len(labels)])
    for fixture, trims in sweeps:
        for trim in trims:
            voltages = []
            for rail in RAILS:
                low, high = sorted(point[rail] for point in trim.endpoints)
                voltages.append(f"{low:.3f}" if high - low < 1e-6 else f"{low:.3f}…{high:.3f}")
            band = "—" if trim.band is None else f"{100 * trim.band[0]:.3f}…{100 * trim.band[1]:.3f}"
            values = [fixture.name, f"{trim.vz:.1f}", *voltages, f"{trim.center['+5V']:.6f}", band]
            lines.append("| " + " | ".join(values) + " |")
    lines.extend(["", "## Все измерения", "", "| " + " | ".join(header) + " |", "|" + " --- |" * len(header)])
    lines.extend("| " + " | ".join(field.replace("|", r"\|") for field in record) + " |" for record in records)
    (directory / "power.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def save_plots(t, signals, trim, fixture):
    directory = HERE / "plots"
    # Limit samples for readability, preserving the full traces in the measurement.
    startup = t <= 0.60
    labels = {"+18V": f"U202 ({fixture.positive:+.2f} В)".replace(".", ","),
              "-18V": f"U203 ({fixture.negative:g} В)".replace("-", "−")}
    plot.chart(directory / "power.svg",
               {labels.get(rail, rail): (1000 * t[startup][::4], signals[rail][startup][::4]) for rail in RAILS},
               title=f"Холодный запуск SH-101 · адаптер 10,5 В · Rev-B LDO · Vz = {trim.vz:g} В",
               xlabel="Время, мс", ylabel="Напряжение, В")
    nearby = (t >= STEP_UP - 0.01) & (t <= STEP_UP + 0.25)
    plot.chart(directory / "power-step.svg",
               {rail: (1000 * (t[nearby] - STEP_UP),
                       1000 * (signals[rail][nearby] - meas.at(t, signals[rail], STEP_UP)))
                for rail in ("+15V", "+14V", "+5V", "-5V", "CPU_Vcc")},
               title=f"Ступень 10 → 30 мА на шину · адаптер 10,5 В · Rev-B LDO · Vz = {trim.vz:g} В",
               xlabel="Время относительно ступени, мс", ylabel="Изменение напряжения, мВ")


def save_cold_plot(t, signals, trim):
    startup = t <= 0.012
    plot.chart(HERE / "plots/power-cold12.svg",
               {rail: (1000 * t[startup], signals[rail][startup])
                for rail in ("+15V", "+14V", "+5V", "-5V", "CPU_Vcc")},
               title=f"Артефакт модели M5218L · адаптер 12 В, 10 мА на шину · Vz = {trim.vz:g} В",
               xlabel="Время, мс", ylabel="Напряжение, В")


def main():
    WORK.mkdir(exist_ok=True)
    board = Board.load()
    expect_board(board)
    positive, negative = ldo_setpoints(board)
    ldo = RailFixture("ldo", positive, float(round(negative)))
    legacy = RailFixture("ideal18", 18.0, -18.0)
    rows = [
        Result(SCHEME, "Rev-B/XML", "U202", "уставка по делителю", positive, "В",
               "FB = +1.185 В по проекту Rev-B", "INFO"),
        Result(SCHEME, "Rev-B/XML", "U203", "уставка по делителю", negative, "В",
               "FB ≈ −1.179 В по локальной модели TI", "INFO"),
        Result(SCHEME, "Service Notes, PDF стр. 6", "CV OUT", "VR-1, PLAY (вне стенда питания)", 2.75,
               "В", "2.75 ± 0.001 В", "INFO", "по цифре Roland"),
    ]
    sweeps = [(fixture, [calibrate(board, vz, fixture) for vz in ZENER_VOLTAGES])
              for fixture in (ldo, legacy)]
    for fixture, trims in sweeps:
        for trim in trims:
            rows.extend(measure_trim(trim, fixture))
    candidates = sweeps[0][1]
    viable = [trim for trim in candidates if trim.error <= TRIM_TOL]
    selected = max(viable, key=lambda trim: trim.margin) if viable else min(candidates, key=lambda trim: trim.error)
    print(f"power: Vz={selected.vz:g} V, RV1={selected.position:.7f}; starting load and cold-start runs",
          flush=True)
    for fixture, _ in sweeps:
        for adapter in INPUTS:
            case = f"{fixture.name}/{adapter:g}V"
            file_label = case.replace("/", "_")
            t, signals = simulate(board, adapter, selected.position, selected.vz, fixture, file_label, load=FULL_LOAD)
            rows.extend(measure_case(case, t, signals, WINDOWS, fixture, trimmed=bool(viable)))
            cold_t, cold_signals = simulate(board, adapter, selected.position, selected.vz, fixture,
                                            f"{file_label}_cold10mA", load=((0, .01),), stop=1.6)
            rows.extend(measure_case(case, cold_t, cold_signals, COLD_WINDOWS, fixture, trimmed=bool(viable)))
            if adapter == CAL_ADAPTER:
                calibrated = meas.stats(t, signals["+5V"], *WINDOWS["R"])
                error = max(abs(calibrated.minimum - TARGET_5V), abs(calibrated.peak - TARGET_5V))
                rows.append(Result(D4_DEPENDENT, f"{case}/R", "+5V", "ошибка после холодного пуска",
                                   1000 * error, "мВ", "≤ 1 мВ на всей пассивной полке",
                                   "PASS" if error <= TRIM_TOL else "FAIL"))
                if fixture == ldo:
                    reference = meas.stats(t, signals["+9V"], *WINDOWS["R"]).mean
                    rows.append(negative_control(selected, fixture, reference))
                    save_plots(t, signals, selected, fixture)
            if adapter == 12 and fixture == ldo:
                save_cold_plot(cold_t, cold_signals, selected)
    summary = result_summary(rows)
    save_results(rows, sweeps, selected, summary)
    failures = summary[SCHEME]["FAIL"]
    print(f"power: scheme FAIL={failures}, D4 FAIL={summary[D4_DEPENDENT]['FAIL']}, "
          f"model FAIL={summary[MODEL]['FAIL']}; results/power.csv, results/power.md, plots/power.png")
    return int(failures != 0)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, KeyError, ValueError, ngrun.NgspiceError, subprocess.SubprocessError, SystemExit) as error:
        if isinstance(error, SystemExit) and isinstance(error.code, int):
            raise
        print(f"power: could not verify: {error}", file=sys.stderr)
        sys.exit(2)
