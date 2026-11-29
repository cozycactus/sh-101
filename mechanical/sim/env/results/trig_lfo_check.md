# SH-101 envelope with S7 in GATE+TRIG and LFO

## Circuit and stand-ins

Envelope and device models from `work/all_short.cir` and its library. Both XML groups are present in every deck. The source of the part table is `orig-netlist.xml` under synth revision v-12.

- Ideal +9 V and −5 V supplies, referenced to GNDPWR.
- U4B is represented by an ideal 2.000 V pitch source at `Net-(J14-Pin_6)` with the specified single step. The voltage stays at 2.000 V in runs without a pitch step.
- A 0 V source connects /CLK and /CLK_IN, representing the P100 to P101 normal contact. Q8 is represented by a voltage-controlled switch from /CLK to GNDPWR (closed = clock low, 1 mΩ on and 1 TΩ off).
- In LFO runs, Q8's switch changes state at key-down, then alternates at 50% duty cycle through the end of the run. The opposite initial state is held from the DC operating point until key-down for 100 ms at 0.1 and 2 Hz and for 50 ms at 30 Hz. Switch control edges are 1 µs wide and centered on the transition.
- The CPU is assumed to hold the gate high during both a legato pitch change and LFO cycles. The ideal gate source has 1 ms edges, timed from their starts.
- S7 is a 1 mΩ link from P84 to P7 in GATE+TRIG and from P84 to /CPU_T1 in LFO. P84 is open in GATE. The clock switch is held open in runs without LFO.
- As in manual_check.py, a slider at zero is represented by position 10⁻⁹ (1 mΩ for a 1 MΩ slider).

| Group | Reference | Value | Pin → XML net |
| --- | --- | --- | --- |
| TRIG | U5 | TL022 | 1 → `Net-(J15-Pin_7)`, 2 → `Net-(U5A--)`, 3 → `Net-(D12-K)`, 4 → `-5V`, 5 → `Net-(U5B-+)`, 6 → `Net-(U5B--)`, 7 → `Net-(D11-K)`, 8 → `+9V` |
| TRIG | C13 | 4n7 | 1 → `Net-(U5B-+)`, 2 → `Net-(J14-Pin_6)` |
| TRIG | R21 | 68k | 1 → `GNDPWR`, 2 → `Net-(U5B-+)` |
| TRIG | R22 | 15k | 1 → `GNDPWR`, 2 → `Net-(U5B--)` |
| TRIG | R23 | 470k | 1 → `Net-(U5B--)`, 2 → `Net-(D11-K)` |
| TRIG | D12 | 1N4148 | 1 → `Net-(D12-K)`, 2 → `Net-(D11-K)` |
| TRIG | R11 | 22k | 1 → `Net-(D12-K)`, 2 → `GNDPWR` |
| TRIG | D11 | 1N4148 | 1 → `Net-(D11-K)`, 2 → `Net-(D11-A)` |
| TRIG | R20 | 22k | 1 → `Net-(D11-A)`, 2 → `Net-(U5A--)` |
| TRIG | R10 | 22k | 1 → `Net-(U5A--)`, 2 → `GNDPWR` |
| TRIG | R19 | 100k | 1 → `Net-(J15-Pin_7)`, 2 → `Net-(U5A--)` |
| CLK | R33 | 100k | 1 → `+9V`, 2 → `/CLK` |
| CLK | C15 | 10n | 1 → `/CLK`, 2 → `GNDPWR` |
| CLK | R45 | 100k | 1 → `/CLK_IN`, 2 → `Net-(Q11-B)` |
| CLK | R46 | 33k | 1 → `GNDPWR`, 2 → `Net-(Q11-B)` |
| CLK | Q11 | 2SC1815 | 1 → `GNDPWR`, 2 → `/CPU_T1`, 3 → `Net-(Q11-B)` |
| CLK | R134 | 100k | 1 → `/CPU_T1`, 2 → `+5V` |

## GATE regression

ENVELOPE at 0.600 s = **8.410573 V** (expected 8.411 ± 0.005 V). **PASS**.

## Pitch step at 0.350 s

P7 width uses half the positive excursion above its pre-step level. The Q32 collector minimum is measured over the pulse at 1% of that excursion. For a P7 excursion below 10 mV, the width is blank and Q32 is measured across the first 5 ms after the step. ENV measurements before the step and gate-off use interpolated levels at the start of their edges. The re-attack threshold is sustain plus half the initial peak-to-sustain difference. The second peak is the highest post-step maximum with a rise and fall of at least 1 mV.

The open-P84 GATE control differs from a matched constant-pitch run by at most **1.9e-11 V** from the step to gate-off (1 mV comparison tolerance, PASS).

| Run | Pitch step (V) | Edge (ms) | P7 base (V) | P7 peak (V) | Half width (ms) | Q32 collector min (V) | ENV before (V) | ENV min in 5 ms (V) | Re-attack | Second peak (V) | Delay (ms) | ENV before gate-off (V) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gt_semitone_up | 0.083333 | 0.100 | 0.020760 | 6.989570 | 0.377 | 0.057225 | 7.412665 | 7.406645 | yes | 9.916928 | 12.582 | 7.411573 |
| gt_semitone_down | -0.083333 | 0.100 | 0.020760 | 6.926281 | 0.208 | 0.057524 | 7.412665 | 7.408994 | yes | 9.916912 | 12.361 | 7.411561 |
| gt_octave_up | 1 | 0.100 | 0.020760 | 6.989569 | 1.201 | 0.057221 | 7.412665 | 7.398445 | yes | 9.916925 | 13.402 | 7.411616 |
| gate_semitone_up | 0.083333 | 0.100 | 0.020761 | 6.989573 | 0.377 | 13.999716 | 7.412665 | 7.412309 | no | – | – | 7.408990 |
| gt_edge_1ms | 0.083333 | 1.000 | 0.020760 | 3.238962 | 0.883 | 0.095662 | 7.412665 | 7.406662 | yes | 9.916906 | 13.152 | 7.411603 |
| gt_edge_5ms | 0.083333 | 5.000 | 0.020760 | 0.274694 | 4.730 | 13.999622 | 7.412665 | 7.412309 | no | – | – | 7.408990 |
| gt_dip_r0 | 0.083333 | 0.100 | 0.020760 | 6.989573 | 0.377 | 0.057083 | 7.412666 | 6.450391 | yes | 9.916922 | 15.984 | 7.411758 |
| gt_dip_r1M | 0.083333 | 0.100 | 0.020760 | 6.989569 | 0.377 | 0.057225 | 7.412645 | 7.412227 | yes | 9.916926 | 12.559 | 7.411572 |

With a 5 ms semitone edge, P7 peaks at 0.275 V and the Q32 base reaches 0.145 V. Its collector stays near 13.9996 V, consistent with insufficient base drive through R147. C13 couples the pitch change into U5B and the slower edge yields a smaller excursion.

## LFO with the gate held high

Clock and loaded T1 levels are sampled at the centers of the two half-cycles. T1 is high during /CLK low. First rise is the crossing 0.10 V above the pre-key rest level. Its /CLK state uses the midpoint of the measured clock levels. Key-down peak counts require a rise and a subsequent fall of at least 0.10 V. The /CLK state is also checked at the start of each counted rise.
The first three period windows start at key-down and are clipped at gate-off. Peak/trough entries are the voltage extrema in each available window, including a partial window.

Post-gate peaks use a 1 mV rise and fall threshold and are counted from the end of the falling gate edge. The rebound column gives the largest rise above any earlier release sample. The late window starts 5τ after that edge. The measured τ is the time for the output above rest to fall to 1/e of its value at the end of the edge. The nominal C59 × (release pot + R148) is used if the measured late window is unavailable. Rest is the pre-key level. Returning to rest means the entire late window is within 0.10 V of that level.

| Run | /CLK high / low (V) | T1 high / low (V) | /CLK at peak rises | First rise (ms) | ENV peaks / clock periods | Cycle 1 peak / trough (V) | Cycle 2 peak / trough (V) | Cycle 3 peak / trough (V) | Rest (V) | τ (ms) | Max after 5τ (V) | Post-gate peaks | Post-gate rebound (µV) | Returns to rest |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| lfo_0.1hz_high | 4.804 / 0.000 | 3.638 / 0.016 | high | 10.899 | 3 / 2.19 | 9.904 / 5.035 | 9.904 / 5.047 | 9.904 / 5.047 | 5.035 | 941.280 | 5.056 | 0 | 3.12 | yes |
| lfo_0.1hz_low | 4.804 / 0.000 | 3.638 / 0.016 | high | 5010.898 | 2 / 2.19 | 9.904 / 5.035 | 9.904 / 5.047 | 7.455 / 5.356 | 5.035 | 941.281 | 5.037 | 0 | 0.00 | yes |
| lfo_2hz_high | 4.804 / 0.000 | 3.639 / 0.016 | high | 0.896 | 4 / 4.00 | 9.912 / 5.017 | 9.912 / 5.210 | 9.912 / 5.210 | 5.017 | 95.400 | 5.019 | 0 | 3.37 | yes |
| lfo_2hz_low | 4.804 / 0.000 | 3.638 / 0.016 | high | 250.895 | 4 / 4.00 | 9.912 / 5.017 | 9.912 / 5.210 | 9.912 / 5.210 | 5.017 | 95.399 | 5.034 | 0 | 3.07 | yes |
| lfo_30hz_high | 4.804 / 0.000 | 3.639 / 0.016 | high | 0.379 | 9 / 9.00 | 9.978 / 5.015 | 9.978 / 5.174 | 9.978 / 5.174 | 5.015 | 6.070 | 5.027 | 0 | 3.47 | yes |
| lfo_30hz_low | 4.804 / 0.000 | 3.638 / 0.016 | high | 17.045 | 9 / 9.00 | 9.978 / 5.015 | 9.978 / 5.174 | 9.978 / 5.174 | 5.015 | 6.074 | 5.030 | 0 | 3.40 | yes |
