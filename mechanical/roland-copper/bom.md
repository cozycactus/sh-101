# BOM платы управления SH-101 (медь Roland 052H398-1)

Дата проверки наличия: 2026-11-06. Каждая строка — деталь у Mouser, DigiKey или LCSC, на складе, без пометок EOL/NRND. Строки, которые нарушают другие требования (номинал, ход), помечены и перечислены в «Решениях». Данные: `candidates.json`. Таблица для заказа: `bom.csv`.

Как читать столбцы:
- **откл., мм** — `best_fit(pins_mm, исходные отверстия).max_dev`, худшее по позициям строки. Это насколько далеко хотя бы один вывод детали окажется от отверстия оригинала при лучшем повороте (0/90/180/270°) и сдвиге.
- **kicad_rot** — угол для `SetOrientationDegrees` в KiCad, при котором достигается это отклонение.
- **+лишн / −недост.** — выводы детали без отверстия оригинала / отверстия оригинала без вывода.
- **лапки, мм** — худшее расстояние от лапки оригинала до ближайшей лапки детали при той же подгонке.
- Для R, C, D, Q, U отверстия оригинала найдены автоматически (полнота ~70–80 %). Там, где отклонение большое, причина проверена на кропах — см. пояснения к группе.

## Сводка (основные детали)

| Группа | Позиции | Основная деталь | откл., мм | kicad_rot | +лишн / −недост. |
|---|---|---|---|---|---|
| RV10-25 | RV10, RV11, RV20 | PTA2043-2010CIA104 (Bourns) | 2.72 | 90 | +0 / −0 |
| RV10-25 | RV12, RV13, RV14, RV15, RV16, RV17, RV18, RV19, RV21, RV24 | PTA2043-2010CIB104 (Bourns) | 2.77 | 90 | +0 / −0 |
| RV10-25 | RV22, RV23, RV25 | PTL20-10O0-105B2 (Bourns) | 3.51 | 90 | +0 / −0 |
| RV9 | RV9 | PTV09A-4020F-B104 (Bourns) | 8.11 | 270 | +0 / −0 |
| S2/S3 | S2, S3 | KC34A30.001NPS (E-Switch) | 2.58 | 0 | +0 / −0 |
| SW4/SW5 | SW4, SW5 | SS-23H06-G060 (G-Switch) | 1.77 | 270 | +0 / −0 |
| S6 | S6 | L102011MS02Q (C&K) | 0.52 | 270 | +0 / −3 |
| S7 | S7 | SS-23H06-G060 (G-Switch) | 1.71 | 270 | +0 / −0 |
| Q | Q38, Q40, Q41 | 2SC1815(RANGE:200-400) (JSCJ) | 0.06 | 0/270 | +1 / −0 |
| Q | Q39, Q42 | 2SA1015(RANGE:200-400) (JSCJ) | 2.89 | 270 | +0 / −0 |
| U17 | U17 | CD4013BE (Texas Instruments) | 0.16 | 0 | +0 / −3 |
| U18 | U18 | TL022CP (Texas Instruments) | 1.65 | 270 | +6 / −0 |
| D35/38/39 | D35, D38, D39 | 1N4148TR (onsemi) | 0.17 | 0 | +0 / −0 |
| LED | D36, D37, D40, D41, D42, D43, D44, D45, D46 | WP113IDT (Kingbright) | 0.18 | 0 | +0 / −1 |
| C | C60 | FG28X7R1H103KNT06 (TDK) | 0.08 | 270 | +0 / −0 |
| C | C162 | K103K15X7RF5TL2 (Vishay) | 0.34 | 270 | +0 / −0 |
| C | C61 | ECE-A1HN100U (Panasonic) | 0.00 | 0 | +1 / −0 |
| C | C63 | ECA-1HM2R2 (Panasonic) | 0.00 | 0 | +1 / −0 |
| C | C64 | ESK105M050AC3AA (KEMET) | — | — | 2 выв., нет отверстий |
| R | 33 шт., 16 номиналов | Yageo MFR-25FBF52-* | 2.43 (артефакт, см. ниже) | — | — |

## Движковые потенциометры RV10–RV25

Оригинальные Panasonic EVH-5XAP20A1x у дистрибьюторов отсутствуют. Ход 20 мм на складе есть у Bourns PTA2043 (корпус 35 мм, от столбика выводов 1–2 до вывода 3 — 33,5 мм) и Alpha RA2043F (25 мм, без крепёжных лапок). У оригинала между крайними выводами 35,3 мм, поэтому основной — PTA2043. TT Electronics PS20 (33,8 мм, та же схема выводов) ближе всех, но на складе его нет ни у кого (Mouser — Non-Stocked, DigiKey — 0, под заказ от 5 520 шт.). Раскладка PTA по чертежу даташита зеркальна оригиналу: вывод 3 стоит напротив вывода 1, а в оригинале — напротив соседнего вывода; отсюда ~2,7 мм. Если чертёж Bourns — вид снизу, отклонение было бы ~1,25 мм; это нужно проверить на живом образце до разводки. Крепёжные лапки PTA (4 шт., отверстия ⌀1,7) не попадают в два отверстия оригинала на оси движка, нужны новые отверстия. Для 1 МОм с логарифмической характеристикой (RV22, RV23, RV25) движка с ходом 20 мм нет на складе ни у одного из трёх дистрибьюторов (Mouser и DigiKey проверены фильтром по 1 МОм, LCSC — категорией). Варианты см. в решениях.

| MPN | Номинал | Ход, мм | Высота рычага над платой, мм | Крепёжные выводы |
|---|---|---|---|---|
| PTA2043-2010CIA104 | 100k A | 20 | ≈16.5 | есть, 4 лапки |
| PTA2043-2010CIB104 | 100k B | 20 | ≈16.5 | есть, 4 лапки |
| RA2043F-20-10EB1-A100K | 100k A | 20 | ≈17 | нет |
| RA2043F-20-10EB1-B100K | 100k B | 20 | ≈17 | нет |
| PTL20-10O0-105B2 | 1M B2 (linear) | 20 | ≈17 | нет |
| PTL30-15O0-105A2 | 1M A | 30 | ≈22 | нет |

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | RV10, RV11, RV20 | 100k A | [PTA2043-2010CIA104](https://www.digikey.com/en/products/detail/bourns-inc/PTA2043-2010CIA104/3781170) | Bourns | DigiKey | 1 069 | Active (DigiKey part status) | 2.72 | 90 | +0 / −0 | 3.37 |
| main | RV12, RV13, RV14, RV15, RV16, RV17, RV18, RV19, RV21, RV24 | 100k B | [PTA2043-2010CIB104](https://www.digikey.com/en/products/detail/bourns-inc/PTA2043-2010CIB104/3781172) | Bourns | DigiKey | 2 147 | Active (DigiKey part status) | 2.77 | 90 | +0 / −0 | 3.33 |
| alt | RV10, RV11, RV20 | 100k A | RA2043F-20-10EB1-A100K ([поиск Mouser](https://www.mouser.com/c/?q=RA2043F-20-10EB1-A100K)) | Alpha (Taiwan) | Mouser | не проверено (в списке поиска: 295) | no EOL/NRND flag (Mouser listing) | 6.80 | 90 | +0 / −0 | нет лапок (у ориг. 2) |
| alt | RV12, RV13, RV14, RV15, RV16, RV17, RV18, RV19, RV21, RV24 | 100k B | RA2043F-20-10EB1-B100K ([поиск Mouser](https://www.mouser.com/c/?q=RA2043F-20-10EB1-B100K)) | Alpha (Taiwan) | Mouser | не проверено (в списке поиска: 1 046) | no EOL/NRND flag (Mouser listing) | 6.91 | 90 | +0 / −0 | нет лапок (у ориг. 2) |
| main | RV22, RV23, RV25 | 1M B2 (linear) | [PTL20-10O0-105B2](https://www.digikey.com/en/products/detail/bourns-inc/PTL20-10O0-105B2/4699460) | Bourns | DigiKey | 310 | Active (DigiKey part status) | 3.51 | 90 | +0 / −0 | нет лапок (у ориг. 2) |
| alt | RV22, RV23, RV25 | 1M A | [PTL30-15O0-105A2](https://www.digikey.com/en/products/detail/bourns-inc/PTL30-15O0-105A2/7314942) | Bourns | DigiKey | 1 118 | Active (DigiKey part status) | 3.40 | 90 | +0 / −0 | нет лапок (у ориг. 2) |

Отступления от требований:
- PTL20-10O0-105B2: движка 20 мм 1 МОм A нет на складе; это 1 МОм ЛИНЕЙНЫЙ (B2) со встроенным оранжевым светодиодом, его выводы не используются.
- PTL30-15O0-105A2: 1 МОм A есть на складе только с ходом 30 мм (корпус 45 мм): нарушает правило «ход около 20 мм» и не встаёт в прорезь 20 мм.

## Поворотный потенциометр RV9 (TUNE)

Раскладка RV9 в оригинале — прямоугольные пазы с низкой достоверностью (±0,3 мм, заметка Task 3): один вывод сверху и два снизу на расстоянии 1,7 мм друг от друга. Стандартный 9-мм потенциометр так не ложится. Взят Bourns PTV09A-4 (вал вверх, как сейчас), 100 кОм линейный. B104 заодно исправляет сегодняшнюю ошибку: в проекте стоит B103, то есть 10 кОм. Отклонение около 8 мм — медь под RV9 переделывается локально.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | RV9 | 100k B | [PTV09A-4020F-B104](https://www.digikey.com/en/products/detail/bourns-inc/PTV09A-4020F-B104/3781124) | Bourns | DigiKey | 674 | Active (DigiKey part status) | 8.11 | 270 | +0 / −0 | — |
| alt | RV9 | 100k B | [PTV09A-4025F-B104](https://www.digikey.com/en/products/detail/bourns-inc/PTV09A-4025F-B104/3820577) | Bourns | DigiKey | 1 700 | Active (DigiKey part status) | 8.11 | 270 | +0 / −0 | — |

## Галетные переключатели S2 (WAVEFORM), S3 (RANGE)

Оригинал — 3P4T: 12 выводов по кольцу ⌀19,2 мм и 3 общих на ⌀13 мм, общие стоят между выводами кольца. На складе есть 3P4T с той же топологией: E-Switch KC34 (кольцо ⌀22,0, общие ⌀8,0) и C&K A304 (⌀22,2 / ⌀7,7). Число выводов совпадает (15 из 15), но кольцо больше на 2,8 мм, а общие ближе к центру на 2,5 мм. Поворот на произвольный угол почти не помогает: лучший — 6°, 2,52 мм. Сегодняшний SR1712F (10 выводов в два ряда) отличается сильнее (~5 мм). Наличие KC34A30.001NPS перепроверено: на странице DigiKey 801 шт. в основной панели цены ($7,40); число 76 на той же странице относится к замене A30415RNCQ. На Mouser этот номер под заказ (~11 недель), но там есть на складе KC-34-A-9.5-01-N-P-S — тот же KC34 с валом 9,5 мм.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | S2, S3 | 3P4T (2 poles used) | [KC34A30.001NPS](https://www.digikey.com/en/products/detail/e-switch/KC34A30-001NPS/101800) | E-Switch | DigiKey | 801 | Active (DigiKey part status) | 2.58 | 0 | +0 / −0 | — |
| alt | S2, S3 | 3P4T (2 poles used) | KC-34-A-9.5-01-N-P-S ([поиск Mouser](https://www.mouser.com/c/?q=KC-34-A-9.5-01-N-P-S)) | E-Switch | Mouser | не проверено (в списке поиска: 772) | no EOL/NRND flag (Mouser listing) | 2.58 | 0 | +0 / −0 | — |
| alt | S2, S3 | 3P4T (2 poles used) | [A30405RNCQ](https://www.digikey.com/en/products/detail/c-k/A30405RNCQ/2055103) | C&K | DigiKey | 248 | Active (DigiKey part status) | 2.73 | 0 | +0 / −0 | — |

## Движковые переключатели SW4 (PULSE WIDTH), SW5 (SUB)

Оригинал — 2 ряда по 4 вывода, 4,0 мм между рядами, вдоль хода 0/4/8/16 мм, плюс 4 лапки по углам. По схеме используется SP3T. Взят DP3T, как разрешено правилом: так заняты все 8 отверстий. G-Switch SS-23H06 (вдоль хода 0/4/8/14, между рядами 2,5 мм) — ближайший из найденных. C&K L203 (4,6 × 5,72 мм) — запасной. Лапок нет ни у одного. SS-23H06 по даташиту переключается с перекрытием (shorting).

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | SW4, SW5 | DP3T | [SS-23H06-G060](https://www.lcsc.com/product-detail/C2848912.html) | G-Switch | LCSC | 210 | no EOL/NRND flag (LCSC listing) | 1.77 | 270 | +0 / −0 | нет лапок (у ориг. 4) |
| alt | SW4, SW5 | DP3T | [L203011MS02Q](https://www.digikey.com/en/products/detail/c-k/L203011MS02Q/308392) | C&K | DigiKey | 3 948 | Active (DigiKey part status) | 2.33 | 270 | +0 / −0 | нет лапок (у ориг. 4) |

## Движковый переключатель S6

Оригинал — DPDT: 3 ряда с шагом 4 мм по 2 вывода в 4,0 мм и 4 лапки. По схеме используется SPDT. C&K L102 (SPDT, один столбец с шагом 4,6) ложится на один столбец оригинала с отклонением 0,52 мм. DPDT L202 занимает все 6 отверстий, но столбцы у него в 5,7 мм вместо 4,0 (1,15 мм). Правило «брать больше полюсов» здесь не помогает, поэтому основной — L102.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | S6 | SPDT | [L102011MS02Q](https://www.digikey.com/en/products/detail/c-k/L102011MS02Q/484143) | C&K | DigiKey | 1 016 | Active (DigiKey part status) | 0.52 | 270 | +0 / −3 | нет лапок (у ориг. 4) |
| alt | S6 | DPDT (1 pole spare) | [L202011MS02Q](https://www.digikey.com/en/products/detail/c-k/L202011MS02Q/13853) | C&K | DigiKey | 4 401 | Active (DigiKey part status) | 1.15 | 270 | +0 / −0 | нет лапок (у ориг. 4) |

## Движковый переключатель S7

Та же геометрия оригинала, что у SW4/SW5 (8 выводов и 4 лапки), схема — DP3T. Детали те же: основной G-Switch SS-23H06, запасной C&K L203.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | S7 | DP3T | [SS-23H06-G060](https://www.lcsc.com/product-detail/C2848912.html) | G-Switch | LCSC | 210 | no EOL/NRND flag (LCSC listing) | 1.71 | 270 | +0 / −0 | нет лапок (у ориг. 4) |
| alt | S7 | DP3T | [L203011MS02Q](https://www.digikey.com/en/products/detail/c-k/L203011MS02Q/308392) | C&K | DigiKey | 3 948 | Active (DigiKey part status) | 2.29 | 270 | +0 / −0 | нет лапок (у ориг. 4) |

## Транзисторы Q38–Q42

Toshiba 2SC1815 и 2SA1015 сняты с производства. На LCSC есть аналоги JSCJ, UTC и YFW с цоколёвкой E-C-B, как у сегодняшнего посадочного места; цоколёвка проверена по их даташитам. У Blue Rocket 2SA1015 цоколёвка B-C-E, поэтому он не взят. Выводы формуются на 2,54 мм (TO-92 Wide) под отверстия оригинала (~2,6 мм). 2,89 мм у Q42 — артефакт: третья автоматическая «дырка» на самом деле надпись TR42, проверено на кропе.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | Q38, Q40, Q41 | 2SC1815 NPN | [2SC1815(RANGE:200-400)](https://www.lcsc.com/product-detail/C23895.html) | JSCJ | LCSC | 4 860 | no EOL/NRND flag (LCSC listing) | 0.06 | 0/270 | +1 / −0 | — |
| alt | Q38, Q40, Q41 | 2SC1815 NPN | [2SC1815L-GR-T92-B](https://www.lcsc.com/product-detail/C73309.html) | UTC | LCSC | 2 020 | no EOL/NRND flag (LCSC listing) | 0.06 | 0/270 | +1 / −0 | — |
| main | Q39, Q42 | 2SA1015 PNP | [2SA1015(RANGE:200-400)](https://www.lcsc.com/product-detail/C168617.html) | JSCJ | LCSC | 7 960 | no EOL/NRND flag (LCSC listing) | 2.89 | 270 | +0 / −0 | — |
| alt | Q39, Q42 | 2SA1015 PNP | [2SA1015-GR](https://www.lcsc.com/product-detail/C22391908.html) | YFW | LCSC | 1 070 | no EOL/NRND flag (LCSC listing) | 2.89 | 270 | +0 / −0 | — |

## U17 — CD4013

TI CD4013BE активен. Запасной — CD4013BEE4: тот же кристалл TI с другим покрытием выводов. onsemi MC14013BCPG и Nexperia HEF4013BP — Obsolete.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | U17 | CD4013 dual D-FF | [CD4013BE](https://www.digikey.com/en/products/detail/texas-instruments/CD4013BE/67245) | Texas Instruments | DigiKey | 9 886 | Active (DigiKey part status) | 0.16 | 0 | +0 / −3 | — |
| alt | U17 | CD4013 dual D-FF | CD4013BEE4 ([поиск Mouser](https://www.mouser.com/c/?q=CD4013BEE4)) | Texas Instruments | Mouser | не проверено (в списке поиска: 1 890) | no EOL/NRND flag (Mouser listing) | 0.16 | 0 | +0 / −3 | — |

## U18 — TL022

TL022 у TI в статусе ACTIVE (NRND только у TL022M). TL022CP на Mouser — 2 391 шт., у DigiKey 0. Замена не нужна. Запасной — TL062CP: входы лучше (200 пА против 100 нА), ток потребления выше (200 мкА на канал против 65). 1,65 мм — артефакт: у U18 найдено всего 2 автоматических отверстия, одно из них ложное (в выемке корпуса). На кропе площадки DIP-8 совпадают с оригиналом.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | U18 | TL022 dual low-power op-amp | TL022CP ([поиск Mouser](https://www.mouser.com/c/?q=TL022CP)) | Texas Instruments | Mouser | не проверено (в списке поиска: 2 391) | Active (TI product page TL022; Mouser listing no EOL/NRND flag) | 1.65 | 270 | +6 / −0 | — |
| alt | U18 | dual op-amp, standard pinout | [TL062CP](https://www.digikey.com/en/products/detail/texas-instruments/TL062CP/277417) | Texas Instruments | DigiKey | 1 482 | Active (DigiKey part status) | 1.65 | 270 | +6 / −0 | — |

## Диоды D35, D38, D39

1N4148 в DO-35, шаг выводов 10,16 мм — как у отверстий оригинала (9,8–10,0 мм).

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | D35, D38, D39 | 1N4148 | [1N4148TR](https://www.digikey.com/en/products/detail/onsemi/1N4148TR/458811) | onsemi | DigiKey | 817 540 | Active (DigiKey part status) | 0.17 | 0 | +0 / −0 | — |
| alt | D35, D38, D39 | 1N4148 | [1N4148-TAP](https://www.digikey.com/en/products/detail/vishay-general-semiconductor-diodes-division/1N4148-TAP/3104053) | Vishay | DigiKey | 17 609 | Active (DigiKey part status) | 0.17 | 0 | +0 / −0 | — |

## Светодиоды D36, D37, D40–D46

Прямоугольные 2 × 5 мм, красные, выводы 2,54 мм. Цвет оригинала отдельно не проверялся. Отверстия есть только у D36, остальные светодиоды стоят в зоне SW-платы без изменения.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | D36, D37, D40, D41, D42, D43, D44, D45, D46 | red 2x5 mm rectangular | [WP113IDT](https://www.mouser.com/en/ProductDetail/Kingbright/WP113IDT?qs=58z0TXQGVSSYC9ESc8gjkQ%3D%3D) | Kingbright | Mouser | 4 998 | no EOL/NRND flag (Mouser listing) | 0.18 | 0 | +0 / −1 | — |
| alt | D36, D37, D40, D41, D42, D43, D44, D45, D46 | red 2x5 mm rectangular | SSL-LX2573SID ([поиск Mouser](https://www.mouser.com/c/?q=SSL-LX2573SID)) | Lumex | Mouser | не проверено (в списке поиска: 10 642) | no EOL/NRND flag (Mouser listing) | 0.18 | 0 | +0 / −1 | — |

## Резисторы (33 шт.)

Металлоплёночные 1/4 Вт Yageo MFR-25FBF52 (1 %, корпус 2,4 × 6,3 мм). Запасной — UNI-ROYAL MFR0W4F (LCSC); где его нет на складе, взят Yageo CFR-25 (углеродные, 5 %). Шаг формовки — 10,16 мм для всех, у R189 — 12,7 мм (пара отверстий оригинала — 12,79 мм). Отклонения 1,9–2,4 мм у R168, R179, R187 и 0,87 мм у R13 — артефакт автоматических отверстий: на кропах эти резисторы стоят с шагом ~10 мм ровно на сегодняшних площадках, а в пару попало отверстие соседа.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | R168 | 220R | [MFR-25FBF52-220R](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-220R/9138097) | Yageo | DigiKey | 16 288 | Active (DigiKey part status) | 1.94 | 270 | +0 / −0 | — |
| alt | R168 | 220R | [MFR0W4F2200A50](https://www.lcsc.com/product-detail/C57439.html) | UNI-ROYAL | LCSC | 10 550 | no EOL/NRND flag (LCSC listing) | 1.94 | 270 | +0 / −0 | — |
| main | R14 | 270R | [MFR-25FBF52-270R](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-270R/9138105) | Yageo | DigiKey | 6 776 | Active (DigiKey part status) | 0.00 | 0 | +1 / −0 | — |
| alt | R14 | 270R | CFR-25JB-52-270R ([поиск Mouser](https://www.mouser.com/c/?q=CFR-25JB-52-270R)) | Yageo | Mouser | не проверено (в списке поиска: 8 445) | no EOL/NRND flag (Mouser listing) | 0.00 | 0 | +1 / −0 | — |
| main | R172 | 1K | [MFR-25FBF52-1K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-1K/13011) | Yageo | DigiKey | 39 488 | Active (DigiKey part status) | 0.07 | 270 | +0 / −1 | — |
| alt | R172 | 1K | [MFR0W4F1001A50](https://www.lcsc.com/product-detail/C57435.html) | UNI-ROYAL | LCSC | 650 | no EOL/NRND flag (LCSC listing) | 0.07 | 270 | +0 / −1 | — |
| main | R197 | 3K3 | [MFR-25FBF52-3K3](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-3K3/9138148) | Yageo | DigiKey | 24 859 | Active (DigiKey part status) | — | — | 2 выв., нет отверстий | — |
| alt | R197 | 3K3 | [MFR0W4F3301A50](https://www.lcsc.com/product-detail/C58610.html) | UNI-ROYAL | LCSC | 6 850 | no EOL/NRND flag (LCSC listing) | — | — | 2 выв., нет отверстий | — |
| main | R190 | 18K | [MFR-25FBF52-18K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-18K/9138059) | Yageo | DigiKey | 5 490 | Active (DigiKey part status) | — | — | 2 выв., нет отверстий | — |
| alt | R190 | 18K | CFR-25JB-52-18K ([поиск Mouser](https://www.mouser.com/c/?q=CFR-25JB-52-18K)) | Yageo | Mouser | не проверено (в списке поиска: 10 520) | no EOL/NRND flag (Mouser listing) | — | — | 2 выв., нет отверстий | — |
| main | R175, R180, R192, R195 | 33K | [MFR-25FBF52-33K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-33K/9138137) | Yageo | DigiKey | 11 315 | Active (DigiKey part status) | 0.07 | 0/270 | +1 / −1 | — |
| alt | R175, R180, R192, R195 | 33K | CFR-25JB-52-33K ([поиск Mouser](https://www.mouser.com/c/?q=CFR-25JB-52-33K)) | Yageo | Mouser | не проверено (в списке поиска: 47 899) | no EOL/NRND flag (Mouser listing) | 0.07 | 0/270 | +1 / −1 | — |
| main | R13, R169, R170, R181, R182, R188 | 47K | MFR-25FBF52-47K ([поиск Mouser](https://www.mouser.com/c/?q=MFR-25FBF52-47K)) | Yageo | Mouser | не проверено (в списке поиска: 9 016) | no EOL/NRND flag (Mouser listing) | 0.87 | 0/270 | +1 / −1 | — |
| alt | R13, R169, R170, R181, R182, R188 | 47K | [MFR0W4F4702A50](https://www.lcsc.com/product-detail/C58605.html) | UNI-ROYAL | LCSC | 1 050 | no EOL/NRND flag (LCSC listing) | 0.87 | 0/270 | +1 / −1 | — |
| main | R183 | 68K | [MFR-25FBF52-68K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-68K/9138202) | Yageo | DigiKey | 9 980 | Active (DigiKey part status) | 0.00 | 0 | +1 / −0 | — |
| alt | R183 | 68K | [MFR0W4F6802A50](https://www.lcsc.com/product-detail/C58630.html) | UNI-ROYAL | LCSC | 2 600 | no EOL/NRND flag (LCSC listing) | 0.00 | 0 | +1 / −0 | — |
| main | R176 | 82K | [MFR-25FBF52-82K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-82K/9138208) | Yageo | DigiKey | 11 855 | Active (DigiKey part status) | — | — | 2 выв., нет отверстий | — |
| alt | R176 | 82K | [MFR0W4F8202A50](https://www.lcsc.com/product-detail/C58623.html) | UNI-ROYAL | LCSC | 8 800 | no EOL/NRND flag (LCSC listing) | — | — | 2 выв., нет отверстий | — |
| main | R173, R185, R189, R191 | 100K | [MFR-25FBF52-100K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-100K/13473) | Yageo | DigiKey | 2 988 | Active (DigiKey part status) | 0.52 | 0/270 | +1 / −0 | — |
| alt | R173, R185, R189, R191 | 100K | [MFR0W4F1003A50](https://www.lcsc.com/product-detail/C58597.html) | UNI-ROYAL | LCSC | 850 | no EOL/NRND flag (LCSC listing) | 0.52 | 0/270 | +1 / −0 | — |
| main | R171, R178, R196, R198 | 120K | [MFR-25FBF52-120K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-120K/9138049) | Yageo | DigiKey | 3 926 | Active (DigiKey part status) | 0.10 | 0 | +1 / −1 | — |
| alt | R171, R178, R196, R198 | 120K | [MFR0W4F1203A50](https://www.lcsc.com/product-detail/C58671.html) | UNI-ROYAL | LCSC | 3 600 | no EOL/NRND flag (LCSC listing) | 0.10 | 0 | +1 / −1 | — |
| main | R177, R193 | 150K | [MFR-25FBF52-150K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-150K/13508) | Yageo | DigiKey | 7 052 | Active (DigiKey part status) | 0.15 | 0 | +1 / −0 | — |
| alt | R177, R193 | 150K | [MFR0W4F1503A50](https://www.lcsc.com/product-detail/C58618.html) | UNI-ROYAL | LCSC | 11 450 | no EOL/NRND flag (LCSC listing) | 0.15 | 0 | +1 / −0 | — |
| main | R186 | 200K | [MFR-25FBF52-200K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-200K/13547) | Yageo | DigiKey | 10 728 | Active (DigiKey part status) | 0.00 | 0 | +1 / −0 | — |
| alt | R186 | 200K | [MFR0W4F2003A50](https://www.lcsc.com/product-detail/C58614.html) | UNI-ROYAL | LCSC | 7 450 | no EOL/NRND flag (LCSC listing) | 0.00 | 0 | +1 / −0 | — |
| main | R167, R179, R184 | 220K | [MFR-25FBF52-220K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-220K/9138096) | Yageo | DigiKey | 6 863 | Active (DigiKey part status) | 2.43 | 0/270 | +1 / −0 | — |
| alt | R167, R179, R184 | 220K | [MFR0W4F2203A50](https://www.lcsc.com/product-detail/C58662.html) | UNI-ROYAL | LCSC | 350 | no EOL/NRND flag (LCSC listing) | 2.43 | 0/270 | +1 / −0 | — |
| main | R187 | 680K | [MFR-25FBF52-680K](https://www.digikey.com/en/products/detail/yageo/MFR-25FBF52-680K/9138200) | Yageo | DigiKey | 8 991 | Active (DigiKey part status) | 2.42 | 270 | +0 / −0 | — |
| alt | R187 | 680K | [MFR0W4F6803A50](https://www.lcsc.com/product-detail/C58631.html) | UNI-ROYAL | LCSC | 5 000 | no EOL/NRND flag (LCSC listing) | 2.42 | 270 | +0 / −0 | — |
| main | R174 | 2M2 | MFR-25FBF52-2M2 ([поиск Mouser](https://www.mouser.com/c/?q=MFR-25FBF52-2M2)) | Yageo | Mouser | не проверено (в списке поиска: 11 230) | no EOL/NRND flag (Mouser listing) | 0.12 | 270 | +0 / −1 | — |
| alt | R174 | 2M2 | CFR-25JB-52-2M2 ([поиск Mouser](https://www.mouser.com/c/?q=CFR-25JB-52-2M2)) | Yageo | Mouser | не проверено (в списке поиска: 13 389) | no EOL/NRND flag (Mouser listing) | 0.12 | 270 | +0 / −1 | — |

## Конденсаторы C60, C61, C63, C64, C162

C60 — 10 нФ с шагом 5 мм, C162 — 10 нФ с шагом 2,5 мм (как сегодня), керамика X7R 50 В. C61 — 10 мкФ неполярный, основной ⌀6,3 мм с шагом 2,5 мм (как сегодня), на 50 В. C63 — 2,2 мкФ 50 В, C64 — 1 мкФ 50 В, оба ⌀5 × 11 мм с шагом 2,0 мм.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | C60 | 10n ceramic, 5 mm | FG28X7R1H103KNT06 ([поиск Mouser](https://www.mouser.com/c/?q=FG28X7R1H103KNT06)) | TDK | Mouser | не проверено (в списке поиска: 13 833) | no EOL/NRND flag (Mouser listing) | 0.08 | 270 | +0 / −0 | — |
| alt | C60 | 10n ceramic, 5 mm | K103K10X7RF5UH5 ([поиск Mouser](https://www.mouser.com/c/?q=K103K10X7RF5UH5)) | Vishay | Mouser | не проверено (в списке поиска: 22 384) | no EOL/NRND flag (Mouser listing) | 0.08 | 270 | +0 / −0 | — |
| main | C162 | 10n ceramic, 2.5 mm | K103K15X7RF5TL2 ([поиск Mouser](https://www.mouser.com/c/?q=K103K15X7RF5TL2)) | Vishay | Mouser | не проверено (в списке поиска: 64 934) | no EOL/NRND flag (Mouser listing) | 0.34 | 270 | +0 / −0 | — |
| alt | C162 | 10n ceramic, 2.5 mm | FG18X7R1H103KNT06 ([поиск Mouser](https://www.mouser.com/c/?q=FG18X7R1H103KNT06)) | TDK | Mouser | не проверено (в списке поиска: 10 861) | no EOL/NRND flag (Mouser listing) | 0.34 | 270 | +0 / −0 | — |
| main | C61 | 10u bipolar | ECE-A1HN100U ([поиск Mouser](https://www.mouser.com/c/?q=ECE-A1HN100U)) | Panasonic | Mouser | не проверено (в списке поиска: 11 552) | no EOL/NRND flag (Mouser listing) | 0.00 | 0 | +1 / −0 | — |
| alt | C61 | 10u bipolar | ECE-A1CN100U ([поиск Mouser](https://www.mouser.com/c/?q=ECE-A1CN100U)) | Panasonic | Mouser | не проверено (в списке поиска: 1 586) | no EOL/NRND flag (Mouser listing) | 0.00 | 0 | +1 / −0 | — |
| main | C63 | 2.2u 50V | ECA-1HM2R2 ([поиск Mouser](https://www.mouser.com/c/?q=ECA-1HM2R2)) | Panasonic | Mouser | не проверено (в списке поиска: 7 403) | no EOL/NRND flag (Mouser listing) | 0.00 | 0 | +1 / −0 | — |
| alt | C63 | 2.2u 50V | ESK225M050AC3AA ([поиск Mouser](https://www.mouser.com/c/?q=ESK225M050AC3AA)) | KEMET | Mouser | не проверено (в списке поиска: 5 627) | no EOL/NRND flag (Mouser listing) | 0.00 | 0 | +1 / −0 | — |
| main | C64 | 1u 50V | ESK105M050AC3AA ([поиск Mouser](https://www.mouser.com/c/?q=ESK105M050AC3AA)) | KEMET | Mouser | не проверено (в списке поиска: 35 513) | no EOL/NRND flag (Mouser listing) | — | — | 2 выв., нет отверстий | — |
| alt | C64 | 1u 50V | ESH105M050AC3AA ([поиск Mouser](https://www.mouser.com/c/?q=ESH105M050AC3AA)) | KEMET | Mouser | не проверено (в списке поиска: 15 076) | no EOL/NRND flag (Mouser listing) | — | — | 2 выв., нет отверстий | — |

## STEP-модели

Прямых ссылок на STEP-файлы производителей или дистрибьюторов проверить не удалось: Bourns, C&K и E-Switch отдают модели через страницы продукта, Mouser — через свой ECAD-загрузчик. Поэтому `step_url = none` во всех строках. В `candidates.json` в поле `step_note` записано, где модель есть: для стандартных корпусов (DIP, TO-92, аксиальные R и D, радиальные C, светодиод 2 × 5) — модели стандартной библиотеки KiCad. Для движков, галетников и движковых переключателей модели нужно будет скачать вручную с сайтов производителей.

## Решения для пользователя

1. **Крепёжные выводы движков.** У Bourns PTA2043 четыре крепёжные лапки (MP). Соединить их с GNDPWR (это изменение схемы относительно сервис-мануала) или оставить свободными? У оригинала было 2 отверстия под лапки на оси движка. Лапки PTA стоят в других местах, так что новые отверстия нужны в любом случае. Сейчас в схеме у RV10–RV25 символ с выводом MP, и он ни к чему не подключён. У Alpha RA2043F, PTL20 и PTL30 крепёжных выводов нет.
2. **RV22, RV23, RV25 (1 МОм, A) — заблокировано.** Движка 1 МОм A с ходом 20 мм на складе нет. Варианты:
   - (а) PTL20-10O0-105B2: ход 20 мм, 1 МОм, но характеристика линейная (B2) и есть встроенный светодиод, его выводы не используются. Отклонение 3.51 мм. Ощущение регулировки изменится по сравнению с оригиналом.
   - (б) PTL30-15O0-105A2: 1 МОм A, но ход 30 мм и корпус 45 мм. Не встанет в прорезь 20 мм. Отклонение 3.40 мм.
   - (в) Заказать 20-мм 1M A у производителя с минимальной партией и сроком. Нарушает правило «на складе»; есть ли такой номер в каталоге, не проверялось.
   - (г) Линейный 1 МОм плюс резистор, имитирующий логарифмическую характеристику. Это изменение схемы.
3. **Движки 100 кОм, PTA2043: 2.77 мм.** Отклонение из-за зеркальной раскладки. Варианты: принять с локальной переделкой у вывода 3 или сначала проверить на образце (если чертёж — вид снизу, будет ~1,25 мм). Alpha RA2043F хуже (6.91 мм).
4. **RV9: 8.11 мм.** Перепроверить раскладку RV9 оригинала (низкая достоверность) или принять локальную переделку меди под PTV09A.
5. **S2/S3: 2.58 мм при совпадающем числе выводов (15/15).** Кольцо KC34 больше оригинала, а общие выводы ближе к центру. Принять с переделкой площадок по кольцу (запасной C&K A30405RNCQ — 2.73 мм)?
6. **SW4/SW5 и S7: 1.77 / 1.71 мм, лапок нет** (4 отверстия оригинала остаются пустыми). Варианты: G-Switch SS-23H06 (LCSC, переключение с перекрытием) или C&K L203011MS02Q (2.33 мм, 4 А).
7. **S6:** L102011MS02Q (0.52 мм, занимает 3 из 6 выводов) или L202011MS02Q (1.15 мм, все 6 выводов, столбцы 5,7 мм вместо 4,0).
8. **К сведению, решение не нужно.** Отклонения > 1 мм у R (R168, R179, R187), Q42 и U18 — артефакты автоматического поиска отверстий, проверено на кропах. R167 и R184 из той же строки 220K — тоже артефакт: у них найдено по одному отверстию. Сами детали стандартные.
9. **К сведению: несовпадение числа выводов у остальных групп** (U17 −3, светодиоды −1, C61/C63 +1, R ±1) объясняется неполным автоматическим поиском отверстий, а не деталями. «+1» — детектор нашёл только одно отверстие из двух (C61, C63, R14, R167, R169, R171, R173, R178, R183, R184, R186, R188, R191, R192, R193, R196). «−1» / «−3» — к детали приписаны чужие или ложные отверстия. У U17 на кропе найдены все 14 отверстий DIP-14, ни одно не пропущено. Три лишних: (316,05; 204,63) и (318,64; 204,78) — ложные срабатывания на надписи «IC17», (313,78; 205,59) — отверстие соседней площадки ниже корпуса. Лишнее отверстие у D36 (104,23; 156,61) — от соседа (на кропе не проверялось). У R170, R172, R174, R180, R182, R198 — по одному отверстию соседа.
