# Панель 1U и плата плитки кнопок — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Цель:** довести плитку кнопок SH-101 до заказа: панель Intellijel 1U (алюминий JLCPCB 1,6 мм), переделанная плата `sh101-sw-1u`, кабели к synth J7/J8, BOM, сцена Blender. Ничего не заказывается.

**Архитектура:** сначала закрываются детали (задача 1), затем переделывается плата (задача 2). Панель строится генератором по координатам платы плитки и переиспользует функции `panels/tools/` (задачи 3–5). Blender и BOM идут последними (задачи 6, 7).

**Технологии:** Python venv `mechanical/roland-copper/.venv` (shapely, numpy, pytest), KiCad Python и `kicad-cli` (пути в `CLAUDE.md`), Blender по образцу `mechanical/blender/add_panel.py`.

**Спецификация:** `docs/superpowers/specs/2026-11-08-panel-1u-and-tile-design.md`. **Журнал:** `.superpowers/sdd/2026-11-08-panel-1u/progress.md`.

## Global Constraints

- Файлы synth Rev-A и `sh101-control/*` не меняются. `verify.sh sh101-control final` остаётся PASS.
- Файлы сессии case-4u (`mechanical/case/*`, `add_case.py`) не меняются без согласования.
- Стек: стойка 7,0; лицо панели 8,6; верх колпачка 10,0 мм над платой.
- Панель 141,90 × 39,65 мм, 1,6 мм, нормы `panels/fab.md`.
- Плата 140,0 × 21,6 мм, y = 100,0…121,6, x = 100…240.
- Панель в координатах платы: левый верхний угол (99,05; 91,975).
- Шины: нижняя s = 0–12, средняя s = 34,45–54,45, глубина 8 мм. Для платы s = 134,025 − y.
- Детали только Mouser, DigiKey, LCSC, наличие со страницы товара. Чёрные винты на лице — записанное исключение.
- Ветка `fit-control-to-rev-a`, без push, коммиты явными путями, файлы до 5 МБ, строка `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. В ветке коммитят другие сессии: при `index.lock` повторить.
- Модели — по разделу «Агенты и модели» `CLAUDE.md`. Заказ, загрузка на заводы — только пользователем.

## Review Focus

1. **Контакт 1 разъёма после переноса на B.Cu.** Перевёрнутый прямой разъём ставит контакт 1 справа. Тест в задаче 2.
2. **J1 и J2 перепутаны при сдвиге.** J2 идёт к J8, J1 к J7: кабели параллельны, не перекрещены. Тест в задаче 2.
3. **Панель и плата разошлись.** Окно не над своей кнопкой или светодиодом, панель зеркальна. Тест в задаче 3.
4. **Винт, стойка, шина.** Головки винтов и стойки не задевают разъёмы, светодиоды и шины. Тест в задаче 3.
5. **`make_bom.py` теряет разделы, добавленные вручную.** Перегенерация не должна удалить строки колпачков и крепежа. Тест в задаче 7.

---

### Task 1. Детали: разъём, кабели, крепёж

**Исполнитель:** Haiku (браузер, цифры со страницы товара), данные и тест DeepSeek. Ревью: контроллер сверяет чертежи сам.

**Файлы:** создать `panels/parts_1u.json`, тест `panels/tests/test_parts_1u.py`.

**Produces:** `panels/parts_1u.json` — `{"<MPN>": {"kind", "source", ...}}`. Виды: `button` (`top`, `body`, `plunger`), `cap` (`w`, `h`, `corner_r`, `assembled_top`), `led`, `header` (`pins`, `pitch`, `straight`), `housing` (`thickness`, `length`, `positions`), `contact`, `standoff`, `screw`. У каждой записи `source` и, если деталь покупается, `stock`, `date`, `url`.

- [ ] **Шаг 1.** Тест `test_every_part_has_source`: есть B3F-4050, B32-1310, WP113IDT, 970070321, 65039-029LF и прямой разъём; у каждого `source`; `housing.thickness ≤ 2.6`; `cap.assembled_top == 10.0`, `cap.w == 12.0`. Запустить, ожидается FAIL.
- [ ] **Шаг 2.** Найти и прочитать на страницах товара и в чертежах:
  - прямой разъём 1×8 2,54 мм Würth, штырь 0,64 мм, штырь мата 6 мм (вероятный номер 61300811121);
  - чертёж Mini-PV 65039-029LF: толщина поперёк ряда, стопор, совместимость со штырём 0,64 мм, контакты (семейство 48037 или 47217);
  - провод 26 AWG, 8 цветов или лента;
  - винт M3 × 4 с полукруглой головкой, той же серии, что RM3X6MM2701.
- [ ] **Шаг 3.** Если корпус Mini-PV толще 2,6 мм или контакт не садится на штырь 0,64 мм: прочитать TE 102241-6 и контакт к нему. Если и он не проходит — остановиться (BLOCKED) с таблицей вариантов для пользователя.
- [ ] **Шаг 4.** Заполнить `parts_1u.json`. Размеры B3F и B32 — из `en-b3f.pdf` и `en-b32.pdf` Omron. Длину провода рассчитать: от торца корпуса у плитки до торца корпуса у synth (J7 у края 7,54 мм, J8 — 11,18 мм от края synth) плюс 20 мм на изгиб. Тест проходит.
- [ ] **Шаг 5.** Коммит `panels/parts_1u.json`, теста.

### Task 2. Плата плитки

**Исполнитель:** Opus (high). Ревью: Opus (high), второе DeepSeek.

**Файлы:** изменить `mechanical/roland-copper/tools/task14_pcb.py`, `task14_sch.py`, `sh101-sw-1u/*`, `mechanical/roland-copper/tests/test_task14.py`; копии в `mechanical/roland-copper/before/`.

**Interfaces:** Consumes MPN и посадочные места из задачи 1. Produces `sh101-sw-1u.kicad_pcb` со всеми площадками на новых местах (задача 3 читает его как текст).

Правила из `CLAUDE.md`: работать на копии в `mechanical/roland-copper/candidate/sh101-sw-1u/`, перед заменой — `verify.sh`, копии в `before/`, KiCad закрыт.

- [ ] **Шаг 1.** Обновить и добавить тесты в `test_task14.py` (фикстура `pcb` уже есть):

```python
def test_headers_straight_on_back_pin1_left(pcb):
    for ref, x1, x8 in [("J2", 132.47, 150.25), ("J1", 193.97, 211.75)]:
        p = pads_xy(pcb, ref)                      # dict: pad -> (x, y)
        assert layer_of(pcb, ref) == "B.Cu"
        assert p["1"] == approx((x1, 103.9), abs=0.01)
        assert p["8"] == approx((x8, 103.9), abs=0.01)

def test_j2_goes_to_j8_left_of_j1(nets):
    assert all(nets["J2", str(k)] == f"/SWB_J8_{k}" for k in range(1, 9))
    assert all(nets["J1", str(k)] == f"/SWB_J7_{48 + k}" for k in range(1, 9))

def test_board_between_the_case_bars(pcb):
    x0, y0, x1, y1 = edges(pcb)
    assert (x0, y0, x1, y1) == approx((100.0, 100.0, 240.0, 121.6), abs=0.01)
    assert 134.025 - y1 - 12.0 >= 0.4 and 34.45 - (134.025 - y0) >= 0.4

def test_four_standoff_holes(pcb):
    assert hole_centres(pcb) == approx(sorted([(104.5, 111), (161.11, 103), (178.89, 103), (235.5, 111)]), abs=0.01)

def test_buttons_are_black_b3f_4050(pcb):
    assert all(fp_name(pcb, sw).endswith("black_cap") and field(pcb, sw, "MPN") == "B3F-4050"
               for sw in ("SW8", "SW9", "SW10", "SW11", "SW12", "SW13", "SW14"))
```

  Прежний тест горизонтальных разъёмов и размера платы заменить. Запустить: FAIL.
- [ ] **Шаг 2.** В `task14_sch.py` поменять поля Footprint и MPN у J1, J2 (прямой 1×8) и кнопок (B3F-4050, колпачок B32-1310 в поле примечания). Текстовая правка, остальной текст побайтно прежний.
- [ ] **Шаг 3.** В `task14_pcb.py`: `H = 21.6`, новые позиции J1/J2 и `HOLES`, посадочное место `Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical` на B.Cu, обновить контур панели на Dwgs.User. Разводка заново. Зазор дорожек до краёв платы ≥ 0,5 мм.
- [ ] **Шаг 4.** Шелкография: убрать пересечения и залезания на контур, метка контакта 1 у J1 и J2 с обеих сторон. На тыльной стороне подписать J1 «к synth J7», J2 «к synth J8».
- [ ] **Шаг 5.** Проверки: `kicad-cli pcb drc --schematic-parity` 0/0/0 с предупреждениями шелкографии 0, ERC 0, `test_task14.py` проходит, `verify.sh sh101-control final` PASS.
- [ ] **Шаг 6.** Заменить рабочие файлы, обновить `sh101-sw-1u-top.png`.
- [ ] **Шаг 7.** README плитки: убрать «земли нет» (J1.8 = J7.56 = GNDPWR), новые размеры, 21HP, стек, стойки, разъёмы.
- [ ] **Шаг 8.** Коммит явными путями.

### Task 3. Геометрия панели и проверка совмещения

**Исполнитель:** DeepSeek. Ревью: DeepSeek, контроллер выборочно проверяет diff.

**Файлы:** создать `panels/tools/panel_1u_geom.py`, `panels/tools/make_panel_1u.py`, `panels/tools/check_panel_1u.py`, проект `panels/sh101-panel-1u/`, тест `panels/tests/test_panel_1u.py`.

**Interfaces:**
- Consumes: `panel_geom.Opening`, `panel_geom.opening_geometry`, `panel_geom.ROUTER_R`; `make_panel.gr_rect`, `npth`, `slot_items`, `LAYERS`, `SETUP`, `DRU`, `_pro`; `panels/parts_1u.json`; площадки из `sh101-sw-1u.kicad_pcb`.
- Produces: `panel_1u_geom.outline(tile_pcb) -> (x0, y0, x1, y1)`; `panel_1u_geom.rail_holes(outline) -> [(x, y)]`; `panel_1u_geom.standoff_holes(tile_pcb) -> [(x, y, d)]`; `panel_1u_geom.openings(tile_pcb, parts) -> [Opening]` с `ref` = SW8…SW14 и D40…D46; `make_panel_1u.write(pcb_out, graphics=None)`; `check_panel_1u.run(tile_pcb, panel_pcb, geometry_json) -> list[str]`.

- [ ] **Шаг 1.** Тесты (координаты панели от левого верхнего угла):

```python
def test_outline():            # 141.90 x 39.65, угол (99.05, 91.975)
def test_rail_holes():         # x 7.5, 134.5; y 3.0, 36.65; d 3.2
def test_button_windows():     # SW14 x 17.61 ... SW8 x 124.29, y 23.025, 12.6 x 12.6, r 0.8
def test_led_windows():        # D46 x 17.61, y 14.225, 5.3 x 2.3
def test_not_mirrored():       # окно SW14 левее SW8, окно D46 ровно над SW14, D40 над SW8
def test_standoff_holes():     # (5.45, 19.025), (136.45, 19.025), (62.06, 11.025), (79.84, 11.025)
def test_web_led_to_button():  # перемычка 1.35 +- 0.02
def test_check_flags_shift():  # сдвиг окна на 0.5 мм даёт сообщение с ref
def test_bars_clearance():     # по geometry.json: плата, стойки 6.35 по углам >= 0.2 до шин; разъёмы не в зоне шин
def test_heads_clear():        # головка dk 5.7 у каждой стойки >= 0.3 от окон
```

- [ ] **Шаг 2.** Запустить: FAIL.
- [ ] **Шаг 3.** Реализовать. Окна — как прорези `Opening` с `shape="slot"` и скруглением r 0,8. Нет детали в `parts_1u.json` — `KeyError` с именем.
- [ ] **Шаг 4.** Сгенерировать без графики, `check_panel_1u.run` — `[]`, DRC 0 ошибок. Тесты проходят.
- [ ] **Шаг 5.** Коммит.

### Task 4. Графика панели

**Исполнитель:** DeepSeek. Ревью: DeepSeek.

**Файлы:** создать `panels/labels_1u.json`, изменить `panels/tools/make_panel_1u.py`, тест `panels/tests/test_graphics_1u.py`; превью `panels/sh101-panel-1u/preview.png`.

**Interfaces:** Consumes функции шрифта и рамок `panels/tools/graphics.py` (`FONT_FILE`, высоты `SECTION_CAP`, `LABEL_CAP`, `FRAME_W`). Если нужная функция закрыта, вынести её без изменения поведения панели 3U.

- [ ] **Шаг 1.** `labels_1u.json`: семь названий по таблице спецификации, рамки SEQUENCER (SW14, SW13), ARPEGGIO (SW12, SW11, SW10), поле `source` у каждой строки.
- [ ] **Шаг 2.** Тесты:
  - `test_label_under_its_window`: подпись LOAD по x над окном SW14, KEY TRANSP. над SW8, y больше низа окна;
  - `test_frames`: SEQUENCER охватывает окна SW14 и SW13, ARPEGGIO — SW12, SW11, SW10;
  - `test_silk_clear`: шелкография ≥ 0,3 мм от окон, отверстий, головок винтов;
  - `test_min_silk`: минимумы `fab.md`;
  - `test_no_roland`: нет слова Roland.

  Запустить: FAIL.
- [ ] **Шаг 3.** Реализовать, сгенерировать панель с графикой. `check_panel_1u.run` — `[]`, DRC 0.
- [ ] **Шаг 4.** Превью на чёрном фоне (`preview.render` с параметром пути панели). Тест панели 3U не изменился: `pytest panels/tests` проходит, Gerber 3U по хэшу те же.
- [ ] **Шаг 5.** Коммит. Остановка: контроллер показывает превью пользователю.

### Task 5. Файлы для заказа и рендеры KiCad

**Исполнитель:** DeepSeek. Ревью: DeepSeek.

**Файлы:** изменить `panels/tools/make_outputs.py` (параметр проекта, панель 3U не меняется); выходы `panels/sh101-panel-1u/fab/`, `.step`, `render_*.png`; служебное посадочное место `lib/footprints/sh-101.pretty/Panel_Knob_B32-1310.kicad_mod`; тест `panels/tests/test_outputs_1u.py`.

- [ ] **Шаг 1.** Тест `test_cap_models_at_height`: модели колпачков по x, y над осями кнопок, смещение по z — верх колпачка на 1,4 мм над лицом панели.
- [ ] **Шаг 2.** Тест `test_fab_files`: есть Gerber F_Cu, F_Mask, F_Silkscreen, Edge_Cuts, NPTH.drl и zip; README называет JLCPCB, алюминий 1,6 мм, чёрная маска, Remove Order Number.
- [ ] **Шаг 3.** Реализовать, сгенерировать fab, STEP, рендеры: фронт, под углом, крупно 3 кнопки. Файлы до 5 МБ. Хэш Gerber панели 3U не изменился. Тесты проходят.
- [ ] **Шаг 4.** Обновить живую страницу `mechanical/roland-copper/work/live.html`, коммит.

### Task 6. Сцена Blender

**Исполнитель:** DeepSeek. Ревью: контроллер по рендерам.

**Файлы:** создать `mechanical/blender/add_panel_1u.py`, рендер `mechanical/blender/SH-101-panel-1u.png`.

**Interfaces:** Consumes сцену `'07 | Front panel 3U'` из `SH-101-panel-assembly.blend`, преобразование координат из `add_panel.py`, `standoffs.py`, `panels/sh101-panel-1u/`, `sh101-sw-1u/`.

- [ ] **Шаг 1.** Добавить в сцену на 21HP: плату плитки, панель, колпачки, стойки 7 мм, винты, разъёмы J7/J8 на synth (Würth 61300811021, угловые, штыри к ряду 1U), два кабеля с корпусами Mini-PV. Кабели — кривая Безье по реальным концам.
- [ ] **Шаг 2.** Проверка в скрипте, выход с ненулевым кодом при нарушении: концы кабелей совпадают с разъёмами (< 0,05 мм), J2 ↔ J8 и J1 ↔ J7 не перекрещены, ни один объект плитки не пересекает шины, зазор кабелей до control board ≥ 1,0 мм.
- [ ] **Шаг 3.** Запуск без рендера, код 0. `add_case.py --no-render` — код 0.
- [ ] **Шаг 4.** Рендер сборки и разрез по кабелю, показать контроллеру. Коммит `.py` и `.png` (большие `.blend` не коммитятся). Если `add_case.py` не проходит из-за новых объектов, остановиться: это согласование с case-4u.

### Task 7. BOM и инструкция на кабели

**Исполнитель:** DeepSeek. Ревью: контроллер сверяет числа со страницами.

**Файлы:** изменить `mechanical/roland-copper/candidates.json`, `tools/make_bom.py`, `bom.md`; создать `mechanical/roland-copper/bom_static.md`; изменить README плитки; тест `mechanical/roland-copper/tests/test_bom_static.py`.

- [ ] **Шаг 1.** Запустить текущий `make_bom.py` на копии и сравнить с `bom.md`, чтобы увидеть разделы, добавленные вручную.
- [ ] **Шаг 2.** Вынести их дословно в `bom_static.md`; `make_bom.py` дописывает файл после сгенерированной части.
- [ ] **Шаг 3.** Тест `test_regen_keeps_hand_sections`: после перегенерации в `bom.md` есть строки колпачков и крепежа панели 3U, все строки плитки, нет `Adafruit 266`. Запустить: FAIL.
- [ ] **Шаг 4.** В `candidates.json` добавить кнопки, колпачки, стойки, прямой разъём, корпуса, контакты, провод, винты. Разъёмы synth оставить. Перегенерировать, тест проходит.
- [ ] **Шаг 5.** В README плитки — раздел «Кабели»: длина, обжим, порядок контактов, метка контакта 1, инструмент (в BOM не входит). Коммит.

## После задач

- [ ] Whole-branch ревью: Opus (high), плата и кабельная карта.
- [ ] Итоговый прогон: все тесты `panels/tests` и `test_task14.py`, DRC и ERC, `verify.sh final`, `mechanical/roland-copper/tools/check_fit.py` — 51 контакт, 7 отверстий, 0,000 мм.
- [ ] Остановка: рендеры пользователю на утверждение, Gerber готовы. Ничего не заказывается.
- [ ] Отчёт об ошибках по `CLAUDE.md` и запись в журнал.
