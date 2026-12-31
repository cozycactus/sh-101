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

## Номер заказа конденсатора 10 мкФ платы питания

Решение пользователя 31 декабря 2026: C_9, C_12S1, C_LCM1, C_LCP1 и C_TPSO1 (5 шт.) заказывать на LCSC как TDK C3225X7R1H106KT000E, [C432929](https://www.lcsc.com/product-detail/C432929.html). На Mouser C3225X7R1H106K250AC закончился до 29 марта 2027. Это та же деталь: TDK указывает для неё обозначение `C3225X7R1H106KT****`. В таблицах BOM, схеме и плате остаётся номер C3225X7R1H106K250AC.

## Замены трёх деталей платы питания

Решение пользователя 31 декабря 2026: на DigiKey закончились три детали, заказывать там же аналоги с теми же номиналами и посадкой.

- 1N5819-TP (D_REV1, D_S9, D_SM1, D_SP1 и диод защиты CEM3340 на synth, 5 шт.) → **1N5819RLG** (onsemi), 1N5819RLGOSCT-ND.
- MFR-25FBF52-240R (R_9TOP1, R_RAWTOP1) → **RNMF14FTC240R** (Stackpole), S240CACT-ND. Корпус меньше, 1,8 × 3,3 мм.
- EEU-FC1V101 (C_IN1) → **EEU-FR1V101** (Panasonic), P124225-ND. Выше: до 13 мм вместо 11,5.

В таблицах BOM, схеме и плате остаются исходные номера.
