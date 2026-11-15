# Повторная проверка сомнений Task 6a

Все 21 пункта unclear покрыты новыми кадрами 3–4×, открытыми инструментом просмотра. Числовые номера выводов, которых нет на листе, в JSON скана не подставлялись. Дополнительные сомнения/ошибки, найденные самой сверкой, перечислены в README и scan-fixes.md.

| Пункт | Классификация | Результат чтения | Кадры | Строка решений |
|---|---|---|---|---|
| S1.1 | б / не отличие ref | Оба C2 подтверждены. Верхний соответствует C2, нижний месту C7 по цепям; ref не исправлялся. | [region_S1-unclear-01.png](../../roland-copper/synth/work/task-6b/crops/region_S1-unclear-01.png) | B04 |
| S1.2 | г | Числа нет; генератор удален из Rev-A. | [psu-top.png](../../roland-copper/synth/work/task-6b/crops/psu-top.png) | D12 |
| S1.3 | а + г | Поправлена ошибочная прямая связь P11 и источник верхнего резистора TR5; все три ref/value остаются пустыми. | [lfo-collectors.png](../../roland-copper/synth/work/task-6b/crops/lfo-collectors.png) | D05, D06, D07 |
| S1.4 | г | Неназванный конденсатор виден; надпись не восстановлена. | [lfo-trig.png](../../roland-copper/synth/work/task-6b/crops/lfo-trig.png) | D04 |
| S1.5 | семантически совпало | Нумерация на листе отсутствует. По секциям и обратным связям сопоставлены U1/U2; номера KiCad в mapping.json не выдаются за напечатанные. | [psu-bottom.png](../../roland-copper/synth/work/task-6b/crops/psu-bottom.png) | C01 |
| S1.6 | в | У T1 номера/тип отсутствуют, сам преобразователь в Rev-A отсутствует. | [psu-top.png](../../roland-copper/synth/work/task-6b/crops/psu-top.png) | C01 |
| S1.7 | в / проверено разделение | Одинаковая надпись +9V у P94/P103 не является merge-ключом; цепи по контактам различны. | [external-jack.png](../../roland-copper/synth/work/task-6b/crops/external-jack.png) | C01 |
| S1.8 | г | Новые участки 3× просмотрены. P20/P97/R151 не склеены; CV OUT совпадает по сопоставленным P96/U9.6/R73, дальняя графическая трасса остается ограничением чтения. | [floor-left-turns.png](../../roland-copper/synth/work/task-6b/crops/floor-left-turns.png) | D02 |
| S2.1 | г / семантически совпало | X1/C19 без чисел; питание IC8 сопоставлено по символам с 16/8 Rev-A, эти цифры не вставлялись в скан. | [cpu-left.png](../../roland-copper/synth/work/task-6b/crops/cpu-left.png) | D09 |
| S2.2 | а / совпало | Матрица, P24/P25/P30/P46, входы/выходы IC8 проверены по точкам; P99/R49 исправлено отдельно. R63/R67 — два одинаковых 1M с переставленными ref. | [matrix-top.png](../../roland-copper/synth/work/task-6b/crops/matrix-top.png), [matrix-right.png](../../roland-copper/synth/work/task-6b/crops/matrix-right.png), [cpu-right.png](../../roland-copper/synth/work/task-6b/crops/cpu-right.png) | C02 |
| S2.3 | г | Плюсы C20/C21/C22 не читаются; схема не использована для дорисовки знаков. | [floor-left-turns.png](../../roland-copper/synth/work/task-6b/crops/floor-left-turns.png) | D10 |
| S3.1 | совпало | Напечатанные выводы 4050 и C65 47p подтверждены. | [region_S3-unclear-01.png](../../roland-copper/synth/work/task-6b/crops/region_S3-unclear-01.png) | Не отличия |
| S3.2 | совпало с ограничением дальней трассы | Обратная связь IC9.6 действительно после R73. P96 сопоставлен по подписи CV OUT; не заявлена независимая непрерывная трассировка каждого пикселя всей шины. | [cvout-turns.png](../../roland-copper/synth/work/task-6b/crops/cvout-turns.png), [gate-floor-1.png](../../roland-copper/synth/work/task-6b/crops/gate-floor-1.png) | Не отличия |
| S4.1 | не электрическое отличие ref | Оба R99 подтверждены; 97.6k соответствует R99, 10k соответствует R199 по узлам. Ref исходника сохранены. | [region_S4-unclear-01.png](../../roland-copper/synth/work/task-6b/crops/region_S4-unclear-01.png) | Не отличия |
| S4.2 | г | Резистор без ref/value; соответствует месту R137, значение 33k лист не доказывает. | [vcf-top.png](../../roland-copper/synth/work/task-6b/crops/vcf-top.png) | D08 |
| S4.3 | г | Номинал 1000p подтвержден, значение S не восстановлено. | [region_S4-unclear-03.png](../../roland-copper/synth/work/task-6b/crops/region_S4-unclear-03.png) | D11 |
| S4.4 | г | Два полукруга и разрыв видны, назначения/состояния лист не объясняет. | [region_S4-unclear-04.png](../../roland-copper/synth/work/task-6b/crops/region_S4-unclear-04.png) | D01 |
| S5.1 | не электрическое отличие ref | Буквально R41 33k подтверждено, соответствует месту R143. CPU R41 100k — отдельная деталь. | [region_S5-unclear-01.png](../../roland-copper/synth/work/task-6b/crops/region_S5-unclear-01.png) | Не отличия |
| S5.2 | г | Знак + у C59 не найден. | [region_S5-unclear-02.png](../../roland-copper/synth/work/task-6b/crops/region_S5-unclear-02.png) | D10 |
| S5.3 | г | R151 виден, дальняя шина не принята за GATE IN лишь по Rev-A. | [floor-right-turns.png](../../roland-copper/synth/work/task-6b/crops/floor-right-turns.png), [gate-floor-4.png](../../roland-copper/synth/work/task-6b/crops/gate-floor-4.png) | D02 |
| S5.4 | совпало | E/B/C TR28/TR34/TR36 сопоставлены по стрелкам; отличий с Rev-A не обнаружено. | [vca-left.png](../../roland-copper/synth/work/task-6b/crops/vca-left.png), [env-bottom-right.png](../../roland-copper/synth/work/task-6b/crops/env-bottom-right.png) | Не отличия |
