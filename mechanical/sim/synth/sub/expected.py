"""Reviewed XML values and complete pin maps, in physical pin order."""

EXPECTED = {
    "control": {
        "U17": ("4013", "Net-(U17A-Q) Net-(U17A-D) Net-(U17A-C) GNDPWR Net-(U17A-D) "
                "GNDPWR GNDPWR GNDPWR Net-(U17B-D) GNDPWR Net-(Q41-C) Net-(U17B-D) "
                "Net-(U17A-C) +14V"),
        "Q41": ("2SC1815", "GNDPWR Net-(Q41-C) Net-(Q41-B)"),
        "SW5": ("SP3T", "Net-(D38-A) Net-(D39-A) Net-(RV15-Pad3) Net-(D38-K)"),
        "D38": ("D", "Net-(D38-K) Net-(D38-A)"),
        "D39": ("D", "Net-(D38-K) Net-(D39-A)"),
        "R179": ("220k", "Net-(J2-Pin_1) Net-(Q41-B)"),
        "R180": ("33k", "GNDPWR Net-(Q41-B)"),
        "R181": ("47k", "Net-(U17A-C) Net-(D38-A)"),
        "R182": ("47k", "Net-(D39-A) Net-(U17A-Q)"),
        "R183": ("68k", "Net-(Q41-C) +14V"),
        "C63": ("2.2u 50V", "+5V GNDPWR"),
        "C64": ("1u 50V", "+14V GNDPWR"),
        "R195": ("33k", "Net-(Q42-E) +14V"),
        "RV15": ("100kB", "GNDPWR Net-(J4-Pin_4) Net-(RV15-Pad3)"),
        "P57": ("P_wire", "Net-(J2-Pin_1)"),
        "P65": ("P_wire", "Net-(J4-Pin_4)"),
    },
    "synth": {
        "U13": ("CEM3340", "Net-(U13-TEMPCO_GEN1) Net-(U13-TEMPCO_GEN2) -5V "
                "Net-(U13-PULSE) Net-(U13-PWM_CTRL) Net-(U13-HARD_SYNC) "
                "Net-(U13-HI-FREQ_TRACK) Net-(J5-Pin_1) Net-(U13-SOFT_SYNC) "
                "unconnected-(U13-TRI-Pad10) Net-(U13-Cf) GNDPWR Net-(U13-LINEAR_FM) "
                "Net-(U13-PRECISION_MULTIPLIER) Net-(U13-FREQ_CTRL) +15V"),
        "P57": ("P_wire", "Net-(J5-Pin_1)"),
        "P65": ("P_wire", "Net-(J3-Pin_4)"),
        "R109": ("150k", "Net-(C45-Pad1) Net-(J3-Pin_7)"),
        "R110": ("680k", "Net-(C45-Pad1) Net-(J3-Pin_6)"),
        "R111": ("470k", "Net-(C45-Pad1) Net-(J3-Pin_5)"),
        "R112": ("820k", "Net-(C45-Pad1) Net-(J3-Pin_4)"),
        "C45": ("10u 16v BP", "Net-(C45-Pad1) Net-(U14-IN1)"),
        "R115": ("560", "Net-(U14-IN1) +5V"),
    },
}


def verify(board):
    for name, parts in EXPECTED.items():
        board.expect({ref: (value, dict(enumerate(nets.split(), 1)))
                      for ref, (value, nets) in parts.items()}, board=name)
    if board.pad_joins["P57"] != board.net_of("U13", 8, "synth"):
        raise ValueError("P57 no longer joins the CEM3340 output to the clock input")
    if board.pad_joins["P65"] != board.net_of("RV15", 2, "control"):
        raise ValueError("P65 no longer joins the SUB slider to the VCF input path")
