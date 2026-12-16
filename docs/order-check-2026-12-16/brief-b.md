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
- MFR-25FBF52-220R — Yageo — 1
- MFR-25FBF52-270R — Yageo — 1
- MFR-25FBF52-1K — Yageo — 2
- MFR-25FBF52-3K3 — Yageo — 1
- MFR-25FBF52-18K — Yageo — 1
- MFR-25FBF52-33K — Yageo — 4
- MFR-25FBF52-47K — Yageo — 6
- MFR-25FBF52-68K — Yageo — 1
- MFR-25FBF52-82K — Yageo — 1
- MFR-25FBF52-100K — Yageo — 12
- MFR-25FBF52-120K — Yageo — 4
- MFR-25FBF52-150K — Yageo — 3
- MFR-25FBF52-200K — Yageo — 1
- MFR-25FBF52-220K — Yageo — 6
- MFR-25FBF52-680K — Yageo — 1
- MFR-25FBF52-2M2 — Yageo — 1
- MFR-25FBF52-240R — Yageo — 2
- MFR-25FBF52-1K4 — Yageo — 1
- MFR-25FBF52-3K01 — Yageo — 1
- MFR-25FBF52-10K — Yageo — 2
- MFR-25FBF52-75K — Yageo — 1
- MFR-25FBF52-1M — Yageo — 1
- MFR-25FBF52-22K — Yageo — 1
- MFR-25FBF52-2K2 — Yageo — 1
- FG28X7R1H103KNT06 — TDK — 9
- K103K15X7RF5TL2 — Vishay — 2
- ECE-A1HN100U — Panasonic — 1
- EEA-GA1H2R2 — Panasonic — 1
- ESS105M050AB2AA — KEMET — 1
- FG28X7R1H104KNT06 — TDK — 2
- FG18C0G1H270JNT06 — TDK — 2
- CD4556BE — Texas Instruments — 1
- 1N4007RLG — onsemi — 1
- 1-2199298-2 — TE Connectivity — 7

Итог: `docs/order-check-2026-12-16/mouser-b.csv`
