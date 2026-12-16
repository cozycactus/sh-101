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
- 970100321 — Würth Elektronik — 8
- 970070321 — Würth Elektronik — 4
- 61300811121 — Würth Elektronik — 3
- 61300811021 — Würth Elektronik — 2
- 65039-029LF — Amphenol CS (FCI) — 6
- 47457-000LF — Amphenol CS (FCI) — 110
- RM3X4MM 2701 — APM Hexseal — 4
- C3225X7R1H106K250AC — TDK — 5
- C0805C104K5RACTU — KEMET — 3
- EEU-FC1V101 — Panasonic — 1
- C1608X7R1H103K080AA — TDK — 1
- 1N5819-TP — MCC — 4
- SMAJ11A — Littelfuse — 1
- SMAJ13A — Littelfuse — 1
- SMAJ18A — Littelfuse — 1
- MF-R005-2 — Bourns — 2
- MF-R050 — Bourns — 1
- 37202000411 — Littelfuse — 2
- MF-R010 — Bourns — 1
- 61300211121 — Würth Elektronik — 7
- 61300311121 — Würth Elektronik — 1
- RLB0914-101KL — Bourns — 2
- 3362P-1-201LF — Bourns — 1
- MKS2C036801E00JSSD — WIMA — 1
- RCE5C1H472J1M1H03A — Murata — 1
- K102J15C0GF53H5 — Vishay — 1
- 50YXM10MEFR5X11 — Rubycon — 2
- EEU-FC1V470 — Panasonic — 1
- RDER71H334K1M1H03A — Murata — 1
- EEU-FC1H2R2 — Panasonic — 1
- 61300411121 — Würth Elektronik — 1
- 61300511121 — Würth Elektronik — 1
- 61301011121 — Würth Elektronik — 1
- 65039-032LF — Amphenol FCI — 2
- 65039-033LF — Amphenol FCI — 2
- 65039-035LF — Amphenol FCI — 9
- 65039-027LF — Amphenol FCI — 2
- 65039-034LF — Amphenol FCI — 1
- 970130321 — Wurth — 1
- MFW030A — Essentra — 21
- RM3X6MM 2701 — APM Hexseal — 26
- 905-6MM — Bivar — 4
- 970120321 — Würth Elektronik — 7
- RM4X16MM 2701 — APM Hexseal — 8
- ASPR-8-062 — Essentra — 4

Итог: `docs/order-check-2026-12-16/mouser-c.csv`
