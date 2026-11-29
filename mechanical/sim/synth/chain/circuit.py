"""XML-checked SH-101 circuit and its external boundaries."""

from dataclasses import dataclass, replace
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
SYNTH_SIM = HERE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(SYNTH_SIM / "common"))
sys.path.insert(0, str(SYNTH_SIM))

from common.reference_parts import ENV_CONTROL, ENV_SYNTH, TRIG, expected
from mod.run_mod import expected_parts as mod_expected
from sub.expected import EXPECTED as SUB_EXPECTED, verify as validate_sub
from synthsim import Board, Deck
from vca.run_vca import CONTROL as VCA_CONTROL, MODELS, SYNTH as VCA_SYNTH

S, C, GND = "synth", "control", "GNDPWR"
WORK = HERE / "work"
F4, A4, C5 = 29, 33, 36   # KCV in twelfths of a volt, M transpose.
RANGE_8 = 2
REFERENCE_HZ = 442
NXP_ENV_IDLE = {"a4_open": 5.06493, "seq_gate": 5.01511, "seq_gate_trig": 5.01511}
# Unrounded positions from vco/work/a4_8ft.cir with the TI SLOJ063 RANGE buffer.
VCO_TRIMS = {"RV4": .568575364092949, "RV5": .481776216086871,
             "RV6": .632192793939608, "RV7": .473559029464570}

ENV_S = expected(ENV_SYNTH)
ENV_C = expected(ENV_CONTROL)
TRIG_S = expected(TRIG)
AUDIO_S = """D13 D14 Q22 Q23 Q24 Q25 Q26 Q27 Q28 D30 D31
             C28 C31 C32 C33 C34 C35 C37 C38 C39 C40 C41 C42 C43 C44
             R39 R83 R84 R85 R86 R87 R88 R89 R90 R91 R92
             R93 R94 R95 R96 R97 R98 R99 R100 R101 R102 R103 R104 R105 R106 R107 R108 R199
             U4 U11 U12 U13 U14 U15 TH1 RV4 RV5 RV6 RV7 RV8 R138 R139 R140 R133""".split()
AUDIO_S += [f"C{i}" for i in range(45, 55)]
AUDIO_S += [f"R{i}" for i in range(109, 138) if i not in (133, 134)]
AUDIO_C = """U17 U18 Q41 Q42 D38 D39 SW5 C63 C64 C162
             R179 R180 R181 R182 R183 R184 R185 R186 R187 R189 R191 R192 R193 R195
             R196 R197 C60 C61 R169 R170 R172 R173 R174 R175 R176 R177 R178 R188 R190
             RV12 S2 S3 SW4 RV9 RV11 RV13 RV14 RV15 RV16 RV17 RV18 RV19 RV20 RV21 S6 S7""".split()
JOINED = "P7 P10 P11 P12 P48 P57 P58 P59 P60 P63 P64 P65 P66 P67 P68 P78 P79 P80 P82 P83 P84 P85 P86 P87 P88 P89 P90 P91 P92".split()
BOUNDARIES = {
    "P18": ("P_wire", {1: "Net-(J14-Pin_6)"}),
    "P20": ("P_wire", {1: "/GATE_IN"}),
    "P70": ("P_wire", {1: "Net-(J3-Pin_2)"}),
    "P71": ("P_wire", {1: "Net-(J3-Pin_3)"}),
    "P72": ("P_wire", {1: "Net-(J4-Pin_3)"}),
    "P73": ("P_wire", {1: "Net-(J4-Pin_4)"}),
    "P97": ("P_wire", {1: "/GATE_IN"}),
    "P98": ("P_wire", {1: "/CV_IN"}),
    "P111": ("P_wire", {1: "/VCA_OUT"}),
}
TABLE_FILES = ("vco/expected.json", "noise/expected_parts.json", "mix/expected_parts.json",
               "vcf/expected_parts.json")


@dataclass(frozen=True)
class Note:
    label: str
    key: int
    on: float
    off: float

    @property
    def target(self):
        return REFERENCE_HZ * 2 ** ((self.key - A4) / 12)


@dataclass(frozen=True)
class Case:
    name: str
    notes: tuple[Note, ...]
    stop: float
    freq: float = 1.
    res: float = 0.
    s7: int = 2
    adsr: tuple[float, ...] = (.5, .5, .5, .5)
    sources: tuple[float, ...] = (0., 1., 0., 0.)
    noise: bool = False
    keyfollow: float = 0.


def normalize(spec):
    value, pins = spec
    return value, {str(pin): net for pin, net in pins.items()}


def validate(board):
    """Check the independent node tables and cover every active XML part."""
    validate_sub(board)
    tables = [(S, ENV_S), (C, ENV_C), (S, TRIG_S),
              (S, VCA_SYNTH), (C, VCA_CONTROL), (S, BOUNDARIES)]
    tables.extend(mod_expected().items())
    dac = json.loads((SYNTH_SIM / "dac/expected.json").read_text())
    tables.append((S, {"U10": dac[S]["U10"]}))
    for name in TABLE_FILES:
        tables.extend(json.loads((SYNTH_SIM / name).read_text()).items())
    covered = {S: set(SUB_EXPECTED[S]),
               C: set(SUB_EXPECTED[C])}
    for side, parts in tables:
        board.expect({ref: normalize(spec) for ref, spec in parts.items()}, board=side)
        covered[side].update(parts)
    for side, refs in ((S, AUDIO_S), (C, AUDIO_C)):
        missing = set(refs) - covered[side]
        if missing:
            raise ValueError(f"{side}: expected table missing for {sorted(missing)}")
    for pad in JOINED:
        if board.pad_joins.get(pad) != board.net_of(pad, 1, S) or (
                board.pad_joins[pad] != board.net_of(pad, 1, C)):
            raise ValueError(f"{pad}: synth/control join changed")
    output = board.net_of("P111", 1, S)
    if set(board.pins_on(output)) != {(S, "P111", "1"), (S, "U15", "8")}:
        raise ValueError("P111: expected U15.8 and the synth output pad on /VCA_OUT")


def open_mixer(board):
    """Break C45.1 in a copy of the loaded XML data, keeping the capacitor."""
    parts = {side: {p.ref: p for p in board.parts(board=side)} for side in (S, C)}
    c45 = parts[S]["C45"]
    parts[S]["C45"] = replace(c45, pins=dict(c45.pins) | {"1": "Chain-open-C45.1"})
    nets = {side: {net for part in table.values() for net in part.pins.values()}
            for side, table in parts.items()}
    return Board(parts, nets)


def configure_contacts(deck, trig_position):
    deck.include(SYNTH_SIM / "mod/model/contacts.lib")
    for ref, pos, pins in (("S2", 4, range(1, 11)),
                           ("S3", 2, range(1, 11)),
                           ("SW4", 2, (1, 2, 3, 4)),
                           ("S6", 1, (1, 2, 3)),
                           ("S7", trig_position, (2, 3, 4, 6, 7, 8)),
                           ("SW5", 1, (1, 2, 3, 4))):
        model, parameter = ("SP3T_BEH", "sel") if ref == "SW5" else (f"{ref}_BEH", "POS")
        nodes = " ".join(deck.board.net_of(ref, pin, C) for pin in pins)
        deck.directive(f"* XML static contacts, {ref}\nX{ref} {nodes} {model} {parameter}={pos}")


def stimuli(deck, case):
    board = deck.board

    def s(ref, pin=1):
        return board.net_of(ref, pin, S)

    deck.stub_v("gnd", GND, "0", 0, reason="SPICE ground reference")
    for name, volts in (("m5", -5), ("p5", 5), ("p9", 9), ("p14", 14), ("p15", 15)):
        deck.stub_v(name, f"{volts:+d}V", GND, volts, reason="ideal supply rails")

    pitch = [(0, case.notes[0].key / 12)]
    for before, after in zip(case.notes, case.notes[1:]):
        change_at = after.on - .03
        pitch.extend(((change_at, before.key / 12), (change_at + .0001, after.key / 12)))
    deck.stub_pwl("kcv", s("P98"), GND, pitch,
                  reason="ideal keyboard DAC at jack normal boundary, 1 V/octave")
    deck.stub_v("range", s("U10", 5), GND, RANGE_8, reason="DAC held RANGE at U10.5, S3 8 ft")
    # U11A retains its actual feedback and output connections to the RANDOM selector.
    deck.stub_v("random", s("U10", 2), GND, 2.5, reason="inactive RANDOM sample held at U10.2")

    gate = [(0, 0)]
    for note in case.notes:
        on, off = note.on, note.off
        gate.extend(((on - .001, 0), (on, 12), (off, 12), (off + .001, 0)))
    deck.stub_pwl("gate", "gate_source", GND, gate, reason="ideal CPU/external 0/12 V gate")
    deck.stub_r("gate_series", "gate_source", s("P97"), "22k",
                reason="ENV reference test source impedance; after jack boundary")

    deck.stub_v("lfo_tri", s("P10"), GND, 5, reason="parked LFO, PWM MAN and S2 NOISE")
    deck.stub_v("lfo_square", s("P11"), GND, 5, reason="parked square LFO")
    deck.stub_v("lfo_clock", s("P82"), GND, 5, reason="parked S7 LFO branch, not selected")
    deck.stub_v("bend_vcf", s("P70"), GND, 5, reason="centered bender, VCF DC")
    deck.stub_v("grip_vcf", s("P71"), GND, 5, reason="inactive modulation grip, VCF DC")
    deck.directive(
        f"* Stubs: OPH178-1 bender at center; ideal closed Portamento OFF contact\n"
        f"Eporta {s('P73')} {GND} {s('P18')} {GND} 1\n"
        f"Bbend {s('P72')} {GND} V=v(+5V)-2/3*(v({s('P13')})-v(+5V)"
        f"+v({s('P71')})-v(+5V))"
    )


def write_noise_samples(stop):
    """Reuse the fixed-seed transient scheme and parameters from noise/run_noise.py."""
    times = np.arange(round(stop / 5e-6) + 1) * 5e-6
    samples = np.random.default_rng(2317).normal(0, 245e-6, len(times))
    samples[0] = 0
    path = WORK / "noise_samples.dat"
    np.savetxt(path, np.column_stack((times, samples)), fmt="%.16e")


def make_deck(board, case, *, release_rate=False, model="beh"):
    deck = Deck(board, f"SH-101 integrated chain, {case.name}")
    method, reltol = ("trap", "5e-4") if release_rate else ("gear", "1e-4")
    deck.directive(f".temp 27\n.options method={method} reltol={reltol} vntol=1e-5 abstol=1e-9"
                   " itl1=500 itl2=500 rshunt=1e12 bypass=1")
    for name in ("vco/model/cem3340_beh.lib", "sub/model/4013.lib", "sub/model/sw5.lib",
                 "noise/model/2sc945_noise.lib", "vcf/model/ir3109_beh.lib",
                 "vcf/model/sdt1000_beh.lib"):
        deck.include(SYNTH_SIM / name)
    library, subckt = MODELS[model]
    deck.include(library)
    deck.include(SYNTH_SIM / "io/model/cv_buffers.lib")
    # Source only: Q23 retains the same avalanche subcircuit as the noise node.
    noise_source = (
        f'Aav [%vd(e avalanche)] fixed_noise\n.model fixed_noise filesource('
        f'file="{WORK / "noise_samples.dat"}" amplstep=false amploffset=[0] amplscale=[1])'
        if case.noise else "Vav e avalanche 0"
    )
    deck.directive(f"""
.subckt 2SC945_NOISE_FIXED e c b
{noise_source}
Xjunction e c b avalanche 2SC945_AVALANCHE
.ends 2SC945_NOISE_FIXED""")
    special = {S: {"U13": "CEM3340_BEH", "U14": "IR3109_BEH", "U15": subckt,
                   "TH1": "SDT1000_BEH", "Q23": "2SC945_NOISE_FIXED"},
               C: {"U17": "4013_BEH"}}
    deck.add_subckt("U4", "TL022_B_ADAPTER", S, pins=(4, 5, 6, 7, 8))
    settings = {S: VCO_TRIMS | {"RV8": .7576904296875},
                C: dict(zip(("RV22", "RV23", "RV24", "RV25"), case.adsr)) |
                dict(zip(("RV13", "RV14", "RV15", "RV16"), case.sources)) |
                {"RV9": .5, "RV11": 0, "RV12": 0, "RV17": case.freq, "RV18": case.res,
                 "RV19": 0, "RV20": 0, "RV21": case.keyfollow}}
    for side, refs in ((S, [*AUDIO_S, *ENV_S, *TRIG_S]),
                       (C, [*AUDIO_C, *ENV_C])):
        for ref in dict.fromkeys(refs):
            if ref in {"U4", "S2", "S3", "S6", "S7", "SW4", "SW5"}:
                continue
            if ref in special[side]:
                deck.add_subckt(ref, special[side][ref], side)
            else:
                deck.add_part(ref, side, position=settings[side].get(ref, .5))
    configure_contacts(deck, case.s7)
    stimuli(deck, case)
    c59_idle = NXP_ENV_IDLE.get(case.name) if model == "clone_nxp" else None
    if case.name == "a4_open" or c59_idle is not None:
        # Seed the gate-low DC solve at the ENV, noise and VCA bias nodes.
        # These are Newton guesses; ngspice releases them before solving the OP.
        idle = (("P85", 1, 5), ("C59", 1, 5), ("P60", 1, 5),
                ("U15", 6, 5), ("U15", 1, .4), ("P111", 1, 5))
        guesses = " ".join(f"v({board.net_of(ref, pin, S)})={volts:g}"
                           for ref, pin, volts in idle)
        deck.directive(f".nodeset {guesses}")
    if c59_idle is not None:
        # Initialize the ENV capacitor at the gate-low DC voltage seen with
        # both reference models. ngspice releases the .ic during tran.
        c59 = board.net_of("C59", 1, S)
        deck.directive(f".ic v({c59})={c59_idle:g}")
    return deck


def trace_nodes(board):
    pins = {
        "kcv": (S, "P98", 1), "key_buffer": (S, "P18", 1), "porta": (S, "P73", 1),
        "range_cv": (S, "U11", 7), "pitch_sum": (S, "U13", 15),
        "saw": (S, "U13", 8), "pulse": (S, "Q24", 2),
        "sub": (C, "SW5", 3), "noise": (S, "U12", 1),
        "saw_mix": (S, "P66", 1), "pulse_mix": (S, "P67", 1),
        "sub_mix": (S, "P65", 1), "noise_mix": (S, "P68", 1),
        "mix": (S, "R111", 1), "vcf_in": (S, "U14", 2),
        "cutoff_cv": (S, "U14", 9), "vcf_out": (S, "U14", 15),
        "vca_in": (S, "U15", 3), "vca_ctrl": (S, "U15", 1),
        "p80": (S, "P80", 1), "env": (S, "P85", 1), "gate": (S, "P97", 1),
        "trig": (S, "P7", 1), "p84": (S, "P84", 1),
        "out": (S, "P111", 1),
    }
    return {name: board.net_of(ref, pin, side) for name, (side, ref, pin) in pins.items()}
