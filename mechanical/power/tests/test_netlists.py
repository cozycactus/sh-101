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

    def pins_on(self, net):
        return {key for key, name in self.nets.items() if name == net}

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
    # -Vo of M1 stays directly on +12S, ahead of the input fuse; +Vin of each module goes through its fuse.
    assert power["M1", MODULE_PINS["-Vo"]] == "+12S"
    assert power["M1", MODULE_PINS["-Vin"]] == power["M2", MODULE_PINS["-Vin"]] == "GND"
    assert power["M1", MODULE_PINS["+Vo"]] == "+24"
    assert power["M2", MODULE_PINS["+Vo"]] == "GND"
    assert power["M2", MODULE_PINS["-Vo"]] == "-12RAW"


@pytest.mark.parametrize("module,fuse", [("M1", "F_M1"), ("M2", "F_M2")])
def test_module_input_fuse_in_series(power, module, fuse):
    assert power[fuse, "1"] == "+12S"
    named = f"/{module}_VIN"
    assert power[fuse, "2"] == power[module, MODULE_PINS["+Vin"]] == named
    assert power.pins_on(named) == {(fuse, "2"), (module, MODULE_PINS["+Vin"])}
    assert power.comps[fuse]["MPN"] == "37202000411"
    assert power.comps[fuse]["footprint"] == "Fuse:Fuse_Littelfuse_372_D8.50mm"


def test_nine_volt_input_capacitor(power):
    assert power["C_9IN1", "1"] == power["U_9", "3"] == power["F_9", "2"] == "/V9IN"
    assert power["C_9IN1", "2"] == "GND"
    assert power.comps["C_9IN1"]["MPN"] == "C0805C104K5RACTU"
    assert power.comps["C_9IN1"]["footprint"] == "Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder"


def test_power_switch_breaks_12v(power):
    assert power["J_12V1", "1"] != "+12S" and power["J_POWER1", "1"] != power["J_POWER1", "2"]


def test_schottky_polarity(power):
    assert power["D_SP1", "A"] == "GND" and power["D_SP1", "K"] == "RAW+"
    assert power["D_SM1", "K"] == "GND" and power["D_SM1", "A"] == "RAW-"


def test_tvs_polarity(power):
    assert power["D_TVSP1", "K"] == "RAW+" and power["D_TVSP1", "A"] == "GND"
    assert power["D_TVSM1", "K"] == "GND" and power["D_TVSM1", "A"] == "RAW-"


def test_oct_links_and_not_ground(io):
    n = io["J_J10", "2"]
    assert n == io["J_J10", "3"] == io["J_J10", "5"] and n.startswith("/") and n != "GND"


@pytest.mark.parametrize("jack,tip,normal", [("J_CVIN1", "7", "9"), ("J_GATEIN1", "8", "6"), ("J_CLKIN1", "4", "5")])
def test_jack_normals(io, jack, tip, normal):
    assert io[jack, "T"] == io["J_J13", tip] and io[jack, "TN"] == io["J_J13", normal]
    assert io[jack, "T"] != io[jack, "TN"]


def test_hold_normal_to_ground(io):
    assert io["J_HOLD1", "T"] == io["J_J13", "3"] and io["J_HOLD1", "TN"] == "GND"


def test_vcf_in_jack_normal_to_ground(io):
    assert io["J_VCFIN1", "TN"] == "GND"
    assert io["J_VCFIN1", "T"] == io["R_VCFIN1", "1"]


def test_unused_input_at_5v(io):
    assert io["J_J4", "2"] == io["J_J14", "4"]
    for pin in ("1", "3", "4"):
        assert io["J_J4", pin] != io["J_J14", "4"], pin


def test_single_ground(io):
    assert io["J_J13", "10"] == "GND"
    assert ("J_J14", "5") not in io and ("J_J6", "110") not in io


def test_s3_pole_is_tr5_base(io):
    base = io["Q_TR5", "B"]                          # S3 common pole
    assert io["S_PORT1", "COM"] == base
    assert io["Q_TR5", "C"] != base and io["R19", "2"] == io["Q_TR5", "C"]
    assert {io["S_PORT1", "OFF"], io["S_PORT1", "ON"], io["S_PORT1", "AUTO"]} >= {"GND"}
    assert io["S_PORT1", "OFF"] == io["R24", "1"] and io["S_PORT1", "AUTO"] == io["R16", "1"]


def test_jfet_gate_network(io):
    assert io["D1", "A"] == io["Q_TR1", "G"] and io["D1", "K"] == io["Q_TR4", "C"]
    assert io["R14", "1"] == io["Q_TR4", "C"] and io["R14", "2"] == io["J_J13", "12"]


def test_values_match_kicad(io_comps):
    v = values()
    # The brief's keys R_MODIN/R_MODFB/R_MODP are named R_VCO_MOD* in values.json.
    for ref, key in [("R_MODIN1", "R_VCO_MODIN"), ("R_MODFB1", "R_VCO_MODFB"), ("R_MODP1", "R_VCO_MODP"), ("C10", "C10"), ("RV_PORT1", "VR2")]:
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
    ("C13", "C13"), ("C14", "C14"), ("RV_VOL1", "R_VOLUME"), ("C_AUD1", "C_AUD_COUPLE"), ("R29", "R_AUD_SERIES"),
    ("C12", "C_AUD_LP"), ("R30", "R_AUD_BLEED"), ("R28", "R_AUD_OUT"), ("C_15", "C_15"),
])
def test_io_values(io_comps, ref, key):
    assert parse_value(io_comps[ref]["value"]) == approx(values()[key], rel=0.01)


@pytest.mark.parametrize("ref,key", [
    ("R_RAWTOP1", "R_RAW_TOP"), ("R_RAWFIX1", "R_RAW_FIXED"), ("RV_RAW1", "R_RAW_TRIM"), ("R_9TOP1", "R_9_TOP"),
    ("R_9BOT1", "R_9_BOT"), ("R_TPSTOP1", "R_TPS_TOP"), ("R_TPSBOT1", "R_TPS_BOT"), ("C_NR1", "C_TPS_NR"),
    ("R_PRE1", "R_PRELOAD"), ("C_IN1", "C_IN"), ("L_P1", "L_RAW_P"), ("L_M1", "L_RAW_M"),
    ("C_LCP1", "C_LC_P"), ("C_LCM1", "C_LC_M"), ("C_9", "C_9"), ("C_9IN1", "C_9IN"), ("C_TPSO1", "C_TPSO"), ("C_12S1", "C_12S"),
])
def test_power_values(power_board, ref, key):
    assert parse_value(power_board.comps[ref]["value"]) == approx(values()[key], rel=0.01)


def test_input_chain(power):
    assert power["F_IN1", "1"] == power["J_12V1", "1"] and power["J_12V1", "2"] == "GND"
    assert power["D_REV1", "A"] == power["F_IN1", "2"]
    assert power["D_REV1", "K"] == power["C_IN1", "1"] == power["J_POWER1", "1"]
    assert power["C_IN1", "2"] == "GND" and power["J_POWER1", "2"] == "+12S"


def test_preload_only_on_m2(power):
    assert {power["R_PRE1", "1"], power["R_PRE1", "2"]} == {"GND", "-12RAW"}


def test_no_preload_on_m1(power):
    assert power.pins_on("+24") == {("M1", MODULE_PINS["+Vo"]), ("L_P1", "1")}
    for ref in power.comps:
        if ref.startswith("R"):
            nets = {power.nets.get((ref, pin)) for pin in ("1", "2")}
            assert nets != {"+24", "+12S"}, ref
            assert "+24" not in nets, ref


def test_lm317_raw_feedback_chain(power):
    out, adj = power["U_RAWP1", "2"], power["U_RAWP1", "1"]
    assert out != "GND" and adj not in (out, "GND")
    assert power["R_RAWTOP1", "1"] == out and power["R_RAWTOP1", "2"] == adj
    trim = power["R_RAWFIX1", "2"]
    assert power["R_RAWFIX1", "1"] == adj and trim not in (adj, out, "GND")
    assert power["RV_RAW1", "1"] == trim and power["RV_RAW1", "2"] == power["RV_RAW1", "3"] == "GND"
    assert power.pins_on(adj) == {("U_RAWP1", "1"), ("R_RAWTOP1", "2"), ("R_RAWFIX1", "1")}
    assert power.pins_on(trim) == {("R_RAWFIX1", "2"), ("RV_RAW1", "1")}
    v = values()
    for ref, key in [("R_RAWTOP1", "R_RAW_TOP"), ("R_RAWFIX1", "R_RAW_FIXED"), ("RV_RAW1", "R_RAW_TRIM")]:
        assert parse_value(power.comps[ref]["value"]) == approx(v[key], rel=0.01)


def test_lm317_nine_volt_feedback_chain(power):
    adj = power["U_9", "1"]
    assert power["U_9", "2"] == "+9V" and adj not in ("+9V", "GND")
    assert power["R_9TOP1", "1"] == "+9V" and power["R_9TOP1", "2"] == adj
    assert power["R_9BOT1", "1"] == adj and power["R_9BOT1", "2"] == "GND"
    assert power.pins_on(adj) == {("U_9", "1"), ("R_9TOP1", "2"), ("R_9BOT1", "1")}
    v = values()
    assert parse_value(power.comps["R_9TOP1"]["value"]) == approx(v["R_9_TOP"], rel=0.01)
    assert parse_value(power.comps["R_9BOT1"]["value"]) == approx(v["R_9_BOT"], rel=0.01)


def test_tps_output_capacitor_before_ptc(power):
    out = power["U_RAWM1", "1"]
    assert out not in ("RAW-", "GND")
    assert {power["C_TPSO1", "1"], power["C_TPSO1", "2"]} == {out, "GND"}
    assert power["F_RAWM1", "1"] == out and power["F_RAWM1", "2"] == "RAW-"
    assert parse_value(power.comps["C_TPSO1"]["value"]) == approx(10e-6, rel=0.01)
    assert values()["C_TPSO"] == approx(10e-6)


def test_local_capacitor_on_switched_12v(power):
    assert {power["C_12S1", "1"], power["C_12S1", "2"]} == {"+12S", "GND"}
    assert parse_value(power.comps["C_12S1"]["value"]) == approx(values()["C_12S"], rel=0.01)
    assert power["C_IN1", "1"] == power["J_POWER1", "1"] != "+12S"


@pytest.mark.parametrize("ref,mpn", [
    ("D_TVSP1", "SMAJ18A"), ("D_TVSM1", "SMAJ13A"), ("D_TVS9", "SMAJ11A"),
    ("D_SP1", "1N5819-TP"), ("D_SM1", "1N5819-TP"), ("D_S9", "1N5819-TP"), ("D_REV1", "1N5819-TP"),
    ("F_IN1", "MF-R050"), ("F_RAWP1", "MF-R010"), ("F_RAWM1", "MF-R005-2"), ("F_9", "MF-R005-2"),
    ("F_M1", "37202000411"), ("F_M2", "37202000411"),
])
def test_protection_mpns(power_board, ref, mpn):
    assert power_board.comps[ref]["MPN"] == mpn


def test_raw_positive_regulator(power):
    assert power["L_P1", "1"] == "+24" and power["L_P1", "2"] == power["C_LCP1", "1"] == power["U_RAWP1", "3"]
    assert power["C_LCP1", "2"] == "GND"
    out, adj = power["U_RAWP1", "2"], power["U_RAWP1", "1"]
    assert {power["R_RAWTOP1", "1"], power["R_RAWTOP1", "2"]} == {out, adj}
    assert adj in (power["R_RAWFIX1", "1"], power["R_RAWFIX1", "2"])
    assert power["F_RAWP1", "1"] == out and power["F_RAWP1", "2"] == "RAW+"
    assert power["J_RAW1", "1"] == "RAW+" and power["J_RAW1", "2"] == "RAW-" and power["J_RAW1", "3"] == "GND"


def test_nine_volt_branch(power):
    assert power["F_9", "1"] == "RAW+"
    assert power["U_9", "3"] == power["F_9", "2"] and power["U_9", "2"] == "+9V"
    assert power["D_TVS9", "K"] == power["D_S9", "K"] == "+9V"
    assert power["D_TVS9", "A"] == power["D_S9", "A"] == "GND"
    assert power["J_9V1", "1"] == "+9V"
    assert PARTS[power.comps["D_TVS9"]["MPN"]]["kind"] == "tvs"


def test_tps_regulator(power):
    pins = {"OUT": "1", "FB": "2", "GND": "4", "EN": "5", "NR": "6", "IN": "8", "EP": "9"}
    assert power["L_M1", "1"] == "-12RAW" and power["L_M1", "2"] == power["U_RAWM1", pins["IN"]] == power["U_RAWM1", pins["EN"]]
    assert power["U_RAWM1", pins["GND"]] == power["U_RAWM1", pins["EP"]] == "GND"
    out, fb = power["U_RAWM1", pins["OUT"]], power["U_RAWM1", pins["FB"]]
    assert {power["R_TPSTOP1", "1"], power["R_TPSTOP1", "2"]} == {out, fb}
    assert {power["R_TPSBOT1", "1"], power["R_TPSBOT1", "2"]} == {fb, "GND"}
    assert {power["C_NR1", "1"], power["C_NR1", "2"]} == {power["U_RAWM1", pins["NR"]], "GND"}
    assert power["F_RAWM1", "1"] == out and power["F_RAWM1", "2"] == "RAW-"
    assert ("U_RAWM1", "3") not in power and ("U_RAWM1", "7") not in power


def test_op_pair(power, io):
    assert power["J_OP1", "1"] == "RAW+" and power["J_OP1", "2"] == "RAW-"
    assert io["J_OP1", "1"] == "RAW+" and io["J_OP1", "2"] == "RAW-"
    assert io["U_P15", "3"] == "RAW+" and io["U_P15", "1"] == "P15V" and io["U_P15", "2"] == "GND"


def test_portamento_path(io):
    cv = io["J_J14", "6"]
    node = io["C10", "1"]
    assert io["RV_PORT1", "2"] == io["RV_PORT1", "3"] == cv and io["RV_PORT1", "1"] == node
    assert io["Q_TR1", "D"] == cv and io["Q_TR1", "S"] == node and io["C10", "2"] == "GND"
    assert io["R17", "1"] == cv and io["R17", "2"] == io["Q_TR1", "G"]
    assert io["U1", "3"] == node and io["U1", "2"] == io["U1", "1"] == io["J_J4", "4"]


def test_tr4_tr5_drive(io):
    plus14, minus5 = io["J_J10", "1"], io["J_J13", "12"]
    assert io["Q_TR4", "E"] == plus14 and io["Q_TR4", "B"] == io["R18", "2"] == io["R19", "1"] and io["R18", "1"] == plus14
    assert io["Q_TR5", "E"] == "GND" and io["R23", "1"] == io["Q_TR5", "B"] and io["R23", "2"] == "GND"
    assert io["D2", "K"] == io["Q_TR5", "B"] and io["D2", "A"] == "GND"
    assert io["R24", "2"] == plus14 and io["S_PORT1", "ON"] == "GND" and minus5 == io["R14", "2"]
    assert io["R15", "1"] == io["J_J14", "8"] and io["C11", "1"] == io["R15", "2"] and io["C11", "2"] == io["R16", "1"]
    assert io["R16", "2"] == io["J_J10", "4"]


def test_vco_mod_inverter(io):
    assert io["R_MODIN1", "1"] == io["J_J14", "1"] and io["R_MODIN1", "2"] == io["U1", "6"] == io["R_MODFB1", "1"]
    assert io["R_MODFB1", "2"] == io["U1", "7"] == io["J_J4", "3"]
    assert io["R_MODP1", "1"] == io["J_J14", "4"] and io["R_MODP1", "2"] == io["U1", "5"]


def test_audio_chain(io):
    assert io["RV_VOL1", "3"] == io["J_J6", "111"] and io["RV_VOL1", "1"] == io["J_J14", "4"]
    assert io["RV_VOL1", "2"] == io["U1", "10"] and io["U1", "9"] == io["U1", "8"] == io["C_AUD1", "1"]
    assert io["C_AUD1", "2"] == io["R29", "1"]
    n3 = io["R29", "2"]
    assert n3 == io["C12", "1"] == io["R30", "1"] == io["R28", "1"] == io["Q_TR7", "C"]
    assert io["C12", "2"] == io["R30", "2"] == "GND"
    assert io["R28", "2"] == io["J_OUT1", "T"]


def test_mute_network(io):
    p9, m5 = io["J_J13", "11"], io["J_J13", "12"]
    timing, drive = io["C13", "2"], io["D4", "K"]
    assert io["C13", "1"] == p9 and io["R36", "1"] == timing and io["R36", "2"] == m5
    assert io["D3", "A"] == m5 and io["D3", "K"] == timing and io["D4", "A"] == timing
    assert io["R35", "1"] == drive and io["R35", "2"] == io["Q_TR7", "B"] and io["Q_TR7", "E"] == "GND"
    assert io["Q_TR8", "C"] == drive and io["Q_TR8", "B"] == io["R37", "1"] and io["R37", "2"] == p9
    assert io["Q_TR8", "E"] == io["C14", "1"] == io["D5", "K"] and io["D5", "A"] == p9 and io["C14", "2"] == "GND"


def test_vcf_in_summer(io):
    """U1D (TL074 pins 12 +, 13 -, 14 out): jack and +5 V into +, feedback and ground leg on -, output to pad 70."""
    plus, minus, out = io["U1", "12"], io["U1", "13"], io["U1", "14"]
    assert len({plus, minus, out}) == 3
    assert io["R_VCFIN1", "2"] == io["R_VCFREF1", "2"] == plus
    assert io["R_VCFREF1", "1"] == io["J_J14", "4"]
    assert io["R_VCFFB1", "1"] == io["R_VCFG1", "1"] == minus
    assert io["R_VCFFB1", "2"] == out == io["J_J4", "1"] == "/VCF_BEND"
    assert io["R_VCFG1", "2"] == "GND"


@pytest.mark.parametrize("ref,ohms", [("R_VCFIN1", 100e3), ("R_VCFREF1", 47e3), ("R_VCFFB1", 47e3), ("R_VCFG1", 100e3)])
def test_vcf_in_resistors(io_comps, ref, ohms):
    assert parse_value(io_comps[ref]["value"]) == approx(ohms)
    assert io_comps[ref]["footprint"] == "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal"


@pytest.mark.parametrize("ref,key", [("R_VCFIN1", "R_VCFIN"), ("R_VCFREF1", "R_VCFREF"), ("R_VCFFB1", "R_VCFFB"), ("R_VCFG1", "R_VCFG")])
def test_vcf_in_values_match_simulation(io_comps, ref, key):
    assert parse_value(io_comps[ref]["value"]) == approx(values()[key])


@pytest.mark.parametrize("jack", ["J_VCFIN1", "J_CVIN1", "J_GATEIN1", "J_CLKIN1", "J_HOLD1", "J_CVOUT1", "J_GATEOUT1", "J_OUT1"])
def test_jack_sleeve_and_ring(io, jack):
    assert io[jack, "S"] == "GND" and (jack, "R") not in io


def test_output_jacks(io):
    assert io["J_CVOUT1", "T"] == io["J_J13", "9"] and io["J_GATEOUT1", "T"] == io["J_J13", "6"]


def test_power_switch_on_panel(io):
    assert io["S_POWER1", "COM"] == io["J_POWER1", "1"] and io["S_POWER1", "ON"] == io["J_POWER1", "2"]
    assert ("S_POWER1", "OFF") not in io


def test_connectors_and_controls_have_mpn(io_board, power_board):
    for board in (io_board, power_board):
        for ref, comp in board.comps.items():
            if ref.startswith(("J_", "RV_VOL1", "RV_PORT1", "S_", "U", "M", "Q_", "D")):
                assert comp["MPN"] in PARTS, (ref, comp)


def test_single_ground_connector_pin(io_board):
    on_connectors = {(ref, pin) for ref, pin in io_board.pins_on("GND")
                     if PARTS.get(io_board.comps[ref]["MPN"], {}).get("kind") == "header"}
    assert on_connectors == {("J_J13", "10")}


def test_board_connectors_are_headers(io_board, power_board):
    jacks = {"J_VCFIN1", "J_CVIN1", "J_GATEIN1", "J_CLKIN1", "J_HOLD1", "J_CVOUT1", "J_GATEOUT1", "J_OUT1"}
    for board in (io_board, power_board):
        for ref, comp in board.comps.items():
            if ref.startswith("J_") and ref not in jacks:
                part = PARTS[comp["MPN"]]
                assert part["kind"] == "header", ref
                assert part["positions"] == int(comp["value"].rsplit("x", 1)[1]), ref


def test_housings_kept_for_the_cables():
    assert {v["positions"] for v in PARTS.values() if v.get("kind") == "housing"} >= {2, 3, 4, 5, 8, 10}


@pytest.mark.parametrize("sch", [POWER_SCH, IO_SCH])
def test_annotation_is_complete(sch, tmp_path):
    for ref in netlist.components(sch):
        assert ref[-1].isdigit(), ref
    run = subprocess.run([netlist.KICAD_CLI, "sch", "export", "netlist", "-o", str(tmp_path / "n.net"), str(sch)],
                         capture_output=True, text=True)
    assert "annotation" not in (run.stdout + run.stderr).lower()
