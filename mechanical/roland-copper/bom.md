# BOM платы управления SH-101 (медь Roland 052H398-1)

Дата проверки наличия: 2026-11-06; движки RV10–RV25 — 2026-11-07 (Дополнение 2); RV9, SW4, SW5, S6, S7, световоды и стойки — 2026-11-07 (задача 5f); S2/S3 — 2026-11-07 (задача 5g); крепёж — 2026-11-07; плитка 1U — 2026-11-08. Каждая строка — деталь у Mouser, DigiKey или LCSC, на складе, без пометок EOL/NRND. Строки, которые нарушают другие требования (номинал, ход), помечены и перечислены в «Решениях». Данные: `candidates.json`. Таблица для заказа: `bom.csv`.

Как читать столбцы:
- **откл., мм** — `best_fit(pins_mm, исходные отверстия).max_dev`, худшее по позициям строки. Это насколько далеко хотя бы один вывод детали окажется от отверстия оригинала при лучшем повороте (0/90/180/270°) и сдвиге.
- **kicad_rot** — угол для `SetOrientationDegrees` в KiCad, при котором достигается это отклонение.
- **+лишн / −недост.** — выводы детали без отверстия оригинала / отверстия оригинала без вывода.
- **лапки, мм** — худшее расстояние от лапки оригинала до ближайшей лапки детали при той же подгонке.
- Для R, C, D, Q, U отверстия оригинала найдены автоматически (полнота ~70–80 %). Там, где отклонение большое, причина проверена на кропах — см. пояснения к группе.

## Сводка (основные детали)

| Группа | Позиции | Основная деталь | откл., мм | kicad_rot | +лишн / −недост. |
|---|---|---|---|---|---|
| RV10-25 | RV10, RV11, RV20 | PTA3043-2015DPA104 (Bourns) | 6.09 | 90 | +0 / −0 |
| RV10-25 | RV12, RV13, RV14, RV15, RV16, RV17, RV18, RV19, RV21, RV24 | PTA3043-2015DPB104 (Bourns) | 6.08 | 90 | +0 / −0 |
| RV10-25 | RV22, RV23, RV25 | PTL30-15O0-105A2 (Bourns) | 3.40 | 90 | +0 / −0 |
| RV9 | RV9 | PTV09A-4025F-B104 (Bourns) | 8.11 | 270 | +0 / −0 |
| S2/S3 | S2, S3 | 56DP30-01-2-AJN (Grayhill) | 6.84 | 270 | +0 / −1 |
| SW4/SW5 | SW4, SW5 | L203031MS02Q (C&K) | 2.33 | 270 | +0 / −0 |
| S6 | S6 | L102021MS02Q (C&K) | 0.52 | 270 | +0 / −3 |
| S7 | S7 | L203031MS02Q (C&K) | 2.29 | 270 | +0 / −0 |
| Q | Q38, Q40, Q41 | 2SC1815(RANGE:200-400) (JSCJ) | 0.11 | 0/270 | +0 / −0 |
| Q | Q39, Q42 | 2SA1015(RANGE:200-400) (JSCJ) | 2.89 | 270 | +0 / −0 |
| U17 | U17 | CD4013BE (Texas Instruments) | 0.16 | 0 | +0 / −3 |
| U18 | U18 | TL022CP (Texas Instruments) | 1.65 | 270 | +6 / −0 |
| D35/38/39 | D35, D38, D39 | 1N4148TR (onsemi) | 0.17 | 0 | +0 / −0 |
| LED | D36, D37, D40, D41, D42, D43, D44, D45, D46 | WP113IDT (Kingbright) | 0.18 | 0 | +0 / −1 |
| C | C60 | FG28X7R1H103KNT06 (TDK) | 0.08 | 270 | +0 / −0 |
| C | C162 | K103K15X7RF5TL2 (Vishay) | 0.34 | 270 | +0 / −0 |
| C | C61 | ECE-A1HN100U (Panasonic) | 0.00 | 0 | +1 / −0 |
| C | C63 | EEA-GA1H2R2 (Panasonic) | 0.00 | 0 | +1 / −0 |
| C | C64 | ESS105M050AB2AA (KEMET) | — | — | 2 выв., нет отверстий |
| LP | LP1, LP2 | PLP2-125 (Bivar) | — | — | механика, 2 шт., не на плате |
| SO | SO1, SO2, SO3, SO4, SO5, SO6, SO7, SO8 | 970100321 (Würth Elektronik) | — | — | механика, 8 шт., не на плате |
| TILE | SW8, SW9, SW10, SW11, SW12, SW13, SW14 | B3F-4050 (Aratas (Omron)) | — | — | механика, 7 шт., не на плате |
| TILE | CAP-SW8, CAP-SW9, CAP-SW10, CAP-SW11, CAP-SW12, CAP-SW13, CAP-SW14 | B32-1310 (Aratas (Omron)) | — | — | механика, 7 шт., не на плате |
| TILE | H1, H2, H3, H4 | 970070321 (Würth Elektronik) | — | — | механика, 4 шт., не на плате |
| TILE | J1, J2 | 61300811121 (Würth Elektronik) | — | — | механика, 2 шт., не на плате |
| TILE | J7, J8 | 61300811021 (Würth Elektronik) | — | — | механика, 2 шт., не на плате |
| TILE | HOUSING-J1, HOUSING-J2, HOUSING-J7, HOUSING-J8 | 65039-029LF (Amphenol CS (FCI)) | — | — | механика, 4 шт., не на плате |
| TILE | CABLE-A, CABLE-B | 47457-000LF (Amphenol CS (FCI)) | — | — | механика, 36 шт., не на плате |
| TILE | CABLE-A, CABLE-B | 3801/08 (3M) | — | — | механика, 1 шт., не на плате |
| TILE | SCREW-H1, SCREW-H2, SCREW-H3, SCREW-H4 | RM3X4MM-2701 (APM Hexseal) | — | — | механика, 4 шт., не на плате |
| Гнёзда | J1, J2, J4, J5, J6, J11 (control board) | PPTC…LFBN-RC (Sullins), 6 шт., 1×12/5/8/9/10/7 | — | — | штыри synth Rev-A |
| H | H1, H2, H3, H4, H5, H6, H7 | 970120321 (Würth Elektronik) | — | — | механика, 7 шт., не на плате |
| Винты H/SO | H1–H7 (обе стороны), SO1–SO8 (сторона control board) | RM3X6MM 2701 (APM Hexseal) | — | — | механика, 22 шт. + 3 запасных, не на плате |
| Шайбы H | H1–H7 | MFW030A (Essentra) | — | — | механика, 14 шт. + 6 запасных, не на плате |
| Винты SO | SO1–SO8 (лицевая сторона) | ISO 7380 M3×6, чёрная сталь | — | — | механика, 8 шт. + 2 запасных, не на плате |
| Винты плитки | H1–H4 (лицевая сторона плитки 1U) | ISO 7380 M3×5, чёрная сталь | — | — | механика, 4 шт., не на плате |
| Винты плитки к шинам | панель 1U, 4 отверстия на шины | ISO 7380 M3×6, чёрная сталь | — | — | механика, 4 шт., не на плате |
| CAP | колпачки RV10–RV25 | SH101-CAP-PTA × 13, SH101-CAP-PTL30 × 3 (печать JLC3DP) | — | — | механика, 16 шт. + 2 запасных + 4 пробных, не на плате |
| R | 33 шт., 16 номиналов | Yageo MFR-25FBF52-* | 2.43 (артефакт, см. ниже) | — | — |

## Движковые потенциометры RV10–RV25

Дополнение 2 (решение пользователя 7 ноября 2026): у оригинала 16 движков ALPS с ходом 30 мм, прежняя запись «ход около 20 мм» была ошибкой. Стоят Bourns с ходом 30 мм и металлическим рычагом 15 мм: PTA3043-2015DPB104 (100 кОм B), PTA3043-2015DPA104 (100 кОм A) и PTL30-15O0-105A2 (1 МОм A, встроенный светодиод не используется). Корпус 45 × 9 мм против 38 × 7 мм у оригинала, поэтому выводы в отверстия оригинала не попадают: столбец «откл.» (подгонка только по выводам) справочный, а при постановке по оси выводы лежат в 3,2–5,5 мм от отверстий оригинала. Каждый движок поставлен так, что середина хода и ось рычага совпадают с серединой и осью корпуса оригинала на рисунке (правило R48, `holes-curated.json` → `bodies`); выводы и лапки получают новые отверстия, медь у них подгоняется в задаче 12. Наличие проверено на страницах товаров 7 ноября 2026; запасная строка — та же деталь у второго дистрибьютора. У PTA3043-2015DPA104 в строке описания Mouser написано «Lin», но атрибут Taper — Audio, а буква A в номере по даташиту означает логарифмическую характеристику.

| MPN | Номинал | Ход, мм | Высота рычага над платой, мм | Крепёжные выводы |
|---|---|---|---|---|
| PTA3043-2015DPA104 | 100k A | 30 | ≈21.5 | есть, 4 лапки |
| PTA3043-2015DPB104 | 100k B | 30 | ≈21.5 | есть, 4 лапки |
| PTL30-15O0-105A2 | 1M A | 30 | ≈22 | нет |

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | RV10, RV11, RV20 | 100k A | [PTA3043-2015DPA104](https://www.mouser.com/ProductDetail/652-PTA30432015A104) | Bourns | Mouser | 568 | no EOL/NRND flag (Mouser product page) | 6.09 | 90 | +0 / −0 | 8.50 |
| main | RV12, RV13, RV14, RV15, RV16, RV17, RV18, RV19, RV21, RV24 | 100k B | [PTA3043-2015DPB104](https://www.mouser.com/ProductDetail/652-PTA30432015B104) | Bourns | Mouser | 679 | no EOL/NRND flag (Mouser product page) | 6.08 | 90 | +0 / −0 | 8.55 |
| alt | RV10, RV11, RV20 | 100k A | [PTA3043-2015DPA104](https://www.digikey.com/en/products/detail/bourns-inc/PTA3043-2015DPA104/6153411) | Bourns | DigiKey | 466 | Active (DigiKey part status) | 6.09 | 90 | +0 / −0 | 8.50 |
| alt | RV12, RV13, RV14, RV15, RV16, RV17, RV18, RV19, RV21, RV24 | 100k B | [PTA3043-2015DPB104](https://www.digikey.com/en/products/detail/bourns-inc/PTA3043-2015DPB104/6153413) | Bourns | DigiKey | 2 132 | Active (DigiKey part status) | 6.08 | 90 | +0 / −0 | 8.55 |
| main | RV22, RV23, RV25 | 1M A | [PTL30-15O0-105A2](https://www.digikey.com/en/products/detail/bourns-inc/PTL30-15O0-105A2/7314942) | Bourns | DigiKey | 1 118 | Active (DigiKey part status) | 3.40 | 90 | +0 / −0 | нет лапок (у ориг. 2) |
| alt | RV22, RV23, RV25 | 1M A | [PTL30-15O0-105A2](https://www.mouser.com/ProductDetail/652-PTL30-15O0-105A2) | Bourns | Mouser | 165 | no EOL/NRND flag (Mouser product page) | 3.40 | 90 | +0 / −0 | нет лапок (у ориг. 2) |

## Поворотный потенциометр RV9 (TUNE)

Раскладка RV9 в оригинале — прямоугольные пазы с низкой достоверностью (±0,3 мм, заметка Task 3): один вывод сверху и два снизу на расстоянии 1,7 мм друг от друга. Стандартный 9-мм потенциометр так не ложится. Взят Bourns PTV09A-4 (вал вверх, как сейчас), 100 кОм линейный. B104 заодно исправляет сегодняшнюю ошибку: в проекте стоит B103, то есть 10 кОм. Отклонение около 8 мм — медь под RV9 переделывается локально. Решение пользователя 7 ноября 2026 (высоты панели, задача 5f): вал 25 мм — PTV09A-4025F-B104 (F-тип, лыска 12 мм), то же посадочное место; над панелью (12,0 мм, правило P5) вал выходит на 13 мм, его можно укоротить.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | RV9 | 100k B | [PTV09A-4025F-B104](https://www.digikey.com/en/products/detail/bourns-inc/PTV09A-4025F-B104/3820577) | Bourns | DigiKey | 1 700 | Active (DigiKey part status) | 8.11 | 270 | +0 / −0 | — |
| alt | RV9 | 100k B | [PTV09A-4025F-B104](https://www.mouser.com/ProductDetail/652-PTV09A4025FB104) | Bourns | Mouser | 326 | no EOL/NRND flag (Mouser product page) | 8.11 | 270 | +0 / −0 | — |

## Галетные переключатели S2 (WAVEFORM), S3 (RANGE)

Оригинал — 3P4T: 12 выводов по кольцу ⌀19,2 мм и 3 общих на ⌀13 мм. До 7 ноября 2026 стоял E-Switch KC34A30.001NPS (3P4T, кольцо ⌀22,2), но его корпус уходит на 14,2 мм над платой и не даёт опустить панель. Решение пользователя 7 ноября 2026 (задача 5g, панель на 12 мм над платой): **Grayhill 56DP30-01-2-AJN** — DP6T на 30°, корпус ⌀12,7 мм, монтажная плоскость на 9,58 мм над платой, втулка 1/4-28, вал 1/8" с лыской. Выводы: 12 по кольцу ⌀9,30 и 2 общих на ⌀4,83 (даташит Series 56, с. 2), поэтому в отверстия оригинала они не попадают: вал стоит на центре оригинала, поворот выбран по наименьшему наибольшему расстоянию вывода до отверстия своей функции (6,6 / 6,7 мм), медь подгоняется в задаче 12. Положение 1 — крайнее против часовой (S3 16', S2 TRIANGLE), как в оригинале. **Сборка: два стопорных штифта из комплекта ставят так, чтобы вал ходил только по положениям 1–4** (упоры регулируемые, наклейка снимается); гайка и шайба в комплекте; вырез в панели ⌀6,45 с лыской 5,28. На складе: DigiKey 217, Mouser 40 (страницы товаров 7 ноября 2026).

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | S2, S3 | DP6T, stops set to 2P4T | [56DP30-01-2-AJN](https://www.digikey.com/en/products/detail/grayhill-inc/56DP30-01-2-AJN/764222) | Grayhill | DigiKey | 217 | Active (DigiKey part status) | 6.84 | 270 | +0 / −1 | — |
| alt | S2, S3 | DP6T, stops set to 2P4T | [56DP30-01-2-AJN](https://www.mouser.com/ProductDetail/Grayhill/56DP30-01-2-AJN?qs=ls7QRyWmRk7Ai%252Bb9hs0TMA%3D%3D) | Grayhill | Mouser | 40 | no EOL/NRND flag (Mouser product page) | 6.84 | 270 | +0 / −1 | — |

## Движковые переключатели SW4 (PULSE WIDTH), SW5 (SUB)

Оригинал — 2 ряда по 4 вывода, 4,0 мм между рядами, вдоль хода 0/4/8/16 мм, плюс 4 лапки по углам. По схеме используется SP3T. Взят DP3T, как разрешено правилом: так заняты все 8 отверстий. Решение пользователя 6 ноября 2026: C&K L203 (4,6 × 5,72 мм, без перекрытия контактов; G-Switch SS-23H06 снят — переключается с перекрытием). 7 ноября (высоты панели, задача 5f, правило P5 для панели на 12,0 мм): нужен рычаг 02, но L203021MS02Q нет на складе (Mouser — под заказ, DigiKey — нет, LCSC — 0), поэтому стоит рычаг 03 — L203031MS02Q: 9,53 мм над корпусом, верх 18,62 мм над платой, на 6,62 мм над лицевой стороной панели; посадочное место то же. На складе только у Mouser (699 шт.); у DigiKey под заказ (от 1000 шт.), у LCSC 0. Запасная строка — прежний L203011MS02Q с рычагом 01 (верх 14,17 мм, на 2,17 мм над панелью).

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | SW4, SW5 | DP3T | [L203031MS02Q](https://www.mouser.com/ProductDetail/611-L203031MS02Q) | C&K | Mouser | 699 | no EOL/NRND flag (Mouser product page) | 2.33 | 270 | +0 / −0 | нет лапок (у ориг. 4) |
| alt | SW4, SW5 | DP3T | [L203011MS02Q](https://www.digikey.com/en/products/detail/c-k/L203011MS02Q/308392) | C&K | DigiKey | 3 948 | Active (DigiKey part status) | 2.33 | 270 | +0 / −0 | нет лапок (у ориг. 4) |

Отступления от требований:
- L203011MS02Q: рычаг 01 (5,08 мм): верх 14,17 мм над платой, всего 2,17 мм над лицевой стороной панели (12,0) — короткий рычаг для колпачка; посадочное место то же. Только если у Mouser кончится L203031MS02Q.

## Движковый переключатель S6

Оригинал — DPDT: 3 ряда с шагом 4 мм по 2 вывода в 4,0 мм и 4 лапки. По схеме используется SPDT. C&K L102 (SPDT, один столбец с шагом 4,6) ложится на один столбец оригинала с отклонением 0,52 мм, DPDT L202 занимает все 6 отверстий, но столбцы у него в 5,7 мм вместо 4,0 (1,15 мм). 6 ноября был выбран L102011MS02Q. 7 ноября (высоты панели, задача 5f, правило P5 для панели на 12,0 мм): L102021MS02Q — тот же корпус и посадочное место, рычаг 02 (8,51 мм над корпусом, верх 17,60 мм над платой, на 5,6 мм над панелью). Плата не меняется: S6 стоит там же, на оси оригинала (R17).

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | S6 | SPDT | [L102021MS02Q](https://www.digikey.com/en/products/detail/c-k/L102021MS02Q/3753567) | C&K | DigiKey | 1 157 | Active (DigiKey part status) | 0.52 | 270 | +0 / −3 | нет лапок (у ориг. 4) |
| alt | S6 | SPDT | [L102021MS02Q](https://www.mouser.com/ProductDetail/611-L102021MS02Q) | C&K | Mouser | 219 | no EOL/NRND flag (Mouser product page) | 0.52 | 270 | +0 / −3 | нет лапок (у ориг. 4) |

## Движковый переключатель S7

Та же геометрия оригинала, что у SW4/SW5 (8 выводов и 4 лапки), схема — DP3T. Деталь та же, что у SW4/SW5: C&K L203031MS02Q с рычагом 03 (решения 6 и 7 ноября 2026), запасной — L203011MS02Q.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | S7 | DP3T | [L203031MS02Q](https://www.mouser.com/ProductDetail/611-L203031MS02Q) | C&K | Mouser | 699 | no EOL/NRND flag (Mouser product page) | 2.29 | 270 | +0 / −0 | нет лапок (у ориг. 4) |
| alt | S7 | DP3T | [L203011MS02Q](https://www.digikey.com/en/products/detail/c-k/L203011MS02Q/308392) | C&K | DigiKey | 3 948 | Active (DigiKey part status) | 2.29 | 270 | +0 / −0 | нет лапок (у ориг. 4) |

Отступления от требований:
- L203011MS02Q: рычаг 01 (5,08 мм): верх 14,17 мм над платой, всего 2,17 мм над лицевой стороной панели (12,0) — короткий рычаг для колпачка; посадочное место то же. Только если у Mouser кончится L203031MS02Q.

## Транзисторы Q38–Q42

Toshiba 2SC1815 и 2SA1015 сняты с производства. На LCSC есть аналоги JSCJ, UTC и YFW с цоколёвкой E-C-B, как у сегодняшнего посадочного места; цоколёвка проверена по их даташитам. У Blue Rocket 2SA1015 цоколёвка B-C-E, поэтому он не взят. Выводы формуются на 2,54 мм (TO-92 Wide) под отверстия оригинала (~2,6 мм). 2,89 мм у Q42 — артефакт: третья автоматическая «дырка» на самом деле надпись TR42, проверено на кропе.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | Q38, Q40, Q41 | 2SC1815 NPN | [2SC1815(RANGE:200-400)](https://www.lcsc.com/product-detail/C23895.html) | JSCJ | LCSC | 4 860 | no EOL/NRND flag (LCSC listing) | 0.11 | 0/270 | +0 / −0 | — |
| alt | Q38, Q40, Q41 | 2SC1815 NPN | [2SC1815L-GR-T92-B](https://www.lcsc.com/product-detail/C73309.html) | UTC | LCSC | 2 020 | no EOL/NRND flag (LCSC listing) | 0.11 | 0/270 | +0 / −0 | — |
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

C60 — 10 нФ с шагом 5 мм, C162 — 10 нФ с шагом 2,5 мм (как сегодня), керамика X7R 50 В. C61 — 10 мкФ неполярный, ⌀6,3 × 11,2 мм с шагом 2,5 мм (как сегодня), на 50 В (не меньше двойного +14 В выхода шума на стороне J2-Pin_4). Задача 5f, правило C2: стоя он упирается в панель (её нижняя сторона на 10 мм), а неполярных 10 мкФ ниже 9,5 мм на складе нет, поэтому **при сборке C61 кладут на бок**: выводы загибают на 90° примерно в 2 мм от корпуса, корпус ложится в сторону +y (вниз на плате, к H2) в контур посадочного места C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying, высота около 6,3 мм (до 6,8). Отверстия те же. C63 — 2,2 мкФ 50 В (на +5V), C64 — 1 мкФ 50 В (на +14V). Задача 5f, правило C1: детали ⌀5 × 11 мм упираются в панель (её нижняя сторона на 10 мм над платой), поэтому стоят низкие ⌀4 × 7 мм на 50 В (не меньше двойного напряжения цепи): Panasonic EEA-GA1H2R2 и KEMET ESS105M050AB2AA. **Сборка: выводы у них с шагом 1,5 мм, их отгибают до 2,0 мм** под прежнее посадочное место CP_Radial_D5.0mm_P2.00mm (оно не меняется). Деталей ⌀5 × 7 или ⌀4 × 7 с шагом 2,0 мм на складе нет (Mouser — параметрический поиск, LCSC; у DigiKey Nichicon UMA/UTT недоступны).

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | C60 | 10n ceramic, 5 mm | FG28X7R1H103KNT06 ([поиск Mouser](https://www.mouser.com/c/?q=FG28X7R1H103KNT06)) | TDK | Mouser | не проверено (в списке поиска: 13 833) | no EOL/NRND flag (Mouser listing) | 0.08 | 270 | +0 / −0 | — |
| alt | C60 | 10n ceramic, 5 mm | K103K10X7RF5UH5 ([поиск Mouser](https://www.mouser.com/c/?q=K103K10X7RF5UH5)) | Vishay | Mouser | не проверено (в списке поиска: 22 384) | no EOL/NRND flag (Mouser listing) | 0.08 | 270 | +0 / −0 | — |
| main | C162 | 10n ceramic, 2.5 mm | K103K15X7RF5TL2 ([поиск Mouser](https://www.mouser.com/c/?q=K103K15X7RF5TL2)) | Vishay | Mouser | не проверено (в списке поиска: 64 934) | no EOL/NRND flag (Mouser listing) | 0.34 | 270 | +0 / −0 | — |
| alt | C162 | 10n ceramic, 2.5 mm | FG18X7R1H103KNT06 ([поиск Mouser](https://www.mouser.com/c/?q=FG18X7R1H103KNT06)) | TDK | Mouser | не проверено (в списке поиска: 10 861) | no EOL/NRND flag (Mouser listing) | 0.34 | 270 | +0 / −0 | — |
| main | C61 | 10u bipolar | [ECE-A1HN100U](https://www.mouser.com/ProductDetail/667-ECE-A1HN100U) | Panasonic | Mouser | 11 532 | no EOL/NRND flag (Mouser product page) | 0.00 | 0 | +1 / −0 | — |
| alt | C61 | 10u bipolar | [ECE-A1HN100UB](https://www.mouser.com/ProductDetail/667-ECE-A1HN100UB) | Panasonic | Mouser | 2 719 | no EOL/NRND flag (Mouser product page) | 0.00 | 0 | +1 / −0 | — |
| main | C63 | 2.2u 50V | [EEA-GA1H2R2](https://www.mouser.com/ProductDetail/667-EEA-GA1H2R2) | Panasonic | Mouser | 8 744 | no EOL/NRND flag (Mouser product page) | 0.00 | 0 | +1 / −0 | — |
| alt | C63 | 2.2u 50V | [EEA-GA1H2R2](https://www.digikey.com/en/products/detail/panasonic-industry/EEA-GA1H2R2/2504595) | Panasonic | DigiKey | 7 251 | Active (DigiKey part status) | 0.00 | 0 | +1 / −0 | — |
| main | C64 | 1u 50V | [ESS105M050AB2AA](https://www.mouser.com/ProductDetail/80-ESS105M050AB2AA) | KEMET | Mouser | 25 616 | no EOL/NRND flag (Mouser product page) | — | — | 2 выв., нет отверстий | — |
| alt | C64 | 1u 50V | [ESS105M050AB2AA](https://www.digikey.com/en/products/detail/kemet/ESS105M050AB2AA/18166678) | KEMET | DigiKey | 14 681 | Active (DigiKey part status) | — | — | 2 выв., нет отверстий | — |

## Световоды над D36, D37 (механика панели)

Решение пользователя 7 ноября 2026 (высоты панели, задача 5f): светодиоды D36 и D37 остаются на плате и не достают до панели. Свет выводят световоды Bivar, 2 шт., вставляются в панель спереди. При панели на 12,0 мм (правило P5) длинный PLP2-350 упёрся бы в светодиоды, поэтому взят короткий PLP2-125 (длина под лицевой стороной .125 дюйма). На плате ничего не меняется.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | LP1, LP2 | light pipe, front panel press-fit, over D36 and D37 | [PLP2-125](https://www.digikey.com/en/products/detail/bivar-inc/PLP2-125/586460) | Bivar | DigiKey | 197 398 | Active (DigiKey part status) | — | — | механика, 2 шт., не на плате | — |
| alt | LP1, LP2 | light pipe, front panel press-fit, over D36 and D37 | [PLP2-125](https://www.mouser.com/ProductDetail/749-PLP2-125) | Bivar | Mouser | 92 636 | no EOL/NRND flag (Mouser product page) | — | — | механика, 2 шт., не на плате | — |

## Стойки панели M3 × 15 мм (механика)

Решение пользователя 7 ноября 2026 (высоты панели, задача 5f, правило P5): 8 стоек Würth 970100321 (WA-SSTII, M3, 10 мм, мама-мама, сталь, под ключ 5,5) держат панель над платой, лицевая сторона на 12,0 мм. Места SO1–SO8 — `panels/standoffs.json`; отверстия M3 в плате добавляет задача 12c.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | SO1, SO2, SO3, SO4, SO5, SO6, SO7, SO8 | M3 hex standoff 10 mm, female-female, steel, 5.5 AF | [970100321](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/970100321/6174761) | Würth Elektronik | DigiKey | 25 860 | Active (DigiKey part status) | — | — | механика, 8 шт., не на плате | — |
| alt | SO1, SO2, SO3, SO4, SO5, SO6, SO7, SO8 | M3 hex standoff 10 mm, female-female, steel, 5.5 AF | [970100321](https://www.mouser.com/ProductDetail/710-970100321) | Würth Elektronik | Mouser | 17 516 | no EOL/NRND flag (Mouser product page) | — | — | механика, 8 шт., не на плате | — |

## Плитка 1U и кабели к synth J7, J8 (задача 7)

Задача 7 (решение пользователя 7 ноября 2026, Дополнение 4): плитка Intellijel 1U `sh101-sw-1u` соединяется с synth Rev-A двумя кабелями 1×8 с шагом 2,54 мм, вывод k к выводу k. На плитке стоят прямые штыревые разъёмы Würth 61300811121 (J1, J2; B.Cu, штыри назад), на synth Rev-A остаются угловые 61300811021 в существующих отверстиях J7 и J8 — плата Rev-A не меняется. Кабели обжимаются вручную: корпуса Amphenol Mini-PV 65039-029LF (4 шт., по два на кабель) и золочёные контакты 47457-000LF (32 шт. + 4 запасных; лужёные 47217-000LF — только запасной вариант) на проводе 26 AWG; готовых F/F-перемычек нет. Провод — плоский 3M 3801/08, 8 жил, шаг 1,27 мм: жилы перед обжимом разделяют и разводят на 2,54 мм; запасной вариант — одиночный Alpha Wire 3049 VI005 (16 отрезков по ~70 мм, всего 1,2 м). Контакт 1 — слева при виде спереди, помечен цветом провода. Кнопки B3F-4050 (7) с колпачками B32-1310 (7), стойки 970070321 (4), винты со стороны платы RM3X4MM 2701 (4), панель к шинам — чёрные ISO 7380 M3 × 6 (4, решение 8 ноября 2026). Чёрные винты лица панели — ISO 7380 M3 × 5, 4 шт., записанное исключение (любой магазин крепежа), см. раздел ниже. Наличие — страницы товаров 8 ноября 2026, винты панели к шинам см. раздел ниже.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | SW8, SW9, SW10, SW11, SW12, SW13, SW14 | tact switch 12 × 12 mm, 7.3 mm plunger, 1.27 N, for cap B32-1310 | [B3F-4050](https://www.digikey.com/en/products/detail/aratas-formerly-omron-components/B3F-4050/95200) | Aratas (Omron) | DigiKey | 19 604 | Active (DigiKey part status) | — | — | механика, 7 шт., не на плате | — |
| alt | SW8, SW9, SW10, SW11, SW12, SW13, SW14 | tact switch 12 × 12 mm, 7.3 mm plunger, 1.27 N, for cap B32-1310 | [B3F-4050](https://www.mouser.com/en/ProductDetail/Aratas/B3F-4050?qs=B3tblJ0Nlt9ObBVoLmesBQ%3D%3D) | Aratas (Omron) | Mouser | 19 485 | no EOL/NRND flag (Mouser product page) | — | — | механика, 7 шт., не на плате | — |
| main | CAP-SW8, CAP-SW9, CAP-SW10, CAP-SW11, CAP-SW12, CAP-SW13, CAP-SW14 | black square cap 12 × 12 × 5.5 mm for B3F-4050 | [B32-1310](https://www.mouser.com/en/ProductDetail/Aratas/B32-1310) | Aratas (Omron) | Mouser | 2 852 | no EOL/NRND flag (Mouser product page) | — | — | механика, 7 шт., не на плате | — |
| alt | CAP-SW8, CAP-SW9, CAP-SW10, CAP-SW11, CAP-SW12, CAP-SW13, CAP-SW14 | black square cap 12 × 12 × 5.5 mm for B3F-4050 | [B32-1310](https://www.digikey.com/en/products/detail/aratas-formerly-omron-components/B32-1310/11535) | Aratas (Omron) | DigiKey | 11 874 | Active (DigiKey part status) | — | — | механика, 7 шт., не на плате | — |
| main | H1, H2, H3, H4 | M3 hex standoff 7 mm, female-female, steel, 5.5 AF | [970070321](https://www.mouser.com/en/ProductDetail/Wurth-Elektronik/970070321) | Würth Elektronik | Mouser | 12 922 | no EOL/NRND flag (Mouser product page) | — | — | механика, 4 шт., не на плате | — |
| main | J1, J2 | header 1x8 2.54 mm, straight, 0.64 mm square pins, 6.0 mm mating | [61300811121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300811121/4846839) | Würth Elektronik | DigiKey | 37 141 | Active (DigiKey part status) | — | — | механика, 2 шт., не на плате | — |
| main | J7, J8 | header 1x8 2.54 mm, right angle, pin 6.0 mm | [61300811021](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300811021/4846838) | Würth Elektronik | DigiKey | 2 052 | Active (DigiKey part status) | — | — | механика, 2 шт., не на плате | — |
| alt | J7, J8 | header 1x8 2.54 mm, right angle, pin 6.0 mm | [61300811021](https://www.mouser.com/ProductDetail/710-61300811021) | Würth Elektronik | Mouser | 3 178 | no EOL/NRND flag (Mouser product page) | — | — | механика, 2 шт., не на плате | — |
| main | HOUSING-J1, HOUSING-J2, HOUSING-J7, HOUSING-J8 | Mini-PV housing 1x8 2.54 mm, keyed latch, 2.55 mm thick | [65039-029LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-029LF/1002650) | Amphenol CS (FCI) | DigiKey | 13 505 | Active (DigiKey part status) | — | — | механика, 4 шт., не на плате | — |
| main | CABLE-A, CABLE-B | Mini-PV socket contact, 22–26 AWG, gold 40 µin | [47457-000LF](https://www.mouser.com/en/ProductDetail/Amphenol-FCI/47457-000LF) | Amphenol CS (FCI) | Mouser | 9 636 | Active (DigiKey part status) | — | — | механика, 36 шт., не на плате | — |
| alt | CABLE-A, CABLE-B | Mini-PV socket contact, 22–26 AWG, tin | [47217-000LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/47217-000LF/1486911) | Amphenol CS (FCI) | DigiKey | 52 345 | Active (DigiKey part status) | — | — | механика, 36 шт., не на плате | — |
| main | CABLE-A, CABLE-B | 26 AWG flat ribbon, 8 conductors, 1.27 mm pitch (1.2 m needed) | [3801/08](https://www.digikey.com/en/products/detail/3m/3801-08/3867687) | 3M | DigiKey | 30 | Active (DigiKey part status) | — | — | механика, 1 шт., не на плате | — |
| alt | CABLE-A, CABLE-B | 26 AWG single wire, violet, 1.3 mm insulation (1.2 m needed) | [3049 VI005](https://www.mouser.com/en/ProductDetail/Alpha-Wire/3049-VI005?qs=ETn8ZDIeaQf%252B%2FYwu6rKsBg%3D%3D) | Alpha Wire | Mouser | 85 | no EOL/NRND flag (Mouser product page) | — | — | механика, 1 шт., не на плате | — |
| main | SCREW-H1, SCREW-H2, SCREW-H3, SCREW-H4 | M3 × 4 pan head Phillips, 18-8 stainless, silicone O-ring | [RM3X4MM-2701](https://www.digikey.com/en/products/detail/apm-hexseal/RM3X4MM-2701/3712298) | APM Hexseal | DigiKey | 34 868 | Active (DigiKey part status) | — | — | механика, 4 шт., не на плате | — |

## STEP-модели

Прямых ссылок на STEP-файлы производителей или дистрибьюторов проверить не удалось: Bourns, C&K и E-Switch отдают модели через страницы продукта, Mouser — через свой ECAD-загрузчик. Поэтому `step_url = none` во всех строках. В `candidates.json` в поле `step_note` записано, где модель есть: для стандартных корпусов (DIP, TO-92, аксиальные R и D, радиальные C, светодиод 2 × 5) — модели стандартной библиотеки KiCad. Для движков, галетников и движковых переключателей модели нужно будет скачать вручную с сайтов производителей.

## Решения для пользователя

1. **Крепёжные выводы движков — решено 6 ноября 2026:** четыре лапки PTA остаются свободными (без GNDPWR, правило R13), у PTL30 лапок нет.
2. **RV22, RV23, RV25 — решено 7 ноября 2026 (Дополнение 2):** PTL30-15O0-105A2, 1 МОм A, ход 30 мм; прежний вариант PTL20-10O0-105B2 (20 мм, линейный) снят вместе с остальными движками 20 мм.
3. **Движки 100 кОм — решено 7 ноября 2026 (Дополнение 2):** PTA3043-2015DPB104 / -2015DPA104 с ходом 30 мм, поставлены по оси и середине корпуса оригинала (R48), а не по выводам (подгонка по выводам дала бы 6.08 мм); медь у выводов подгоняется в задаче 12.
4. **RV9: 8.11 мм — принято 6 ноября 2026** (локальная переделка меди под PTV09A); 7 ноября вал 25 мм: PTV09A-4025F-B104.
5. **S2/S3 — решено 7 ноября 2026 (задача 5g):** Grayhill 56DP30-01-2-AJN (монтажная плоскость 9,58 мм, панель на 12 мм) вместо KC34A30.001NPS (14,2 мм). Выводы на кольце ⌀9,3 лежат в 4,3–6,7 мм от отверстий оригинала, медь подгоняется в задаче 12; при сборке упоры ставят на положения 1–4.
6. **SW4/SW5 и S7 — решено:** 6 ноября 2026 C&K L203011MS02Q (без перекрытия), 7 ноября по высоте панели L203031MS02Q с рычагом 03 (2.33 / 2.29 мм, лапок нет); рычага 02 (правило P5) нет на складе. Запасной L203011MS02Q (рычаг 01) — только как замена при отсутствии на складе.
7. **S6 — решено:** 6 ноября L102011MS02Q, 7 ноября по высоте панели L102021MS02Q (рычаг 02, то же посадочное место; 0.52 мм, 3 из 6 отверстий оригинала).
8. **К сведению, решение не нужно.** Отклонения > 1 мм у R (R168, R179, R187), Q42 и U18 — артефакты автоматического поиска отверстий, проверено на кропах. R167 и R184 из той же строки 220K — тоже артефакт: у них найдено по одному отверстию. Сами детали стандартные.
9. **К сведению: несовпадение числа выводов у остальных групп** (U17 −3, светодиоды −1, C61/C63 +1, R ±1) объясняется неполным автоматическим поиском отверстий, а не деталями. «+1» — детектор нашёл только одно отверстие из двух (C61, C63, R14, R167, R169, R171, R173, R178, R183, R184, R186, R188, R191, R192, R193, R196). «−1» / «−3» — к детали приписаны чужие или ложные отверстия. У U17 на кропе найдены все 14 отверстий DIP-14, ни одно не пропущено. Три лишних: (316,05; 204,63) и (318,64; 204,78) — ложные срабатывания на надписи «IC17», (313,78; 205,59) — отверстие соседней площадки ниже корпуса. Лишнее отверстие у D36 (104,23; 156,61) — от соседа (на кропе не проверялось). У R170, R172, R174, R180, R182, R198 — по одному отверстию соседа.

## Гнёзда control board к synth Rev-A (финальное ревью)

Наличие и цены — страницы DigiKey, 8 ноября 2026. Корпус 8,5 мм (чертёж Sullins 10492), хвост 3,20 × 0,75 × 0,40 мм (диагональ ~0,85 мм) в отверстие 1,0 мм; производитель рекомендует 1,02 ± 0,05 мм. Стек: корпус гнезда 8,5 + пластик штыревой линейки 2,54 = 11,04 мм, значит при зазоре плат 12 мм между корпусами остаётся около 0,96 мм. Глубина контакта в гнезде у Sullins не указана: проверить вхождение штырей synth на образце.

| Вариант | Позиция | Описание | Деталь | Производитель | Дистрибьютор | Наличие | Статус; цена | откл., мм | kicad_rot | Примечание | STEP |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | J2 | female socket 1x05 2.54 mm, straight, 8.5 mm | [PPTC051LFBN-RC](https://www.digikey.com/en/products/detail/sullins-connector-solutions/PPTC051LFBN-RC/807239) | Sullins | DigiKey S6103-ND | 50 121 | Active; $0.44 @1 | — | — | посадка на штыри synth Rev-A | — |
| main | J11 | female socket 1x07 2.54 mm, straight, 8.5 mm | [PPTC071LFBN-RC](https://www.digikey.com/en/products/detail/sullins-connector-solutions/PPTC071LFBN-RC/810146) | Sullins | DigiKey S7005-ND | 1 470 | Active; $0.56 @1 | — | — | посадка на штыри synth Rev-A | — |
| main | J4 | female socket 1x08 2.54 mm, straight, 8.5 mm | [PPTC081LFBN-RC](https://www.digikey.com/en/products/detail/sullins-connector-solutions/PPTC081LFBN-RC/810147) | Sullins | DigiKey S7006-ND | 79 186 | Active; $0.58 @1 | — | — | посадка на штыри synth Rev-A | — |
| main | J5 | female socket 1x09 2.54 mm, straight, 8.5 mm | [PPTC091LFBN-RC](https://www.digikey.com/en/products/detail/sullins-connector-solutions/PPTC091LFBN-RC/810148) | Sullins | DigiKey S7007-ND | 3 342 | Active; $0.69 @1 | — | — | посадка на штыри synth Rev-A | — |
| main | J6 | female socket 1x10 2.54 mm, straight, 8.5 mm | [PPTC101LFBN-RC](https://www.digikey.com/en/products/detail/sullins-connector-solutions/PPTC101LFBN-RC/810149) | Sullins | DigiKey S7008-ND | 26 108 | Active; $0.64 @1 | — | — | посадка на штыри synth Rev-A | — |
| main | J1 | female socket 1x12 2.54 mm, straight, 8.5 mm | [PPTC121LFBN-RC](https://www.digikey.com/en/products/detail/sullins-connector-solutions/PPTC121LFBN-RC/807231) | Sullins | DigiKey S6100-ND | 18 455 | Active; $0.75 @1 | — | — | посадка на штыри synth Rev-A | — |

## Стойки synth–control M3 × 12 мм (механика)

Решение пользователя 7 ноября 2026: 7 стоек Würth 970120321 (WA-SSTII, M3, 12 мм, мама-мама, сталь, под ключ 5,5) между synth и control board в отверстиях H1–H7. Крепёж: 14 винтов M3 × 6, pan head (APM Hexseal RM3X6MM 2701, строка «Винты M3 × 6 мм» ниже), по одному с каждой стороны каждой стойки, под них 14 нейлоновых шайб MFW030A (строка «Нейлоновые шайбы M3» ниже).

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | H1, H2, H3, H4, H5, H6, H7 | M3 hex standoff 12 mm, female-female, steel, 5.5 AF | [970120321](https://www.digikey.com/en/products/result?keywords=732-10553-ND) | Würth Elektronik | DigiKey | 1 119 | Active (DigiKey part status); $0.45 @1 | — | — | механика, 7 шт., не на плате | — |
| alt | H1, H2, H3, H4, H5, H6, H7 | M3 hex standoff 12 mm, female-female, steel, 5.5 AF | [970120321](https://www.mouser.com/ProductDetail/710-970120321) | Würth Elektronik | Mouser | 3 656 | no EOL/NRND flag (Mouser product page); $0.44 @1 | — | — | механика, 7 шт., не на плате | — |

## Винты M3 × 6 мм платы и стоек (механика)

Решение пользователя 7 ноября 2026: со стороны платы 22 винта M3 × 6, заказ 25 шт. (3 запасных). H1–H7 — по одному винту с каждой стороны каждой стойки, 14 шт.; SO1–SO8 — по одному со стороны control board, 8 шт. Взят APM Hexseal RM3X6MM 2701 — панельная головка Phillips, 18-8 нержавеющая сталь, силиконовое O-кольцо (seal screw); номера дистрибьюторов: Mouser 608-RM3X6MM2701, DigiKey 335-1156-ND. Это тот же винт, что у винтов панельных рельсов корпуса (`mechanical/case/parts.json` → `screws.m3_panel`). Наличие и цены — страницы товаров 7 ноября 2026; запасная строка — та же деталь у второго дистрибьютора.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | H1, H2, H3, H4, H5, H6, H7 (обе стороны), SO1, SO2, SO3, SO4, SO5, SO6, SO7, SO8 (сторона control board) | M3 × 6 pan head Phillips, 18-8 stainless, silicone O-ring | [RM3X6MM 2701](https://www.mouser.com/ProductDetail/APM-HEXSEAL/RM3X6MM-2701) | APM Hexseal | Mouser | 19 951 | no EOL/NRND flag (Mouser product page); $0.404 @25 | — | — | механика, 22 шт. + 3 запасных, не на плате | — |
| alt | H1, H2, H3, H4, H5, H6, H7 (обе стороны), SO1, SO2, SO3, SO4, SO5, SO6, SO7, SO8 (сторона control board) | M3 × 6 pan head Phillips, 18-8 stainless, silicone O-ring | [RM3X6MM 2701](https://www.digikey.com/en/products/detail/apm-hexseal/RM3X6MM-2701/612968) | APM Hexseal | DigiKey | 57 954 | Active (DigiKey part status); $0.4316 @25 | — | — | механика, 22 шт. + 3 запасных, не на плате | — |

## Нейлоновые шайбы M3 под винты H1–H7 (механика)

Решение пользователя 7 ноября 2026: под каждый из 14 винтов H1–H7 — нейлоновая шайба M3, всего 14 шт., заказ 20 шт. (6 запасных). Essentra MFW030A, 3,2 × 7 × 0,5 мм, натуральный нейлон; номера дистрибьюторов: Mouser 144-MFW030A, DigiKey RPC1552-ND. Наличие и цены — страницы товаров 7 ноября 2026, запасная строка — та же деталь у второго дистрибьютора.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | H1, H2, H3, H4, H5, H6, H7 | M3 nylon flat washer, 3.2 × 7 × 0.5 mm | [MFW030A](https://www.mouser.com/en/ProductDetail/Essentra/MFW030A?qs=PzGy0jfpSMu%2FnObaQQ4o4A%3D%3D) | Essentra | Mouser | 62 083 | no EOL/NRND flag (Mouser product page); $0.061 @10 (20 шт. = $1.22) | — | — | механика, 14 шт. + 6 запасных, не на плате | — |
| alt | H1, H2, H3, H4, H5, H6, H7 | M3 nylon flat washer, 3.2 × 7 × 0.5 mm | [MFW030A](https://www.digikey.com/en/products/detail/essentra-components/MFW030A/4105389) | Essentra | DigiKey | 133 507 | Active (DigiKey part status); $0.072 @10 (20 шт. = $1.44) | — | — | механика, 14 шт. + 6 запасных, не на плате | — |

## Винты лицевой стороны панели SO1–SO8 (механика)

Решение пользователя 7 ноября 2026: на лицевой стороне панели в SO1–SO8 — 8 чёрных винтов ISO 7380 M3 × 6 с шестигранным углублением (button head), заказ 10 шт. (2 запасных). У Mouser, DigiKey и LCSC чёрных ISO 7380 M3 × 6 на складе нет (проверка 7 ноября 2026), поэтому их покупают в любом магазине крепежа — это исключение из правила, решение пользователя 7 ноября 2026. MPN не выбран.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | SO1, SO2, SO3, SO4, SO5, SO6, SO7, SO8 (лицевая сторона) | M3 × 6 button head hex socket (ISO 7380), чёрная сталь | — | — | любой магазин крепежа | не проверено | исключение из правила, решение пользователя 7 ноября 2026 | — | — | механика, 8 шт. + 2 запасных, не на плате | — |

## Колпачки движков RV10–RV25 (механика панели, печать JLC3DP)

Решение пользователя 7 ноября 2026 (Дополнение 2 спецификации панели, правила P9–P12): все 16 колпачков печатаются по одному образцу. Это исключение из правила «только Mouser, DigiKey или LCSC». Снаружи колпачок в габарите Davies 1300-F (16 вдоль хода × 10 × 11 мм) с полным средним гребнем 9,2 мм и риской поперёк хода. Внутри два гнезда: под лезвие PTA3043 DP и под рычаг PTL30. Зазор над панелью 1,0 мм, верх всех колпачков на одной высоте. Модель, STL и порядок заказа, окраски риски и пробы посадки — `panels/caps-3dp/README.md`; данные — `panels/knobs.json`. Заказ — в одном заказе с запасными и пробными колпачками (тугие и свободные рёбра). Davies 1300-F / 1300-A остаются записанной заменой (поле `fallback` в `knobs.json`).

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | колпачки RV10–RV21, RV24 | slider cap, bore for the PTA3043 DP blade, rib gap 0.75 | SH101-CAP-PTA (`panels/caps-3dp/SH101_cap_PTA.stl`) | печать, MJF PA11-HP, чёрный | [JLC3DP](https://jlc3dp.com/help/article/pa11-hp-nylon) | под заказ | от $1.00 за деталь (страница материала, 2026-11-07) | — | — | механика, 13 + 1 запасной, не на плате | — |
| test | — | пробные PTA: рёбра 0.60 (1 точка) и 0.90 (2 точки) | `SH101_cap_PTA_tight.stl`, `SH101_cap_PTA_loose.stl` | печать, MJF PA11-HP, чёрный | JLC3DP | под заказ | — | — | — | механика, 1 + 1 | — |
| main | колпачки RV22, RV23, RV25 | slider cap, bore for the PTL30 lever, rib gap 1.90 | SH101-CAP-PTL30 (`panels/caps-3dp/SH101_cap_PTL30.stl`) | печать, MJF PA11-HP, чёрный | [JLC3DP](https://jlc3dp.com/help/article/pa11-hp-nylon) | под заказ | от $1.00 за деталь (страница материала, 2026-11-07) | — | — | механика, 3 + 1 запасной, не на плате | — |
| test | — | пробные PTL30: рёбра 1.75 (1 точка) и 2.05 (2 точки) | `SH101_cap_PTL30_tight.stl`, `SH101_cap_PTL30_loose.stl` | печать, MJF PA11-HP, чёрный | JLC3DP | под заказ | — | — | — | механика, 1 + 1 | — |
| fallback | колпачки RV10–RV21, RV24 | slider cap, molded slot 3.8 × 1.6 | [1300-F](https://www.digikey.com/en/products/detail/davies-molding-llc/1300-F/7908417) | Davies Molding | DigiKey | 477 | 2026-11-07 | — | — | механика, 13 шт. | — |
| fallback | колпачки RV22, RV23, RV25 | slider cap, shaft 6 × 2.2 (line along the travel) | [1300-A](https://www.digikey.com/en/products/detail/davies-molding-llc/1300-A/7908412) | Davies Molding | DigiKey | 68 | 2026-11-07 | — | — | механика, 3 шт. | — |

Доставка колпачков в Израиль отдельно: FedEx около $28,40, 6–9 рабочих дней (2026-11-07), без пошлин и НДС. Ничего не заказано: загрузку и заказ делает пользователь.

## Винты лицевой стороны панели плитки 1U (механика)

Решение пользователя 8 ноября 2026 (спецификация 1U, раздел «Крепёж»): на лицевой стороне панели плитки в стойки H1–H4 — 4 чёрных винта ISO 7380 **M3 × 5** с шестигранным углублением (button head). Это **M3 × 5, а не M3 × 6**, как у панели 3U: лицевой винт входит в стойку на 3,4 мм, задний на 2,4 мм, между ними остаётся 1,2 мм; при M3 × 6 зазор был бы 0,2 мм при допуске винта. Чёрные ISO 7380 M3 × 5 на Mouser, DigiKey и LCSC не выбирались: это записанное исключение из правила, винты покупают в любом магазине крепежа (решение пользователя 8 ноября 2026). MPN не выбран, наличие отдельно не проверялось.

| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | kicad_rot | +лишн / −недост. | лапки, мм |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main | H1, H2, H3, H4 (лицевая сторона плитки) | M3 × 5 button head hex socket (ISO 7380), чёрная сталь | — | — | любой магазин крепежа | не проверено | исключение из правила, решение пользователя 8 ноября 2026 | — | — | механика, 4 шт., не на плате | — |
| main | панель 1U, 4 отверстия на шины | M3 × 6 button head hex socket (ISO 7380), чёрная сталь | — | — | любой магазин крепежа | не проверено | исключение из правила, решение пользователя 8 ноября 2026 (рельсовые винты чёрные) | — | — | механика, 4 шт., не на плате | — |

## Питание и плата 1U — дополнение 9 ноября 2026

Сформировано `tools/make_bom.py` по `netlist.components` обеих схем и `mechanical/power/cables.json`. Дополнительная таблица заказа: `power-bom.csv` (количество, MPN, изготовитель, поставщик/PN, склад, цена, ссылка). Старая таблица `bom.csv` относится к прежним разделам. Снимки наличия сохранены из исходных файлов; нового чтения страниц не было. Цены в USD за указанное количество, не сумма строки. «Не проверено» и «не прочитана» означают открытый подбор, а не нулевой остаток.

Гнездо адаптера FC681473 уже учтено в `mechanical/case/bom.md`; здесь повторно не заказывать. LM337 остаётся запасным вариантом и в закупку не входит.

| Узел | Позиции | Номинал / описание | Кол-во | MPN | Производитель | Дистрибьютор | PN дистрибьютора | Склад | Цена USD / кол-во | Источник |
|---|---|---|---:|---|---|---|---|---|---|---|
| sh101-power | C_9 | 10u | 1 | [C3225X7R1H106K250AC](https://www.mouser.com/en/ProductDetail/TDK/C3225X7R1H106K250AC?qs=P1JMDcb91o63VE%252BNwtSqAw%3D%3D) | TDK | Mouser | 810-C3225X7R1H106250 | 118325 | 1.02 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | C_12S1 | 10u | 1 | [C3225X7R1H106K250AC](https://www.mouser.com/en/ProductDetail/TDK/C3225X7R1H106K250AC?qs=P1JMDcb91o63VE%252BNwtSqAw%3D%3D) | TDK | Mouser | 810-C3225X7R1H106250 | 118325 | 1.02 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | C_IN1 | 100u | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-power | C_LCM1 | 10u | 1 | [C3225X7R1H106K250AC](https://www.mouser.com/en/ProductDetail/TDK/C3225X7R1H106K250AC?qs=P1JMDcb91o63VE%252BNwtSqAw%3D%3D) | TDK | Mouser | 810-C3225X7R1H106250 | 118325 | 1.02 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | C_LCP1 | 10u | 1 | [C3225X7R1H106K250AC](https://www.mouser.com/en/ProductDetail/TDK/C3225X7R1H106K250AC?qs=P1JMDcb91o63VE%252BNwtSqAw%3D%3D) | TDK | Mouser | 810-C3225X7R1H106250 | 118325 | 1.02 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | C_NR1 | 10n | 1 | [C1608X7R1H103K080AA](https://www.digikey.com/en/products/detail/tdk/C1608X7R1H103K080AA/513809) | TDK | DigiKey | 445-1311-1-ND | 520492 | 0.1 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | C_TPSO1 | 10u | 1 | [C3225X7R1H106K250AC](https://www.mouser.com/en/ProductDetail/TDK/C3225X7R1H106K250AC?qs=P1JMDcb91o63VE%252BNwtSqAw%3D%3D) | TDK | Mouser | 810-C3225X7R1H106250 | 118325 | 1.02 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | D_REV1 | 1N5819 | 1 | [1N5819-TP](https://www.digikey.com/en/products/detail/mcc-micro-commercial-components/1N5819-TP/950396) | MCC | DigiKey | 1N5819-TPCT-ND | 9378 | 0.31 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | D_S9 | 1N5819 | 1 | [1N5819-TP](https://www.digikey.com/en/products/detail/mcc-micro-commercial-components/1N5819-TP/950396) | MCC | DigiKey | 1N5819-TPCT-ND | 9378 | 0.31 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | D_SM1 | 1N5819 | 1 | [1N5819-TP](https://www.digikey.com/en/products/detail/mcc-micro-commercial-components/1N5819-TP/950396) | MCC | DigiKey | 1N5819-TPCT-ND | 9378 | 0.31 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | D_SP1 | 1N5819 | 1 | [1N5819-TP](https://www.digikey.com/en/products/detail/mcc-micro-commercial-components/1N5819-TP/950396) | MCC | DigiKey | 1N5819-TPCT-ND | 9378 | 0.31 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | D_TVS9 | SMAJ11A | 1 | [SMAJ11A](https://www.digikey.com/en/products/detail/littelfuse-inc/SMAJ11A/762268) | Littelfuse | DigiKey | SMAJ11ALFCT-ND | 33228 | 0.48 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | D_TVSM1 | SMAJ13A | 1 | [SMAJ13A](https://www.lcsc.com/search?q=SMAJ13A) | Littelfuse | LCSC | C148214 | 9115 | 0.1352 / 5 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | D_TVSP1 | SMAJ18A | 1 | [SMAJ18A](https://www.lcsc.com/search?q=SMAJ18A) | Littelfuse | LCSC | C148219 | 9385 | 0.1146 / 5 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | F_9 | MF-R005 | 1 | [MF-R005-2](https://www.lcsc.com/search?q=MF-R005) | Bourns | LCSC | C913267 | 51 | 1.0235 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | F_IN1 | MF-R050 | 1 | [MF-R050](https://www.lcsc.com/product-detail/C208476.html) | Bourns | LCSC | C208476 | 4335 | 0.1325 / 5 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | F_RAWM1 | MF-R005 | 1 | [MF-R005-2](https://www.lcsc.com/search?q=MF-R005) | Bourns | LCSC | C913267 | 51 | 1.0235 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | F_RAWP1 | MF-R010 | 1 | [MF-R010](https://www.lcsc.com/product-detail/C89660.html) | Bourns | LCSC | C89660 | 2345 | 0.1317 / 5 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | J_9V1 | Conn_1x2 | 1 | [61300211121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300211121/4846823) | Würth Elektronik | DigiKey | 732-5315-ND | 393331 | 0.13 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | J_12V1 | Conn_1x2 | 1 | [61300211121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300211121/4846823) | Würth Elektronik | DigiKey | 732-5315-ND | 393331 | 0.13 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | J_OP1 | Conn_1x2 | 1 | [61300211121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300211121/4846823) | Würth Elektronik | DigiKey | 732-5315-ND | 393331 | 0.13 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | J_POWER1 | Conn_1x2 | 1 | [61300211121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300211121/4846823) | Würth Elektronik | DigiKey | 732-5315-ND | 393331 | 0.13 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | J_RAW1 | Conn_1x3 | 1 | [61300311121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300311121/4846825) | Würth Elektronik | DigiKey | 732-5316-ND | 206361 | 0.13 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | L_M1 | 100u | 1 | [RLB0914-101KL](https://www.digikey.com/en/products/detail/bourns-inc/RLB0914-101KL/2352772) | Bourns | DigiKey | RLB0914-101KL-ND | 6680 | 0.38 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | L_P1 | 100u | 1 | [RLB0914-101KL](https://www.digikey.com/en/products/detail/bourns-inc/RLB0914-101KL/2352772) | Bourns | DigiKey | RLB0914-101KL-ND | 6680 | 0.38 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | M1 | MEE1S1212SC | 1 | [MEE1S1212SC](https://www.digikey.com/en/products/detail/murata-power-solutions-inc/MEE1S1212SC/3511375) | Murata | DigiKey | 811-2761-ND | 568 | 5.63 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | M2 | MEE1S1212SC | 1 | [MEE1S1212SC](https://www.digikey.com/en/products/detail/murata-power-solutions-inc/MEE1S1212SC/3511375) | Murata | DigiKey | 811-2761-ND | 568 | 5.63 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | RV_RAW1 | 200 | 1 | [3362P-1-201LF](https://www.digikey.com/en/products/detail/bourns-inc/3362P-1-201LF/1088415) | Bourns | DigiKey | 3362P-201LF-ND | 1177 | 1.37 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | R_9BOT1 | 1.5k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-power | R_9TOP1 | 240 | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-power | R_PRE1 | 1.4k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-power | R_RAWFIX1 | 3.01k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-power | R_RAWTOP1 | 240 | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-power | R_TPSBOT1 | 10k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-power | R_TPSTOP1 | 75k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-power | U_9 | LM317 | 1 | [LM317T](https://www.digikey.com/en/products/detail/stmicroelectronics/LM317T/591677) | STMicroelectronics | DigiKey | 497-1575-5-ND | 103657 | 1.07 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | U_RAWM1 | TPS7A3001 | 1 | [TPS7A3001DGNR](https://www.lcsc.com/product-detail/C33835.html) | Texas Instruments | LCSC | C33835 | 5691 | 2.0292 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-power | U_RAWP1 | LM317 | 1 | [LM317T](https://www.digikey.com/en/products/detail/stmicroelectronics/LM317T/591677) | STMicroelectronics | DigiKey | 497-1575-5-ND | 103657 | 1.07 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | C10 | 680n | 1 | [MKS2C036801E00JSSD](https://www.mouser.com/en/ProductDetail/WIMA/MKS2C036801E00JSSD?qs=ISKKXg98%252B1ltx3FXNsH09A%3D%3D) | WIMA | Mouser | 505-MKS20.68/63/5 | 15191 | 0.87 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | C11 | 4.7n | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | C12 | 1n | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | C13 | 10u | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | C14 | 47u | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | C_15 | 10u | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | C_15IN1 | 330n | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | C_AUD1 | 2.2u | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | C_U1M1 | 100n | 1 | [C0805C104K5RACTU](https://www.digikey.com/en/products/detail/kemet/C0805C104K5RACTU/411169) | KEMET | DigiKey | 399-C0805C104K5RACTUCT-ND | 7076881 | 0.18 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | C_U1P1 | 100n | 1 | [C0805C104K5RACTU](https://www.digikey.com/en/products/detail/kemet/C0805C104K5RACTU/411169) | KEMET | DigiKey | 399-C0805C104K5RACTUCT-ND | 7076881 | 0.18 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | D1 | 1N4148 | 1 | [1N4148TR](https://www.digikey.com/en/products/detail/onsemi/1N4148TR/458811) | onsemi | DigiKey | не прочитан | 817540 | не прочитана / 1 | mechanical/roland-copper/candidates.json и bom.md; 2026-11-06 |
| sh101-io-1u | D2 | 1N4148 | 1 | [1N4148TR](https://www.digikey.com/en/products/detail/onsemi/1N4148TR/458811) | onsemi | DigiKey | не прочитан | 817540 | не прочитана / 1 | mechanical/roland-copper/candidates.json и bom.md; 2026-11-06 |
| sh101-io-1u | D3 | 1N4148 | 1 | [1N4148TR](https://www.digikey.com/en/products/detail/onsemi/1N4148TR/458811) | onsemi | DigiKey | не прочитан | 817540 | не прочитана / 1 | mechanical/roland-copper/candidates.json и bom.md; 2026-11-06 |
| sh101-io-1u | D4 | 1N4148 | 1 | [1N4148TR](https://www.digikey.com/en/products/detail/onsemi/1N4148TR/458811) | onsemi | DigiKey | не прочитан | 817540 | не прочитана / 1 | mechanical/roland-copper/candidates.json и bom.md; 2026-11-06 |
| sh101-io-1u | D5 | 1N4148 | 1 | [1N4148TR](https://www.digikey.com/en/products/detail/onsemi/1N4148TR/458811) | onsemi | DigiKey | не прочитан | 817540 | не прочитана / 1 | mechanical/roland-copper/candidates.json и bom.md; 2026-11-06 |
| sh101-io-1u | J_CLKIN1 | FC681375V | 1 | [FC681375V](https://www.digikey.com/en/products/detail/cliff-electronic-components-ltd/FC681375V/21264760) | CLIFF | DigiKey | 4654-FC681375V-ND | 122 | 2.21 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_CVIN1 | FC681375V | 1 | [FC681375V](https://www.digikey.com/en/products/detail/cliff-electronic-components-ltd/FC681375V/21264760) | CLIFF | DigiKey | 4654-FC681375V-ND | 122 | 2.21 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_CVOUT1 | FC681375V | 1 | [FC681375V](https://www.digikey.com/en/products/detail/cliff-electronic-components-ltd/FC681375V/21264760) | CLIFF | DigiKey | 4654-FC681375V-ND | 122 | 2.21 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_GATEIN1 | FC681375V | 1 | [FC681375V](https://www.digikey.com/en/products/detail/cliff-electronic-components-ltd/FC681375V/21264760) | CLIFF | DigiKey | 4654-FC681375V-ND | 122 | 2.21 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_GATEOUT1 | FC681375V | 1 | [FC681375V](https://www.digikey.com/en/products/detail/cliff-electronic-components-ltd/FC681375V/21264760) | CLIFF | DigiKey | 4654-FC681375V-ND | 122 | 2.21 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_HOLD1 | FC681375V | 1 | [FC681375V](https://www.digikey.com/en/products/detail/cliff-electronic-components-ltd/FC681375V/21264760) | CLIFF | DigiKey | 4654-FC681375V-ND | 122 | 2.21 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_J4 | Conn_1x4 | 1 | [61300411121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300411121/4846827) | Würth Elektronik | DigiKey | 732-5317-ND | 121776 | 0.18 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_J6 | Conn_1x2 | 1 | [61300211121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300211121/4846823) | Würth Elektronik | DigiKey | 732-5315-ND | 393331 | 0.13 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_J10 | Conn_1x5 | 1 | [61300511121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300511121/4846831) | Würth Elektronik | DigiKey | 732-5318-ND | 43741 | 0.25 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_J13 | Conn_1x10 | 1 | [61301011121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61301011121/2508439) | Würth Elektronik | DigiKey | 732-2670-ND | 4940 | 0.9 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_J14 | Conn_1x8 | 1 | [61300811121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300811121/4846839) | Würth Elektronik | DigiKey | 732-5321-ND | 37141 | 0.38 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_OP1 | Conn_1x2 | 1 | [61300211121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300211121/4846823) | Würth Elektronik | DigiKey | 732-5315-ND | 393331 | 0.13 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_OUT1 | FC681375V | 1 | [FC681375V](https://www.digikey.com/en/products/detail/cliff-electronic-components-ltd/FC681375V/21264760) | CLIFF | DigiKey | 4654-FC681375V-ND | 122 | 2.21 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | J_POWER1 | Conn_1x2 | 1 | [61300211121](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61300211121/4846823) | Würth Elektronik | DigiKey | 732-5315-ND | 393331 | 0.13 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | Q_TR1 | 2SK208-GR | 1 | [2SK208-GR](https://www.mouser.com/ProductDetail/Toshiba/2SK208-GRTE85LF) | Toshiba | Mouser | 2SK208-GR(TE85L,F) | 11340 | 0.66 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | Q_TR4 | 2SA1015 | 1 | [2SA1015(RANGE:200-400)](https://www.lcsc.com/product-detail/C168617.html) | JSCJ | LCSC | не прочитан | 7960 | не прочитана / 1 | mechanical/roland-copper/candidates.json и bom.md; 2026-11-06 |
| sh101-io-1u | Q_TR5 | 2SC1815 | 1 | [2SC1815(RANGE:200-400)](https://www.lcsc.com/product-detail/C23895.html) | JSCJ | LCSC | не прочитан | 4860 | не прочитана / 1 | mechanical/roland-copper/candidates.json и bom.md; 2026-11-06 |
| sh101-io-1u | Q_TR7 | 2SC1815 | 1 | [2SC1815(RANGE:200-400)](https://www.lcsc.com/product-detail/C23895.html) | JSCJ | LCSC | не прочитан | 4860 | не прочитана / 1 | mechanical/roland-copper/candidates.json и bom.md; 2026-11-06 |
| sh101-io-1u | Q_TR8 | 2SA1015 | 1 | [2SA1015(RANGE:200-400)](https://www.lcsc.com/product-detail/C168617.html) | JSCJ | LCSC | не прочитан | 7960 | не прочитана / 1 | mechanical/roland-copper/candidates.json и bom.md; 2026-11-06 |
| sh101-io-1u | R14 | 100k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R15 | 47k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R16 | 220k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R17 | 1M | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R18 | 22k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R19 | 100k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R23 | 100k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R24 | 220k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R28 | 1k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R29 | 2.2k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R30 | 100k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R35 | 47k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R36 | 220k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R37 | 10k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | RV_PORT1 | 1M | 1 | [PTV09A-4025F-A105](https://www.digikey.com/en/products/detail/bourns-inc/PTV09A-4025F-A105/3820576) | Bourns | DigiKey | 118-PTV09A-4025F-A105-ND | 1091 | 1.2 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | RV_VOL1 | 100k | 1 | [PTV09A-4030F-A104](https://www.digikey.com/en/products/result?keywords=PTV09A-4030F-A104) | Bourns | DigiKey | не прочитан | 176 | 1.17 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | R_MODFB1 | 100k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R_MODIN1 | 150k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | R_MODP1 | 100k | 1 | не выбран | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Схема: MPN отсутствует; подбор и наличие не проверены |
| sh101-io-1u | S_PORT1 | L203031MS02Q | 1 | [L203031MS02Q](https://www.mouser.com/en/ProductDetail/611-L203031MS02Q) | C&K | Mouser | 611-L203031MS02Q | 699 | 5.6 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | S_POWER1 | L102021MS02Q | 1 | [L102021MS02Q](https://www.digikey.com/en/products/detail/c-k/L102021MS02Q/3753567) | C&K | DigiKey | CKN11171-ND | 1157 | 4.16 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | U1 | TL074CN | 1 | [TL074CN](https://www.lcsc.com/product-detail/C133542.html) | Texas Instruments | LCSC | C133542 | 1855 | 0.6475 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| sh101-io-1u | U_P15 | 78L15 | 1 | [UA78L15ACLP](https://www.digikey.com/en/products/detail/texas-instruments/UA78L15ACLP/382185) | Texas Instruments | DigiKey | 296-11133-ND | 1731 | 1.92 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 1 / from | Корпус Mini-PV | 1 | [65039-029LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-029LF/1002650) | Amphenol FCI | DigiKey | not read | 13505 | 0.5 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 1 / to | Корпус Mini-PV | 1 | [65039-029LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-029LF/1002650) | Amphenol FCI | DigiKey | not read | 13505 | 0.5 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 1 | Обжимной контакт Mini-PV | 8 | 47457-000LF | Amphenol FCI | DigiKey | не прочитан | 16073 | 0.74 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 1 | Провод 26 AWG: 4 × 375 мм | 1.5 | 26 AWG | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено |
| Кабели | Сигнал 2 / from | Корпус Mini-PV | 1 | [65039-032LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-032LF/1002653) | Amphenol FCI | DigiKey | 609-2338-ND | 11442 | 1.11 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 2 / to | Корпус Mini-PV | 1 | [65039-032LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-032LF/1002653) | Amphenol FCI | DigiKey | 609-2338-ND | 11442 | 1.11 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 2 | Обжимной контакт Mini-PV | 10 | 47457-000LF | Amphenol FCI | DigiKey | не прочитан | 16073 | 0.74 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 2 | Провод 26 AWG: 5 × 325 мм | 1.625 | 26 AWG | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено |
| Кабели | Сигнал 3 / from | Корпус Mini-PV | 1 | [65039-033LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-033LF/1002654) | Amphenol FCI | DigiKey | 609-2339-ND | 14172 | 0.89 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 3 / to | Корпус Mini-PV | 1 | [65039-033LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-033LF/1002654) | Amphenol FCI | DigiKey | 609-2339-ND | 14172 | 0.89 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 3 | Обжимной контакт Mini-PV | 8 | 47457-000LF | Amphenol FCI | DigiKey | не прочитан | 16073 | 0.74 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 3 | Провод 26 AWG: 4 × 175 мм | 0.7 | 26 AWG | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено |
| Кабели | Сигнал 4 / from | Корпус Mini-PV | 1 | [65039-035LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-035LF/1002656) | Amphenol FCI | DigiKey | 609-2341-ND | 13398 | 0.8 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 4 / to | Корпус Mini-PV | 1 | [65039-035LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-035LF/1002656) | Amphenol FCI | DigiKey | 609-2341-ND | 13398 | 0.8 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 4 | Обжимной контакт Mini-PV | 2 | 47457-000LF | Amphenol FCI | DigiKey | не прочитан | 16073 | 0.74 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 4 | Провод 26 AWG: 1 × 175 мм | 0.175 | 26 AWG | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено |
| Кабели | Сигнал 5 / from | Корпус Mini-PV | 1 | [65039-027LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-027LF/1002648) | Amphenol FCI | DigiKey | not read | 1228 | 1.5 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 5 / to | Корпус Mini-PV | 1 | [65039-027LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-027LF/1002648) | Amphenol FCI | DigiKey | not read | 1228 | 1.5 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 5 | Обжимной контакт Mini-PV | 20 | 47457-000LF | Amphenol FCI | DigiKey | не прочитан | 16073 | 0.74 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сигнал 5 | Провод 26 AWG: 10 × 400 мм | 4.0 | 26 AWG | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено |
| Кабели | +9 В / from | Корпус Mini-PV | 1 | [65039-035LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-035LF/1002656) | Amphenol FCI | DigiKey | 609-2341-ND | 13398 | 0.8 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | +9 В / to | Корпус Mini-PV | 1 | [65039-035LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-035LF/1002656) | Amphenol FCI | DigiKey | 609-2341-ND | 13398 | 0.8 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | +9 В | Обжимной контакт Mini-PV | 2 | 47457-000LF | Amphenol FCI | DigiKey | не прочитан | 16073 | 0.74 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | +9 В | Провод 26 AWG: 1 × 250 мм | 0.25 | 26 AWG | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено |
| Кабели | Сырые шины / from | Корпус Mini-PV | 1 | [65039-034LF](https://www.lcsc.com/product-detail/C168664.html) | Amphenol FCI | LCSC | C168664 | 129 | 1.1381 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сырые шины | Обжимной контакт Mini-PV | 3 | 47457-000LF | Amphenol FCI | DigiKey | не прочитан | 16073 | 0.74 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Сырые шины | Провод 26 AWG: 3 × 325 мм | 0.975 | 26 AWG | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено |
| Кабели | Питание ОУ / from | Корпус Mini-PV | 1 | [65039-035LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-035LF/1002656) | Amphenol FCI | DigiKey | 609-2341-ND | 13398 | 0.8 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Питание ОУ / to | Корпус Mini-PV | 1 | [65039-035LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-035LF/1002656) | Amphenol FCI | DigiKey | 609-2341-ND | 13398 | 0.8 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Питание ОУ | Обжимной контакт Mini-PV | 4 | 47457-000LF | Amphenol FCI | DigiKey | не прочитан | 16073 | 0.74 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Питание ОУ | Провод 26 AWG: 2 × 200 мм | 0.4 | 26 AWG | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено |
| Кабели | POWER / from | Корпус Mini-PV | 1 | [65039-035LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-035LF/1002656) | Amphenol FCI | DigiKey | 609-2341-ND | 13398 | 0.8 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | POWER / to | Корпус Mini-PV | 1 | [65039-035LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-035LF/1002656) | Amphenol FCI | DigiKey | 609-2341-ND | 13398 | 0.8 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | POWER | Обжимной контакт Mini-PV | 4 | 47457-000LF | Amphenol FCI | DigiKey | не прочитан | 16073 | 0.74 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | POWER | Провод 26 AWG: 2 × 200 мм | 0.4 | 26 AWG | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено |
| Кабели | Адаптер / to | Корпус Mini-PV | 1 | [65039-035LF](https://www.digikey.com/en/products/detail/amphenol-cs-fci/65039-035LF/1002656) | Amphenol FCI | DigiKey | 609-2341-ND | 13398 | 0.8 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Адаптер | Обжимной контакт Mini-PV | 2 | 47457-000LF | Amphenol FCI | DigiKey | не прочитан | 16073 | 0.74 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Кабели | Адаптер | Провод 26 AWG: 2 × 175 мм | 0.35 | 26 AWG | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено |
| Внешнее питание | Адаптер | 12 В, 1,5 А, плюс в центре | 1 | [GST18A12-P1J](https://www.digikey.com/en/products/detail/mean-well-usa-inc/GST18A12-P1J/7703607) | Mean Well | DigiKey | 1866-2052-ND | 3857 | 14.1 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Внешнее питание | Сетевой шнур | SI-32 → C13 | 1 | 398001-01 | Qualtek | DigiKey | Q421-ND | 596 | 11.77 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Механика 1U | RV_VOL1, RV_PORT1 | Ручки; зазор 0,7 мм | 2 | [OEJL-50-4-7](https://www.digikey.com/en/products/detail/kilo-international/OEJL-50-4-7/710650) | Kilo International | DigiKey | 226-4092-ND | 1266 | не прочитана / 1 | panels/knobs.md; страница товара прочитана 7 ноября 2026 |
| Механика 1U | H1 | Стойка M3, 13,0 мм | 1 | [970130321](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/970130321/6174779) | Wurth | DigiKey | 732-10559-ND | 9621 | 0.45 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Механика 1U | H1, сторона платы | Нейлоновая шайба M3, 0,51 мм | 1 | [MFW030A](https://www.digikey.com/en/products/detail/essentra-components/MFW030A/4105389) | Essentra | DigiKey | MFW030A | 133507 | 0.1 / 1 | mechanical/power/parts.json; снимок 8–9 ноября 2026 |
| Механика 1U | H1, лицевая сторона и 6 отверстий к шинам | Чёрный винт ISO 7380 M3×6 | 7 | ISO 7380 M3×6 | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Решение пользователя: любой магазин крепежа; MPN и наличие не проверены |
| Механика 1U | H1, сторона платы | Винт M3×6 | 1 | M3×6 | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Отдельный винт с обратной стороны стойки; наличие не проверено |
| Монтаж | C1/C8 | Стяжка разгрузки проводов | 1 | стяжка | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Спецификация, ручной монтаж; размер по месту; наличие не проверено |
| Монтаж | J15.1–2, J15.5–6 | Две паяные перемычки | 2 | перемычка | не выбран | не выбран | не прочитан | не проверено | не прочитана / 1 | Спецификация; отрезки монтажного провода по месту, наличие не проверено |

### Сводка кабельных материалов

| Материал | Всего без запаса |
|---|---:|
| 26 AWG | 10.375 м жилы |
| 47457-000LF | 63 шт. |
| 65039-027LF | 2 шт. |
| 65039-029LF | 2 шт. |
| 65039-032LF | 2 шт. |
| 65039-033LF | 2 шт. |
| 65039-034LF | 1 шт. |
| 65039-035LF | 9 шт. |

Провод 26 AWG — отдельные жилы; сырые шины свить тройкой, питание ОУ парой. Для J15 нужны ещё два коротких отрезка по месту. Сумма длин — минимальная заготовка; запас на пробные обжимы и ошибки закупается отдельно.
