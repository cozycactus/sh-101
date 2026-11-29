# SH-101 ENV: simulation against the Roland specification

| Phase | Slider | gate/start to end | 10-90 % | tau | to 10 % left | to 5 % left | to 1 % left | Roland |
|---|---|---|---|---|---|---|---|---|
| attack | 0 Ohm | 1.31 ms from the gate, 1.30 ms from first movement | 1.02 ms | - | - | - | - | 1.5 ms |
| attack | 100 Ohm | 1.51 ms from the gate, 1.49 ms from first movement | 1.16 ms | - | - | - | - | 1.5 ms |
| attack | 1 kOhm | 4.80 ms from the gate, 4.77 ms from first movement | 3.76 ms | - | - | - | - | 1.5 ms |
| attack | 1 MOhm | 3.64 s from the gate, 3.61 s from first movement | 2.86 s | - | - | - | - | 4 s |
| decay | 0 Ohm | - | 1.91 ms | 0.92 ms | 2.04 ms | 2.73 ms | 4.67 ms | 2 ms |
| decay | 100 Ohm | - | 2.94 ms | 1.29 ms | 3.08 ms | 4.14 ms | 6.93 ms | 2 ms |
| decay | 1 kOhm | - | 12.62 ms | 5.64 ms | 13.21 ms | 17.35 ms | 27.21 ms | 2 ms |
| decay | 1 MOhm, S 0 % | - | 10.32 s | 4.70 s | 10.81 s | 14.06 s | 21.54 s | 10 s |
| decay | 1 MOhm, S 50 % | - | 10.32 s | 4.70 s | 10.81 s | 14.06 s | 21.55 s | 10 s |
| release | 0 Ohm | - | 3.01 ms | 1.26 ms | 3.13 ms | 4.14 ms | 6.53 ms | 2 ms |
| release | 100 Ohm | - | 4.03 ms | 1.76 ms | 4.20 ms | 5.52 ms | 8.63 ms | 2 ms |
| release | 1 kOhm | - | 13.34 ms | 6.04 ms | 13.96 ms | 18.19 ms | 28.01 ms | 2 ms |
| release | 1 MOhm | - | 10.31 s | 4.70 s | 10.81 s | 14.06 s | 21.54 s | 10 s |

| Sustain slider | level at the end of the gate | % of rest-to-peak swing |
|---|---|---|
| 0 % | 5.017 V | 0.1 % |
| 25 % | 6.213 V | 24.2 % |
| 50 % | 7.408 V | 48.6 % |
| 75 % | 8.607 V | 73.4 % |
| 100 % | 9.814 V | 98.8 % |
