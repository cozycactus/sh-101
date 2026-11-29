#!/usr/bin/env python3
"""Exercise the SH-101 DAC and analog demultiplexer from the board XML."""
import csv
from dataclasses import dataclass, replace
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic
from xml.etree.ElementTree import ParseError

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
COMMON = HERE.parent / "common"
sys.path.insert(0, str(COMMON))
from synthsim import Board, Deck, meas, ngrun, plot  # noqa: E402

SYNTH = "synth"
CONTROL = "control"
WORK = HERE / "work"
RESULTS = HERE / "results"
MAX_STEP = 2e-6
STATIC_STEP = 15e-6
SAMPLE_MARGIN = 30e-6
EDGE = 2e-6
BLANK = 60e-6
TRACK = 0.75e-3
HOLD = 3.5e-3
SERVICE_TOL = 0.001
SEMITONE = 1 / 12
D4_SWEEP = tuple(tenths / 10 for tenths in range(56, 73))
REFERENCE_BV = 6.5

BEHAVIOR = "качественно"
ROLAND = "по цифре Roland"
TIMING = "порядок величины"
D4_DEPENDENT = "зависит от D4"

# With an inverting summer, sending raw DB[5:0]=111111 gives code zero.
# Test modes are pitch code, range code, KCV target, range target.
MODES = {
    "Вход в TEST MODE": (0, 0, 0, 0),
    "LOAD": (0, 0, 0, 0),
    "PLAY": (33, 0, 2.75, 0),
    "ARPEGGIO DOWN": (30, 0, 2.5, 0),
    "ARPEGGIO U&D": (57, 0, 4.75, 0),
    "ARPEGGIO UP": (0, 57, 0, 4.75),
}
NOTE_TARGETS = {
    "L lowest F": (5, 0.417),
    "M lowest F": (17, 1.417),
    "H lowest F": (29, 2.417),
    "H highest C": (60, 5.0),
}
RANGE_TARGETS = {"16′": (12, 1), "8′": (24, 2), "4′": (36, 3), "2′": (48, 4)}
MODE_SIGNALS = ("CV_OUT", "KCV", "Range")
# Addresses in order DB6 (A), DB7 (B): 00, 10, 01, 11.
KCV, RANGE, RANDOM, PARK = range(4)
DATA_PINS = tuple(range(12, 20))
LED_PINS = (21, 22, 23, 36, 37)  # P20/P21/P22, P25, P26

DAC_PARTS = (
    "C18 C23 C24 C26 C27 C28 C29 C30 C65 D16 Q10 Q15 Q16 Q17 Q18 Q19 Q20 Q21 R48 R50"
).split() + [f"R{i}" for i in range(53, 83)]
POWER_PARTS = "U1 U2 Q3 C2 C3 C7 C16 D6 R2 R3 R4 R5 R6 R7 R12"
SUPPLY_SIGNALS = ("D4.K", "+15V", "+14V", "+5V", "-5V", "CPU VCC")
# Ideal upstream boundaries in the power node's Rev-B ldo fixture.
UPSTREAM_SUPPLIES = (
    ("+9V", 10.5, "adapter"),
    ("/+18V MAXIMUM", 17.49234, "positive_ldo"),
    ("/-18V MAXIMUM", -10.0, "negative_ldo"),
)


@dataclass(frozen=True)
class Frame:
    code: int
    channel: int
    duration: float
    port2: int = 0


@dataclass(frozen=True)
class Row:
    name: str
    category: str
    target: str
    value: float
    unit: str
    status: str


def net(board, ref, pin):
    return board.net_of(ref, pin, SYNTH)


def rail(board, name):
    return board.merged_net(SYNTH, name)


def add_dac(deck, *, tune=0.5, linearity=0.5):
    """Add only the XML-derived DAC, three holds, and LED drivers to a Deck."""
    for file in ("4050", "14556", "4052"):
        deck.include(HERE / "model" / f"{file}.lib")
    deck.add(DAC_PARTS, SYNTH)
    for ref, model, reason in (
        ("U7", "4050_BEH", "non-inverting CMOS buffers, 1 ohm output"),
        ("U8", "HD14556B_BEH", "active-low LED decoder"),
        ("U9", "TL062_DUAL", "TI SLOJ063: DAC summer and CV output buffer"),
        ("U10", "4052B_BEH", "behavioral analog multiplexer, Ron=125 ohm"),
        ("U11", "TL062_DUAL", "TI SLOJ063: RANDOM and RANGE buffers"),
    ):
        deck.add_subckt(ref, model, SYNTH, reason=reason)
    deck.add_part("RV2", SYNTH, position=tune)
    deck.add_part("RV3", SYNTH, position=linearity)


class Program:
    """CPU stimulus with the data bus updated while Y3 is selected."""

    def __init__(self, initial_code=0):
        self.frames = [Frame(initial_code, KCV, TRACK)]
        self.marks = {}

    @property
    def stop(self):
        return sum(frame.duration for frame in self.frames)

    def sample(self, channel, code, name=None, *, port2=0):
        previous = self.frames[-1]
        self.frames.extend((
            Frame(previous.code, PARK, BLANK, previous.port2),
            Frame(code, PARK, BLANK, port2),
            Frame(code, channel, TRACK, port2),
        ))
        if name is not None:
            self.marks[name] = self.stop - SAMPLE_MARGIN

    def park(self, code, name, *, port2=0):
        previous = self.frames[-1]
        self.frames.extend((Frame(previous.code, PARK, BLANK, previous.port2),
                            Frame(code, PARK, HOLD, port2)))
        self.marks[name] = self.stop - SAMPLE_MARGIN

    def drive(self, deck):
        def state(frame):
            db = (63 - frame.code) | (frame.channel << 6)
            p2 = frame.port2
            return tuple((db >> i) & 1 for i in range(8)) + tuple(
                (p2 >> i) & 1 for i in (0, 1, 2, 5, 6)
            )

        states = [state(frame) for frame in self.frames]
        board = deck.board
        ground = rail(board, "GNDPWR")
        cpu_supply = net(board, "U6", 40)
        for index, pin in enumerate(DATA_PINS + LED_PINS):
            previous = states[0][index]
            points = [(0, previous)]
            t = 0.0
            for frame, after in zip(self.frames, states[1:]):
                t += frame.duration
                bit = after[index]
                if bit != previous:
                    points.extend(((t, previous), (t + EDGE, bit)))
                    previous = bit
            logic = f"cpu_bit_{pin}"
            deck.stub_pwl(logic, logic, ground, points, reason=f"U6 pin {pin}, 0/1 word")
            deck.directive(f"Bcpu_{pin} {net(board, 'U6', pin)} {ground}"
                           f" V=V({logic},{ground})*V({cpu_supply},{ground})")


class Bench:
    def __init__(self, board, program, name, *, bv):
        self.program = program
        self.bv = bv
        self.board = board
        self.name = name
        self.nodes = {
            "DAC": net(board, "U9", 1),
            "SUM": net(board, "U9", 2),
            "CV_OUT": net(board, "U9", 6),
            "KCV": net(board, "U10", 1),
            "Range": net(board, "U10", 5),
            "Random": net(board, "U10", 2),
            "Random buffer": net(board, "U11", 1),
            "Range buffer": net(board, "U11", 7),
            "Mux VDD": net(board, "U10", 16),
            "D4.K": net(board, "D4", 1),
            "+15V": net(board, "U1", 7),
            "+14V": net(board, "Q3", 1),
            "+5V": rail(board, "+5V"),
            "-5V": rail(board, "-5V"),
            "CPU VCC": net(board, "U6", 40),
        }

    def run(self, controls, *, tag=None, extra_nodes=(), step=MAX_STEP, static=False):
        width, tune, linearity = controls
        board = self.board
        deck = Deck(board, f"SH-101 DAC: {self.name}")
        add_dac(deck, tune=tune, linearity=linearity)
        ground = rail(board, "GNDPWR")
        deck.stub_v("ground", ground, "0", 0, reason="SPICE reference")
        deck.add(POWER_PARTS, SYNTH)
        deck.add_part("RV1", SYNTH, position=width)
        deck.add_part("D4", SYNTH, model="D4_SWEEP")
        # Match the power sweep's hypothetical breakdown card at 1 mA.
        deck.directive(f".model D4_SWEEP D(IS=1n N=1.5 RS=5 CJO=100p BV={self.bv:.9f} IBV=1m)")
        for name, voltage, suffix in UPSTREAM_SUPPLIES:
            deck.stub_v(suffix, rail(board, name), ground, voltage, reason="upstream power boundary")
        deck.stub_v("S1_on", board.net_of("S1", 2, CONTROL), board.net_of("S1", 3, CONTROL),
                    0, reason="closed S1 supply contact")
        deck.stub_r("cpu_supply_load", self.nodes["CPU VCC"], ground, "10k",
                    reason="DC load for D6; processor supply current is outside the model")
        self.program.drive(deck)
        path = WORK / f"{tag or self.name}.cir"
        vectors = [f"v({node})" for node in (*self.nodes.values(), *extra_nodes)]
        return self.solve(deck, path, vectors, step, width, static=static)

    def solve(self, deck, path, vectors, step, width, *, static):
        # These guesses are released after the initial Newton passes. U2A follows
        # the +5 V reference and U1A compensates the forward drop across D6.
        seed = (f".nodeset V({self.nodes['+5V']})=5 V({self.nodes['CPU VCC']})=5 "
                f"V({net(self.board, 'U1', 1)})=5.6")
        rail_15 = self.nodes["+15V"]
        seeds = (f"V({rail_15})=12", f"V({rail_15})=15",
                 f"V({rail_15})=15 V({self.nodes['-5V']})=-5",
                 f"V({rail_15})=15 V({self.nodes['D4.K']})={self.bv:g}")
        circuit = deck.render().removesuffix(".end\n")
        if static:
            # The unselected capacitors start discharged. The constant PLAY
            # word then drives KCV while C28/C29 hold through the transient.
            circuit += f".ic V({self.nodes['Range']})=0 V({self.nodes['Random']})=0\n"
        # Gear damps numerical ringing at the mux edges. The relative and
        # current tolerances let the JFET Newton iterates settle near cutoff.
        # The constant-word RV1 sweep has no edges and can keep tighter current tolerance.
        abstol = "1e-12" if static else "1e-10"
        options = f".options method=gear reltol=1e-3 vntol=1e-7 abstol={abstol} itl4=100"
        for index, guess in enumerate(seeds):
            path.write_text(f"{circuit}{seed} {guess}\n{options}\n.end\n", encoding="utf-8")
            try:
                return ngrun.run(path, tran=(step, self.program.stop), vectors=vectors,
                                 work_dir=WORK, timeout=30)
            except ngrun.NgspiceError as error:
                dc_failure = any(message in str(error) for message in
                                 ("initial timepoint", "Transient op started"))
                if not dc_failure or index == len(seeds) - 1:
                    raise
                print(f"Retry DC {path.stem}, BV={self.bv:g}, RV1={width:.8g}: {seeds[index + 1]}",
                      file=sys.stderr)

    def value(self, wave, signal, mark):
        return meas.at(wave.time, wave.v(self.nodes[signal]), self.program.marks[mark])


def verify_board(board):
    expected = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    for source, parts in expected.items():
        board.expect(parts, board=source)


def check_voltage(rows, name, actual, goal, *, category=ROLAND):
    rows.append(Row(name, category, f"{goal:g} В ± {SERVICE_TOL * 1000:g} мВ", actual, "В",
                    "PASS" if abs(actual - goal) <= SERVICE_TOL else "FAIL"))


def check_bound(rows, name, actual, limit, unit, *, at_least=False, category=BEHAVIOR):
    passed = actual >= limit if at_least else actual <= limit
    direction = "≥" if at_least else "≤"
    rows.append(Row(name, category, f"{direction} {limit:g} {unit}", actual, unit,
                    "PASS" if passed else "FAIL"))


def calibrate(bench):
    """Set the three physical trimmers at the reference BV."""
    names = ("LOAD", "PLAY", "ARPEGGIO DOWN")
    targets = np.array([MODES[name][2] for name in names])
    controls = np.full(3, 0.5)

    def measure(values):
        wave = bench.run(values)
        return np.array([bench.value(wave, "CV_OUT", mode) for mode in names])

    voltage = initial = measure(controls)
    for _ in range(6):
        if np.max(np.abs(targets - voltage)) <= SERVICE_TOL / 10:
            break
        deltas = np.diag(np.where(controls > 0.999, -0.001, 0.001))
        jacobian = np.column_stack([
            (measure(controls + delta) - voltage) / delta[i]
            for i, delta in enumerate(deltas)
        ])
        # A bounded least-squares step also handles an insensitive trimmer.
        correction = np.linalg.lstsq(jacobian, targets - voltage, rcond=None)[0]
        updated = np.clip(controls + correction, 0, 1)
        if np.array_equal(updated, controls):
            break
        controls = updated
        voltage = measure(controls)
    return controls, initial


def transfer(bench, wave, rows, label=""):
    cv = np.array([bench.value(wave, "CV_OUT", code) for code in range(64)])
    kcv = np.array([bench.value(wave, "KCV", code) for code in range(64)])
    for signal, values in (("CV_OUT", cv), ("KCV", kcv)):
        steps = np.diff(values)
        # Absolute scale comes from the regulator; step uniformity comes from the DAC.
        check_bound(rows, f"{label}{signal} максимальная ошибка шага",
                    np.max(np.abs(steps - SEMITONE)) * 1e3, 1, "мВ", category=ROLAND)
        check_bound(rows, f"{label}{signal} максимальное отклонение от среднего шага",
                    np.max(np.abs(steps - steps.mean())) * 1e3, 1, "мВ")
        rows.append(Row(f"{label}{signal} минимальный шаг", BEHAVIOR, "> 0 мВ",
                        steps.min() * 1e3, "мВ", "PASS" if steps.min() > 0 else "FAIL"))
        octaves = values[12:] - values[:-12]
        check_bound(rows, f"{label}{signal} максимальная ошибка октавы",
                    np.max(np.abs(octaves - 1)) * 1e3, 1, "мВ", category=ROLAND)
    return cv, kcv


def fault_board(board):
    sources = (SYNTH, CONTROL)
    parts = {source: {part.ref: part for part in board.parts(board=source)} for source in sources}
    nets = {source: {net for part in parts[source].values() for net in part.pins.values()}
            for source in sources}
    original = parts[SYNTH]["R57"]
    # Double the XML-derived resistor's nominal in the copy only.
    nominal, comment = original.value.split(maxsplit=1)
    whole, fraction = nominal.split("k")
    bad_nominal = 2 * float(f"{whole}.{fraction}")
    parts[SYNTH]["R57"] = replace(original, value=f"{bad_nominal:g}k {comment}")
    return Board(parts, nets)


def hold_test(board, controls, rows, reference):
    program = Program()
    before = (15, 48, 9)
    after = (42, 21, 54)
    signals = ("KCV", "Range", "Random")
    for channel, code in enumerate(before):
        program.sample(channel, code, f"sample {channel}")
    program.park(63, "parked")
    for channel, code in enumerate(after):
        program.sample(channel, code, f"refresh {channel}")
    program.park(0, "final")
    bench = Bench(board, program, "hold", bv=REFERENCE_BV)
    wave = bench.run(controls, step=1e-6)
    for channel, signal in enumerate(signals):
        captured = bench.value(wave, signal, f"sample {channel}")
        refreshed = bench.value(wave, signal, f"refresh {channel}")
        t0 = program.marks[f"sample {channel}"]
        t1 = program.marks["parked"]
        hold = meas.stats(wave.time, wave.v(bench.nodes[signal]), t0, t1)
        check_bound(rows, f"{signal} ошибка выборки", abs(captured - reference[before[channel]]) * 1e3,
                    1, "мВ")
        check_bound(rows, f"{signal} размах удержания при изменении шины",
                    hold.peak_to_peak * 1e3, 1, "мВ")
        check_bound(rows, f"{signal} ошибка обновления", abs(refreshed - reference[after[channel]]) * 1e3,
                    1, "мВ")
    for channel, signal, gain in ((RANGE, "Range", 1), (RANDOM, "Random", 2)):
        mark = f"refresh {channel}"
        hold_voltage = bench.value(wave, signal, mark)
        output = bench.value(wave, f"{signal} buffer", mark)
        check_bound(rows, f"U11 {signal}, ошибка усиления ×{gain}",
                    abs(output - gain * hold_voltage) * 1e3, 1, "мВ")

    time = program.marks["refresh 0"]
    rise = meas.rise_time(wave.time, wave.v(bench.nodes["KCV"]),
                          levels=(reference[before[0]], reference[after[0]]),
                          start=time - TRACK, stop=time)
    if rise is not None:
        rows.append(Row("KCV фронт 10–90 %", TIMING, "оценка для поведенческого U10",
                        rise * 1e6, "мкс", "INFO"))
    sample_times = np.linspace(0, program.stop, 320)
    chart_signals = ("DAC", "CV_OUT", "Range", "Random")
    plot.chart(HERE / "plots/dac.svg", {
        signal: (sample_times * 1e3, np.interp(sample_times, wave.time, wave.v(bench.nodes[signal])))
        for signal in chart_signals
    }, title="Выборка, удержание и обновление трёх каналов", xlabel="Время, мс",
        ylabel="Напряжение, В", xlim=(0, 13.5), ylim=(0, 6), width=1120, height=500)


def led_test(board, controls, rows):
    program = Program()
    for index in range(8):
        program.sample(KCV, 0, index, port2=index)
    # Each tuple is the expected active-low output of sections A and B.
    outputs = ((4, 12), (5, 10), (6, None), (7, None), (None, 11), (None, 9),
               (None, None), (None, None))
    pins = (4, 5, 6, 7, 9, 10, 11, 12)
    nodes = {pin: net(board, "U8", pin) for pin in pins}
    bench = Bench(board, program, "led_decoder", bv=REFERENCE_BV)
    wave = bench.run(controls, extra_nodes=nodes.values())
    mismatches = 0
    for port, selected in enumerate(outputs):
        time = program.marks[port]
        threshold = bench.value(wave, "+5V", port) / 2
        for pin, node in nodes.items():
            high = meas.at(wave.time, wave.v(node), time) > threshold
            mismatches += high != (pin not in selected)
    check_bound(rows, "U8 ошибки таблицы декодирования P20–P22", mismatches, 0, "выв.")


def find_setting(measure, target, left, right, *, tolerance=10e-6):
    """Refine a bracket and keep the closest simulated setting."""
    left_error, right_error = measure(left) - target, measure(right) - target
    endpoints = ((left, left_error), (right, right_error))
    best, best_error = min(endpoints, key=lambda point: abs(point[1]))
    if left_error * right_error >= 0:
        return best
    # A stray operating point can spoil a bracket. Restart with interpolation
    # from the original end stops if bisection misses the voltage target.
    for interpolate in (False, True):
        (low, low_error), (high, high_error) = endpoints
        for _ in range(20):
            if interpolate:
                mid = low - low_error * (high - low) / (high_error - low_error)
            else:
                mid = (low + high) / 2
            error = measure(mid) - target
            if abs(error) < abs(best_error):
                best, best_error = mid, error
            if abs(error) <= tolerance:
                return mid
            if error * low_error > 0:
                low, low_error = mid, error
            else:
                high, high_error = mid, error
    return best


def service_readings(bench, wave):
    for name, (_, _, cv_goal, range_goal) in MODES.items():
        for signal, target in zip(MODE_SIGNALS, (cv_goal, cv_goal, range_goal)):
            yield name, signal, bench.value(wave, signal, name), target


def regulator_sweep(board, controls, rows, modes):
    # For the supply sweep, hold the PLAY word and KCV address from the DC solution.
    program = Program(initial_code=MODES["PLAY"][0])
    program.marks["PLAY"] = program.stop - SAMPLE_MARGIN
    readings = {}

    def measure(bv, position):
        key = (bv, position)
        if key not in readings:
            bench = Bench(board, program, "rv1_sweep", bv=bv)
            wave = bench.run((position, *controls[1:]), step=STATIC_STEP, static=True)
            readings[key] = {signal: bench.value(wave, signal, "PLAY")
                             for signal in ("CV_OUT", *SUPPLY_SIGNALS)}
        return readings[key]

    def play(bv, position):
        return measure(bv, position)["CV_OUT"]

    goal = MODES["PLAY"][2]
    samples = []
    for bv in D4_SWEEP:
        rv1 = find_setting(lambda position: play(bv, position), goal, 0, 1)
        values = measure(bv, rv1)
        measured = values["CV_OUT"]
        check_voltage(rows, f"RV1, BV {bv:.1f} В, достижимый PLAY CV_OUT", measured, goal,
                      category=D4_DEPENDENT)
        mode_error = None
        if abs(measured - goal) <= SERVICE_TOL:
            bench = Bench(board, modes, "modes_sweep", bv=bv)
            wave = bench.run((rv1, *controls[1:]))
            mode_error = max(abs(value - target)
                             for _, _, value, target in service_readings(bench, wave))
            check_bound(rows, f"BV {bv:.1f} В, максимальная ошибка шести состояний",
                        mode_error * 1e3, 1, "мВ", category=D4_DEPENDENT)
        samples.append((bv, rv1, play(bv, 0), play(bv, 1), values, mode_error))

    def edge(target, select):
        # Refine the crossing of the end-stop envelope with the tolerance band.
        def envelope(bv):
            return select(play(bv, 0), play(bv, 1))

        for first, second in zip(samples, samples[1:]):
            left, right = first[0], second[0]
            if (select(*first[2:4]) - target) * (select(*second[2:4]) - target) <= 0:
                bv = find_setting(envelope, target, left, right, tolerance=0.1e-6)
                position = select((0, 1), key=lambda setting: play(bv, setting))
                return bv, position, measure(bv, position)
        return None

    limits = (edge(goal - SERVICE_TOL, max), edge(goal + SERVICE_TOL, min))
    for label, limit in zip(("нижняя", "верхняя"), limits):
        if limit is not None:
            bv, _, _ = limit
            rows.append(Row(f"RV1, {label} граница развёртки", D4_DEPENDENT,
                            "пересечение с полосой PLAY ±1 мВ", bv, "В BV", "INFO"))
    return samples, limits


def write_results(rows, controls, cv, kcv, runtime, supply, samples, limits):
    RESULTS.mkdir(exist_ok=True)
    with (RESULTS / "dac.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("check", "category", "target", "measured", "unit", "status"))
        for row in rows:
            writer.writerow((row.name, row.category, row.target, f"{row.value:.10g}", row.unit, row.status))
    with (RESULTS / "transfer.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("pitch_code", "DB5_DB0", "ideal_V", "CV_OUT_V", "KCV_V",
                         "CV_OUT_step_V", "KCV_step_V"))
        for code in range(64):
            steps = (cv[code] - cv[code - 1], kcv[code] - kcv[code - 1]) if code else ("", "")
            writer.writerow((code, f"{63 - code:06b}", code * SEMITONE, cv[code], kcv[code], *steps))
    rv1, tune, linearity = controls
    with (RESULTS / "d4-sweep.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("BV_V", "RV1", "PLAY_CV_OUT_RV1_0_V", "PLAY_CV_OUT_RV1_1_V",
                         "PLAY_CV_OUT_V", *SUPPLY_SIGNALS, "six_mode_max_error_V"))
        for bv, position, play_0, play_1, values, mode_error in samples:
            writer.writerow((bv, position, play_0, play_1, values["CV_OUT"],
                             *(values[name] for name in SUPPLY_SIGNALS), mode_error))
    markdown = [
        "# Результаты симуляции DAC", "",
        f"Рабочая точка: BV D4 {REFERENCE_BV:g} В, RV1 {rv1:.6f}, "
        f"RV2 {tune:.6f}, RV3 {linearity:.6f}. Время прогона {runtime:.1f} с.", "",
        "Напряжения в PLAY (" + ", ".join(
            f"{name} = {supply[name]:.6f} В" for name in SUPPLY_SIGNALS) + ").", "",
        "| Проверка | Тип | Цель | Измерено | Итог |",
        "|---|---|---|---:|---|",
        *(f"| {r.name} | {r.category} | {r.target} | {r.value:.8g} {r.unit} | {r.status} |"
          for r in rows),
        "", "## Границы регулировки RV1", "",
        "| Граница | BV, В | D4.K, В | RV1 | +5V, В | PLAY CV_OUT, В |",
        "|---|---:|---:|---:|---:|---:|",
        *(f"| {label} | {limit[0]:.5f} | {limit[2]['D4.K']:.6f} | {limit[1]:.0%} | "
          f"{limit[2]['+5V']:.6f} | {limit[2]['CV_OUT']:.6f} |" if limit is not None
          else f"| {label} | вне развёртки | — | — | — | — |"
          for label, limit in zip(("Нижняя", "Верхняя"), limits)),
        "", "[Развёртка BV и положение RV1](d4-sweep.csv) · "
        "[Все 64 кода](transfer.csv) · [Осциллограмма](../plots/dac.png)", "",
    ]
    (RESULTS / "dac.md").write_text("\n".join(markdown), encoding="utf-8")


def main():
    start = monotonic()
    board = Board.load()
    verify_board(board)
    WORK.mkdir(exist_ok=True)
    rows = []
    cal = Program()
    for name in ("LOAD", "PLAY", "ARPEGGIO DOWN"):
        cal.sample(KCV, MODES[name][0], name)
    controls, initial = calibrate(Bench(board, cal, "calibration", bv=REFERENCE_BV))
    for name, value in zip(cal.marks, initial):
        rows.append(Row(f"{name} CV_OUT до регулировки", BEHAVIOR, "середина движков",
                        value, "В", "INFO"))
    modes = Program()
    modes.sample(KCV, 12)
    modes.sample(RANGE, 24)
    for name, (pitch, range_code, _, _) in MODES.items():
        modes.sample(KCV, pitch)
        modes.sample(RANGE, range_code, name)
    for name, (code, _) in RANGE_TARGETS.items():
        modes.sample(RANGE, code, name)
    bench = Bench(board, modes, "modes", bv=REFERENCE_BV)
    wave = bench.run(controls)
    supply = {name: bench.value(wave, name, "PLAY") for name in SUPPLY_SIGNALS}
    for name, signal, value, target in service_readings(bench, wave):
        check_voltage(rows, f"{name} {signal}", value, target)
    for name, (_, goal) in RANGE_TARGETS.items():
        check_voltage(rows, f"Range {name}", bench.value(wave, "Range", name), goal)

    sweep = Program()
    for code in range(64):
        sweep.sample(KCV, code, code)
    bench = Bench(board, sweep, "transfer", bv=REFERENCE_BV)
    cv, kcv = transfer(bench, bench.run(controls), rows)
    for name, (code, voltage) in NOTE_TARGETS.items():
        check_voltage(rows, f"{name} CV_OUT", cv[code], voltage)
        check_voltage(rows, f"{name} KCV", kcv[code], voltage)
    check_bound(rows, "Наибольшее расхождение CV_OUT и KCV", np.max(np.abs(cv - kcv)) * 1e3,
                1, "мВ")

    hold_test(board, controls, rows, kcv)
    led_test(board, controls, rows)
    fault = Bench(fault_board(board), sweep, "negative_r57", bv=REFERENCE_BV)
    fault_rows = []
    transfer(fault, fault.run(controls), fault_rows, "R57 ×2, ")
    fault_rows = [row for row in fault_rows if row.category == BEHAVIOR]
    for row in fault_rows:
        rows.append(replace(row, target=f"{row.target}, ожидается FAIL", status=f"контроль {row.status}"))
    detected = any(row.status == "FAIL" for row in fault_rows)
    rows.append(Row("Отрицательный контроль R57", BEHAVIOR, "не менее одного отказа",
                    sum(row.status == "FAIL" for row in fault_rows), "отказов",
                    "PASS" if detected else "FAIL"))

    samples, limits = regulator_sweep(board, controls, rows, modes)
    runtime = monotonic() - start
    write_results(rows, controls, cv, kcv, runtime, supply, samples, limits)
    failed = [row.name for row in rows if row.status == "FAIL" and row.category != D4_DEPENDENT]
    conditional = sum(row.status == "FAIL" and row.category == D4_DEPENDENT for row in rows)
    print(f"DAC: {len(failed)} circuit failures, {conditional} D4-dependent misses "
          f"({runtime:.1f} s). {RESULTS / 'dac.md'}")
    for name in failed:
        print(f"FAIL: {name}")
    for row in fault_rows:
        print(f"Negative control {row.status}: {row.name}: {row.value:.8g} {row.unit}")
    return int(bool(failed))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as error:
        if isinstance(error.code, int):
            raise
        print(str(error), file=sys.stderr)
        sys.exit(2)
    except (ngrun.NgspiceError, OSError, ValueError, KeyError, ParseError,
            np.linalg.LinAlgError, subprocess.SubprocessError) as error:
        print(f"DAC could not be verified: {error}", file=sys.stderr)
        sys.exit(2)
