"""Write bom.csv and bom.md from candidates.json (Task 4).

Deviation of a candidate = rc.deviation.best_fit(pins_mm, target).max_dev, worst over the candidate's refs.
Targets: holes-curated.json "parts" for the BOM groups, work/targets.json (automatic) for R/C/D/Q/U.
Lugs: candidate lugs_mm moved by the same rotation/shift as the pins, compared with holes-curated.json "lugs".
"""
import csv
import json
import math
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.deviation import best_fit  # noqa: E402
from rc.targets import load_curated, lugs_for  # noqa: E402

CSV_COLS = ["group", "refs", "rank", "mpn", "maker", "distributor", "url", "stock", "checked", "lifecycle",
            "max_dev_mm", "step_url"]
GROUP_ORDER = ["RV10-25", "RV9", "S2/S3", "SW4/SW5", "S6", "S7", "Q", "U17", "U18", "D35/38/39", "LED", "R", "C"]


def load_targets():
    curated = load_curated()
    tg = {k: v for k, v in curated["parts"].items()}
    auto = ROOT / "work" / "targets.json"
    if not auto.exists():
        sys.exit("work/targets.json missing: run tools/deviation_report.py first")
    for k, v in json.loads(auto.read_text()).items():
        tg.setdefault(k, v)
    return curated, tg


def transform(pts, fit):
    t = math.radians(fit.rot)
    c, s = math.cos(t), math.sin(t)
    return [(x * c - y * s + fit.dx, x * s + y * c + fit.dy) for x, y in pts]


def evaluate(cand, curated, tg):
    """Per-ref fits -> dict with worst deviation and the details bom.md shows."""
    per = []
    for ref in cand["refs"]:
        if ref not in tg:
            continue
        pins = cand.get("pins_mm_by_ref", {}).get(ref, cand["pins_mm"])
        f = best_fit(np.array(pins, float), np.array(tg[ref], float))
        orig_lugs = lugs_for(curated, ref)
        lug_dev = None
        if orig_lugs and cand.get("lugs_mm"):
            moved = transform(cand["lugs_mm"], f)
            lug_dev = max(min(math.hypot(ox - mx, oy - my) for mx, my in moved) for ox, oy in orig_lugs)
        per.append(dict(ref=ref, dev=f.max_dev, kicad_rot=f.kicad_rot, extra=len(f.extra_pads),
                        missing=len(f.missing_targets), n_lugs=len(orig_lugs), lug_dev=lug_dev))
    if not per:
        return dict(dev=None, worst=None, rots=[], extra=0, missing=0, lug=None, n_orig_lugs=0)
    worst = max(per, key=lambda p: p["dev"])
    lugs = [p["lug_dev"] for p in per if p["lug_dev"] is not None]
    return dict(dev=worst["dev"], worst=worst["ref"], rots=sorted({p["kicad_rot"] for p in per}),
                extra=max(p["extra"] for p in per), missing=max(p["missing"] for p in per),
                lug=max(lugs) if lugs else None, n_orig_lugs=max(p["n_lugs"] for p in per))


def write_csv(cands, evals, path):
    with path.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(CSV_COLS)
        for c, e in zip(cands, evals):
            w.writerow([c["group"], " ".join(c["refs"]), c["rank"], c["mpn"], c["maker"], c["distributor"],
                        c["url"], c["stock"], c["checked"], c["lifecycle"],
                        "" if e["dev"] is None else f"{e['dev']:.3f}", c["step_url"]])


# ----------------------------------------------------------------------------------------- bom.md (Russian)
GROUP_TITLE = {
    "RV10-25": "Движковые потенциометры RV10–RV25",
    "RV9": "Поворотный потенциометр RV9 (TUNE)",
    "S2/S3": "Галетные переключатели S2 (WAVEFORM), S3 (RANGE)",
    "SW4/SW5": "Движковые переключатели SW4 (PULSE WIDTH), SW5 (SUB)",
    "S6": "Движковый переключатель S6",
    "S7": "Движковый переключатель S7",
    "Q": "Транзисторы Q38–Q42",
    "U17": "U17 — CD4013",
    "U18": "U18 — TL022",
    "D35/38/39": "Диоды D35, D38, D39",
    "LED": "Светодиоды D36, D37, D40–D46",
    "R": "Резисторы (33 шт.)",
    "C": "Конденсаторы C60, C61, C63, C64, C162",
}
GROUP_TEXT = {
    "RV10-25": (
        "Дополнение 2 (решение пользователя 7 ноября 2026): у оригинала 16 движков ALPS с ходом 30 мм, прежняя "
        "запись «ход около 20 мм» была ошибкой. Стоят Bourns с ходом 30 мм и металлическим рычагом 15 мм: "
        "PTA3043-2015DPB104 (100 кОм B), PTA3043-2015DPA104 (100 кОм A) и PTL30-15O0-105A2 (1 МОм A, "
        "встроенный светодиод не используется). Корпус 45 × 9 мм против 38 × 7 мм у оригинала, поэтому выводы "
        "в отверстия оригинала не попадают: столбец «откл.» (подгонка только по выводам) справочный, а при постановке "
        "по оси выводы лежат в 3,2–5,5 мм от отверстий оригинала. Каждый движок поставлен "
        "так, что середина хода и ось рычага совпадают с серединой и осью корпуса оригинала на рисунке "
        "(правило R48, `holes-curated.json` → `bodies`); выводы и лапки получают новые отверстия, медь у них "
        "подгоняется в задаче 12. Наличие проверено на страницах товаров 7 ноября 2026; запасная строка — та "
        "же деталь у второго дистрибьютора. У PTA3043-2015DPA104 в строке описания Mouser написано «Lin», но "
        "атрибут Taper — Audio, а буква A в номере по даташиту означает логарифмическую характеристику."),
    "RV9": (
        "Раскладка RV9 в оригинале — прямоугольные пазы с низкой достоверностью (±0,3 мм, заметка Task 3): "
        "один вывод сверху и два снизу на расстоянии 1,7 мм друг от друга. Стандартный 9-мм потенциометр "
        "так не ложится. Взят Bourns PTV09A-4 (вал вверх, как сейчас), 100 кОм линейный. B104 заодно "
        "исправляет сегодняшнюю ошибку: в проекте стоит B103, то есть 10 кОм. Отклонение около 8 мм — медь "
        "под RV9 переделывается локально."),
    "S2/S3": (
        "Оригинал — 3P4T: 12 выводов по кольцу ⌀19,2 мм и 3 общих на ⌀13 мм, общие стоят между выводами "
        "кольца. На складе есть 3P4T с той же топологией: E-Switch KC34 (кольцо ⌀22,0, общие ⌀8,0) и "
        "C&K A304 (⌀22,2 / ⌀7,7). Число выводов совпадает (15 из 15), но кольцо больше на 2,8 мм, а общие "
        "ближе к центру на 2,5 мм. Поворот на произвольный угол почти не помогает: лучший — 6°, 2,52 мм. "
        "Сегодняшний SR1712F (10 выводов в два ряда) отличается сильнее (~5 мм). Наличие KC34A30.001NPS "
        "перепроверено: на странице DigiKey 801 шт. в основной панели цены ($7,40); число 76 на той же странице "
        "относится к замене A30415RNCQ. На Mouser этот номер под заказ (~11 недель), но там есть на складе "
        "KC-34-A-9.5-01-N-P-S — тот же KC34 с валом 9,5 мм."),
    "SW4/SW5": (
        "Оригинал — 2 ряда по 4 вывода, 4,0 мм между рядами, вдоль хода 0/4/8/16 мм, плюс 4 лапки по углам. "
        "По схеме используется SP3T. Взят DP3T, как разрешено правилом: так заняты все 8 отверстий. "
        "G-Switch SS-23H06 (вдоль хода 0/4/8/14, между рядами 2,5 мм) — ближайший из найденных. C&K L203 "
        "(4,6 × 5,72 мм) — запасной. Лапок нет ни у одного. SS-23H06 по даташиту переключается с "
        "перекрытием (shorting)."),
    "S6": (
        "Оригинал — DPDT: 3 ряда с шагом 4 мм по 2 вывода в 4,0 мм и 4 лапки. По схеме используется SPDT. "
        "C&K L102 (SPDT, один столбец с шагом 4,6) ложится на один столбец оригинала с отклонением 0,52 мм. "
        "DPDT L202 занимает все 6 отверстий, но столбцы у него в 5,7 мм вместо 4,0 (1,15 мм). Правило "
        "«брать больше полюсов» здесь не помогает, поэтому основной — L102."),
    "S7": (
        "Та же геометрия оригинала, что у SW4/SW5 (8 выводов и 4 лапки), схема — DP3T. Детали те же: "
        "основной G-Switch SS-23H06, запасной C&K L203."),
    "Q": (
        "Toshiba 2SC1815 и 2SA1015 сняты с производства. На LCSC есть аналоги JSCJ, UTC и YFW с цоколёвкой "
        "E-C-B, как у сегодняшнего посадочного места; цоколёвка проверена по их даташитам. У Blue Rocket "
        "2SA1015 цоколёвка B-C-E, поэтому он не взят. Выводы формуются на 2,54 мм (TO-92 Wide) под отверстия "
        "оригинала (~2,6 мм). 2,89 мм у Q42 — артефакт: третья автоматическая «дырка» на самом деле надпись "
        "TR42, проверено на кропе."),
    "U17": ("TI CD4013BE активен. Запасной — CD4013BEE4: тот же кристалл TI с другим покрытием выводов. "
            "onsemi MC14013BCPG и Nexperia HEF4013BP — Obsolete."),
    "U18": (
        "TL022 у TI в статусе ACTIVE (NRND только у TL022M). TL022CP на Mouser — 2 391 шт., у DigiKey 0. "
        "Замена не нужна. Запасной — TL062CP: входы лучше (200 пА против 100 нА), ток потребления выше "
        "(200 мкА на канал против 65). 1,65 мм — артефакт: у U18 найдено всего 2 автоматических отверстия, "
        "одно из них ложное (в выемке корпуса). На кропе площадки DIP-8 совпадают с оригиналом."),
    "D35/38/39": "1N4148 в DO-35, шаг выводов 10,16 мм — как у отверстий оригинала (9,8–10,0 мм).",
    "LED": ("Прямоугольные 2 × 5 мм, красные, выводы 2,54 мм. Цвет оригинала отдельно не проверялся. "
            "Отверстия есть только у D36, остальные светодиоды стоят в зоне SW-платы без изменения."),
    "R": (
        "Металлоплёночные 1/4 Вт Yageo MFR-25FBF52 (1 %, корпус 2,4 × 6,3 мм). Запасной — UNI-ROYAL "
        "MFR0W4F (LCSC); где его нет на складе, взят Yageo CFR-25 (углеродные, 5 %). Шаг формовки — 10,16 мм "
        "для всех, у R189 — 12,7 мм (пара отверстий оригинала — 12,79 мм). Отклонения 1,9–2,4 мм у R168, "
        "R179, R187 и 0,87 мм у R13 — артефакт автоматических отверстий: на кропах эти резисторы стоят с "
        "шагом ~10 мм ровно на сегодняшних площадках, а в пару попало отверстие соседа."),
    "C": (
        "C60 — 10 нФ с шагом 5 мм, C162 — 10 нФ с шагом 2,5 мм (как сегодня), керамика X7R 50 В. "
        "C61 — 10 мкФ неполярный, основной ⌀6,3 мм с шагом 2,5 мм (как сегодня), на 50 В. "
        "C63 — 2,2 мкФ 50 В, C64 — 1 мкФ 50 В, оба ⌀5 × 11 мм с шагом 2,0 мм."),
}


COMPROMISE_RU = {}


def fmt_dev(e):
    return "—" if e["dev"] is None else f"{e['dev']:.2f}"


def fmt_rot(e):
    return "/".join(str(int(r)) for r in e["rots"]) or "—"


def fmt_pins(c, e):
    if e["dev"] is None:
        return f"{len(c['pins_mm'])} выв., нет отверстий"
    return f"+{e['extra']} / −{e['missing']}"


def fmt_lug(c, e):
    if e["n_orig_lugs"] == 0:
        return "—"
    if not c.get("lugs_mm"):
        return f"нет лапок (у ориг. {e['n_orig_lugs']})"
    return f"{e['lug']:.2f}"


def write_md(cands, evals, path):
    by_group = {g: [(c, e) for c, e in zip(cands, evals) if c["group"] == g] for g in GROUP_ORDER}
    L = ["# BOM платы управления SH-101 (медь Roland 052H398-1)", "",
         "Дата проверки наличия: 2026-11-06, движки RV10–RV25 — 2026-11-07 (Дополнение 2). Каждая строка — деталь у Mouser, DigiKey или LCSC, на складе, без "
         "пометок EOL/NRND. Строки, которые нарушают другие требования (номинал, ход), помечены и перечислены в "
         "«Решениях». Данные: `candidates.json`. Таблица для заказа: `bom.csv`.", "",
         "Как читать столбцы:",
         "- **откл., мм** — `best_fit(pins_mm, исходные отверстия).max_dev`, худшее по позициям строки. Это "
         "насколько далеко хотя бы один вывод детали окажется от отверстия оригинала при лучшем повороте "
         "(0/90/180/270°) и сдвиге.",
         "- **kicad_rot** — угол для `SetOrientationDegrees` в KiCad, при котором достигается это отклонение.",
         "- **+лишн / −недост.** — выводы детали без отверстия оригинала / отверстия оригинала без вывода.",
         "- **лапки, мм** — худшее расстояние от лапки оригинала до ближайшей лапки детали при той же "
         "подгонке.",
         "- Для R, C, D, Q, U отверстия оригинала найдены автоматически (полнота ~70–80 %). Там, где "
         "отклонение большое, причина проверена на кропах — см. пояснения к группе.", "",
         "## Сводка (основные детали)", "",
         "| Группа | Позиции | Основная деталь | откл., мм | kicad_rot | +лишн / −недост. |",
         "|---|---|---|---|---|---|"]
    for g in GROUP_ORDER:
        for c, e in by_group[g]:
            if c["rank"] != "main":
                continue
            if g == "R":
                continue
            L.append(f"| {g} | {', '.join(c['refs'])} | {c['mpn']} ({c['maker']}) | {fmt_dev(e)} | "
                     f"{fmt_rot(e)} | {fmt_pins(c, e)} |")
    rmain = [(c, e) for c, e in by_group["R"] if c["rank"] == "main"]
    rdev = max((e["dev"] for _, e in rmain if e["dev"] is not None), default=None)
    L.append(f"| R | 33 шт., 16 номиналов | Yageo MFR-25FBF52-* | {rdev:.2f} (артефакт, см. ниже) | — | — |")
    L += [""]
    for g in GROUP_ORDER:
        L += [f"## {GROUP_TITLE[g]}", "", GROUP_TEXT[g], ""]
        if g == "RV10-25":
            L += ["| MPN | Номинал | Ход, мм | Высота рычага над платой, мм | Крепёжные выводы |", "|---|---|---|---|---|"]
            seen = set()
            for c, _ in by_group[g]:
                if c["mpn"] in seen:            # main and alt can be the same part from two distributors
                    continue
                seen.add(c["mpn"])
                L.append(f"| {c['mpn']} | {c['value']} | {c['travel_mm']} | ≈{c['lever_height_mm']} | "
                         f"{'есть, 4 лапки' if c['has_mount_pins'] else 'нет'} |")
            L.append("")
        L += ["| Ранг | Позиции | Номинал | MPN | Производитель | Дистрибьютор | Склад | Статус | откл., мм | "
              "kicad_rot | +лишн / −недост. | лапки, мм |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for c, e in by_group[g]:
            stock = f"{c['stock']:,}".replace(",", " ")
            link = f"[{c['mpn']}]({c['url']})"
            if "mouser.com/c/?q=" in c["url"]:
                link = f"{c['mpn']} ([поиск Mouser]({c['url']}))"
                stock = f"не проверено (в списке поиска: {stock})"
            L.append(f"| {c['rank']} | {', '.join(c['refs'])} | {c['value']} | {link} | "
                     f"{c['maker']} | {c['distributor']} | {stock} | {c['lifecycle']} | {fmt_dev(e)} | "
                     f"{fmt_rot(e)} | {fmt_pins(c, e)} | {fmt_lug(c, e)} |")
        notes = [f"- {c['mpn']}: {COMPROMISE_RU.get(c['mpn'], c['compromise'])}" for c, _ in by_group[g]
                 if c.get("compromise")]
        if notes:
            L += ["", "Отступления от требований:"] + notes
        L.append("")
    ev = {(c["group"], c["mpn"], c["rank"]): e for c, e in zip(cands, evals)}

    def d(g, mpn, rank="main"):
        return fmt_dev(ev[(g, mpn, rank)])

    L += [
        "## STEP-модели", "",
        "Прямых ссылок на STEP-файлы производителей или дистрибьюторов проверить не удалось: Bourns, C&K и "
        "E-Switch отдают модели через страницы продукта, Mouser — через свой ECAD-загрузчик. Поэтому "
        "`step_url = none` во всех строках. В `candidates.json` в поле `step_note` записано, где модель есть: "
        "для стандартных корпусов (DIP, TO-92, аксиальные R и D, радиальные C, светодиод 2 × 5) — модели "
        "стандартной библиотеки KiCad. Для движков, галетников и движковых переключателей модели нужно будет "
        "скачать вручную с сайтов производителей.", "",
        "## Решения для пользователя", "",
        "1. **Крепёжные выводы движков — решено 6 ноября 2026:** четыре лапки PTA остаются свободными (без "
        "GNDPWR, правило R13), у PTL30 лапок нет.",
        "2. **RV22, RV23, RV25 — решено 7 ноября 2026 (Дополнение 2):** PTL30-15O0-105A2, 1 МОм A, ход 30 мм; "
        "прежний вариант PTL20-10O0-105B2 (20 мм, линейный) снят вместе с остальными движками 20 мм.",
        "3. **Движки 100 кОм — решено 7 ноября 2026 (Дополнение 2):** PTA3043-2015DPB104 / -2015DPA104 с ходом "
        f"30 мм, поставлены по оси и середине корпуса оригинала (R48), а не по выводам (подгонка по выводам дала бы "
        f"{d('RV10-25', 'PTA3043-2015DPB104')} мм); медь у выводов подгоняется в задаче 12.",
        f"4. **RV9: {d('RV9', 'PTV09A-4020F-B104')} мм.** Перепроверить раскладку RV9 оригинала (низкая "
        "достоверность) или принять локальную переделку меди под PTV09A.",
        f"5. **S2/S3: {d('S2/S3', 'KC34A30.001NPS')} мм при совпадающем числе выводов (15/15).** Кольцо KC34 "
        "больше оригинала, а общие выводы ближе к центру. Принять с переделкой площадок по кольцу (запасной "
        f"C&K A30405RNCQ — {d('S2/S3', 'A30405RNCQ', 'alt')} мм)?",
        f"6. **SW4/SW5 и S7: {d('SW4/SW5', 'SS-23H06-G060')} / {d('S7', 'SS-23H06-G060')} мм, лапок нет** (4 "
        "отверстия оригинала остаются пустыми). Варианты: G-Switch SS-23H06 (LCSC, переключение с "
        f"перекрытием) или C&K L203011MS02Q ({d('SW4/SW5', 'L203011MS02Q', 'alt')} мм, 4 А).",
        f"7. **S6:** L102011MS02Q ({d('S6', 'L102011MS02Q')} мм, занимает 3 из 6 выводов) или "
        f"L202011MS02Q ({d('S6', 'L202011MS02Q', 'alt')} мм, все 6 выводов, столбцы 5,7 мм вместо 4,0).",
        "8. **К сведению, решение не нужно.** Отклонения > 1 мм у R (R168, R179, R187), Q42 и U18 — "
        "артефакты автоматического поиска отверстий, проверено на кропах. R167 и R184 из той же строки 220K — "
        "тоже артефакт: у них найдено по одному отверстию. Сами детали стандартные.",
        "9. **К сведению: несовпадение числа выводов у остальных групп** (U17 −3, светодиоды −1, C61/C63 +1, "
        "R ±1) объясняется неполным автоматическим поиском отверстий, а не деталями. «+1» — детектор нашёл "
        "только одно отверстие из двух (C61, C63, R14, R167, R169, R171, R173, R178, R183, R184, R186, R188, "
        "R191, R192, R193, R196). «−1» / «−3» — к детали приписаны чужие или ложные отверстия. У U17 на кропе "
        "найдены все 14 отверстий DIP-14, ни одно не пропущено. Три лишних: (316,05; 204,63) и (318,64; 204,78) "
        "— ложные срабатывания на надписи «IC17», (313,78; 205,59) — отверстие соседней площадки ниже "
        "корпуса. Лишнее отверстие у D36 (104,23; 156,61) — от соседа (на кропе не проверялось). У R170, R172, "
        "R174, R180, R182, R198 — по одному отверстию соседа.",
        ""]
    path.write_text("\n".join(L))


def main():
    cands = json.loads((ROOT / "candidates.json").read_text())
    curated, tg = load_targets()
    evals = [evaluate(c, curated, tg) for c in cands]
    write_csv(cands, evals, ROOT / "bom.csv")
    write_md(cands, evals, ROOT / "bom.md")
    for c, e in zip(cands, evals):
        print(f"{c['group']:10} {c['rank']:4} {c['mpn']:26} dev={fmt_dev(e):>5} rot={fmt_rot(e):7} "
              f"pins={fmt_pins(c, e):10} lugs={fmt_lug(c, e)}")


if __name__ == "__main__":
    main()
