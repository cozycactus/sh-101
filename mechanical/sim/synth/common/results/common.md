# Самопроверка общей основы

| Проверка | Измерено | Ожидание |
| --- | ---: | --- |
| `synth_count` | 482 деталей | 482 |
| `control_count` | 143 деталей | 143 |
| `pad_pairs` | 51 пар | 51 |
| `joined_nets` | 48 цепей | 48 |
| `env_600ms` | 8.410568461 В | 8.411 ± 0.005 |
| `p7_peak` | 6.989569432 В | 6.99 ± 0.01 |
| `clk_open` | 4.803924857 В | 4.804 ± 0.02 |
| `negative_r148_env_600ms` | 8.744741487 В | вне 8.411 ± 0.005 |

Таблица XML отклонила копию с `R148=1M` вместо `220`.

## Заглушки ENV

- Vground GNDPWR → 0, 0 V: привязка GNDPWR к опорному узлу
- Vsupply5 +5V → GNDPWR, 5 V: идеальная шина +5 В
- Vsupply14 +14V → GNDPWR, 14 V: идеальная шина +14 В
- Vgate gate_source → GNDPWR, PWL(0 0 0.01 0 0.011 12 0.511 12 0.512 0): гейт 0–12 В от процессора в тесте
- Rgate_series gate_source ↔ synth__/GATE_IN, 22k ohm: R1 тестовой обвязки env
- Rp83_load Net-_J1-Pin_1_ ↔ GNDPWR, 100k ohm: R2 тестовой обвязки env
- Rp85_load Net-_J1-Pin_3_ ↔ GNDPWR, 100k ohm: R3 тестовой обвязки env

## Дополнения для TRIG и CLK

- Vsupply9 +9V → GNDPWR, 9 V: идеальная шина +9 В
- VsupplyN5 -5V → GNDPWR, -5 V: идеальная шина −5 В
- Vpitch synth__Net-_J14-Pin_6_ → GNDPWR, PWL(0 2 0.35 2 0.3501 2.08333333333333): идеальный выход U4B, шаг высоты на полутон
- Vnormal_contact synth__/CLK → synth__/CLK_IN, 0 V: нормальный контакт между P100 и P101
- Vclock_control clock_ctl → GNDPWR, 0 V: в этом прогоне ключ Q8 остаётся разомкнут
- Sclock synth__/CLK ↔ GNDPWR, control clock_ctl/GNDPWR, Ron=0.001 Roff=1000000000000 Vt=0.5 Vh=0: идеальный ключ вместо Q8
- Rs7 Net-_J1-Pin_2_ ↔ Net-_J15-Pin_7_, 1m ohm: контакт S7 в положении GATE+TRIG
