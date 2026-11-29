"""Frozen part tables checked against the reference ENV and TRIG/CLK decks."""

ENV_SYNTH = ("""\
C57  47n | GNDPWR Net-(J1-Pin_1)
C58  10u 16v | Net-(Q31-E) GNDPWR
C59  4.7u 16v | /ENV_D_R_WIPER GNDPWR
D32  1N4148 | Net-(D32-K) Net-(D32-A)
D33  1N4148 | Net-(D33-K) Net-(D33-A)
D34  1N4148 | Net-(D33-A) Net-(D34-A)
Q29  2SC1815 | GNDPWR Net-(Q29-C) Net-(Q29-B)
Q30  2SA1015 | +14V Net-(Q30-C) Net-(Q30-B)
Q31  2SC1815 | Net-(Q31-E) Net-(Q31-C) Net-(Q31-B)
Q32  2SC1815 | GNDPWR Net-(D33-K) Net-(Q32-B)
Q33  2SA1015 | +14V Net-(D32-A) Net-(Q33-B)
Q34  2SA1015 | +14V Net-(Q34-C) Net-(Q34-B)
Q35  2SC1815 | Net-(Q35-E) Net-(Q35-C) Net-(Q35-B)
Q36  2SA1015 | Net-(Q35-E) GNDPWR Net-(Q36-B)
Q37  2SC1815 | Net-(Q36-B) +14V /ENV_S_WIPER
R141 270 | /ENV_A_WIPER Net-(Q34-C)
R142 12k | Net-(Q30-C) Net-(J1-Pin_1)
R143 33k | Net-(J1-Pin_1) +5V
R144 100k | Net-(Q29-C) Net-(Q30-B)
R145 10k | Net-(Q30-B) +14V
R146 100k | Net-(D32-A) +5V
R147 220k | Net-(Q32-B) Net-(J1-Pin_2)
R148 220 | /ENV_R Net-(Q31-C)
R149 220k | Net-(Q29-C) Net-(Q32-B)
R150 33k | GNDPWR Net-(Q29-B)
R151 100k | /GATE_IN Net-(Q29-B)
R152 100k | Net-(D33-K) Net-(Q33-B)
R153 10k | +14V Net-(Q33-B)
R154 10k | +14V Net-(Q34-B)
R155 10k | Net-(D32-K) Net-(Q34-B)
R156 47k | Net-(R156-Pad1) Net-(D32-K)
R157 47k | Net-(D32-A) Net-(Q31-B)
R158 82k | +14V Net-(J1-Pin_8)
R159 33k | Net-(R156-Pad1) Net-(Q35-B)
R160 47k | Net-(D34-A) Net-(R156-Pad1)
R161 33k | +14V Net-(D34-A)
R162 100k | Net-(J1-Pin_3) Net-(D33-A)
R163 47 | Net-(Q31-E) +5V
R164 150 | /ENV_D Net-(Q35-C)
R165 10k | Net-(Q35-B) Net-(Q35-E)
R166 33k | Net-(Q36-B) GNDPWR
U16  TL022 | Net-(R156-Pad1) Net-(J1-Pin_8) Net-(D33-A) GNDPWR /ENV_D_R_WIPER Net-(J1-Pin_3) Net-(J1-Pin_3) +14V
""")

ENV_CONTROL = ("""\
RV22 1MA | Net-(J6-Pin_6) Net-(J6-Pin_4) Net-(J6-Pin_4)
RV23 1MA | Net-(J6-Pin_10) Net-(J6-Pin_6) Net-(J6-Pin_6)
RV24 100kB | Net-(J6-Pin_7) Net-(J6-Pin_9) Net-(J6-Pin_8)
RV25 1MA | Net-(J6-Pin_5) Net-(J6-Pin_6) Net-(J6-Pin_6)
""")

TRIG = ("""\
U5   TL022 | Net-(J15-Pin_7) Net-(U5A--) Net-(D12-K) -5V Net-(U5B-+) Net-(U5B--) Net-(D11-K) +9V
C13  4n7 | Net-(U5B-+) Net-(J14-Pin_6)
R21  68k | GNDPWR Net-(U5B-+)
R22  15k | GNDPWR Net-(U5B--)
R23  470k | Net-(U5B--) Net-(D11-K)
D12  1N4148 | Net-(D12-K) Net-(D11-K)
R11  22k | Net-(D12-K) GNDPWR
D11  1N4148 | Net-(D11-K) Net-(D11-A)
R20  22k | Net-(D11-A) Net-(U5A--)
R10  22k | Net-(U5A--) GNDPWR
R19  100k | Net-(J15-Pin_7) Net-(U5A--)
""")

CLOCK = ("""\
R33  100k | +9V /CLK
C15  10n | /CLK GNDPWR
R45  100k | /CLK_IN Net-(Q11-B)
R46  33k | GNDPWR Net-(Q11-B)
Q11  2SC1815 | GNDPWR /CPU_T1 Net-(Q11-B)
R134 100k | /CPU_T1 +5V
""")


def expected(table):
    result = {}
    for line in table.splitlines():
        part, nets = line.split(" | ")
        ref, value = part.split(maxsplit=1)
        result[ref] = value, dict(enumerate(nets.split(), 1))
    return result
