# Бриф: живое наличие и цена, 28 ноября 2026

Задача для `stock-checker`. Только чтение страниц товара в браузере. **Замен не предлагать и не искать**: если детали нет на складе, так и записать.
Заказывать, класть в корзину и входить в аккаунты нельзя.

Результат: одна таблица `docs/order-check-2026-11-28/stock.md`, по строке на (деталь, дистрибьютор). Столбцы:
`MPN | дистрибьютор | URL страницы товара | склад (число с этой страницы) | цена за 1 шт. и за нужное количество | статус (Active / EOL / NRND / под заказ / срок поставки) | нужно шт. | хватает? | замечания`.
Число брать **со страницы товара**, не из списка поиска. Если страница не открылась, написать «не прочитано» и причину. Дату и время чтения указать в заголовке таблицы.

Если в списке только ссылка поиска Mouser, найти страницу товара по MPN (точное совпадение) и записать её URL.

## A. Рискованные детали (чек-лист, раздел 2) — проверять на всех трёх магазинах, где есть страница

| MPN | Позиции | Нужно | Известные страницы (снимок 6–9 ноября) |
|---|---|---|---|
| L203031MS02Q (C&K) | SW4, SW5, S7 на control + S_PORT1 на I/O | 4 | Mouser https://www.mouser.com/ProductDetail/611-L203031MS02Q (было 699); DigiKey и LCSC — найти по MPN (было: под заказ от 1000 / 0) |
| 56DP30-01-2-AJN (Grayhill) | S2, S3 | 2 | DigiKey https://www.digikey.com/en/products/detail/grayhill-inc/56DP30-01-2-AJN/764222 (было 217); Mouser https://www.mouser.com/ProductDetail/Grayhill/56DP30-01-2-AJN?qs=ls7QRyWmRk7Ai%252Bb9hs0TMA%3D%3D (было 40) |
| PTA3043-2015DPA104 (Bourns) | RV10, RV11, RV20 | 3 | Mouser https://www.mouser.com/ProductDetail/652-PTA30432015A104 (568); DigiKey https://www.digikey.com/en/products/detail/bourns-inc/PTA3043-2015DPA104/6153411 (466) |
| PTA3043-2015DPB104 (Bourns) | RV12–RV19, RV21, RV24 | 10 | Mouser https://www.mouser.com/ProductDetail/652-PTA30432015B104 (679); DigiKey https://www.digikey.com/en/products/detail/bourns-inc/PTA3043-2015DPB104/6153413 (2 132) |
| PTL30-15O0-105A2 (Bourns) | RV22, RV23, RV25 | 3 | DigiKey https://www.digikey.com/en/products/detail/bourns-inc/PTL30-15O0-105A2/7314942 (1 118); Mouser https://www.mouser.com/ProductDetail/652-PTL30-15O0-105A2 (165) |
| PTV09A-4025F-B104 (Bourns) | RV9 | 1 | DigiKey https://www.digikey.com/en/products/detail/bourns-inc/PTV09A-4025F-B104/3820577 (1 700); Mouser https://www.mouser.com/ProductDetail/652-PTV09A4025FB104 (326) |
| 1300-F (Davies Molding), колпачок, запасной вариант | RV10–RV21, RV24 | 13 | DigiKey https://www.digikey.com/en/products/detail/davies-molding-llc/1300-F/7908417 (477) |
| 1300-A (Davies Molding), колпачок, запасной вариант | RV22, RV23, RV25 | 3 | DigiKey https://www.digikey.com/en/products/detail/davies-molding-llc/1300-A/7908412 (68) |

Основные колпачки печатаются на JLC3DP — их не проверять (шаг пользователя).

## B. Строки BOM, где наличие «не проверено» (основной ранг; в BOM только число из списка поиска)

| MPN | Позиции | Нужно | Магазин |
|---|---|---|---|
| TL022CP (Texas Instruments) | U18 | 1 | Mouser (в поиске было 2 391) |
| MFR-25FBF52-47K (Yageo) | R13, R169, R170, R181, R182, R188 | 6 | Mouser (9 016) |
| MFR-25FBF52-2M2 (Yageo) | R174 | 1 | Mouser (11 230) |
| FG28X7R1H103KNT06 (TDK) | C60 | 1 | Mouser (13 833) |
| K103K15X7RF5TL2 (Vishay) | C162 | 1 | Mouser (64 934) |

Если основной вариант из блока B на складе меньше нужного, ничего не подбирать, а записать «нет на складе» и привести то, что сказано в BOM как запасной (`mechanical/roland-copper/bom.md`, строки `alt` той же позиции), и прочитать эту страницу тоже.

## Правила чтения

- Цена: для нужного количества взять строку ценовой лесенки, которая его покрывает, и указать цену за штуку.
- «Под заказ», «срок поставки N недель» или минимальная партия больше нужного — это не «в наличии»: так и писать.
- Страницу, где нужен вход или капча, не обходить: записать «не прочитано».
