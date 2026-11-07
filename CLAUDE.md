# SH-101 — правила и факты проекта

## Что здесь
- `sh-101.kicad_*` в корне — synth board. **Изготовлена**, тег `Rev-A` = `68f0691`. Её файлы не менять.
- `sh101-control/` — control board, ведётся работа. `sh101-sw-1u/` — плитка Intellijel 1U с кнопками SW8–SW14 и светодиодами D40–D46.
- `lib/` — общие символы, посадочные места, 3D-модели (библиотека `sh-101`).
- `mechanical/` — проверки, сборки FreeCAD и Blender. Большие `.blend`, `.FCStd`, STEP в git не идут.
- `mechanical/roland-copper/` — перенос меди с рисунка Roland 052H398-1: пакет `rc/`, `tools/`, `tests/`, venv `.venv`.

## Неизменное
- **Стыковка с synth Rev-A.** Разъёмы J1, J2, J4, J5, J6, J11, J7, J8 и отверстия H1–H7 не двигаются. `tools/check_fit.py` должен давать 67 контактов, 7 отверстий, отклонение 0.000 мм.
- **Схема control совпадает с листом service manual**, кроме вынесенного S1. Сверка: `mechanical/service-manual-check/` (`compare.py`).
- **Форм-фактор — Eurorack «4U»:** ряд 3U шириной 104HP (synth и control, высота control не больше 108 мм) плюс ряд Intellijel 1U.
- **Детали — только Mouser, DigiKey или LCSC.** Утверждённый BOM: `mechanical/roland-copper/bom.md`. Исключение — печатные колпачки движков панели (JLC3DP, решение 7 ноября 2026, Дополнение 2 спецификации панели).

## Текущая работа
- **Спецификация:** `docs/superpowers/specs/2026-11-06-control-board-roland-copper-design.md`.
- **План:** `docs/superpowers/plans/2026-11-06-control-board-roland-copper.md`.
- **Журнал выполнения и все решения (R1…)** — `.superpowers/sdd/2026-11-06-control-board-roland-copper/progress.md`. Перед продолжением прочитать его и `git log`.
- **Живая страница хода работы:** конфигурация `sh101-live` в `.claude/launch.json` → `http://localhost:8765/mechanical/roland-copper/work/live.html`.

## Правила работы с KiCad
- **Никогда не сохранять рабочую плату через pcbnew `Board.Save()`** — он переписывает около 10 000 чужих строк. Порядок такой:
  - править копию в `mechanical/roland-copper/candidate/sh101-control/` (рядом ссылка `candidate/lib → ../../../lib`);
  - переносить в исходный текст только изменённые блоки (`tools/splice.py`).
- **Схему править на уровне текста:** вставки и замены, весь остальной текст побайтно прежний.
- **Перед заменой рабочих файлов:**
  - пройти `tools/verify.sh <proj_dir> part1|final` (код 0 — критерии выполнены, 1 — нет, 2 — не удалось проверить);
  - сделать копии в `mechanical/roland-copper/before/`;
  - убедиться, что KiCad закрыт: `pgrep -fl -i 'kicad|eeschema|pcbnew' | grep -v pgrep` ничего не выводит.
- **Инструменты:**
  - KiCad Python (pcbnew): `/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3`;
  - `kicad-cli`: `/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli`;
  - обработка изображений: `mechanical/roland-copper/.venv/bin/python`.
- **Углы:** `rc.deviation.best_fit` отдаёт `rot` по часовой стрелке (ось y вниз). В `SetOrientationDegrees` передаётся только `kicad_rot`.
- **Рисунок 052H398-1:** `mechanical/routing/kicad_pcb-reference-1.png`. Пересчёт в мм — `rc/geom.py`, совмещение — `work/registration.json` (аффинное). Участки x 251.6–300.6 и 447.8–546.0 мм не привязаны к точкам совмещения.

## Git
- Ветка `fit-control-to-rev-a`. Без push, пока пользователь не попросит.
- Добавлять файлы явными путями, без `git add -A`. Файлы больше 5 МБ не коммитить.
- Коммиты оканчивать строкой `Co-Authored-By`, как просит среда.

## Общение
- Отвечать на языке последнего сообщения пользователя, обычно по-русски.
- Для решений давать 2–4 конкретных варианта с рекомендацией.
- Показывать ход работы: обновлять живую страницу, коротко сообщать о каждом этапе.

## Уроки этой работы
- Числа и пороги для плана сначала измерять на реальном рисунке или плате, а не задавать заранее.
- Перед большим конвейером прогнать его целиком на одном небольшом участке (например, окно VR13) и посмотреть, где он ломается.
- В самом начале спрашивать о форм-факторе: корпус, питание, глубина, гнёзда. Поздние требования дороже всего.
- Цифры наличия у дистрибьюторов брать со страницы товара через браузер, а не из пересказа страницы.
