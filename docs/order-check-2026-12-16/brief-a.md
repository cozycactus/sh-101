# Наличие и цены на Mouser, 16 декабря 2026

Время прогона: 16.12.2026 (местное, утро). Только Mouser. Только точный MPN, замен не искать, ничего не покупать.

Как читать: `https://www.mouser.com/c/?q=<MPN>` открывает либо страницу товара, либо список. Из списка открыть страницу товара,
у которой Mfr. Part # совпадает знак в знак. Числа брать со страницы товара. Для экономии — `get_page_text` с `max_chars` 4000.
Всплывающее окно «Select Your Location» закрыть крестиком, регион и валюту не менять. Работать в своей вкладке (`tabs_create`) и
передавать её `tabId` в каждый вызов: параллельно работает другой агент. Если появилась проверка от ботов и она не прошла сама
за 10 секунд — остановиться, остальные строки пометить `not_read`.

Писать итог в CSV (UTF-8, разделитель запятая, поля с запятыми в кавычках), по строке на MPN, в порядке списка. Столбцы:
`mpn,mouser_pn,mfr,qty,stock,on_order,price_break_qty,unit_price_usd,min,mult,status,tariff,url,quote`
- `stock` — число со страницы без запятых; нет на складе — 0; MPN на Mouser нет — `not_found`; не прочитано — `not_read`.
- `on_order` — сколько ожидается и дата, если указано.
- `price_break_qty`, `unit_price_usd` — ступень цены, которая действует для нужного количества (qty), и цена за штуку на ней.
- `status` — Obsolete / NRND / End of Life / Discontinued, если такие слова есть на странице, иначе `no flag`.
- `tariff` — процент из строки «A tariff of N% may be applied…», иначе пусто.
- `url` — `https://www.mouser.com/ProductDetail/<Mouser #>`.
- `quote` — дословно строка наличия со страницы, например «23,601 Can Ship Immediately».

Не выдумывать: поле, которого на странице нет, оставить пустым. Записать файл сразу после каждых 10 строк (перезаписью целиком),
чтобы работа не пропала. Ответ — до 10 строк: путь, сколько прочитано, какие MPN `not_found`, `not_read` или со складом меньше нужного.

## Список (MPN — производитель — нужно, шт.)
- PTA3043-2015DPA104 — Bourns — 3
- PTA3043-2015DPB104 — Bourns — 10
- PTL30-15O0-105A2 — Bourns — 3
- PTV09A-4025F-B104 — Bourns — 1
- PTV09A-4025F-A105 — Bourns — 1
- PTV09A-4030F-A104 — Bourns — 1
- 56DP30-01-2-AJN — Grayhill — 2
- L203031MS02Q — C&K — 4
- L102021MS02Q — C&K — 2
- OEJL-50-4-6 — Kilo International — 2
- OEJL-50-4-7 — Kilo International — 3
- B3F-4050 — Aratas (Omron) — 7
- B32-1310 — Aratas (Omron) — 7
- PLP2-125 — Bivar — 2
- WP113IDT — Kingbright — 9
- CD4013BE — Texas Instruments — 1
- TL022CP — Texas Instruments — 1
- TL074CN — Texas Instruments — 1
- 1N4148TR — onsemi — 50
- 2SK208-GR — Toshiba — 1 (на Mouser в MPN может быть хвост «(TE85L,F)»: это та же деталь)
- UA78L15ACLP — Texas Instruments — 1
- LM317T — STMicroelectronics — 2
- TPS7A3001DGNR — Texas Instruments — 1
- MEE1S1212SC — Murata — 2
- GST18A12-P1J — Mean Well — 1
- 398001-01 — Qualtek — 1
- FC681375V — CLIFF — 8
- FC681473 — CLIFF — 1
- AL-04-18-9-C — Advanced Cable Ties — 100

Итог: `docs/order-check-2026-12-16/mouser-a.csv`
