"""Frozen XML values and raw nets, listed in physical pin order."""

from reference_parts import CLOCK, ENV_CONTROL, ENV_SYNTH, expected


GATE_OUT = expected("""\
Q9 2SC1815 | GNDPWR /GATE_OUT Net-(Q9-B)
R47 22k | /GATE_OUT +14V
R49 100k | Net-(Q9-B) Net-(U6-P27)
""")

EXT_CLOCK = {
    ref: spec for ref, spec in expected(CLOCK).items()
    if ref in ("R45", "R46", "Q11", "R134")
}

HOLD = expected("""\
Q12 2SC1815 | GNDPWR Net-(Q12-C) Net-(Q12-B)
R41 100k | Net-(J13-Pin_3) +9V
R42 100k | Net-(Q12-B) Net-(J13-Pin_3)
R43 100k | Net-(Q12-C) +5V
R44 33k | GNDPWR Net-(Q12-B)
""")

CV_IN = expected("""\
R39 1k | /CV_IN Net-(D13-K)
D13 1N4148 | Net-(D13-K) GNDPWR
D14 1N4148 | +9V Net-(D13-K)
U4 TL022 | Net-(D7-A) Net-(U4A--) Net-(U4A-+) -5V Net-(D13-K) Net-(J14-Pin_6) Net-(J14-Pin_6) +15V
""")

CV_OUT = expected("""\
R73 1k | /CV_OUT Net-(R73-Pad2)
U9 TL062 | Net-(C65-Pad2) Net-(U9A--) GNDPWR -5V Net-(U10-0Y) /CV_OUT Net-(R73-Pad2) +14V
""")

PADS = expected("""\
P18 P_wire | Net-(J14-Pin_6)
P20 P_wire | /GATE_IN
P73 P_wire | Net-(J4-Pin_4)
P82 P_wire | /CPU_T1
P83 P_wire | Net-(J1-Pin_1)
P84 P_wire | Net-(J1-Pin_2)
P85 P_wire | Net-(J1-Pin_3)
P95 P_wire | GNDPWR
P96 P_wire | /CV_OUT
P97 P_wire | /GATE_IN
P98 P_wire | /CV_IN
P99 P_wire | /GATE_OUT
P100 P_wire | /CLK
P101 P_wire | /CLK_IN
P102 P_wire | Net-(J13-Pin_3)
""")

VCO_BOUNDARY = expected("""\
R104 100k 1% MF | Net-(J4-Pin_4) Net-(U13-FREQ_CTRL)
""")

CONTROL_PADS = expected("""\
P82 P_wire | Net-(J5-Pin_9)
P83 P_wire | Net-(J6-Pin_1)
P84 P_wire | Net-(J6-Pin_2)
P85 P_wire | Net-(J6-Pin_3)
""")

ENV = expected(ENV_SYNTH)
ENV_POTS = expected(ENV_CONTROL)


def validate(board):
    board.expect(GATE_OUT | EXT_CLOCK | HOLD | CV_IN | CV_OUT | PADS | ENV | VCO_BOUNDARY,
                 board="synth")
    board.expect(CONTROL_PADS | ENV_POTS, board="control")
    for ref, pin, peer, peer_pin in (
        ("U6", 38, "R49", 2),
        ("U6", 39, "Q11", 2),
        ("U6", 1, "Q12", 2),
        ("U10", 1, "U9", 5),
        ("C30", 2, "U9", 5),
        ("U13", 15, "R104", 2),
    ):
        if board.part(ref, "synth").pins.get(str(pin)) != board.part(peer, "synth").pins[str(peer_pin)]:
            raise SystemExit(f"XML netlist mismatch: synth:{ref}.{pin} and {peer}.{peer_pin}")
