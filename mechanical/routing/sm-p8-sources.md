# Страница 8 сервис-мануала (CIRCUIT BOARD DIAGRAM): источники

Страница 8 содержит control board 052H398-1, synth board 052H398-2 (OPH177-2) и switch board 052H398-3
в одной системе координат. Файлы скачаны 15 ноября 2026 года для переноса меди synth board.

| Файл | Откуда | Размер | Что это |
|---|---|---|---|
| `sm-p8-052H398-300dpi-gray.jpg` | archive.org, item `synthmanual-roland-sh-101-service-notes`, файл `rolandsh-101servicenotes.pdf` (11 394 245 байт, SHA256 `f5772752b3ee7d1b…`), картинка страницы 8, извлечена `pdfimages -all` без пересжатия | 5443 × 3513, 2,0 МБ, SHA256 `1b0a19bc07ea8687…` | Серый скан 300 dpi (Florian, 2009). **Основной источник.** Около 8 пикселей на мм платы |
| `sm-p8-052H398-400ppi-bw.jp2` | archive.org, item `roland_SH-101_SERVICE_NOTES`, `SH-101_SERVICE_NOTES_jp2.zip` → `SH-101_SERVICE_NOTES_0005.jp2` | 6614 × 4673, 4,1 МБ, SHA256 `cfba62624aa2d6a6…` | Другой скан, 400 ppi, но чёрно-белый: серая медь передана растровыми точками. Второе мнение там, где зазор на основном источнике не виден. В PNG: `sips -s format png <файл> --out <png>` |

`mechanical/power/sim/work/sh101_text.pdf` — пережатая производная archive.org (JPX, 3,2 МБ) того же скана, что и первая строка;
для меди её не использовать.

Происхождение `kicad_pcb-reference-1.png` (control board, около 17 пикселей на мм) в проекте не записано. Тот же рисунок synth board
в таком качестве найти не удалось. Исходная ссылка Florian `fa.utfs.org/diy/rolandsh101/Roland-SH101-Service-Manual.pdf` отвечает 404.

## Страницы 7 и 9 (добавлено 15 ноября 2026)

Из того же исходного PDF (`rolandsh-101servicenotes.pdf`, archive.org), `pdfimages -all` без пересжатия:

| Файл | Страница | SHA256 |
|---|---|---|
| `sm-p7-jack-bender-300dpi-gray.jpg` | 7: CIRCUIT DIAGRAM & CIRCUIT BOARD DIAGRAM — платы гнёзд A/B, бендер; номера проводов к synth (93…104 и др.) | `da4dcaf84603e7e3…` |
| `sm-p9-synth-schematic-300dpi-gray.jpg` | 9: CIRCUIT DIAGRAM — схема synth board OPH177-2 | `43cceba27a7d4ef7…` |
