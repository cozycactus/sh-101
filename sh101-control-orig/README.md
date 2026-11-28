# sh101-control-orig — плата control в размерах Roland (052H398-1)

Оригинальная плата control SH-101 (контрольная панель: движки, переключатели, S1 POWER). Медь перенесена со скана Roland
плавными дорожками, цепи — по схеме Rev-A (R22). Пара к synth orig (`../sh101-synth-rb-orig/`), платы соединяются гибкими шлейфами,
как у Roland (площадки P#). **Не заказывать:** установка в оригинальный SH-101 не проверена (R12), вопросы пользователю открыты.

## Как открыть
Открыть `sh101-control-orig.kicad_pro` в KiCad 10: плата `sh101-control-orig.kicad_pcb`, схема `sh101-control-orig.kicad_sch`.
Библиотеки берутся из `fp-lib-table` / `sym-lib-table` по относительным путям (`../lib`, `../mechanical/roland-copper/synth/lib`).
В `.kicad_pro` лежат 10 исключений DRC: 6 courtyard (решения R12 / R51 / R52 и C64 × RV20 — R54), 3 `hole_clearance` для меди Roland с недобором зазора до отверстия ≤ 0.04 мм (C4-t) и 1 `unconnected_items` — +5V группы P61 ↔ группы P77, связь через synth (C4-x); у каждого причина в комментарии.

## Схема и lock
Схему пишет генератор `mechanical/roland-copper/synth/tools/make_control_orig_sch.py`. Её SHA256 сверяется с
`mechanical/roland-copper/synth/data/netlists.lock` → `control_orig`. Отличия от `sh101-control/` и от листа service manual — в `adaptations.md`.
Если перезапустить генератор, он перепишет `.kicad_pro` без исключений DRC. Их возвращает `publish`, описанный ниже.

## Как пересобрать
Из `mechanical/roland-copper/synth/` (KiCad закрыт; команды KiCad — через замок `work/task-13b/tools/klock.sh`):

    work/task-13b/tools/klock.sh ../.venv/bin/python -m sc.origboard build --profile control      # сборка в work/task-C4/build/control
    work/task-13b/tools/klock.sh ../.venv/bin/python tools/publish_control_orig.py                # сборка в pub-N, проверка, публикация

`publish_control_orig.py` проверяет перед публикацией:
- схема и нетлист совпадают с lock;
- каждая площадка стоит на своей цепи;
- числа DRC и parity такие же, как у эталонной сборки (ключ `--ref`; сейчас `work/task-C4/build/z2-1`).

Потом он пишет сюда плату сборки с 3D-моделями, подогнанными к отверстиям Roland (C162, S1, C61; `tools/apply_model_fit.sh`, 13b, R53:
меняются только записи `(model …)`, без pcbnew `Board.Save()`), и вписывает исключения в `.kicad_pro`.
Повторный запуск ничего не меняет. Ключ `--dry-run` показывает, что изменилось бы.

## Состояние (25.11.2026)
- Плата: SHA `608b1e7e…` (сборка `z2-1`, публикация `pub-11`, + подгонка 3D), 4.5 МБ. DRC из проекта (`kicad-cli pcb drc --severity-all --schematic-parity --refill-zones`): **ошибок 0, неразведённых 0, расхождений со схемой 0**, исключено 10; медь против нетлиста — касаний и расхождений 0.
- Внесены все ответы пользователя по меди control orig (R54 / R55 / R59 / R60; стадии C4-w, C4-x, C4-y, C4-z, C4-z2). Открытых вопросов нет. Не заказывать (R12). Подробности — `adaptations.md`, раздел «Состояние».

## Ссылки
- `adaptations.md` — все отличия от Roland, от листа и от control Rev-A.
- Спецификация: `docs/superpowers/specs/2026-11-15-synth-board-rev-b-roland-copper-design.md`; план — `docs/superpowers/plans/2026-11-15-synth-board-rev-b-roland-copper.md`.
- Журнал и решения R…: `.superpowers/sdd/2026-11-15-synth-board-rev-b/progress.md`, раздел «C-4».
- Отчёты стадий: `mechanical/roland-copper/synth/work/reports/task-C4-*.md`.
