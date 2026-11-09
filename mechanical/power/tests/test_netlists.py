"""Connectivity of the two power/1U schematics, against the spec and the simulated circuits."""
import json
import pathlib
import subprocess
import sys

import pytest
from pytest import approx

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "mechanical/power/tools"))
import netlist  # noqa: E402

PARTS = json.loads((ROOT / "mechanical/power/parts.json").read_text())
POWER_SCH = ROOT / "sh101-power/sh101-power.kicad_sch"
IO_SCH = ROOT / "sh101-io-1u/sh101-io-1u.kicad_sch"
MODULE_PINS = {name: str(num) for name, num in PARTS["MEE1S1212SC"]["pins"].items()}

# Functional pin names the tests use that differ from the parts.json key.
ALIASES = {"T": "tip", "TN": "tip_switch", "S": "sleeve", "R": "ring"}


def values():
    return json.loads((ROOT / "mechanical/power/values.json").read_text())


def parse_value(text):
    mult = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6}
    head = text.split()[0]
    if head[-1] in mult:
        return float(head[:-1]) * mult[head[-1]]
    return float(head)


class Board:
    """(ref, pin) -> net. A pin is a number, or a functional name mapped through parts.json by the MPN."""

    def __init__(self, path):
        self.nets = netlist.load(path)
        self.comps = netlist.components(path)

    def number(self, ref, pin):
        if pin.isdigit():
            return pin
        mpn = self.comps[ref]["MPN"]
        pins = PARTS[mpn]["pins"]
        return str(pins[ALIASES.get(pin, pin)] if ALIASES.get(pin, pin) in pins else pins[pin])

    def __getitem__(self, key):
        ref, pin = key
        return self.nets[(ref, self.number(ref, pin))]

    def __contains__(self, key):
        ref, pin = key
        return (ref, self.number(ref, pin)) in self.nets


@pytest.fixture(scope="session")
def power_board():
    return Board(POWER_SCH)


@pytest.fixture(scope="session")
def io_board():
    return Board(IO_SCH)


@pytest.fixture
def power(power_board):
    return power_board


@pytest.fixture
def io(io_board):
    return io_board


@pytest.fixture
def io_comps(io_board):
    return io_board.comps


# ---- brief assertions ----

def test_module_stack(power):
    assert power["M1", MODULE_PINS["+Vin"]] == power["M1", MODULE_PINS["-Vo"]] == "+12S"
    assert power["M1", MODULE_PINS["-Vin"]] == power["M2", MODULE_PINS["-Vin"]] == "GND"
    assert power["M1", MODULE_PINS["+Vo"]] == "+24"
    assert power["M2", MODULE_PINS["+Vin"]] == "+12S" and power["M2", MODULE_PINS["+Vo"]] == "GND"
    assert power["M2", MODULE_PINS["-Vo"]] == "-12RAW"


def test_power_switch_breaks_12v(power):
    assert power["J_12V", "1"] != "+12S" and power["J_POWER", "1"] != power["J_POWER", "2"]


def test_schottky_polarity(power):
    assert power["D_SP", "A"] == "GND" and power["D_SP", "K"] == "RAW+"
    assert power["D_SM", "K"] == "GND" and power["D_SM", "A"] == "RAW-"


def test_tvs_polarity(power):
    assert power["D_TVSP", "K"] == "RAW+" and power["D_TVSP", "A"] == "GND"
    assert power["D_TVSM", "K"] == "GND" and power["D_TVSM", "A"] == "RAW-"


def test_oct_links_and_not_ground(io):
    n = io["J_J10", "2"]
    assert n == io["J_J10", "3"] == io["J_J10", "5"] and n.startswith("/") and n != "GND"


@pytest.mark.parametrize("jack,tip,normal", [("J_CVIN", "7", "9"), ("J_GATEIN", "8", "6"), ("J_CLKIN", "4", "5")])
def test_jack_normals(io, jack, tip, normal):
    assert io[jack, "T"] == io["J_J13", tip] and io[jack, "TN"] == io["J_J13", normal]
    assert io[jack, "T"] != io[jack, "TN"]


def test_hold_normal_to_ground(io):
    assert io["J_HOLD", "T"] == io["J_J13", "3"] and io["J_HOLD", "TN"] == "GND"


def test_spare_opamp_section_at_5v(io):
    assert io["U1", "12"] == io["J_J14", "4"]         # section 4 input + (TL074 pin 12)


def test_unused_inputs_at_5v(io):
    assert io["J_J4", "1"] == io["J_J4", "2"] == io["J_J14", "4"]
    assert io["J_J4", "3"] != io["J_J14", "4"] and io["J_J4", "4"] != io["J_J14", "4"]


def test_single_ground(io):
    assert io["J_J13", "10"] == "GND"
    assert ("J_J14", "5") not in io and ("J_J6", "110") not in io


def test_s3_pole_is_tr5_base(io):
    base = io["Q_TR5", "B"]                          # S3 common pole
    assert io["S_PORT", "COM"] == base
    assert io["Q_TR5", "C"] != base and io["R19", "2"] == io["Q_TR5", "C"]
    assert {io["S_PORT", "OFF"], io["S_PORT", "ON"], io["S_PORT", "AUTO"]} >= {"GND"}
    assert io["S_PORT", "OFF"] == io["R24", "1"] and io["S_PORT", "AUTO"] == io["R16", "1"]


def test_jfet_gate_network(io):
    assert io["D1", "A"] == io["Q_TR1", "G"] and io["D1", "K"] == io["Q_TR4", "C"]
    assert io["R14", "1"] == io["Q_TR4", "C"] and io["R14", "2"] == io["J_J13", "12"]


def test_values_match_kicad(io_comps):
    v = values()
    # The brief's keys R_MODIN/R_MODFB/R_MODP are named R_VCO_MOD* in values.json.
    for ref, key in [("R_MODIN", "R_VCO_MODIN"), ("R_MODFB", "R_VCO_MODFB"), ("R_MODP", "R_VCO_MODP"), ("C10", "C10"), ("RV_PORT", "VR2")]:
        assert parse_value(io_comps[ref]["value"]) == approx(v[key], rel=0.01)


def test_opamp_rails(io):
    assert io["U1", "4"] == "P15V" and io["U1", "11"] == "RAW-"


BASE = "3d86911"


def test_protected_files_unchanged():
    paths = ["sh-101.kicad_sch", "sh-101.kicad_pcb"]
    assert subprocess.run(["git", "diff", "--exit-code", "Rev-A", "--", *paths], cwd=ROOT, capture_output=True).returncode == 0
    assert subprocess.run(["git", "diff", "--exit-code", BASE, "--", "sh101-control", "mechanical/roland-copper/tools/verify.sh", "tools/check_fit.py"], cwd=ROOT, capture_output=True).returncode == 0


# ---- cross-checks against the spec and sim/circuits/*.cir ----

@pytest.mark.parametrize("ref,key", [
    ("R14", "R14"), ("R15", "R15"), ("R16", "R16"), ("R17", "R17"), ("R18", "R18"), ("R19", "R19"),
    ("R23", "R23"), ("R24", "R24"), ("C11", "C11"), ("R35", "R35"), ("R36", "R36"), ("R37", "R37"),
    ("C13", "C13"), ("C14", "C14"), ("RV_VOL", "R_VOLUME"), ("C_AUD", "C_AUD_COUPLE"), ("R29", "R_AUD_SERIES"),
    ("C12", "C_AUD_LP"), ("R30", "R_AUD_BLEED"), ("R28", "R_AUD_OUT"), ("C_15", "C_15"),
])
def test_io_values(io_comps, ref, key):
    assert parse_value(io_comps[ref]["value"]) == approx(values()[key], rel=0.01)


@pytest.mark.parametrize("ref,key", [
    ("R_RAWTOP", "R_RAW_TOP"), ("R_RAWFIX", "R_RAW_FIXED"), ("RV_RAW", "R_RAW_TRIM"), ("R_9TOP", "R_9_TOP"),
    ("R_9BOT", "R_9_BOT"), ("R_TPSTOP", "R_TPS_TOP"), ("R_TPSBOT", "R_TPS_BOT"), ("C_NR", "C_TPS_NR"),
    ("R_PRE", "R_PRELOAD"), ("C_IN", "C_IN"), ("L_P", "L_RAW_P"), ("L_M", "L_RAW_M"),
    ("C_LCP", "C_LC_P"), ("C_LCM", "C_LC_M"), ("C_9", "C_9"),
])
def test_power_values(power_board, ref, key):
    assert parse_value(power_board.comps[ref]["value"]) == approx(values()[key], rel=0.01)


def test_input_chain(power):
    assert power["F_IN", "1"] == power["J_12V", "1"] and power["J_12V", "2"] == "GND"
    assert power["D_REV", "A"] == power["F_IN", "2"]
    assert power["D_REV", "K"] == power["C_IN", "1"] == power["J_POWER", "1"]
    assert power["C_IN", "2"] == "GND" and power["J_POWER", "2"] == "+12S"


def test_preload_only_on_m2(power):
    assert {power["R_PRE", "1"], power["R_PRE", "2"]} == {"GND", "-12RAW"}
    two_pin = [r for r, c in power.comps.items() if c["value"] == power.comps["R_PRE"]["value"]]
    assert two_pin == ["R_PRE"]


def test_raw_positive_regulator(power):
    assert power["L_P", "1"] == "+24" and power["L_P", "2"] == power["C_LCP", "1"] == power["U_RAWP", "3"]
    assert power["C_LCP", "2"] == "GND"
    out, adj = power["U_RAWP", "2"], power["U_RAWP", "1"]
    assert {power["R_RAWTOP", "1"], power["R_RAWTOP", "2"]} == {out, adj}
    assert adj in (power["R_RAWFIX", "1"], power["R_RAWFIX", "2"])
    assert power["F_RAWP", "1"] == out and power["F_RAWP", "2"] == "RAW+"
    assert power["J_RAW", "1"] == "RAW+" and power["J_RAW", "2"] == "RAW-" and power["J_RAW", "3"] == "GND"


def test_nine_volt_branch(power):
    assert power["F_9", "1"] == "RAW+"
    assert power["U_9", "3"] == power["F_9", "2"] and power["U_9", "2"] == "+9V"
    assert power["D_TVS9", "K"] == power["D_S9", "K"] == "+9V"
    assert power["D_TVS9", "A"] == power["D_S9", "A"] == "GND"
    assert power["J_9V", "1"] == "+9V"
    assert PARTS[power.comps["D_TVS9"]["MPN"]]["kind"] == "tvs"


def test_tps_regulator(power):
    pins = {"OUT": "1", "FB": "2", "GND": "4", "EN": "5", "NR": "6", "IN": "8", "EP": "9"}
    assert power["L_M", "1"] == "-12RAW" and power["L_M", "2"] == power["U_RAWM", pins["IN"]] == power["U_RAWM", pins["EN"]]
    assert power["U_RAWM", pins["GND"]] == power["U_RAWM", pins["EP"]] == "GND"
    out, fb = power["U_RAWM", pins["OUT"]], power["U_RAWM", pins["FB"]]
    assert {power["R_TPSTOP", "1"], power["R_TPSTOP", "2"]} == {out, fb}
    assert {power["R_TPSBOT", "1"], power["R_TPSBOT", "2"]} == {fb, "GND"}
    assert {power["C_NR", "1"], power["C_NR", "2"]} == {power["U_RAWM", pins["NR"]], "GND"}
    assert power["F_RAWM", "1"] == out and power["F_RAWM", "2"] == "RAW-"
    assert ("U_RAWM", "3") not in power and ("U_RAWM", "7") not in power


def test_op_pair(power, io):
    assert power["J_OP", "1"] == "RAW+" and power["J_OP", "2"] == "RAW-"
    assert io["J_OP", "1"] == "RAW+" and io["J_OP", "2"] == "RAW-"
    assert io["U_P15", "3"] == "RAW+" and io["U_P15", "1"] == "P15V" and io["U_P15", "2"] == "GND"


def test_portamento_path(io):
    cv = io["J_J14", "6"]
    node = io["C10", "1"]
    assert io["RV_PORT", "2"] == io["RV_PORT", "3"] == cv and io["RV_PORT", "1"] == node
    assert io["Q_TR1", "D"] == cv and io["Q_TR1", "S"] == node and io["C10", "2"] == "GND"
    assert io["R17", "1"] == cv and io["R17", "2"] == io["Q_TR1", "G"]
    assert io["U1", "3"] == node and io["U1", "2"] == io["U1", "1"] == io["J_J4", "4"]


def test_tr4_tr5_drive(io):
    plus14, minus5 = io["J_J10", "1"], io["J_J13", "12"]
    assert io["Q_TR4", "E"] == plus14 and io["Q_TR4", "B"] == io["R18", "2"] == io["R19", "1"] and io["R18", "1"] == plus14
    assert io["Q_TR5", "E"] == "GND" and io["R23", "1"] == io["Q_TR5", "B"] and io["R23", "2"] == "GND"
    assert io["D2", "K"] == io["Q_TR5", "B"] and io["D2", "A"] == "GND"
    assert io["R24", "2"] == plus14 and io["S_PORT", "ON"] == "GND" and minus5 == io["R14", "2"]
    assert io["R15", "1"] == io["J_J14", "8"] and io["C11", "1"] == io["R15", "2"] and io["C11", "2"] == io["R16", "1"]
    assert io["R16", "2"] == io["J_J10", "4"]


def test_vco_mod_inverter(io):
    assert io["R_MODIN", "1"] == io["J_J14", "1"] and io["R_MODIN", "2"] == io["U1", "6"] == io["R_MODFB", "1"]
    assert io["R_MODFB", "2"] == io["U1", "7"] == io["J_J4", "3"]
    assert io["R_MODP", "1"] == io["J_J14", "4"] and io["R_MODP", "2"] == io["U1", "5"]


def test_audio_chain(io):
    assert io["RV_VOL", "3"] == io["J_J6", "111"] and io["RV_VOL", "1"] == io["J_J14", "4"]
    assert io["RV_VOL", "2"] == io["U1", "10"] and io["U1", "9"] == io["U1", "8"] == io["C_AUD", "1"]
    assert io["C_AUD", "2"] == io["R29", "1"]
    n3 = io["R29", "2"]
    assert n3 == io["C12", "1"] == io["R30", "1"] == io["R28", "1"] == io["Q_TR7", "C"]
    assert io["C12", "2"] == io["R30", "2"] == "GND"
    assert io["R28", "2"] == io["J_OUT", "T"]


def test_mute_network(io):
    p9, m5 = io["J_J13", "11"], io["J_J13", "12"]
    timing, drive = io["C13", "2"], io["D4", "K"]
    assert io["C13", "1"] == p9 and io["R36", "1"] == timing and io["R36", "2"] == m5
    assert io["D3", "A"] == m5 and io["D3", "K"] == timing and io["D4", "A"] == timing
    assert io["R35", "1"] == drive and io["R35", "2"] == io["Q_TR7", "B"] and io["Q_TR7", "E"] == "GND"
    assert io["Q_TR8", "C"] == drive and io["Q_TR8", "B"] == io["R37", "1"] and io["R37", "2"] == p9
    assert io["Q_TR8", "E"] == io["C14", "1"] == io["D5", "K"] and io["D5", "A"] == p9 and io["C14", "2"] == "GND"


def test_spare_section_follower(io):
    assert io["U1", "13"] == io["U1", "14"]


@pytest.mark.parametrize("jack", ["J_CVIN", "J_GATEIN", "J_CLKIN", "J_HOLD", "J_CVOUT", "J_GATEOUT", "J_OUT"])
def test_jack_sleeve_and_ring(io, jack):
    assert io[jack, "S"] == "GND" and (jack, "R") not in io


def test_output_jacks(io):
    assert io["J_CVOUT", "T"] == io["J_J13", "9"] and io["J_GATEOUT", "T"] == io["J_J13", "6"]


def test_power_switch_on_panel(io):
    assert io["S_POWER", "COM"] == io["J_POWER", "1"] and io["S_POWER", "ON"] == io["J_POWER", "2"]
    assert ("S_POWER", "OFF") not in io


def test_connectors_and_controls_have_mpn(io_board, power_board):
    for board in (io_board, power_board):
        for ref, comp in board.comps.items():
            if ref.startswith(("J_", "RV_VOL", "RV_PORT", "S_", "U", "M", "Q_", "D")):
                assert comp["MPN"] in PARTS, (ref, comp)
