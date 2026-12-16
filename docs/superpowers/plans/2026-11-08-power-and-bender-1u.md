# Питание и замена BENDER BOARD — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Цель:** довести до заказа плату питания `sh101-power`, плату `sh101-io-1u` и панель 55HP, с которыми SH-101 включается и играет от CV IN и GATE IN, не меняя synth Rev-A и control board.

**Архитектура:** сначала закрываются детали (задача 1) и схемы проверяются в ngspice (задача 2). Схемы KiCad и тест соответствия Rev-A — задача 3, затем обе платы (задачи 4, 5) и панель по координатам платы (задача 6). Кабельная карта, BOM, инструкция, файлы заказа и согласование с корпусом замыкают работу.

**Технологии:** Python venv `mechanical/roland-copper/.venv` (pytest, shapely), ngspice (`/opt/homebrew/bin/ngspice`), KiCad Python и `kicad-cli` (пути в `CLAUDE.md`), генераторы панелей `panels/tools/`.

**Спецификация:** `docs/superpowers/specs/2026-11-08-power-and-bender-1u-design.md`. Числа и таблицы берутся оттуда. **Журнал:** `.superpowers/sdd/2026-11-08-power-bender/progress.md`.

## Global Constraints

- Файлы synth Rev-A и `sh101-control/*` не меняются; `tools/check_fit.py` и `verify.sh sh101-control final` проходят.
- Файлы сессии case-4u (`mechanical/case/*`, `add_case.py`) меняет только эта сессия, по задаче 9.
- Детали только Mouser, DigiKey, LCSC, наличие со страницы товара. Шнур 230 В — только по решению пользователя (задача 1).
- Шины: сырая + 17,5 В (LM317, 240 Ом, 3,01 кОм + подстроечный 200 Ом; с 16 декабря 2026 — 18,4 В и 3,24 кОм), сырая − −10 В (TPS7A3001, запасной LM337 −9,5 В при подтверждённом запасе), +9 В (LM317 от сырой +, 240 Ом и 1,5 кОм). TL074 питается +15 В от местного 78L15 и −10 В. Рабочий вход 11,4–12,6 В.
- Плата питания 120 × 80 мм, отверстия M3 (6; 6), (114; 6), (6; 74), (114; 74) от угла платы (шаг 108 × 68 из `geometry.json`).
- Панель 279,06 × 39,65 мм, 1,6 мм, отверстия x = 10,06; 139,53; 269,00, y = 3,0 и 36,65, нормы `panels/fab.md`. Ось ряда y = 18,85 от верха панели; окно между шинами y = 7,6…30,05.
- Значения деталей — единый файл `mechanical/power/values.json`: его читают и `.cir`, и тест схем KiCad.
- Плата 1U на глубине не меньше 11 мм от задней плоскости панели, сборка с разъёмами не глубже 30 мм.
- Ветка `fit-control-to-rev-a`, без push, коммиты явными путями, файлы до 5 МБ, строка `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. `mechanical/power/sim/work/` в git не идёт.
- Модели — по разделу «Агенты и модели» `CLAUDE.md`. Заказ, загрузка на заводы — только пользователем.

## Review Focus

1. **Перевёрнутый разъём на кабеле.** Контакт 1 корпуса Mini-PV у Rev-A не совпадает с контактом 1 платы 1U: сигналы приходят в зеркальном порядке. Тест в задаче 7.
2. **Стопка модулей перепутана.** Выход − M1 должен быть на +12S, выход + M2 — на GND; иначе шины неверного знака. Тест в задаче 3.
3. **Шины без нагрузки или при коротком замыкании стабилизатора.** Сырая − не должна превысить 16 В модуля (C8), сырая + — 25 В. Тест в задаче 2.
4. **J10.5 оказался на земле или октавные линии разомкнуты.** Тест в задаче 3.
5. **Гнездо CV IN при вставленном штекере.** Размыкание должно отключать CV OUT от входа; при обратном порядке контактов CV IN не работает. Тест в задаче 3.

---

### Task 1. Детали

**Исполнитель:** Haiku (браузер, цифры со страницы товара), данные и тест DeepSeek. Ревью: контроллер.

**Файлы:** создать `mechanical/power/parts.json`, `mechanical/power/tests/test_parts.py`.

**Produces:** `parts.json` — `{"<MPN>": {"kind", "source", "stock", "price", ...}}`. Виды: `dcdc` (`min_load_ma`, `ripple_mv`, `fsw_khz`, `isolated_v`), `reg`, `opamp`, `jfet` (`vp_v`, `idss_ma`), `jack` (`bushing_d`, `body`, `height_from_pcb`, `pins`), `pot` (`r`, `taper`, `height`), `switch` (`positions`, `act_top`), `tvs`, `ptc`, `housing`, `contact`, `adapter`, `cord`.

- [ ] **Шаг 1.** Тест `test_every_part_has_source`: есть MEE1S1212SC, GST18A12-P1J, TL074, SMAJ18A, SMAJ13A; у каждого `source`; `height_from_pcb ≥ 11` у гнёзд; есть 78L15; `min_load_ma` заполнен у `dcdc`; `bushing_top ≥ 11 + 1,6 + 2` у гнёзд и потенциометров (резьба выходит за лицо панели). Запустить: FAIL.
- [ ] **Шаг 2.** Открыть даташиты и страницы товара для: MEE1S1212SC (минимальная нагрузка, пульсации, допускается ли соединять выход с входом); TPS7A3001 или LM337 (падение при 15 мА); замены JFET 2SK30A-GR (Vp −0,4…−3 В, Idss 1–6 мА); гнезда 3,5 мм TS с размыканием; PTV09 100 кОм A и 2 МОм A; C&K L-series ON-OFF и на 3 положения; TL074 в DIP-14; PTC 0,5 А, 100 мА, 50 мА; корпусов Mini-PV на 1 (или 2), 3, 4, 7 и 10 контактов; TVS SMAJ18A и SMAJ13A (напряжение при малом токе); Шоттки; 78L15; транзисторов и диодов приглушения TR7, TR8, D3–D5.
- [ ] **Шаг 3.** Если потенциометра 2 МОм A нет: 1 МОм A и C10 0,68 мкФ. Если TPS7A3001 нет: LM337 −9,5 В. Обе замены записать в `progress.md`.
- [ ] **Шаг 4.** Лист JACK BOARD A (PDF стр. 7): подтвердить размыкания EXT CLK (на CLK) и HOLD (на GND) и соответствие J13. При расхождении — остановиться и спросить пользователя.
- [ ] **Шаг 5.** Шнур: спросить пользователя о шнуре C13 с вилкой SI-32. Записать решение в `parts.json` и `progress.md`.
- [ ] **Шаг 6.** Заполнить `parts.json`, прогнать тест: PASS. Коммит.

### Task 2. Симуляция

**Исполнитель:** DeepSeek. Ревью: DeepSeek, контроллер проверяет результаты запуском.

**Файлы:** создать `mechanical/power/values.json`, `mechanical/power/sim/circuits/{psu,portamento,vco_mod,audio}.cir`, `mechanical/power/sim/sim.py`, `mechanical/power/tests/test_sim.py`.

**Interfaces:** Produces `sim.run(name: str, params: dict) -> dict[str, float]` (запуск ngspice `-b`). Consumes модели деталей из `parts.json`.

- [ ] **Шаг 1.** Тесты, значения спецификации:

```python
@pytest.mark.parametrize("vin", [11.4, 12.0, 12.6])
@pytest.mark.parametrize("i_ma", [5, 45, 60])
def test_rails_regulate(vin, i_ma):
    r = sim.run("psu", dict(vin=vin, ip=i_ma, im=15))
    assert r["vp"] == approx(17.5, abs=0.5) and r["vm"] == approx(-10.0, abs=0.5) and r["v9"] == approx(9.06, abs=0.3)

@pytest.mark.parametrize("vin", [11.0, 13.0])
def test_no_damage_out_of_range(vin):
    r = sim.run("psu", dict(vin=vin, ip=0, im=0))
    assert 0 < r["vp_max"] < 25.0 and -16.0 < r["vm_min"] < 0

@pytest.mark.parametrize("vin", [12.6, 13.0])
@pytest.mark.parametrize("short", ["u_pos", "u_neg", "u_9"])
def test_regulator_short_with_ptc_and_tvs(short, vin):
    r = sim.run("psu", dict(vin=vin, short=short, ptc=True, tvs=True))
    assert r["vp_max"] < 25.0 and -16.0 < r["vm_min"]

def test_vco_mod():
    assert sim.run("vco_mod", dict(v13=5.0))["v72"] == approx(5.0, abs=0.01)
    assert (sim.run("vco_mod", dict(v13=6.5))["v72"] - 5.0) / 1.5 == approx(-0.667, rel=0.02)

def test_portamento_modes():
    v = values()                                    # values.json: VR2 and C10
    for cv in (0.4, 2.5, 7.0):                      # JFET must stop conducting across the CV range
        assert sim.run("portamento", dict(mode="off", cv=cv))["tau_ms"] < 5
    assert sim.run("portamento", dict(mode="on", cv=0.4))["tau_ms"] == approx(v["VR2"] * v["C10"] * 1e3, rel=0.2)
    auto = sim.run("portamento", dict(mode="auto", gate=[(0, 0), (1, 5)], porta_off=0))
    assert auto["glide_on_gate_edge"] is True
    assert sim.run("portamento", dict(mode="auto", porta_off=1))["tau_ms"] < 5

def test_audio():
    assert abs(sim.run("audio", dict(vca=5.0))["vout_dc"]) < 0.005
    full = sim.run("audio", dict(vca=5.0, ac=1.0, volume=1.0))["vout_ac"]
    assert 0.4 < full < 1.1 and sim.run("audio", dict(vca=5.0, ac=1.0, volume=0.0))["vout_ac"] < 0.01
    assert sim.run("audio", dict(power_step=True))["vout_peak"] < 0.1   # TR7/TR8 mute at turn-on
```

- [ ] **Шаг 2.** Запустить: FAIL.
- [ ] **Шаг 3.** Написать схемы и `sim.run`. Схема портаменто — по листу и таблице спецификации, с JFET 2SK208-GR (`models/2sk208.lib`), затвор по узлу TR4/TR5/D1 из спецификации. Модули DC-DC — нерегулируемый источник: выход = вход × коэффициент минус падение по току, из даташита. PTC — модель с порогом. Номиналы — из `values.json`; при замене 1 МОм/0,68 мкФ `values.json` меняется, тест читает R и C оттуда.
- [ ] **Шаг 4.** Запустить: PASS. Если JFET не даёт режимов, остановиться и выбрать другой с пользователем.
- [ ] **Шаг 5.** Коммит.

### Task 3. Схемы KiCad и тест соответствия Rev-A

**Исполнитель:** Opus (high). Ревью: Opus (high), второе DeepSeek.

**Файлы:** создать `sh101-power/sh101-power.kicad_{pro,sch}`, `sh101-io-1u/sh101-io-1u.kicad_{pro,sch}`, `mechanical/power/tools/netlist.py`, `mechanical/power/tests/test_netlists.py`.

**Interfaces:** Produces `netlist.load(path) -> dict[tuple[str, str], str]` (`(ref, pin_number) → net`, через `kicad-cli sch export netlist`) и `netlist.components(path) -> dict[str, dict]` (`value`, `MPN`). Имена выводов модуля в тестах — через словарь `MODULE_PINS` номера выводов MEE1S1212SC из даташита (задача 1). Разъём `J_J4` на плате 1U: контакт k = pad 69 + k Rev-A; цепи: `+12S`, `+24`, `-12RAW`, `RAW+`, `RAW-`, `P15V`, земля платы 1U `GND`. ref платы: `M1`, `M2`, `J_RAW`, `J_12V`, `J_POWER`, `J_9V`, `J_OP` (питание) и `J_J14`, `J_J10`, `J_J4`, `J_J6`, `J_J13`, `J_OP` (1U).

- [ ] **Шаг 1.** Тесты:

```python
def test_module_stack(power):
    assert power["M1", MODULE_PINS["+Vin"]] == power["M1", MODULE_PINS["-Vo"]] == "+12S"
    assert power["M1", MODULE_PINS["-Vin"]] == power["M2", MODULE_PINS["-Vin"]] == "GND"
    assert power["M1", MODULE_PINS["+Vo"]] == "+24"
    assert power["M2", MODULE_PINS["+Vin"]] == "+12S" and power["M2", MODULE_PINS["+Vo"]] == "GND"
    assert power["M2", MODULE_PINS["-Vo"]] == "-12RAW"

def test_power_switch_breaks_12v(power):
    assert power["J_12V", "1"] != "+12S" and power["J_POWER", "1"] != power["J_POWER", "2"]

def test_schottky_polarity(power):
    assert power["D_SP", "A"] == "GND" and power["D_SP", "K"] == "RAW+"
    assert power["D_SM", "K"] == "GND" and power["D_SM", "A"] == "RAW-"

def test_tvs_polarity(power):
    assert power["D_TVSP", "K"] == "RAW+" and power["D_TVSP", "A"] == "GND"
    assert power["D_TVSM", "K"] == "GND" and power["D_TVSM", "A"] == "RAW-"

def test_oct_links_and_not_ground(io):
    n = io["J_J10", "2"]
    assert n == io["J_J10", "3"] == io["J_J10", "5"] and n.startswith("/") and n != "GND"

@pytest.mark.parametrize("jack,tip,normal", [("J_CVIN", "7", "9"), ("J_GATEIN", "8", "6"), ("J_CLKIN", "4", "5")])
def test_jack_normals(io, jack, tip, normal):
    assert io[jack, "T"] == io["J_J13", tip] and io[jack, "TN"] == io["J_J13", normal]
    assert io[jack, "T"] != io[jack, "TN"]

def test_hold_normal_to_ground(io):
    assert io["J_HOLD", "T"] == io["J_J13", "3"] and io["J_HOLD", "TN"] == "GND"

def test_spare_opamp_section_at_5v(io):
    assert io["U1", "12"] == io["J_J14", "4"]         # section 4 input + (TL074 pin 12)

def test_unused_inputs_at_5v(io):
    assert io["J_J4", "1"] == io["J_J4", "2"] == io["J_J14", "4"]
    assert io["J_J4", "3"] != io["J_J14", "4"] and io["J_J4", "4"] != io["J_J14", "4"]

def test_single_ground(io):
    assert io["J_J13", "10"] == "GND"
    assert ("J_J14", "5") not in io and ("J_J6", "110") not in io

def test_s3_pole_is_tr5_base(io):
    base = io["Q_TR5", "B"]                          # S3 common pole
    assert io["S_PORT", "COM"] == base
    assert io["Q_TR5", "C"] != base and io["R19", "2"] == io["Q_TR5", "C"]
    assert {io["S_PORT", "OFF"], io["S_PORT", "ON"], io["S_PORT", "AUTO"]} >= {"GND"}
    assert io["S_PORT", "OFF"] == io["R24", "1"] and io["S_PORT", "AUTO"] == io["R16", "1"]

def test_jfet_gate_network(io):
    assert io["D1", "A"] == io["Q_TR1", "G"] and io["D1", "K"] == io["Q_TR4", "C"]
    assert io["R14", "1"] == io["Q_TR4", "C"] and io["R14", "2"] == io["J_J13", "12"]

def test_values_match_kicad(io_comps):
    v = values()
    for ref, key in [("R_MODIN", "R_MODIN"), ("R_MODFB", "R_MODFB"), ("R_MODP", "R_MODP"), ("C10", "C10"), ("RV_PORT", "VR2")]:
        assert parse_value(io_comps[ref]["value"]) == approx(v[key], rel=0.01)

def test_opamp_rails(io):
    assert io["U1", "4"] == "P15V" and io["U1", "11"] == "RAW-"

BASE = "3d86911"
def test_protected_files_unchanged():
    paths = ["sh-101.kicad_sch", "sh-101.kicad_pcb"]
    assert subprocess.run(["git", "diff", "--exit-code", "Rev-A", "--", *paths]).returncode == 0
    assert subprocess.run(["git", "diff", "--exit-code", BASE, "--", "sh101-control", "mechanical/roland-copper/tools/verify.sh", "tools/check_fit.py"]).returncode == 0
```

- [ ] **Шаг 2.** Запустить: FAIL.
- [ ] **Шаг 3.** Нарисовать обе схемы по разделам спецификации: питание и защита; пункты 1–6 схемы 1U; органы панели. Портаменто и приглушение — номиналы с листа, сверить с PDF стр. 7; R17 в цепи затвора TR1. Шоттки, минимальная нагрузка и 78L15 — по спецификации. Все разъёмы и органы панели — с полем MPN из `parts.json`.
- [ ] **Шаг 4.** ERC 0 для обеих. Тесты: PASS.
- [ ] **Шаг 5.** Коммит.

### Task 4. Плата питания

**Исполнитель:** Opus (high). Ревью: Opus (high), второе DeepSeek.

**Файлы:** создать `sh101-power/sh101-power.kicad_pcb`, тест `mechanical/power/tests/test_power_pcb.py`.

- [ ] **Шаг 1.** Тесты: контур 120 × 80, четыре отверстия на координатах из Global Constraints, высота деталей до 25 мм, разъёмы у края со стороны прохода проводов.
- [ ] **Шаг 2.** Запустить: FAIL.
- [ ] **Шаг 3.** Разместить и развести. Токи импульсов модулей замыкаются на своей плате; модули и LC отдельно от стабилизаторов; провод земли J_RAW от узла стабилизаторов.
- [ ] **Шаг 4.** DRC `--schematic-parity` 0/0/0, шелкография без предупреждений, тесты PASS.
- [ ] **Шаг 5.** Коммит.

### Task 5. Плата 1U

**Исполнитель:** Opus (high). Ревью: Opus (high), второе DeepSeek.

**Файлы:** создать `sh101-io-1u/sh101-io-1u.kicad_pcb`, тест `mechanical/power/tests/test_io_pcb.py`.

**Produces:** положения органов (`J_*`, `RV_VOL`, `RV_PORT`, `S_POWER`, `S_PORT`) — их читает задача 6; смещение платы к панели `panel_offset = (dx, dy)` записано в `sh101-io-1u/panel_map.json`. Координаты центров, x от левого края панели: POWER 20, VOLUME 46, OUT 68, PORTAMENTO 98, OFF/ON/AUTO 122, CV IN 152, GATE IN 174, EXT CLK 196, HOLD 218, CV OUT 240, GATE OUT 262.

- [ ] **Шаг 1.** Тесты: контур не шире панели; центр каждого органа на оси ряда и на x из списка, ±0,05; тело каждого органа целиком внутри окна y = 7,6…30,05; глубина с разъёмами ≤ 30 мм; узел 2 МОм — охранное кольцо не уже 0,5 мм вокруг площадок и без шелкографии в 1 мм от них (проверка по дорожкам и шелкографии).
- [ ] **Шаг 2.** Запустить: FAIL.
- [ ] **Шаг 3.** Разместить и развести. ОУ и цепь портаменто вдали от разъёмов шин; земля 1U — только от J_J13 и J_J6.
- [ ] **Шаг 4.** DRC `--schematic-parity` 0/0/0, тесты PASS.
- [ ] **Шаг 5.** Коммит.

### Task 6. Панель 55HP

**Исполнитель:** DeepSeek. Ревью: DeepSeek, контроллер выборочно проверяет diff.

**Файлы:** создать `panels/tools/panel_io_geom.py`, `panels/tools/make_panel_io.py`, `panels/tools/check_panel_io.py`, проект `panels/sh101-panel-io/`, тест `panels/tests/test_panel_io.py`.

**Interfaces:** Consumes `panel_geom.Opening`, `opening_geometry`, `make_panel.gr_rect`, `npth`, `LAYERS`, `SETUP`, `DRU`, `_pro`; `sh101-io-1u.kicad_pcb`. Produces `panel_io_geom.outline(pcb)`, `rail_holes(outline)`, `openings(pcb, parts, panel_map)`: координаты платы в панель через `panel_map.json`.

- [ ] **Шаг 1.** Тесты: размер панели; шесть отверстий на заданных x, y; каждое окно над своим органом; окна ≥ 1,5 мм до края и отверстий; панель не зеркальна (POWER слева, GATE OUT справа); шелкография не заходит в окна, отступ ≥ 0,3 мм.
- [ ] **Шаг 2.** Запустить: FAIL.
- [ ] **Шаг 3.** Генератор по образцу `make_panel_1u.py`. Подписи органов — как в таблице спецификации, группы рамками: BENDER отсутствует, логотипа Roland нет. Минимальные размеры `fab.md`.
- [ ] **Шаг 4.** DRC 0, `check_panel_io` пуст, тесты PASS.
- [ ] **Шаг 5.** Коммит.

### Task 7. Кабели, BOM, инструкция

**Исполнитель:** DeepSeek. Ревью: DeepSeek, контроллер.

**Файлы:** создать `mechanical/power/cables.json`, `mechanical/power/tests/test_cables.py`, `mechanical/power/README.md`; изменить `mechanical/roland-copper/tools/make_bom.py` и его таблицу, `mechanical/roland-copper/bom.md`.

**Produces:** `cables.json`: `[{"name", "from_ref", "to_ref", "from_pin1_xy", "to_pin1_xy", "pairs": [[from_pin, to_pin]], "length_mm", "route_mm": [[x, y, z]]}]`.

- [ ] **Шаг 1.** Тесты: каждая строка таблицы контактов спецификации соответствует цепи netlist Rev-A и цепи платы 1U; у каждого кабеля контакт 1 с обоих концов указан в `cables.json`, порядок проверен геометрически: по `from_pin1_xy`, `to_pin1_xy` и шагу контактов обоих разъёмов контакт k приходит на k и кабель не перекручен (тест падает на зеркальном разъёме); длины не меньше расчётных по `geometry.json` (150–250 мм).
- [ ] **Шаг 2.** Запустить: FAIL.
- [ ] **Шаг 3.** Заполнить `cables.json`, рассчитать длины. В README: ручные соединения на Rev-A (C1, C8, стяжка, перемычки J15, пустой J13.1), обжим кабелей, порядок первого включения из спецификации дословно по шагам.
- [ ] **Шаг 4.** BOM через `make_bom.py`: новые строки, существующие разделы не теряются (тест сравнивает строки до и после); каждая деталь обеих схем есть в BOM (тест по `netlist.components`).
- [ ] **Шаг 5.** Тесты PASS. Коммит.

### Task 8. Файлы заказа и рендеры

**Исполнитель:** DeepSeek. Ревью: контроллер смотрит рендеры, пользователь утверждает.

**Файлы:** `sh101-power/fab/`, `sh101-io-1u/fab/`, `panels/sh101-panel-io/fab/`, `mechanical/blender/add_power_io.py`.

- [ ] **Шаг 1.** Gerber и сверловка `kicad-cli` по образцу `make_outputs.py`; проверка: файлы не пустые, контур совпадает с размером платы.
- [ ] **Шаг 2.** Рендеры KiCad двух плат и панели. Сцена Blender: плата питания, плата 1U, панель, кабели; существующие скрипты не ломаются.
- [ ] **Шаг 3.** Показать рендеры пользователю, получить утверждение.
- [ ] **Шаг 4.** Коммит файлов до 5 МБ.

### Task 9. Корпус

**Исполнитель:** сессия case-4u; контроллер передаёт числа и проверяет результат.

**Файлы:** правит только case-4u: `mechanical/case/tools/case_geom.py`, `mechanical/case/out/*`.

- [ ] **Шаг 1.** Передать case-4u: колонки M3 на осях s = 5,4 и s = 39,05: x = 259,10; 388,57; 518,04 от левого торца шины (край панели 3U на 0,12 мм правее торца). Глубина платы 1U и панель из задач 5, 6.
- [ ] **Шаг 2.** Проверить: в `geometry.json` появились колонки, `add_case.py --no-render` даёт код 0, проверки стенок проходят.
- [ ] **Шаг 3.** Итоговая проверка: `tools/check_fit.py`, `verify.sh sh101-control final`, `test_rev_a_files_unchanged`. Коммит журнала.

## После задач

Отчёт об ошибках по каждому исполнителю (раздел «Агенты и модели» в `CLAUDE.md`), строка `Task N: errors — …` в журнале. Финальное ревью всей ветки — Opus. Первое включение делается после изготовления, порядок в `mechanical/power/README.md`.
