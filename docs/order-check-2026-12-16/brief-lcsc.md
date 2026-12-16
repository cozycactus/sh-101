# Наличие и цены на LCSC, 16 декабря 2026

Время прогона: 16.12.2026 (местное, утро). Только LCSC. Только точный MPN, замен не искать, ничего не покупать.

Как читать: если в списке есть номер C…, открыть `https://www.lcsc.com/product-detail/<C…>.html`; если нет —
`https://www.lcsc.com/search?q=<MPN>` и из выдачи страницу товара с MPN знак в знак. Числа брать со страницы товара.
Для экономии — `get_page_text` с `max_chars` 4000. Между страницами пауза 3–5 секунд (`computer` → `wait`). Работать в своей
вкладке (`tabs_create`). Проверка от ботов не прошла сама за 10 секунд — остановиться, остальное пометить `not_read`.

Писать итог в CSV (UTF-8, разделитель запятая, поля с запятыми в кавычках), по строке на MPN, в порядке списка. Столбцы:
`mpn,lcsc_pn,mfr,qty,stock,on_order,price_break_qty,unit_price_usd,min,mult,status,tariff,url,quote`
- `stock` — число со страницы без запятых; нет на складе — 0; MPN на LCSC нет — `not_found`; не прочитано — `not_read`.
- `on_order` — сколько ожидается и дата, если указано.
- `price_break_qty`, `unit_price_usd` — ступень цены, которая действует для нужного количества (qty), и цена за штуку на ней.
- `status` — Obsolete / NRND / End of Life / Discontinued, если такие слова есть на странице, иначе `no flag`.
- `tariff` — оставить пустым.
- `url` — `https://www.lcsc.com/product-detail/<C…>.html`.
- `quote` — дословно строка наличия со страницы, например «In-Stock: 4,335».

Не выдумывать: поле, которого на странице нет, оставить пустым. Записать файл сразу после каждых 10 строк (перезаписью целиком),
чтобы работа не пропала. Ответ — до 10 строк: путь, сколько прочитано, какие MPN `not_found`, `not_read` или со складом меньше нужного.

## Список (MPN — производитель — нужно, шт. — номер LCSC, если известен)
- PTV09A-4025F-B104 — Bourns — 1 — C5830005
- B32-1310 — Omron / Aratas — 7 — найти
- SMAJ13A — Littelfuse — 1 — C148214
- SMAJ18A — Littelfuse — 1 — C148219
- SMAJ11A — Littelfuse — 1 — найти
- MF-R005-2 — Bourns — 2 — C913267
- MF-R050 — Bourns — 1 — C208476
- MF-R010 — Bourns — 1 — C89660
- TPS7A3001DGNR — Texas Instruments — 1 — C33835
- TL074CN — Texas Instruments — 1 — C133542
- 65039-034LF — Amphenol FCI — 1 — C168664
- MFR0W4F1501A50 — UNI-ROYAL — 1 — C58620
- MFR0W4F1203A50 — UNI-ROYAL — 4 — найти
- CD4556BE — Texas Instruments — 1 — найти
- OEJL-50-4-7 — Kilo International — 3 — найти
- FC681375V — CLIFF — 8 — найти
- PPTC121LFBN-RC — Sullins — 1 — найти

Итог: `docs/order-check-2026-12-16/lcsc.csv`
