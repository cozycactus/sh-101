#!/usr/bin/env python3
"""Exercise the public simulation API on the SH-101 XML exports."""

import csv
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import xml.etree.ElementTree as ET

from reference_parts import CLOCK, ENV_CONTROL, ENV_SYNTH, TRIG, expected
from synthsim import Board, Deck, meas, ngrun, plot
from synthsim.netlist import SYNTH_XML, spice_net


HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
RESULTS = HERE / "results"
PLOTS = HERE / "plots"
ENV_TABLE = expected(ENV_SYNTH)
POTS_TABLE = expected(ENV_CONTROL)
TRIG_TABLE = expected(TRIG)
CLOCK_TABLE = expected(CLOCK)
ENV_REFS = (
    *(f"C{i}" for i in range(57, 60)), *(f"D{i}" for i in range(32, 35)),
    *(f"Q{i}" for i in range(29, 38)), *(f"R{i}" for i in range(141, 167)), "U16",
)
POTS = ("RV22", "RV23", "RV24", "RV25")
ENV_PADS = (
    "Net-(J1-Pin_1)", "Net-(J1-Pin_2)", "Net-(J1-Pin_3)", "/ENV_A_WIPER", "/ENV_R",
    "/ENV_D_R_WIPER", "+5V", "Net-(J1-Pin_8)", "/ENV_S_WIPER", "/ENV_D",
)
GND = "GNDPWR"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_xml_pair(board):
    counts = (len(board.parts(board="synth")), len(board.parts(board="control")),
              len(board.pad_joins), len(set(board.pad_joins.values())))
    require(counts == (482, 143, 51, 48), f"unexpected part or pad counts: {counts}")
    require(tuple(ENV_TABLE) == ENV_REFS and tuple(POTS_TABLE) == POTS,
            "unexpected ENV part list")
    board.expect(ENV_TABLE, "synth")
    board.expect(POTS_TABLE, "control")
    board.expect(TRIG_TABLE | CLOCK_TABLE, "synth")
    for number, name in enumerate(ENV_PADS, 83):
        ref = f"P{number}"
        require(board.pad_joins.get(ref) == spice_net(name), f"unexpected join on {ref}")
    require(board.pad_joins.get("P7") == spice_net("Net-(J15-Pin_7)"), "unexpected join on P7")
    require(board.part("P20", "synth").pins == {"1": "/GATE_IN"}, "unexpected gate pad")
    return counts


def envelope(board, gate_off, *, with_trigger=False):
    deck = Deck(board, "SH-101 ENV + TRIG/CLK" if with_trigger else "SH-101 ENV")
    deck.directive(".options gmin=1e-12 abstol=1e-10 vntol=1e-6 reltol=1e-4"
                   "\n+ itl1=500 itl2=500 rshunt=1e12")
    deck.add(ENV_REFS, "synth")
    instances = deck.add(POTS, "control")
    deck.stub_v("ground", GND, "0", 0, reason="привязка GNDPWR к опорному узлу")
    deck.stub_v("supply5", "+5V", GND, 5, reason="идеальная шина +5 В")
    deck.stub_v("supply14", "+14V", GND, 14, reason="идеальная шина +14 В")
    gate = board.net_of("P20", 1, "synth")
    deck.stub_pwl("gate", "gate_source", GND,
                  [(0, 0), (0.010, 0), (0.011, 12), (gate_off, 12), (gate_off + .001, 0)],
                  reason="гейт 0–12 В от процессора в тесте")
    deck.stub_r("gate_series", "gate_source", gate, "22k", reason="R1 тестовой обвязки env")
    deck.stub_r("p83_load", board.pad_joins["P83"], GND, "100k", reason="R2 тестовой обвязки env")
    deck.stub_r("p85_load", board.pad_joins["P85"], GND, "100k", reason="R3 тестовой обвязки env")
    if with_trigger:
        deck.add(TRIG_TABLE, "synth")
        deck.add(CLOCK_TABLE, "synth")
        deck.stub_v("supply9", "+9V", GND, 9, reason="идеальная шина +9 В")
        deck.stub_v("supplyN5", "-5V", GND, -5, reason="идеальная шина −5 В")
        pitch = board.net_of("C13", 2)
        deck.stub_pwl("pitch", pitch, GND, [(0, 2), (.350, 2), (.3501, 2 + 1 / 12)],
                      reason="идеальный выход U4B, шаг высоты на полутон")
        clk = board.net_of("C15", 1)
        deck.stub_v("normal_contact", clk, board.net_of("R45", 1), 0,
                    reason="нормальный контакт между P100 и P101")
        deck.stub_v("clock_control", "clock_ctl", GND, 0,
                    reason="в этом прогоне ключ Q8 остаётся разомкнут")
        deck.stub_switch("clock", clk, GND, "clock_ctl", GND, reason="идеальный ключ вместо Q8")
        deck.stub_r("s7", board.pad_joins["P84"], board.pad_joins["P7"], "1m",
                    reason="контакт S7 в положении GATE+TRIG")
    return deck, instances


def run_env(board, label, *, with_trigger=False):
    deck, pots = envelope(board, 0.700 if with_trigger else 0.511, with_trigger=with_trigger)
    path = deck.write(WORK / f"{label}.cir")
    nodes = [board.pad_joins["P85"], board.net_of("P20", 1, "synth")]
    if with_trigger:
        nodes.extend((board.pad_joins["P7"], board.net_of("C15", 1), board.net_of("Q11", 2)))
    positions = (.005, .01, .5, .05) if with_trigger else (.2, .2, .5, .2)
    wave = ngrun.run(path, tran=(1e-5, .9) if with_trigger else (1e-3, 1.5),
                     vectors=[f"v({node})" for node in nodes],
                     positions=dict(zip(pots, positions)), timeout=30, work_dir=WORK)
    return deck, wave


def measure_env(board, wave):
    return meas.at(wave.time, wave.v(board.pad_joins["P85"]), 0.600)


def negative_control():
    with TemporaryDirectory(prefix="negative-", dir=WORK) as temp:
        copy = Path(temp) / "synth.xml"
        tree = ET.parse(SYNTH_XML)
        value = tree.find("./components/comp[@ref='R148']/value")
        require(value is not None and value.text == "220", "R148 fixture changed")
        value.text = "1M"
        tree.write(copy, encoding="utf-8", xml_declaration=True)
        board = Board.load(synth_path=copy)
    try:
        check_xml_pair(board)
    except SystemExit as error:
        require("synth:R148: value expected '220', found '1M'" in str(error), str(error))
    else:
        raise ValueError("negative XML control passed unexpectedly")
    _, wave = run_env(board, "negative-r148")
    voltage = measure_env(board, wave)
    require(abs(voltage - 8.411) > .005, "negative ENV control passed unexpectedly")
    return voltage, wave


def write_results(counts, voltage, p7, clock, damaged, env, trig):
    RESULTS.mkdir(exist_ok=True)
    rows = [
        ("synth_count", counts[0], "деталей", "482"),
        ("control_count", counts[1], "деталей", "143"),
        ("pad_pairs", counts[2], "пар", "51"),
        ("joined_nets", counts[3], "цепей", "48"),
        ("env_600ms", f"{voltage:.9f}", "В", "8.411 ± 0.005"),
        ("p7_peak", f"{p7:.9f}", "В", "6.99 ± 0.01"),
        ("clk_open", f"{clock:.9f}", "В", "4.804 ± 0.02"),
        ("negative_r148_env_600ms", f"{damaged:.9f}", "В", "вне 8.411 ± 0.005"),
    ]
    with (RESULTS / "common.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("check", "measured", "unit", "expected"))
        writer.writerows(rows)

    report = [
        "# Самопроверка общей основы", "",
        "| Проверка | Измерено | Ожидание |", "| --- | ---: | --- |",
        *(f"| `{name}` | {value} {unit} | {target} |" for name, value, unit, target in rows),
        "", "Таблица XML отклонила копию с `R148=1M` вместо `220`.", "",
        "## Заглушки ENV", "",
        *(f"- {item}" for item in env.stubs()),
        "", "## Дополнения для TRIG и CLK", "",
        *(f"- {item}" for item in trig.stubs()[len(env.stubs()):]),
    ]
    (RESULTS / "common.md").write_text("\n".join(report) + "\n", encoding="utf-8")


def main():
    start = perf_counter()
    WORK.mkdir(exist_ok=True)
    board = Board.load()
    counts = check_xml_pair(board)
    print(f"XML: synth={counts[0]}, control={counts[1]}, пар площадок={counts[2]}, цепей={counts[3]}")

    env, wave = run_env(board, "env")
    voltage = measure_env(board, wave)
    require(abs(voltage - 8.411) <= .005, f"ENV at 0.600 s = {voltage:.6f} V")
    print(f"ENV на 0,600 с: {voltage:.6f} В")

    trig, trig_wave = run_env(board, "trig", with_trigger=True)
    p7_data = trig_wave.v(board.pad_joins["P7"])
    p7 = meas.stats(trig_wave.time, p7_data, .350, .355).peak
    require(abs(p7 - 6.99) <= .01, f"P7 semitone peak = {p7:.6f} V")
    clock = meas.at(trig_wave.time, trig_wave.v(board.net_of("C15", 1)), .3)
    require(abs(clock - 4.804) <= .02, f"open CLK voltage = {clock:.6f} V")
    print(f"TRIG: пик P7 {p7:.6f} В, CLK при разомкнутом ключе {clock:.6f} В")

    damaged, damage_wave = negative_control()
    print(f"Отрицательный контроль: XML отклонён, ENV = {damaged:.6f} В")

    node = board.pad_joins["P85"]
    plot.oscilloscope(PLOTS / "common.svg",
                      {"ENV по XML": (wave.time, wave.v(node)),
                       "ENV с R148 = 1 МОм": (damage_wave.time, damage_wave.v(node)),
                       "Гейт на P20": (wave.time, wave.v(board.net_of("P20", 1, "synth")))},
                      title="Регрессия генератора огибающей", ylim=(0, 13))
    plot.oscilloscope(PLOTS / "trig.svg",
                      {"P7": meas.window(trig_wave.time, p7_data, .3498, .3525)},
                      title="Импульс P7 при шаге на полутон", ylim=(0, 7.5))
    write_results(counts, voltage, p7, clock, damaged, env, trig)
    print(f"Самопроверка пройдена за {perf_counter() - start:.2f} с")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, SystemExit, ET.ParseError, ngrun.NgspiceError,
            subprocess.SubprocessError) as error:
        if isinstance(error, SystemExit) and error.code == 0:
            raise
        print(error, file=sys.stderr)
        sys.exit(1)
