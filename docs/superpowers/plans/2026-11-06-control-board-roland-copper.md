# Control board с разводкой Roland 052H398-1 — план работ

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Цель.** Подобрать у дистрибьюторов детали, выводы которых ближе всего к оригиналу, и перенести на control board медь со скана платы 052H398-1.

**Архитектура.** Обработку изображения делает пакет `rc` (Python 3.9, numpy, OpenCV, scikit-image, shapely, scipy). Плату читают и пишут скрипты на KiCad Python (pcbnew) в `tools/`. Между собой они обмениваются только JSON-файлами в `work/`. В PCB новые блоки вставляются в исходный текст, весь остальной текст не меняется. Все проверки собраны в `tools/verify.sh`.

**Инструменты.** KiCad 10.0.7 (`kicad-cli`, pcbnew), системный Python 3.9.6 с venv, pytest.

**Спецификация:** `docs/superpowers/specs/2026-11-06-control-board-roland-copper-design.md`

## Общие ограничения

- **Пересчёт рисунка в мм.** Рисунок `mechanical/routing/kicad_pcb-reference-1.png` размером 8573 × 1296 px. Центр (304.000001, 184.107373) мм, масштаб 0.688842 при 300 ppi, `K = 25.4/300*0.688842` мм на пиксель (≈0.058322). Зеркалить не нужно.
- **Стыковка с synth Rev-A.** J1, J2, J4, J5, J6, J11 и H1–H7 не двигаются. `check_fit.py`: 51 контакт и 7 отверстий с отклонением 0.000 мм.
- **Схема.** Меняется только поле Footprint. ERC: набор замечаний тот же (35 ошибок и 21 предупреждение). `compare.py`: `split 2 merged 0`, из отсутствующих деталей S1, J7 и J8.
- **Детали.** Только Mouser, DigiKey или LCSC, на складе, не EOL и не NRND. Ход движков около 20 мм.
- **Медь.** Зазор 0.4 мм. Дорожки на B.Cu, ширина округляется до 0.1 мм, шаг ломаной около 0.25 мм. Широкие области становятся зонами на B.Cu. Перемычки J становятся дорожками на F.Cu.
- **Порядок работы:**
  - работа идёт в `mechanical/roland-copper/candidate/`;
  - копии «до» лежат в `mechanical/roland-copper/before/`;
  - рабочие `sh101-control/sh-101_control_board.kicad_{sch,pcb}` заменяются только после того, как `verify.sh` пройден;
  - перед записью проверяется, что KiCad не запущен (`pgrep -fl -i 'kicad|eeschema|pcbnew'` ничего не выводит).
- **Остановки.** После задачи 4 (BOM) и после задачи 13 (медь) работа останавливается до явного «да» пользователя.
- **Коммиты.** Только с согласия пользователя. Перед первым коммитом спросить, коммитить ли `sh101-control/`, `lib/` и небольшие файлы из `mechanical/`. `.venv/`, `candidate/`, `work/` и всё тяжелее 5 МБ в git не идут, их надо добавить в `.gitignore`.
- **Готово, когда** DRC (`--refill-zones --schematic-parity`) даёт 0 ошибок, 0 неразведённых связей и 0 расхождений со схемой.

## Что проверить в первую очередь

1. **Чёрная шелкография поверх меди** (контуры движков, надписи «100KB») не должна рвать медь. Тест `test_silk_over_copper_stays_continuous` в задаче 6.
2. **Растровая крупа серого** не должна давать мусорные дорожки и зоны. Куски меньше 0.5 мм² отбрасываются. Тест `test_halftone_specks_dropped` в задаче 6.
3. **Медь, касающаяся площадок разных цепей**, попадает в конфликты и не получает цепь «по большинству». Тест `test_two_nets_is_conflict` в задаче 9.
4. **Искажения скана до 1.3 мм** выправляются совмещением: остаток не больше 0.05 мм на синтетике, на реальных данных медиана 0.3 мм и максимум 0.6 мм. Тест `test_recovers_synthetic_warp` в задаче 7.
5. **Конец перемычки J.** Если ближе 1.0 мм две площадки, перемычка помечается, а не привязывается к ближайшей. Тест `test_ambiguous_endpoint_flagged` в задаче 10.
6. **Медь вне оригинального контура** не удаляется. Тест `test_outside_region_untouched` в задаче 11.

---

## Структура файлов

```
mechanical/roland-copper/
  README.md               итоги, на русском
  requirements.txt        numpy, opencv-python-headless, scikit-image, shapely, scipy, pytest
  rc/__init__.py
  rc/geom.py              мм <-> пиксели рисунка; ORIG_REGION
  rc/holes.py             центры оригинальных отверстий на рисунке
  rc/targets.py           целевая раскладка выводов на деталь
  rc/deviation.py         наилучшее совмещение посадочного места с целевой раскладкой
  rc/segment.py           рисунок -> маски copper/silk/holes/jumper
  rc/register.py          кусочно-аффинное совмещение рисунка с платой
  rc/vectorize.py         маска меди -> дорожки и зоны в мм
  rc/nets.py              назначение цепей, конфликты
  rc/jumpers.py           перемычки J -> отрезки F.Cu
  rc/report.py            наложение и метрики
  tests/test_*.py         pytest, синтетика и окна реального рисунка
  tools/export_board.py   KiCad Python: плата -> work/board.json
  tools/apply_footprints.py  KiCad Python: замена посадочных мест (задача 5)
  tools/apply_copper.py   KiCad Python: work/copper.json -> блоки PCB (задача 11)
  tools/splice.py         удалить или вставить блоки PCB в исходном тексте
  tools/check_fit.py      перенос scratchpad/check_fit.py (стыковка с synth)
  tools/verify.sh         ERC, DRC, compare.py, check_fit.py -> PASS/FAIL по критериям
  work/                   JSON и изображения (не в git)
  candidate/sh101-control/ копия проекта, lib -> ../../../lib (не в git)
  before/                 копии рабочих файлов до изменений
lib/footprints/sh-101.pretty/  новые посадочные места (задача 5)
```

Обмен данными идёт только через `work/`. `board.json`, `holes.json`, `targets.json`, `copper.json` и `adaptations.json` описаны в блоках Interfaces у задач.

---

## Часть 1. Детали и посадочные места

### Task 1. Каркас, пересчёт координат, экспорт платы, verify.sh

**Файлы:** создать `requirements.txt`, `rc/__init__.py`, `rc/geom.py`, `tools/export_board.py`, `tools/check_fit.py` (перенести из `/private/tmp/claude-501/-Users-ruslanmigirov-cozycactus-sh-101/a384957a-5749-4619-b9a1-ff7691a1e79b/scratchpad/check_fit.py`), `tools/verify.sh`, `tests/test_geom.py`. Изменить `.gitignore`.

**Интерфейсы:**
- `rc.geom.mm_to_px(x: float, y: float) -> tuple[float, float]` и `px_to_mm(px: float, py: float) -> tuple[float, float]`.
- `rc.geom.ORIG_REGION = (x0, y0, x1, y1)`: прямоугольник рисунка в мм.
- `work/board.json = {"pads": [{"ref","num","x","y","net","drill","w","h","shape","layer_set"}], "footprints": [{"ref","x","y","rot","layer","fpid","pads":[num...]}], "outline": [[x,y],...]}`.
- `tools/verify.sh <proj_dir>` печатает строки `ERC errors=N warnings=N`, `DRC errors=N shorts=N unconnected=N parity=N`, `FIT contacts=51 holes=7 max=0.000`, `COMPARE split=N merged=N missing=[...]` и завершается кодом 0, только если выполнены критерии того режима, который передан вторым аргументом (`part1` или `final`).

- [ ] **Шаг 1.** Создать venv и поставить пакеты: `python3 -m venv mechanical/roland-copper/.venv && mechanical/roland-copper/.venv/bin/pip install -r mechanical/roland-copper/requirements.txt`. Ожидается, что `pip` завершится без ошибок.
- [ ] **Шаг 2.** Написать тест:

```python
def test_center_maps_to_image_middle():
    assert mm_to_px(304.000001, 184.107373) == pytest.approx((4286.5, 648.0), abs=1e-6)

def test_roundtrip():
    assert px_to_mm(*mm_to_px(218.6, 194.9)) == pytest.approx((218.6, 194.9), abs=1e-9)

def test_known_part_lands_on_drawing():   # U17 bbox centre, measured 6 Nov 2026
    assert mm_to_px(316.79, 194.48) == pytest.approx((4507, 836), abs=15)
```

- [ ] **Шаг 3.** Запустить `.venv/bin/python -m pytest tests/test_geom.py -v`. Ожидается FAIL: модуля ещё нет.
- [ ] **Шаг 4.** Реализовать `rc/geom.py` с константами из «Общих ограничений». `ORIG_REGION = (*px_to_mm(0, 0), *px_to_mm(8573, 1296))`.
- [ ] **Шаг 5.** Запустить тест, ожидается PASS.
- [ ] **Шаг 6.** Написать `tools/export_board.py <pcb> <out.json>` и `tools/verify.sh`. В verify.sh: `kicad-cli sch erc`, `kicad-cli pcb drc --refill-zones --schematic-parity --all-track-errors --severity-all --format json`, `mechanical/service-manual-check/cmp/compare.py` на netlist из `<proj_dir>` (control.json пересобирается из `kicad-cli sch export netlist`) и `tools/check_fit.py`.
- [ ] **Шаг 7.** Снять опорные числа на текущих рабочих файлах: `tools/verify.sh sh101-control part1`. Ожидается: `ERC errors=35 warnings=21`, `DRC errors=154 shorts=37 unconnected=191 parity=2`, `FIT contacts=67 holes=7 max=0.000`, `COMPARE split=2 merged=0 missing=['S1']`. Записать их в `work/baseline.txt`.
  (до Task 5h: 67 контактов; теперь 51, см. Дополнение 4)
- [ ] **Шаг 8.** Коммит (если пользователь согласен).

### Task 2. Отверстия оригинала на рисунке

**Файлы:** создать `rc/holes.py`, `tests/test_holes.py`, `work/holes.json`, `work/holes-overlay.png`.

**Интерфейсы:**
- `rc.holes.find_holes(gray: np.ndarray) -> list[Hole]`, где `Hole = namedtuple("Hole", "x y r pad_r")`: координаты и радиусы в мм.
- Отверстие — светлое пятно (`gray > 200`) с радиусом 0.3–0.8 мм и округлостью ≥ 0.7. Средний уровень кольца от r до r + 0.6 мм должен быть меньше 170. `pad_r` — радиус, на котором кольцо переходит в фон.

- [ ] **Шаг 1.** Написать тесты:

```python
def test_synthetic_pad():   # grey disc r=1.0 mm with white hole r=0.4 mm at (100 px, 100 px)
    h = find_holes(img)
    assert len(h) == 1 and h[0].r == pytest.approx(0.4, abs=0.06)

def test_ic17_window_has_14_holes():   # real drawing; U17 DIP-14 pins x 312.98/320.60, y 186.86..202.10 mm
    hs = holes_in(find_holes(ref_gray()), 311, 185, 323, 204)
    assert len(hs) == 14
    assert pitch_mm(hs) == pytest.approx(2.54, abs=0.15)

def test_r177_window_has_2_holes():   # R177 pads today at x 237.2 / 247.6, y 177.1 mm; R178 sits at y 180.8
    assert len(holes_in(find_holes(ref_gray()), 234, 175.5, 249, 179)) == 2
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL.
- [ ] **Шаг 3.** Реализовать `find_holes`. OpenCV: `threshold` → `connectedComponentsWithStats` → проверки площади, округлости и кольца → пересчёт в мм через `rc.geom`.
- [ ] **Шаг 4.** Запустить, ожидается PASS. Записать `work/holes.json` и `work/holes-overlay.png` (найденные отверстия кружками на рисунке). Глазами проверить окна VR12–VR15, S2, S6/S7 и J1.
- [ ] **Шаг 5.** Коммит (если пользователь согласен).

### Task 3. Целевые раскладки и отклонение посадочных мест

**Файлы:** создать `rc/targets.py`, `rc/deviation.py`, `tests/test_deviation.py`, `work/targets.json`, `work/deviation-current.md`.

**Интерфейсы:**
- `rc.targets.targets_for(board: dict, holes: list[Hole]) -> dict[str, list[tuple[float, float]]]`: целевая раскладка на каждую деталь из групп спецификации (RV9–RV25, S2, S3, SW4, SW5, S6, S7, R*, C*, D*, Q*, U*). В раскладку попадают оригинальные отверстия внутри курьерной зоны детали, расширенной на 2 мм.
- `rc.deviation.best_fit(pads: np.ndarray, target: np.ndarray, rotations=(0, 90, 180, 270)) -> Fit`, где `Fit = namedtuple("Fit", "rot dx dy max_dev pairs extra_pads missing_targets")`. Для каждого поворота выводы сопоставляются через `scipy.optimize.linear_sum_assignment`, сдвиг берётся как среднее разностей. Итерировать до трёх раз и выбрать вариант с наименьшим `max_dev`.

- [ ] **Шаг 1.** Написать тесты:

```python
def test_identical_layout_zero():
    f = best_fit(P, P);  assert f.max_dev == pytest.approx(0, abs=1e-9)

def test_rotated_and_shifted_found():
    f = best_fit(rot180(P) + (3.0, -1.5), P)
    assert f.rot == 180 and f.max_dev == pytest.approx(0, abs=1e-6)

def test_extra_mount_pads_reported():
    f = best_fit(np.vstack([P, M]), P);  assert len(f.extra_pads) == len(M)

def test_current_pta3043_far_from_rv13_original():   # documents today's mismatch
    assert best_fit(pads_of("RV13"), targets["RV13"]).max_dev > 2.0
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL.
- [ ] **Шаг 3.** Реализовать `targets_for` и `best_fit`.
- [ ] **Шаг 4.** Запустить, ожидается PASS. Записать `work/targets.json` и `work/deviation-current.md`: таблица «деталь, max_dev текущего посадочного места, лишние площадки, недостающие отверстия» для всех групп.
- [ ] **Шаг 5.** Коммит (если пользователь согласен).

### Task 4. Подбор деталей и BOM — затем остановка

**Файлы:** создать `mechanical/roland-copper/candidates.json`, `bom.md`, `bom.csv`, `tests/test_bom.py`.

**Интерфейсы:**
- `candidates.json = [{"group", "refs":[...], "mpn", "maker", "distributor", "url", "stock", "checked":"YYYY-MM-DD", "lifecycle", "datasheet", "pins_mm":[[x,y],...], "rank":"main|alt"}]`. `pins_mm` берётся из чертежа даташита, в системе координат детали.
- `bom.csv`: колонки `group,refs,rank,mpn,maker,distributor,url,stock,checked,lifecycle,max_dev_mm`. `max_dev_mm` вычисляется через `best_fit(pins_mm, targets[ref])` и берётся худший по группе.

- [ ] **Шаг 1.** Написать тест-валидатор:

```python
def test_every_group_has_main_and_alt():
    for g in GROUPS:   # RV10-25, RV9, S2/S3, SW4/SW5, S6, S7, Q, U17, U18, D35/38/39, LED, R, C
        assert {"main", "alt"} <= {c["rank"] for c in cands if c["group"] == g}

def test_rows_are_buyable():
    for c in cands:
        assert c["distributor"] in {"Mouser", "DigiKey", "LCSC"} and c["stock"] > 0
        assert c["lifecycle"] not in {"EOL", "NRND", "Obsolete"} and c["url"].startswith("https://")

def test_dev_matches_pins():
    for row in read_csv("bom.csv"):
        assert float(row["max_dev_mm"]) == pytest.approx(worst_dev(row), abs=0.01)
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL (кандидатов ещё нет).
- [ ] **Шаг 3.** Найти кандидатов через WebSearch/WebFetch: страницы дистрибьюторов и даташиты. Что искать по группам:
  - движки: 100k или 1M, A или B, ход 20 мм;
  - поворотные: 2 полюса, 4 положения, монтаж на плату;
  - движковые: SP3T и DP3T, 2 ряда;
  - TL022: сначала проверить его статус. Если он EOL, взять двойной ОУ в DIP-8 со стандартной цоколёвкой и с параметрами не хуже TL022 (ток потребления и входы);
  - 2SC1815/2SA1015: TO-92 с цоколёвкой ECB.

  Раскладку выводов по даташиту записать в `candidates.json`.
- [ ] **Шаг 4.** Сгенерировать `bom.csv` и `bom.md`. В `bom.md` таблица по группам и краткое обоснование выбора. Для движков отдельно указать: ход, высоту рычага, есть ли крепёжные выводы. Это нужно для открытого вопроса про MP из спецификации.
- [ ] **Шаг 5.** Запустить `test_bom.py`, ожидается PASS.
- [ ] **Шаг 6.** **ОСТАНОВКА.** Показать пользователю `bom.md` и спросить о крепёжных выводах движков, если они есть у выбранных: соединять с GNDPWR (изменение схемы) или оставить свободными. Дальше идти только после «да».

### Task 5. Посадочные места, поле Footprint, расстановка

**Файлы:**
- создать `lib/footprints/sh-101.pretty/<новые>.kicad_mod`, `tools/apply_footprints.py`, `tools/splice.py`, `tests/test_splice.py`;
- изменить `candidate/sh101-control/sh-101_control_board.kicad_sch` (только `(property "Footprint" ...)` у деталей из BOM) и `.kicad_pcb`;
- после проверки заменить рабочие файлы.

**Интерфейсы:**
- `tools/splice.py`: `remove_blocks(text: str, uuids: set[str]) -> str`, `insert_after_last(text: str, kind: str, blocks: list[str]) -> str`, `blocks_by_ref(text: str, refs: set[str]) -> dict[str, str]`. Блок — `\n\t(<kind> ...\n\t)` верхнего уровня.
- `tools/apply_footprints.py <pcb> <sch> <bom.csv> <targets.json>`. На каждую деталь:
  - загрузить новое посадочное место;
  - повернуть и поставить по `best_fit` (`rot`, `dx`, `dy`);
  - перенести цепи по номерам выводов (номера выводов в символе не меняются);
  - сохранить в scratch;
  - через `splice` заменить старый блок footprint новым; UUID и path берутся из старого блока.

- [ ] **Шаг 1.** Написать тесты:

```python
def test_remove_then_insert_roundtrip():
    t2 = insert_after_last(remove_blocks(T, {U}), "footprint", [B])
    assert t2.replace(B, "") == T.replace(old_block(T, U), "")

def test_other_bytes_untouched():   # real PCB: only footprint blocks of BOM refs differ
    assert strip_blocks(new_text, BOM_REFS) == strip_blocks(old_text, BOM_REFS)
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL.
- [ ] **Шаг 3.** Сделать посадочные места по `pins_mm` выбранных деталей. Нумерация выводов как у текущего символа. Нарисовать курьерную зону и шелкографию.
- [ ] **Шаг 4.** Реализовать `splice.py` и `apply_footprints.py`, применить к `candidate/`.
- [ ] **Шаг 5.** Запустить тесты, ожидается PASS.
- [ ] **Шаг 6.** Запустить `tools/verify.sh mechanical/roland-copper/candidate/sh101-control part1`. Ожидается:
  - ERC: тот же набор, что в `baseline.txt`;
  - `parity=0`;
  - `FIT contacts=67 holes=7 max=0.000`;
    (до Task 5h: 67 контактов; теперь 51, см. Дополнение 4)
  - `COMPARE split=2 merged=0 missing=['S1']`;
  - ни одного нового `courtyards_overlap` с участием деталей из BOM.

  Числа замыканий и неразведённых в этой части не оцениваются, медь пока старая.
- [ ] **Шаг 7.** Проверить, что KiCad закрыт, и скопировать candidate в рабочие файлы. Предыдущие версии лежат в `before/`. Повторить шаг 6 на `sh101-control`.
- [ ] **Шаг 8.** Коммит (если пользователь согласен).


### Task 5a. Eurorack: контур 3U, D37, разъём шлейфа к плитке 1U

(J20 и шлейф отменены в Task 5h, см. Дополнение 4 спецификации)

Дополнение 1 спецификации. Выполняется после Task 5 и до части 2.

**Файлы:** создать `tools/eurorack_cut.py`, `tests/test_eurorack_cut.py`, новый проект `sh101-sw-1u/sh101-sw-1u.kicad_{pro,sch}` (только схема, плата — в Task 14). Изменить `sh101-control/sh-101_control_board.kicad_{sch,pcb}` (через candidate) и `tools/verify.sh` (сверка со сканом по объединённому netlist двух проектов).

**Интерфейсы:**
- `tools/eurorack_cut.py <pcb> --bottom <y_mm>`:
  - заменяет нижнюю часть контура Edge.Cuts прямой на `y_mm`;
  - удаляет footprint SW8–SW14, D40–D46 и H8, а также сегменты и переходные, у которых хотя бы один конец ниже `y_mm`;
  - сообщает каждый удалённый объект.
- Разъём шлейфа `J20` (IDC 2×8, 2.54 мм, вертикальный, на B.Cu рядом с J7/J8). Назначение контактов: цепи, которые сейчас соединяют J7 и J8 с SW8–SW14 и D40–D46, плюс GNDPWR, если он нужен плитке. Таблица контактов записывается в README.
- `verify.sh`: `COMPARE` идёт по netlist control + sw-1u. Цепь через J20 на одной плате и ответный разъём на плитке считаются одной цепью (по совпадающим номерам контактов).

- [ ] **Шаг 1.** Написать тесты:

```python
def test_cut_removes_only_below():   # copper/footprints above y stay byte-identical
    assert strip_below(new, Y) == strip_below(old, Y)

def test_outline_height():
    assert outline_height(new_pcb) <= 108.0
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL.
- [ ] **Шаг 3.** Реализовать `eurorack_cut.py`. Нижнюю границу выбрать как max(y низа курьерных зон J1–J8, J11) + 2 мм.
- [ ] **Шаг 4.** Перенести D37 на место с рисунка: найти его отверстия на кропе, записать в `holes-curated.json` `parts.D37` и поставить по `best_fit`/`kicad_rot`.
- [ ] **Шаг 5.** Схемы:
  - перенести символы SW8–SW14 и D40–D46 в `sh101-sw-1u.kicad_sch` с ответным разъёмом `J1` (IDC 2×8);
  - на control добавить `J20` и подключить его к тем же цепям;
  - соединения между кнопками и светодиодами — как на листе SW BOARD OPH177-3.
- [ ] **Шаг 6.** Запустить тесты, ожидается PASS. Затем `verify.sh … part1` на candidate. Ожидается:
  - ERC без новых типов замечаний;
  - `parity=0`;
  - `FIT contacts=67 holes=7 max=0.000`;
    (до Task 5h: 67 контактов; теперь 51, см. Дополнение 4)
  - `COMPARE split=2 merged=0 missing=['S1']` по объединённому netlist.
- [ ] **Шаг 7.** Проверить, что KiCad закрыт, сделать копии «до», заменить рабочие файлы и повторить `verify.sh`.
- [ ] **Шаг 8.** Коммит.


### Task 5b. Q38/Q40/Q41 на широкий TO-92

Поправка по итогам разбора Task 9: у Q38, Q40 и Q41 посадочное место TO-92_Inline с шагом 1.27 мм, а отверстия оригинала идут через 2.54 мм. Средняя площадка задевает обе соседние дорожки.

**Файлы:** изменить `sh101-control/sh-101_control_board.kicad_{sch,pcb}` (через candidate). Инструменты — `tools/apply_footprints.py` и `tools/splice.py`.

- [ ] **Шаг 1.** В схеме поле Footprint у Q38, Q40, Q41 становится `sh-101:TO-92_Inline_Wide` (как у Q39 и Q42). На плате footprint ставится по `best_fit`/`kicad_rot` на отверстия оригинала; при необходимости отверстия добавляются в `holes-curated.json` `parts`. Номера выводов прежние (E-C-B).
- [ ] **Шаг 2.** `verify.sh … part1`. Ожидается PASS, без новых `courtyards_overlap`, PCB вне трёх блоков побайтно прежняя.
- [ ] **Шаг 3.** Проверить, что KiCad закрыт, сделать копии «до», заменить рабочие файлы, повторить проверку. Коммит.


### Task 5c. Разворот C63

Поправка по итогам разбора Task 9b: по меди оригинала нижнее отверстие C63 стоит на шине +5V, а верхнее — в земляной заливке. Плюс у C63 был поставлен вверх, то есть наоборот.

- [ ] **Шаг 1.** Сверить по рисунку метку полярности и медь у C63. Развернуть footprint C63 на 180°: вывод 1 (+) ложится на нижнее отверстие, вывод 2 — на верхнее. Перенос блоков через `splice`, плата вне блока C63 побайтно прежняя.
- [ ] **Шаг 2.** `verify.sh … part1`, затем проверить, что KiCad закрыт, сделать копии «до», заменить рабочие файлы, повторить проверку. Коммит.

---

## Часть 2. Перенос меди

### Task 6. Слои рисунка

**Файлы:** создать `rc/segment.py`, `tests/test_segment.py`, `work/masks/*.png`.

**Интерфейсы:**
- `rc.segment.segment(gray: np.ndarray) -> Masks`, где `Masks = namedtuple("Masks", "copper silk holes jumper")`: булевы массивы размером с рисунок.
- **copper:** растр серого сглажен (медианный фильтр 5 px) и попадает в диапазон 90–215.
- **silk:** уровень меньше 90.
- **holes:** берутся из задачи 2.
- **jumper:** чёрные пунктиры, найденные морфологией по штрихам длиной 0.8–3 мм.
- Пиксели silk внутри меди становятся медью, если по нормали к штриху на расстоянии до 0.6 мм с обеих сторон есть copper. Компоненты copper меньше 0.5 мм² отбрасываются.

- [ ] **Шаг 1.** Написать тесты:

```python
def test_silk_over_copper_stays_continuous():   # grey 2 mm bar crossed by 0.3 mm black line
    assert components(segment(img).copper) == 1

def test_halftone_specks_dropped():   # white field with 0.3 mm grey dots
    assert segment(img).copper.sum() == 0

def test_silk_on_white_not_copper():   # black text on white
    assert segment(img).copper.sum() == 0

def test_real_vr13_window_copper_fraction():   # window 243..270 x 158..214 mm, stable bounds
    assert 0.35 < segment(crop).copper.mean() < 0.75
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL.
- [ ] **Шаг 3.** Реализовать `segment`.
- [ ] **Шаг 4.** Запустить, ожидается PASS. Сохранить маски и посмотреть в увеличении окна VR12–VR15, S2, IC17 и J1. Где шелкография порвала медь или склеила дорожки, подобрать пороги, не ослабляя тесты.
- [ ] **Шаг 5.** Коммит (если пользователь согласен).

### Task 7. Совмещение рисунка с платой

**Файлы:** создать `rc/register.py`, `tests/test_register.py`, `work/registration.json`.

**Интерфейсы:**
- `rc.register.fit_warp(src_px: np.ndarray, dst_mm: np.ndarray) -> Warp`, где у `Warp` есть `.apply(px: np.ndarray) -> np.ndarray` (мм) и `.residuals: np.ndarray`.
- Пары: отверстия из `holes.json` и площадки из `board.json` у деталей, не попавших в BOM, ближе 2 мм после глобального пересчёта `rc.geom`. Внутри выпуклой оболочки пар используется `skimage.transform.PiecewiseAffineTransform`, снаружи — глобальное аффинное преобразование, построенное по тем же парам.

- [ ] **Шаг 1.** Написать тесты:

```python
def test_recovers_synthetic_warp():   # sinusoidal 1.3 mm warp over 500 x 75 mm, 200 pairs
    assert np.max(np.abs(w.apply(test_px) - true_mm)) < 0.05

def test_outside_hull_uses_affine():
    assert np.all(np.isfinite(w.apply(far_px)))

def test_real_residuals():
    r = fit_warp(*real_pairs()).residuals
    assert np.median(r) < 0.3 and r.max() < 0.6
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL.
- [ ] **Шаг 3.** Реализовать `fit_warp`. Пары, у которых остаток больше 1.0 мм, отбросить с записью в `registration.json`, затем пересчитать.
- [ ] **Шаг 4.** Запустить, ожидается PASS. В `work/registration.json` записать число пар, медиану, максимум и отброшенные пары.
- [ ] **Шаг 5.** Коммит (если пользователь согласен).

### Task 8. Медь → дорожки и зоны

**Файлы:** создать `rc/vectorize.py`, `tests/test_vectorize.py`.

**Интерфейсы:**
- `rc.vectorize.vectorize(copper: np.ndarray, warp: Warp) -> Copper`, где `Copper = namedtuple("Copper", "tracks zones")`, `Track = namedtuple("Track", "pts width")` и `Zone = namedtuple("Zone", "polygon")`; всё в мм после `warp`.
- Ширина в каждой точке — удвоенное значение distance transform. Компонента с 95-м перцентилем ширины ≤ 3.0 мм становится дорожками: скелет `skimage.morphology.skeletonize` → полилинии между узлами → упрощение Дугласа–Пекера 0.05 мм → разбивка с шагом 0.25 мм. Ширина отрезка — медиана по нему, округлённая до 0.1 мм. Иначе компонента становится зоной: `cv2.findContours` → `shapely` упрощение 0.05 мм, отверстия внутри полигона сохраняются.

- [ ] **Шаг 1.** Написать тесты:

```python
def test_straight_bar_is_one_track():   # 1.5 mm wide, 20 mm long
    c = vectorize(bar, ident);  assert len(c.tracks) == 1 and c.tracks[0].width == pytest.approx(1.5, abs=0.1)

def test_l_shape_two_segments_joined():
    assert endpoints_shared(vectorize(lshape, ident).tracks)

def test_wide_blob_is_zone():   # 8 x 6 mm
    c = vectorize(blob, ident);  assert not c.tracks and len(c.zones) == 1

def test_step_and_rounding():
    for t in vectorize(curve, ident).tracks:
        assert max_step(t.pts) <= 0.26 and round(t.width * 10) == t.width * 10
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL.
- [ ] **Шаг 3.** Реализовать `vectorize`.
- [ ] **Шаг 4.** Запустить, ожидается PASS.
- [ ] **Шаг 5.** Коммит (если пользователь согласен).


### Task 8b. Сшивка дорожек, разрезанных шелкографией

Поправка по итогам разбора Task 9: около 59 % висящей меди — это дорожки, разрезанные надписями, зигзагами резисторов, контурами деталей и пунктирами J. Зазоры 0.15–2.5 мм. Простое объединение по расстоянию сшивает соседние шины (между ними 0.5–0.7 мм), поэтому оно не годится.

**Файлы:** создать `rc/join.py`, `tests/test_join.py`. Изменить `tools/vectorize_copper.py` (шаг после векторизации), `work/copper_geom.json`.

**Интерфейсы:** `rc.join.join_silk_cuts(copper: Copper, masks: Masks, warp: Warp) -> tuple[Copper, list[dict]]`. Два свободных конца дорожек сшиваются, если выполнены все условия:
- концы принадлежат разным компонентам;
- зазор ≤ 3.0 мм;
- направления концов смотрят друг на друга (угол между ними ≥ 150°, боковое смещение ≤ половины ширины);
- на рисунке зазор между ними закрыт шелкографией (доля silk-пикселей ≥ 0.6 вдоль отрезка);
- ширины отличаются не больше чем на 0.3 мм.

Сшивка добавляет отрезок той же ширины, компоненты объединяются. Каждая сшивка записывается: координаты, зазор, доля шелкографии.

- [ ] **Шаг 1.** Написать тесты:
  - два отрезка, разрезанные чёрной полосой, сшиваются;
  - два параллельных отрезка соседних шин не сшиваются;
  - два конца без шелкографии между ними не сшиваются;
  - пунктир J поперёк дорожки: её части сшиваются.
- [ ] **Шаг 2.** Запустить, ожидается FAIL. Реализовать, запустить, ожидается PASS.
- [ ] **Шаг 3.** Прогнать на всём рисунке, перезаписать `copper_geom.json`. В отчёте: число сшивок, гистограмма зазоров, просмотр фрагментов у R176, R18x/R189/R191 и у пунктиров J на шине x≈194.7. Коммит.

### Task 9. Назначение цепей

**Файлы:** создать `rc/nets.py`, `tests/test_nets.py`.

**Интерфейсы:**
- `rc.nets.assign(copper: Copper, pads: list[dict]) -> tuple[list[dict], list[dict]]`. Возвращает `assigned` с элементами `{"kind":"track|zone","geom":...,"net":str}` и `conflicts` с элементами `{"kind","geom","nets":[...],"pads":[...]}`.
- Кусок меди касается площадки, если его геометрия с шириной пересекает круг площадки (`max(w,h)/2`). Цепь назначается, только если у всех задетых площадок одна цепь. Кусок без площадок — конфликт с `nets=[]`.

- [ ] **Шаг 1.** Написать тесты:

```python
def test_single_net():
    a, c = assign(cu_touching(["R1.1:N1", "U1.3:N1"]), PADS);  assert a[0]["net"] == "N1" and not c

def test_two_nets_is_conflict():   # never "majority wins"
    a, c = assign(cu_touching(["R1.1:N1", "R2.1:N1", "R3.1:N2"]), PADS)
    assert not a and c[0]["nets"] == ["N1", "N2"]

def test_floating_copper_is_conflict():
    a, c = assign(cu_touching([]), PADS);  assert c[0]["nets"] == []
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL.
- [ ] **Шаг 3.** Реализовать `assign` на `shapely` (буфер дорожки на половину ширины, пересечение с кругами площадок, STRtree для скорости).
- [ ] **Шаг 4.** Запустить, ожидается PASS.
- [ ] **Шаг 5.** Коммит (если пользователь согласен).

### Task 10. Перемычки J

**Файлы:** создать `rc/jumpers.py`, `tests/test_jumpers.py`.

**Интерфейсы:**
- `rc.jumpers.find(jumper_mask: np.ndarray, warp: Warp, pads: list[dict]) -> list[dict]`, элемент `{"a":[x,y],"b":[x,y],"net":str|None,"flag":str|None}`.
- Штрихи пунктира собираются в отрезок по общей прямой, если промежутки ≤ 2 мм. Концы привязываются к центру площадки ближе 1.0 мм. Если ближе 1.0 мм две площадки, ставится `flag="ambiguous"`; если площадки нет, `flag="no_pad"`. Цепь назначается, только если у обоих концов цепь одна. Ширина на F.Cu 1.0 мм, как у нынешних перемычек.

- [ ] **Шаг 1.** Написать тесты:

```python
def test_dashed_line_becomes_one_jumper():
    j = find(dashes((0, 0), (10, 0)), ident, pads_at([(0, 0, "N1"), (10, 0, "N1")]))
    assert len(j) == 1 and j[0]["net"] == "N1"

def test_ambiguous_endpoint_flagged():
    j = find(dashes((0, 0), (10, 0)), ident, pads_at([(0, 0.4, "N1"), (0, -0.5, "N2"), (10, 0, "N1")]))
    assert j[0]["flag"] == "ambiguous" and j[0]["net"] is None
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL.
- [ ] **Шаг 3.** Реализовать `find`.
- [ ] **Шаг 4.** Запустить, ожидается PASS. Сверить найденные перемычки с текущими нецепными сегментами на F.Cu (их сейчас около 30, отрезки шириной 1 мм с `net ""`). Расхождения перечислить в `work/jumpers-review.md`.
- [ ] **Шаг 5.** Коммит (если пользователь согласен).


### Task 9b. Источники цепей и перемычки при назначении

Поправка по итогам разбора Task 9. Площадки заменённых деталей стоят в 1.3–4.3 мм от выводов оригинала и дают меди неверные цепи. У новых движков вывод движка и крайний вывод стоят зеркально к оригиналу, а разъёмы J передвинуты под synth.

**Файлы:** изменить `rc/nets.py`, `tools/assign_nets.py`, `tests/test_nets.py`.

**Правила:**
- **Источники цепей:**
  - реальные площадки деталей, которые не заменены и не сдвинуты;
  - виртуальные контакты разъёмов в местах контактов оригинала (отверстия рядов 1–12, 42–48, 57–61, 62–69, 74–82, 83–92 на рисунке). Их цепь берётся по номеру контакта у нынешнего пина J: P1–12 → J1, P42–48 → J11, P57–61 → J2, P62–69 → J4, P74–82 → J5, P83–92 → J6.
- **Не источники цепей:** площадки RV9–RV25, S2, S3, SW4, SW5, S6, S7, D37, J*. Их выводы оригинала (`holes-curated.json` `parts`) записываются как «точки подключения» в компоненте меди, которой они касаются. Task 12 подводит медь к нужному выводу новой детали по цепи.
- **Перемычки** из Task 10 объединяют компоненты своих концов до назначения цепей.
- **Компоненты, касающиеся только площадок без цепи**, попадают в общую сводку как отдельный вид (замечание ревью Task 9).

- [ ] **Шаг 1.** Тесты:
  - виртуальный контакт даёт цепь;
  - площадка заменённой детали цепь не даёт, но попадает в точки подключения;
  - перемычка объединяет два компонента;
  - сводка покрывает все компоненты.
- [ ] **Шаг 2.** Реализовать, прогнать на реальных данных, перезаписать `work/nets.json`. В отчёте:
  - доля назначенной площади и число конфликтов по видам, до и после;
  - для каждого движка: какие цепи пришли к его выводам оригинала и сходятся ли они со схемой по функции (крайний вывод или движок).

  Коммит.


### Task 6b. Мост через шелкографию только вдоль дорожки и перезапуск конвейера

Поправка по итогам разбора Task 9b: `_bridge` в `rc/segment.py` заливает медью штрихи шелкографии, которые перекрывают узкие зазоры между соседними дорожками. Из 1714 мостов 445 соединяют два и больше куска меди. Так склеиваются параллельные дорожки (+5V с землёй и другие); на них приходится 9 из 12 найденных слияний цепей.

**Файлы:** изменить `rc/segment.py`, `tests/test_segment.py`, `holes-curated.json` (убрать «перемычку» j11x — это корпус C72; добавить сшивку через надпись «VR12»), затем перезапустить `tools/vectorize_copper.py` (8 и 8b), `tools/find_jumpers.py` (10) и `tools/assign_nets.py` (9b).

**Правила:**
- **Мост принимается только как продолжение одной дорожки:**
  - по обе стороны штриха медь одной и той же дорожки, по одной оси;
  - угол ≥ 150°;
  - боковое смещение ≤ половины ширины;
  - ширины совпадают с точностью ±0.3 мм.
  
  Мосты, соединяющие дорожки вбок, не делаются. Пиксели пунктира J и глифов не заливаются вне одной дорожки.
- **Сшивка через «VR12»:** куски от трека R175.1 под надписью соединяются с компонентом у контакта P48 (около 5 мм). Запись — в `holes-curated.json` `joins` по координатам.
- **Виртуальные контакты** P1, P2, P5, P6 (выводы внешнего S1, у которых нет цепи) получают отдельный вид в сводке.

- [ ] **Шаг 1.** Тесты:
  - две параллельные дорожки, между которыми надпись поперёк узкого зазора, — 2 компонента;
  - дорожка, разрезанная надписью вдоль оси, — 1 компонент;
  - тест на места из разбора: R13/R14, C162, R171, J13, R175, «VR12», «VR15», цифры у рядов разъёмов.
- [ ] **Шаг 2.** Реализовать, перезапустить конвейер. В отчёте до/после:
  - число мостов;
  - multi_net по объединениям и по площади;
  - floating;
  - доля назначенной площади.
  
  Перерисовать пробу `work/probe/probe_vr12-15_6b.png`. Коммит.

### Task 11. Медь в candidate

**Файлы:** создать `tools/apply_copper.py`, `tests/test_apply_copper.py`, `work/copper.json`, `work/conflicts.json`.

**Интерфейсы:**
- `work/copper.json = {"tracks":[{"pts","width","net","layer":"B.Cu"}],"zones":[{"polygon","net","layer":"B.Cu"}],"jumpers":[{"a","b","width":1.0,"net","layer":"F.Cu"}]}`.
- `tools/apply_copper.py <pcb> <copper.json>`:
  - удаляет сегменты и переходные, у которых оба конца внутри `ORIG_REGION`; сегменты, пересекающие границу, записывает в `conflicts.json`;
  - создаёт в pcbnew дорожки, зоны (заполнение сплошное, зазор 0.4 мм, соединение с площадками solid) и перемычки;
  - сохраняет в scratch и через `splice` переносит в исходный текст только новые блоки `segment` и `zone`.

- [ ] **Шаг 1.** Написать тесты:

```python
def test_outside_region_untouched():   # outside original contour copper stays
    assert segs_outside(new_pcb) == segs_outside(old_pcb)

def test_only_copper_blocks_change():
    assert strip_kinds(new_text, {"segment", "via", "zone"}) == strip_kinds(old_text, {"segment", "via", "zone"})

def test_all_assigned_copper_written():
    assert count_new_blocks(new_text) == expected_blocks(copper_json)
```

- [ ] **Шаг 2.** Запустить, ожидается FAIL.
- [ ] **Шаг 3.** Собрать конвейер `rc` (segment → register → vectorize → nets → jumpers), записать `copper.json` и `conflicts.json`, реализовать `apply_copper.py` и применить к candidate.
- [ ] **Шаг 4.** Запустить тесты, ожидается PASS.
- [ ] **Шаг 5.** Запустить `tools/verify.sh … final` и записать числа (шаг ещё не обязан пройти). Ожидается `FIT` и `COMPARE` без изменений, а DRC — отправная точка для задачи 12.
- [ ] **Шаг 6.** Коммит (если пользователь согласен).


### Task 5d. Движки с ходом 30 мм (Дополнение 2)

**Файлы:** `candidates.json`, `bom.md`, `bom.csv` (строки RV10–RV25), посадочные места PTA3043 и PTL30 в `lib/`, `sh101-control/sh-101_control_board.kicad_{sch,pcb}` (через candidate и `splice`), инструмент `tools/apply_sliders30.py`, тест `tests/test_sliders30.py`.

- [ ] **Шаг 1.** Сверить по даташитам Bourns PTA30 и PTL30:
  - раскладку выводов, лапки и вид (сверху или снизу);
  - положение середины хода рычага относительно выводов.
  
  Наличие и статус проверить на странице товара через браузер. Выбрать посадочные места: PTA3043 из `lib/`, если оно совпадает с даташитом; PTL30 сделать по даташиту. Подключить 3D-модели (STEP производителя, если есть).
- [ ] **Шаг 2.** Тест: середина хода и ось каждого RV10–RV25 совпадают с серединой и осью оригинального корпуса (по рисунку и `holes-curated.json` parts/axes) с точностью 0.2 мм; значения и MPN совпадают с Дополнением 2; вне блоков RV10–RV25 файл PCB побайтно прежний.
- [ ] **Шаг 3.** Поставить детали:
  - в схеме поменять только поля Footprint, MPN и прочие поля деталей, текстом;
  - на плате поменять блоки RV10–RV25 через candidate и `splice`.
  
  Затем `verify.sh part1`, проверить, что KiCad закрыт, сделать копии в `before/task5d/`, заменить рабочие файлы.
- [ ] **Шаг 4.** Обновить candidate из рабочего проекта, заново собрать `copper.json` и `conflicts.json` (`tools/build_copper.py`) и применить медь (`tools/apply_copper.py`). Записать `verify.sh final`, перекрытия корпусов и рендер участка VR12–VR15. Коммит.


### Task 9c. Ошибки переноса у движков и проверка выводов новых деталей

Поправка 7 ноября. Диагностика (`work/diag12/`, таблица `table.md`) и моделирование (`work/sim12/report.md`) показали две ошибки конвейера. Новые детали не служат источниками цепей, поэтому эти ошибки нигде не проявлялись.

**Ошибки конвейера:**
- **RV12.** Под цифрой «5» над рядом контактов 57–61 серый фон прочитан как медь. Он склеил дорожку движка RV12 с дорожкой TUNE, которая идёт к P62.
- **RV14.** Под «1» надписи «100KB» и вдоль правого края корпуса VR15 склеены три соседние дорожки. Сшивка #143 подвесила на этот кусок дорожку движка RV13 (к P67). Настоящее продолжение дорожки RV14 к P66 разорвано на шве скана около x 300 и на пунктире перемычки j13.

**Настоящие отличия рисунка от листа:** RV15 вывод 1 (земля через перемычку 12) и RV18 вывод 1 (+5V из заливки). Они решаются в задаче 12 по R49/R38.

**Файлы:**
- `holes-curated.json`: `cuts`, `joins`, при необходимости `no_joins`;
- `rc/join.py`: `no_joins`, если сшивка #143 переживёт разрезы;
- `tools/check_replaced_nets.py`, `tests/test_check_replaced_nets.py`;
- перезапуск 6 → 8/8b → 10 → 9b → 11, новая `work/t12/base.kicad_pcb`, повтор разбора 12a.

- [ ] **Шаг 1.** Тест для `check_replaced_nets.py`. Для каждого вывода RV9–RV25, S2, S3, SW4, SW5, S6 и S7 он берёт исходное отверстие (по исправленным картам функций из Task 5d) и цепь меди в этом отверстии. Эта цепь сравнивается с цепью вывода по схеме. Результат: совпадение, медь без цепи или расхождение с причиной из списка разрешённых. Сейчас в списке разрешённых только RV15.1 и RV18.1, причина «рисунок ≠ лист».
- [ ] **Шаг 2.** Внести разрезы и сшивки по `work/diag12` (координаты уточнить на кропах) и перезапустить конвейер. Ожидается:
  - движок RV12 на Net-(J2-Pin_3), RV13 на Net-(J4-Pin_6), RV14 на Net-(J4-Pin_5);
  - TUNE на Net-(J4-Pin_1);
  - сшивок между разными цепями 0;
  - multi_net только R197 ↔ P85.
- [ ] **Шаг 3.** Прогнать проверку по всей плате. Каждое новое расхождение разобрать тем же способом: ошибку конвейера исправить, настоящее отличие внести в список.
- [ ] **Шаг 4.** Обновить candidate (`build_copper` и `apply_copper`), записать новую базу 12a с sha256 и заново прогнать разбор `drc_triage`. Коммит.


### Task 5e. Посадочное место KC34 по чертежу и 3D-модели деталей

Поправка 7 ноября (R57). Модели деталей построены по даташитам (`lib/3dmodels/sh101_made/`, сверка в `work/models3d/report.md`). При сверке нашлась ошибка посадочного места KC34: выводы на окружностях Ø22.0/Ø8.0 с отверстиями 1.3 мм, а по чертежу E-Switch G510460 нужно Ø22.20/Ø7.70 и 1.50 мм. С отверстиями 1.3 мм общие выводы не входят в плату.

**Файлы:** `lib/footprints/sh-101.pretty/` (KC34 и строки `model` у RV9, PTA3043, KC34, C&K L203/L102), `lib/3dmodels/sh101_made/*.step`, блоки этих деталей в `sh101-control/sh-101_control_board.kicad_pcb` (через candidate и `splice`), тест `tests/test_footprints_5e.py`.

- [ ] **Шаг 1.** Тесты:
  - площадки KC34 лежат на Ø22.20 и Ø7.70 под углами чертежа, сверловка 1.50, нумерация площадок по R55;
  - у RV9, RV10–RV21, RV24, S2, S3, S6, S7, SW4 и SW5 модель указывает на файл из `sh101_made`, смещение и поворот 0;
  - вне этих блоков плата побайтно прежняя.
- [ ] **Шаг 2.** Свести высоты самодельных моделей с даташитами (`panels/parts.json`):
  - высота рычага C&K L должна быть 12.40, а не 14.17;
  - высота рычага PTA3043-2015DP — 21.5, а не 21.0.
  
  Заводскую модель PTL30 Bourns оставить как есть, расхождение (23.0 против 22.0) записать.
- [ ] **Шаг 3.** Внести изменения через candidate и `splice`, затем:
  - `verify.sh … part1`, все числа прежние;
  - проверить, что KiCad закрыт, сделать копии в `before/task5e/`, заменить рабочие файлы;
  - обновить candidate, заново собрать медь (`build_copper` и `apply_copper`);
  - прогнать проверку выводов (выход 0);
  - записать новую базу 12a и повторить разбор.
- [ ] **Шаг 4.** Рендер платы с моделями (сверху и под углом). Коммит.


### Task 5f. Замены в BOM по высоте панели (решение пользователя 7 ноября)

Пользователь утвердил замены, найденные при расчёте высот панели (`panels/fixes.json`, план панели, задача 2):
- SW4, SW5, S7: L203031MS02Q (высокий рычаг, то же посадочное место);
- S6: L202031MS02Q (DPDT с высоким рычагом, второй полюс свободен), нужно новое посадочное место C&K L202 на исходных отверстиях;
- RV9: PTV09A-4025F-B104 (вал 25 мм);
- световоды Bivar PLP2-350 над D36 и D37 (ставятся в панель);
- стойки M3 15 мм Würth 970150321, 8 шт.

**Файлы:** `sh101-control/*.kicad_sch` (поля деталей, текстом), `.kicad_pcb` (блоки SW4, SW5, S6, S7, RV9 через candidate и `splice`), посадочное место L202 в `lib/`, модели в `lib/3dmodels/sh101_made/`, `bom.md`, `bom.csv`, `candidates.json`, `panels/parts.json`.

- [ ] **Шаг 1.** Тесты:
  - MPN и посадочные места пяти деталей как в списке;
  - выводы S6 L202 лежат на исходных отверстиях с отклонением не больше, чем у прежнего L102 (best-fit, как в Task 5), полюс 2 без цепей;
  - модели L203031, L202031 и PTV09A-4025F в своих посадочных местах (смещение 0), высота рычага по даташиту;
  - вне блоков плата побайтно прежняя, COMPARE без изменений.
- [ ] **Шаг 2.** Внести изменения через candidate и `splice`, затем:
  - `verify.sh … part1`;
  - копии в `before/task5f/`;
  - заменить рабочие файлы;
  - обновить candidate;
  - заново собрать медь;
  - прогнать проверку выводов (выход 0);
  - записать новую базу 12a и повторить разбор.

  Коммит.


### Task 5g. S2/S3 → Grayhill 56DP30-01-2-AJN (решение пользователя 7 ноября)

Корпус KC34 высотой 14.2 мм не давал опустить панель. Пользователь выбрал Grayhill 56DP30-01-2-AJN: корпус 9.58 мм, шаг 30°, упоры на 4 положения, 2 полюса, втулка 1/4-28, вал 1/8" с лыской. Панель стоит на 12 мм над платой.

**Файлы:** посадочное место Grayhill 56 в `lib/footprints/sh-101.pretty/`, модель в `lib/3dmodels/sh101_made/`, поля S2/S3 в схеме (текстом), блоки S2/S3 на плате (через candidate и `splice`), карта отверстий S2/S3 в `tools/check_replaced_nets.py`, BOM, тест `tests/test_task5g.py`.

- [ ] **Шаг 1.** По даташиту Grayhill 56 задать:
  - раскладку выводов и вид (сверху или снизу);
  - какие выводы образуют 2 полюса × 4 положения при упорах на 4;
  - положение 1, крайнее против часовой.
  
  Посадочное место ставится на центр вала оригинала. Поворот выбирается по наибольшему числу совпадений выводов с исходными отверстиями по функции (как в Task 5 и R55). Положение 1 — 16' у S3 и TRIANGLE у S2. Модель берётся производителя, если доступна, иначе строится по чертежу и сверяется с ним.
- [ ] **Шаг 2.** Тесты:
  - положение 1 через цепи площадок;
  - вне блоков S2/S3 плата прежняя;
  - COMPARE без изменений;
  - модель в посадочном месте (смещение 0).
- [ ] **Шаг 3.** `verify.sh … part1`, копии в `before/task5g/`, замена рабочих файлов. Затем обновить candidate, заново собрать медь, прогнать проверку выводов (выход 0), записать новую базу и повторить разбор. Рендер, коммит.


### Task 5h. Убрать J7, J8, J20: плитка кнопок и светодиодов идёт прямо к synth (решение пользователя 7 ноября)

Пользователь решил подключать плитку 1U (SW8–SW14, D40–D46) прямо к разъёмам synth J7 и J8. Сейчас она идёт через ленту на J20 control board, а оттуда через J7 и J8.

- **Synth J7 (8 выводов):** линии светодиодов, транзисторы Q15–Q21 на synth.
- **Synth J8 (8 выводов):** линии кнопок, диоды D19–D25 и R64 на synth.

Control board теряет J7, J8, J20, их 16 цепей SWB_* и 32 метки. Эти цепи соединяют только J7, J8 и J20 между собой, больше ни с чем на плате они не связаны.

**Файлы:**
- `sh101-control/*.kicad_sch` — удалить блоки символов, меток и проводов этих трёх деталей и заметку, текстом;
- `.kicad_pcb` — удалить блоки J7, J8, J20 через candidate и `splice`;
- `tools/check_fit.py` — в PAIRS не остаётся пар J7/J8, ожидается 51 контакт;
- `tools/verify.sh` и сводка — новые ожидаемые числа;
- `mechanical/service-manual-check/cmp/compare.py` — J7/J8 вынесены, как S1;
- `tools/assign_nets.py` (CONTACT_NET) — контакты P26–33 и P49–56 больше не источники цепей;
- `CLAUDE.md` — список неизменных разъёмов.

- [ ] **Шаг 1.** Тесты:
  - в схеме и на плате нет J7, J8, J20 и цепей SWB_*, остальной текст побайтно прежний;
  - check_fit даёт 51 контакт, 7 отверстий и 0.000;
  - COMPARE без расхождений, кроме объявленных (S1, J7, J8).
- [ ] **Шаг 2.** Внести изменения, затем:
  - `verify.sh … part1` с новыми ожидаемыми числами;
  - копии в `before/task5h/`;
  - заменить рабочие файлы;
  - обновить candidate, заново собрать медь (медь, у которой источником были только контакты J7/J8, становится мёртвой и уходит в задачу 12);
  - прогнать проверку выводов;
  - записать новую базу 12a, повторить разбор.
**Часть B. Все 16 движков на уровень S (Дополнение 3 спецификации, решение пользователя 7 ноября).** Делается в той же пересборке, что часть A.
- `rc/axes.py` (`SLIDER_SHIFT`) и `tools/apply_sliders30.py`: сдвиг каждого движка вдоль его оси вычисляется из цели «середина хода на высоте середины хода RV24», а не вписывается числом; RV24 остаётся на месте.
- Тесты: у всех 16 середина хода на одной высоте (разброс ≤ 0.01 мм), ось прежняя (отклонение ≤ 0.114 мм, как в задаче 5d); корпуса не пересекают чужие корпуса и отверстия H1–H7; зазор площадок движков до чужих площадок не меньше правила платы.
- RV10 и R14, RV18 и R185: по Дополнению 3 — сначала меньше крепёжные площадки движка (кольцо по даташиту), потом, если нужно, сдвиг резистора. Каждое такое решение в отчёт.

- [ ] **Шаг 3.** Пробный участок задачи 12b не накладывать старым списком: положения площадок RV12–RV15 изменились. Запустить исправленный `pilot12b` (окно параметром) на новой базе и получить новый `adaptations.json`; DRC окна 0 ошибок и 0 несоединённых внутри. Коммит.

Плитку 1U (задача 14) потом переделать под два кабеля 1×8 к synth J7/J8. На synth в отверстия J7/J8 ставятся угловые штыревые разъёмы 1×8 с шагом 2.54 мм, кабели идут вбок в зазоре между платами 12 мм. Плата synth Rev-A не меняется, меняется только тип разъёма при сборке (решение пользователя 7 ноября).

### Task 12a. Разбор нарушений и инструменты подгонки

Поправка 7 ноября: задача 12 разбита на три части. Разбор показал, что DRC обрезает счёт: clearance останавливается на 499, а замыкания, hole_clearance, solder_mask_bridge и track_dangling — на 199. Без разбора по причинам и участкам объём работы не оценить. Плату в этой задаче не меняем.

**Файлы:** `tools/adapt.py`, `tools/drc_triage.py`, `tests/test_adapt.py`, `work/t12/triage.json`, `work/t12/triage.md`.

**`tools/adapt.py <pcb> adaptations.json`:**
- применяет к результату задачи 11 список правок `[{"id","where":[x,y],"reason","remove":[uuid],"add":[block-text]}]`;
- правит только текст и добавляет блоки `segment`, `via` и `zone`;
- не сохраняет плату через pcbnew, потому что при загрузке KiCad переносит цепи на медь без цепи (`work/t11/propagation.json`);
- повторный запуск даёт тот же файл.

**`tools/drc_triage.py`:**
- даёт настоящие счёты DRC, которые не упираются в ограничение (например, прогон по полосам на scratch-копиях);
- относит каждое нарушение и каждую несоединённую пару к участку (окна по 50 мм) и к причине:
  - деталь с другой раскладкой (RV, S, SW);
  - площадка оставленной детали больше оригинальной;
  - кусок меди без цепи или с несколькими цепями;
  - перемычка или переходное;
  - сдвинутый разъём;
  - непривязанная полоса рисунка;
  - не медь (маска, шелкография, контуры деталей).

- [ ] **Шаг 1.** Тесты `adapt.py`:
  - применение и откат правки;
  - текст вне правок побайтно прежний;
  - отказ, если UUID не найден.
- [ ] **Шаг 2.** Реализовать оба инструмента. Записать разбор: таблицу «участок × причина» с настоящими счётами и по 2–3 примера на причину с кропами.
- [ ] **Шаг 3.** Предложить правила подгонки для каждой причины. Например:
  - перекрещивание вывода 1 и движка у PTA3043 через F.Cu и два переходных вне корпуса;
  - для маски — настройку платы (минимальная перемычка маски), если нарушение не в меди.

  Коммит.

### Task 12b. Пробный участок VR12–VR15 до чистого DRC

**Окно:** x 200–300, y 150–222.

- [ ] **Шаг 1.** По правилам 12a записать правки окна в `work/adaptations.json` и применить их к candidate через `adapt.py`. Требования:
  - сохранять оригинальный путь меди;
  - у чужой площадки делать разрез и короткую подводку;
  - зазор 0.4 мм.
- [ ] **Шаг 2.** Внутри окна 0 ошибок DRC и 0 несоединённых. Записать время и число правок по причинам, рендер до и после.
- [ ] **Шаг 3.** Поправить правила 12a по опыту окна. Коммит.

### Task 12c. Остальная плата до чистого DRC

- [ ] **Шаг 1.** Пройти остальные окна по порядку правилами 12b. Сюда же:
  - R197 ↔ P85 (R38);
  - сшивки #76, #84, #87, #92, #96 (8b);
  - шесть кусков без цепи из R43;
  - разъём J6 (сдвиг около 9 мм);
  - C64;
  - отверстия M3 ⌀3.2 под стойки панели по `panels/standoffs.json` (план панели, задача 2) с зазором 0.4 мм до меди.
- [ ] **Шаг 2.** Повторять `verify.sh … final` до результата:
  - `DRC errors=0 unconnected=0 parity=0`;
  - `FIT contacts=51 holes=7 max=0.000`;
  - `COMPARE split=2 merged=0 missing=['J7','J8','S1']`;
  - ERC без изменений.
- [ ] **Шаг 3.** Коммит.

### Task 13. Отчёт — затем остановка и замена рабочих файлов

**Файлы:** создать `rc/report.py`, `tests/test_report.py`, `work/overlay.png`, `work/overlay-diff.png`. Изменить `mechanical/roland-copper/README.md`.

**Интерфейсы:**
- `rc.report.metrics(orig_copper_mm: np.ndarray, new_copper_mm: np.ndarray, region) -> dict`, ключи `iou`, `orig_covered`, `extra`. Обе маски растрируются в мм с шагом 0.05 внутри `ORIG_REGION`.
- `overlay-diff.png`: зелёным медь, совпавшая с оригиналом; красным — оригинальная медь, которой нет; синим — новая медь, которой не было. Места из `adaptations.json` подписаны номерами.

- [ ] **Шаг 1.** Написать тест:

```python
def test_identical_masks_iou_1():
    assert metrics(M, M, R)["iou"] == pytest.approx(1.0)
```

- [ ] **Шаг 2.** Запустить и увидеть FAIL, реализовать, запустить и увидеть PASS.
- [ ] **Шаг 3.** Сгенерировать изображения и метрики. В README (на русском) записать:
  - итоговые числа `verify.sh`;
  - `iou` и `orig_covered`;
  - остатки совмещения;
  - таблицу мест подгонки;
  - ссылки на `bom.md`.
- [ ] **Шаг 4.** **ОСТАНОВКА.** Показать пользователю `overlay-diff.png` и README. Дальше идти только после «да».
- [ ] **Шаг 5.** Проверить, что KiCad закрыт, скопировать candidate в `sh101-control/`, повторить `verify.sh sh101-control final`. Ожидается тот же PASS.
- [ ] **Шаг 6.** Коммит (если пользователь согласен).

### Task 14. Плитка Intellijel 1U с кнопками и светодиодами

Дополнение 1 спецификации. Выполняется после Task 13.

**Файлы:** создать `sh101-sw-1u/sh101-sw-1u.kicad_pcb` и `sh101-sw-1u/README.md`.

**Интерфейсы:**
- Размеры платы и положение отверстий крепления панели берутся из технических условий Intellijel 1U (intellijel.com/support/1u-technical-specifications/), ширина в HP указывается в README.
- Кнопки SW8–SW14 стоят в один ряд, равномерно. Светодиоды D40–D46 — над своими кнопками, порядок слева направо как на листе SW BOARD OPH177-3. Два ответных разъёма `J1` и `J2` (1×8, 2.54 мм) расположены так, чтобы два кабеля 1×8 шли прямо к synth J7 и J8 (Дополнение 4).

- [ ] **Шаг 1.** Расставить детали. Записать размеры из технических условий Intellijel и ссылку на них в README.
- [ ] **Шаг 2.** Развести 2 слоя, зазор 0.4 мм.
- [ ] **Шаг 3.** Запустить DRC (`--schematic-parity`). Ожидается 0 ошибок, 0 неразведённых, 0 расхождений. ERC без ошибок.
- [ ] **Шаг 4.** Проверить, что `verify.sh sh101-control final` по объединённому netlist по-прежнему проходит.
- [ ] **Шаг 5.** Коммит.
