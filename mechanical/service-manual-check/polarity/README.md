# Проверка полярности двухвыводных деталей

Плата управления SH-101 (`sh101-control/sh-101_control_board.kicad_sch`,
`sh101-control/sh-101_control_board.kicad_pcb`) и 1U-плитка
(`sh101-sw-1u/sh101-sw-1u.kicad_sch`). Дата: 2026-11-08.

**Расхождений нет (0).** Проверены все 15 полярных/поляризуемых двухвыводных
деталей: 8 на плате управления (D35–D39, C61, C63, C64) и 7 на плитке
(D40–D46). Из них 14 полярных; C61 — биполярный (non-polar), включён в отчёт
как требует задание.

## Сводка

| Проверка | Результат |
|---|---|
| 1. Сервис-мануал (scan) ↔ схема | 14 match, C61 — non-polar (scan и схема согласны), scan silent — 0 |
| 2. Вывод схемы ↔ пад футпринта (плата управления) | 7/7 полярных ok; C61 — n/a (non-polar); плитка — n/a (PCB ещё нет) |
| 3. Чертёж Roland (+/полоса) | C63 — match (R36); остальные 13 — not checked; C61 — n/a |
| 4. Пады платы Task 12c ↔ рабочая плата | 8/8 деталей платы управления — pad nets равны; плитка — n/a |

«Scan silent» — ни для одной детали: в транскрипте есть указание K/A или +/−
для всех полярных деталей. Для D41–D46 отдельной записи нет, но примечание
D40 явно говорит «Series string D40..D46, all drawn anode left / cathode right».

## Плата управления

| ref | value | scan says | schematic net on K/+ | schematic net on A/− | pad mapping ok? | 12c pads ok? | board drawing | verdict |
|---|---|---|---|---|---|---|---|---|
| D35 | D | «triangle points right: anode left (VR10 top/P9), cathode right (R171)» — A слева, K справа | `Net-(D35-K)`: R171.1 | `Net-(D35-A)`: J1.9 (P9), RV10.3 (VR10 top) | ok — D_DO-35, pad 1 = K (silk «K»), pad 1 net = `Net-(D35-K)` | ok | not checked | match |
| D36 | LED | «Triangle points DOWN: anode = top (TR40.C node), cathode = bottom (TR40.E node)» | `Net-(D36-K)`: Q40.1 (TR40.E), J11.6 (P47) | `Net-(D36-A)`: Q40.2 (TR40.C), Q38.1 (TR38.E), D37.K | ok — LED_Rectangular, pad 1 = K (двойная полоса катода), pad 1 net = `Net-(D36-K)` | ok | not checked | match |
| D37 | LED | «Triangle points UP: anode = bottom (TR38.C node), cathode = top (TR38.E node)» | `Net-(D36-A)`: Q38.1 (TR38.E), Q40.2 (TR40.C), D36.A | `Net-(D37-A)`: Q38.2 (TR38.C), Q39.2 (TR39.C) | ok — LED_Rectangular, pad 1 = K (двойная полоса катода), pad 1 net = `Net-(D36-A)` | ok | not checked | match |
| D38 | D | «Bar on the left, triangle points left: K = left (2OCT pulse node), A = right (1OCT node)» | `Net-(D38-K)`: D39.1, SW5.4 (S5 2OCT pulse) | `Net-(D38-A)`: R181.2, SW5.1 (S5 1OCT) | ok — D_DO-35, pad 1 = K (silk «K»), pad 1 net = `Net-(D38-K)` | ok | not checked | match |
| D39 | D | «K = left (2OCT pulse node), A = right (2OCT square node / R182)» | `Net-(D38-K)`: D38.1, SW5.4 (S5 2OCT pulse) | `Net-(D39-A)`: R182.1, SW5.2 (S5 2OCT square) | ok — D_DO-35, pad 1 = K (silk «K»), pad 1 net = `Net-(D38-K)` | ok | not checked | match |
| C63 | 2.2u 50V | «+ mark at top (C63.+ to the +5v bar-dot symbol), C63.- to GND» | `+5V`: C63.1, J2.5 (P61), RV12/13/14/15 | `GNDPWR`: C63.2 | ok — CP_Radial, pad 1 = + (silk «+»), pad 1 net = `+5V` | ok | match — R36: + на нижнем отверстии, шина +5 В; pad 1 y=196.9 (нижнее), net `+5V` | match |
| C64 | 1u 50V | «'+' printed on the side joined to +14V/P81; other side to GND» | `+14V`: C64.1, J5.8 (P81), R195.2, R183.2, U17.14, U18.8 | `GNDPWR`: C64.2 | ok — CP_Radial, pad 1 = + (silk «+»), pad 1 net = `+14V` | ok | not checked | match |
| C61 | 10u 16V BP | «Non-polar (BP). Left = R172/R173/R174 node, right = long wire to P60 and VR16 top» | pin 1 (не K/+): `Net-(C61-Pad1)` = C61.1, R172.1, R173.2, R174.2 | pin 2 (не A/−): `Net-(J2-Pin_4)` = C61.2, J2.4 (P60), RV16.3 | n/a — non-polar (C_Radial, метки полярности нет) | ok | n/a — non-polar | OK (non-polar) |

## 1U-плитка (D40–D46)

Отдельная схема `sh101-sw-1u/sh101-sw-1u.kicad_sch`. PCB плитки в репозитории
пока нет, поэтому проверки 2 и 4 для этих деталей — n/a; проверка 3 —
not checked (записанного положения +/полосы нет). Проверка 1 (scan ↔ схема)
выполнена.

| ref | value | scan says | schematic net on K/+ | schematic net on A/− | pad mapping ok? | 12c pads ok? | board drawing | verdict |
|---|---|---|---|---|---|---|---|---|
| D40 | LED | D40..D46: «all drawn anode left / cathode right» — A слева, K справа | `/SWB_J7_50`: J1.2 (J7.50) | `/SWB_J7_49`: J1.1 (J7.49) | n/a — PCB плитки нет | n/a | not checked | match |
| D41 | LED | то же (D40..D46: A слева, K справа) | `/SWB_J7_51`: J1.3 (J7.51) | `/SWB_J7_50`: J1.2 (J7.50) | n/a — PCB плитки нет | n/a | not checked | match |
| D42 | LED | то же (D40..D46: A слева, K справа) | `/SWB_J7_52`: J1.4 (J7.52) | `/SWB_J7_51`: J1.3 (J7.51) | n/a — PCB плитки нет | n/a | not checked | match |
| D43 | LED | то же (D40..D46: A слева, K справа) | `/SWB_J7_53`: J1.5 (J7.53) | `/SWB_J7_52`: J1.4 (J7.52) | n/a — PCB плитки нет | n/a | not checked | match |
| D44 | LED | то же (D40..D46: A слева, K справа) | `/SWB_J7_54`: J1.6 (J7.54) | `/SWB_J7_53`: J1.5 (J7.53) | n/a — PCB плитки нет | n/a | not checked | match |
| D45 | LED | то же (D40..D46: A слева, K справа) | `/SWB_J7_55`: J1.7 (J7.55) | `/SWB_J7_54`: J1.6 (J7.54) | n/a — PCB плитки нет | n/a | not checked | match |
| D46 | LED | то же (D40..D46: A слева, K справа) | `/SWB_J7_56`: J1.8 (J7.56) | `/SWB_J7_55`: J1.7 (J7.55) | n/a — PCB плитки нет | n/a | not checked | match |

## Как проверялось

1. **Scan ↔ схема.** Транскрипт `mechanical/service-manual-check/scan/region_*.json`
   даёт для каждой детали net-члены вида `D38.K`, `C63.+`, `TR40.C`, `P47`.
   Схемный нетлист экспортируется в kicadxml:
   `kicad-cli sch export netlist --format kicadxml`. Для каждого полярного
   вывода (K/A или +/−) берётся scan-net, содержащий этот вывод, и все его
   «якоря» (кроме самой детали) переводятся в обозначения KiCad:
   TR→Q, VR→RV, IC→U, S→SW, контакты P→J. Затем проверяется, что каждый
   якорь лежит в схемном нетлисте этого же вывода. Например, для D37:
   scan-net `TR38.E, D37.K, TR40.C, D36.A` ↔ схема
   `Net-(D36-A): Q38.1, Q40.2, D36.2` — все якоря совпали.
2. **Вывод схемы ↔ пад футпринта.** В рабочей плате
   `sh101-control/sh-101_control_board.kicad_pcb` pad 1 каждого футпринта
   должен нести net схемного вывода 1 (K/+), pad 2 — net вывода 2 (A/−).
   Метка pad 1 проверена по silk самого футпринта:
   - `D_DO-35_SOD27_P10.16mm_Horizontal` — silk-текст «K» у pad 1, три
     полосы катода у pad 1, pad 2 на +10.16 мм;
   - `LED_Rectangular_W5.0mm_H2.0mm` — двойная полоса катода со стороны
     pad 1 (x=−1.17/−1.29 мм), pad 2 на +2.54 мм;
   - `CP_Radial_D5.0mm_P2.00mm` — silk-«+» у pad 1 (x=−1.55, y=−1.48 мм),
     pad 2 на +2.00 мм;
   - `C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying` (C61) — метки полярности нет,
     деталь non-polar.
3. **Чертёж Roland.** Единственная ранее записанная проверка по чертежу —
   решение R36 для C63 в
   `.superpowers/sdd/2026-11-06-control-board-roland-copper/progress.md`:
   «rotate C63 180°, + on the lower hole on the +5V bus». В
   `mechanical/roland-copper/work/c63_rot.json` после поворота pad 1 = `+5V`
   на y=196.9 (нижнее отверстие), pad 2 = `GNDPWR` на y=194.9. Текущая плата
   совпадает. Для остальных деталей записанного положения +/полосы нет —
   «not checked». Отдельно: D37 по Task 5a вообще отсутствует на чертеже
   052H398-1 (`holes-curated.json`: «NOT FOUND on the 052H398-1 drawing»),
   поэтому для него проверка по чертежу невозможна; D36 на чертеже есть
   (контур LED у TR40), но положение полосы ранее не записывалось.
4. **Плата Task 12c.** Файл
   `mechanical/roland-copper/work/view-12c-2026-11-08/sh101-control/sh-101_control_board.kicad_pcb`
   сначала копируется во временный каталог (sha256 source = copy), затем
   читается только копия. Для всех 8 деталей платы управления номера падов и
   их net-имена совпадают с рабочей платой. sha256 исходника 12c:
   `0ab07385976ae2be347804748f505b8312cf04ccdc837900a1f88188e6547889`
   (совпадает с копией).

Других полярных двухвыводных деталей в нетлистах нет: остальные двухвыводные
элементы — резисторы, керамические C60/C162 (Unpolarized) и переключатели.

## Воспроизведение

```sh
/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 \
    mechanical/service-manual-check/polarity/check_polarity.py
```

Можно и обычным `python3`: если `pcbnew` не импортируется, скрипт
перезапускает себя интерпретатором KiCad. Код возврата 0 — расхождений нет,
1 — есть (`MISMATCH`). Скрипт только читает KiCad-файлы; нетлисты и копия
платы 12c создаются во временном каталоге и удаляются после запуска.
