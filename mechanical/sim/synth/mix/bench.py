"""Build the mixer and the related control paths from the paired XML netlists."""

from math import pi
from pathlib import Path
import re

import numpy as np
from synthsim import Deck
from synthsim.deck import spice_value

HERE = Path(__file__).resolve().parent
CONTROL, SYNTH = "control", "synth"
# Role, input at the slider, summing resistor, pilot frequency, DC and peak.
CHANNELS = (
    ("PULSE", "RV13", "R110", 200, 5.2, 5.2),
    ("SAW", "RV14", "R111", 250, 5.0, 5.0),
    ("SUB", "RV15", "R112", 300, 4.5, 4.5),
    ("NOISE", "RV16", "R109", 350, 5.08, .185),
)
ROTARY_LABELS = {
    "S2": ("TRIANGLE", "SQUARE", "RANDOM", "NOISE"),
    "S3": ("16'", "8'", "4'", "2'"),
}
PWM_LABELS = ("LFO", "MAN", "ENV")


def nominal(board, ref, side=SYNTH):
    value = board.part(ref, side).value.split()[0].rstrip("AB")
    match = re.fullmatch(r"([\d.]+)(Meg|[kmunp])?", spice_value(value))
    scale = {None: 1, "k": 1e3, "Meg": 1e6, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12}
    return float(match[1]) * scale[match[2]]


def powered(board, title):
    deck = Deck(board, title)
    deck.stub_v("gnd", "GNDPWR", "0", 0, reason="SPICE reference")
    for volts in (5, 14, 15):
        deck.stub_v(f"rail{volts}", f"+{volts}V", "GNDPWR", volts, reason="ideal supply")
    return deck


def add_switch(deck, ref, pos):
    rotary = ref in ROTARY_LABELS
    model = "ROTARY_2P4T_BEH" if rotary else "SLIDE_SP3T_BEH"
    pins = range(1, 11 if rotary else 5)
    nodes = [deck.board.net_of(ref, pin, CONTROL) for pin in pins]
    deck.include(HERE / "model/switches.lib")
    deck.directive(f"* {ref}: static mechanical contacts, XML pin order")
    deck.directive(f"X{ref} {' '.join(nodes)} {model} POS={pos}")


def add_u18(deck):
    deck.include(HERE.parent / "common/models/tl022.lib")
    deck.include(HERE / "model/tl022_beh.lib")
    deck.add_subckt("U18", "TL022_BEH", CONTROL, reason="local TI TL022C model, both sections")


def add_vcf_cv(deck, tracking):
    """Build U18B and its keyboard CV input through RV8, RV21 and Q42."""
    deck.add("R184 R185 R186 R187 R189 R191 R192 R193 R195 Q42", CONTROL)
    for ref, position in (("RV17", .25), ("RV19", 0), ("RV20", 0), ("RV21", tracking)):
        deck.add_part(ref, CONTROL, position=position)
    deck.add("R125 R127 R128", SYNTH)
    for pad in ("P63", "P64", "P85"):
        deck.stub_v(pad, deck.board.pad_joins[pad], "GNDPWR", 5,
                    reason="quiescent external VCF CV input")


def add_audio_parts(deck, positions):
    """Populate the passive summing network and the VCF audio termination."""
    for (_, ref, _, _, _, _), position in zip(CHANNELS, positions, strict=True):
        deck.add_part(ref, CONTROL, position=position)
    deck.add("R109 R110 R111 R112 C45 R113 R114 R115 R129 D30 D31", SYNTH)


def pwl(deck, name, node, points, reason):
    # Keep large audio fixtures readable and below SPICE line length limits.
    pairs = [f"{t:.15g} {v:.15g}" for t, v in points]
    lines = [f"* Stub V{name}: {reason}", f"V{name} {node} GNDPWR PWL("]
    lines += ["+ " + " ".join(pairs[i:i + 5]) for i in range(0, len(pairs), 5)]
    deck.directive("\n".join([*lines, "+ )"]))


def excite_audio(deck, kind, stop):
    time = np.linspace(0, stop, round(stop / 50e-6) + 1)
    rng = np.random.default_rng(101)
    for name, slider, _, freq, bias, peak in CHANNELS:
        node = deck.board.net_of(slider, 3, CONTROL)
        if kind == "tones":
            deck.directive(f"* Stub V{name}: ideal pilot voltage in place of the external audio source")
            deck.directive(f"V{name} {node} GNDPWR SIN({bias} {peak} {freq})")
            continue
        if kind == "corners":
            # Align the extrema, including the wider envelope seen in the SUB bench.
            signal = np.where((time * 440) % 1 < .5, -1., 1.)
            bias, peak = {
                "PULSE": (7., 7.), "SAW": (5., 5.), "SUB": (4.7, 9.3), "NOISE": (5.08, 2.5),
            }[name]
        elif name == "NOISE":
            white = rng.normal(size=len(time))
            signal = np.empty_like(white)
            decay = np.exp(-2 * pi * 1425 * 50e-6)
            signal[0] = white[0]
            for i in range(1, len(signal)):
                signal[i] = decay * signal[i - 1] + (1 - decay) * white[i]
            signal = np.clip((signal - np.mean(signal)) * .047 / np.std(signal), -peak, peak) / peak
        else:
            phase = (time * (110 if name == "SUB" else 220)) % 1
            signal = 2 * phase - 1 if name == "SAW" else np.where(phase < .5, -1., 1.)
        pwl(deck, name, node, zip(time, bias + peak * signal), f"ideal {name} audio ({kind})")


def audio_deck(board, positions, kind, stop, tracking=0, sweep_kcv=False):
    deck = powered(board, f"SH-101 MIX audio, {kind}")
    add_audio_parts(deck, positions)
    add_u18(deck)
    deck.add("R188", CONTROL)
    deck.add_part("RV11", CONTROL, position=0)
    add_vcf_cv(deck, tracking)
    deck.add("R104", SYNTH)
    deck.add_part("RV8", SYNTH, position=.5)
    kcv = board.net_of("P73", 1, SYNTH)
    if sweep_kcv:
        deck.stub_pwl("kcv", kcv, "GNDPWR", [(0, .417), (.05, .417), (.055, 4.417), (stop, 4.417)],
                      reason="keyboard CV from the external bender board")
    else:
        deck.stub_v("kcv", kcv, "GNDPWR", 2.417, reason="fixed keyboard CV from the external bender board")
    deck.stub_v("VCOsum", board.net_of("U13", 15, SYNTH), "GNDPWR", 0,
                reason="virtual ground at CEM3340 frequency summing input")
    deck.stub_v("VCFstage1", board.net_of("U14", 4, SYNTH), "GNDPWR", 5,
                reason="quiescent first filter-stage output through R114")
    deck.stub_v("resonance", board.net_of("C52", 2, SYNTH), "GNDPWR", 5,
                reason="quiescent resonance injection boundary through R129")
    excite_audio(deck, kind, stop)
    return deck


def switch_deck(board, s2, s3):
    deck = powered(board, f"SH-101 selectors, positions {s2}/{s3}")
    add_u18(deck)
    for ref, position in (("S2", s2), ("S3", s3)):
        add_switch(deck, ref, position)
    deck.add("R169 R170 R172 R173 R174 R175 R188 C60 C61 RV11 RV20 R192", CONTROL)
    deck.add("R66 D28 D29", SYNTH)
    deck.stub_v("triangle", board.pad_joins["P10"], "GNDPWR", 8, reason="triangle DC probe")
    deck.stub_v("square", board.net_of("R31", 1, SYNTH), "GNDPWR", 3,
                reason="square probe at LFO collector side of original R31")
    deck.add("R31", SYNTH)
    deck.stub_v("random", board.pad_joins["P48"], "GNDPWR", 2, reason="sample/hold DC probe")
    deck.directive(f"Vnoise {board.pad_joins['P60']} GNDPWR SIN(5 1 200)")
    deck.stub_v("cpu_scan", board.net_of("R66", 2, SYNTH), "GNDPWR", 0,
                reason="CPU DB4 selected row, active low")
    for diode in ("D28", "D29"):
        anode = board.net_of(diode, 2, SYNTH)
        drive = f"mix_pull_{diode}"
        deck.stub_v(diode, drive, "GNDPWR", 5, reason="CPU input pull-up source")
        deck.stub_r(diode, anode, drive, "10k", reason="test pull-up at CPU input")
    return deck


def pwm_deck(board, position, depth):
    deck = powered(board, f"SH-101 PWM source {PWM_LABELS[position - 1]}")
    add_switch(deck, "SW4", position)
    deck.add("R176 R177 R178 R190", CONTROL)
    # Exact stops retain the full track and short the wiper to the chosen end.
    # This avoids tiny timesteps from a near-zero XSPICE arm driving Q25/C37.
    end1, wiper, end3 = [board.net_of("RV12", pin, CONTROL) for pin in (1, 2, 3)]
    deck.directive(f"RRV12 {end1} {end3} {nominal(board, 'RV12', CONTROL)}")
    deck.directive(f"VRV12 {wiper} {(end3 if depth else end1)} 0")
    deck.add_part("RV4", SYNTH, position=.5)
    deck.add("Q25 R94 R96 C37", SYNTH)
    deck.stub_pwl("triangle", board.pad_joins["P10"], "GNDPWR",
                  [(0, 2), (.02, 2), (.022, 8), (.12, 8)], reason="independent LFO excursion")
    deck.stub_pwl("envelope", board.pad_joins["P85"], "GNDPWR",
                  [(0, 5), (.06, 5), (.062, 9.9), (.12, 9.9)], reason="independent ENV excursion")
    return deck


def input_load(board):
    """Linearized audio termination with the filter/resonance outputs fixed."""
    r113, r114, r115, r129 = [nominal(board, ref) for ref in ("R113", "R114", "R115", "R129")]
    return 1 / (1 / r114 + 1 / r115 + 1 / (r113 + r129))


def pilot_gain(board, positions, channel):
    """Independent phasor result from the four loaded Thevenin sources."""
    rsum = np.array([nominal(board, channel[2]) for channel in CHANNELS])
    rpots = np.array([nominal(board, channel[1], CONTROL) for channel in CHANNELS])
    pos = np.array(positions)
    source_r = rpots * pos * (1 - pos)
    conductance = 1 / (rsum + source_r)
    load = input_load(board)
    freq = CHANNELS[channel][3]
    cap_z = 1 / (2j * pi * freq * nominal(board, "C45"))
    return pos[channel] * conductance[channel] * load / (
        1 + (load + cap_z) * sum(conductance))
