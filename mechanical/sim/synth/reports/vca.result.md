Стенд VCA собран из XML плат synth и control. Все проверки прошли в 27 штатных режимах. Прогон ngspice занял около 8 секунд и вернул код 0.

- **GATE.** При 0 В VCA закрывается. При 12 В усиление от C53.1 до P111 составило **+53,58 дБ** при 1 кГц.
- **ENV.** При 5–10 В на P85 сеть R196/R197 и нагрузка Q28 дают 5,241–9,160 В на P80. На участке 7–10 В наклон усиления по P85 составил **57,14 (В/В)/В**.
- **Смещения и перегрузка.** При GATE ON эмиттер Q28 установился на 5,638 В. При входе 20 мВ пик компрессия модели составила 1,96 дБ, а КГИ — 17,78 %.
- **АЧХ и отрицательный контроль.** Размах в полосе 20 Гц–20 кГц составил **2,13 дБ**. Подмена R133 с 12 кОм на 12 МОм в копии XML провалила сверку номинала и проверку открытия VCA.

Результаты относятся к поведенческой модели BA662A. Паспортные **0 дБм max** относятся к выходу SH-101 после регулятора громкости и усилителя, за пределами стенда.

[Отчёт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/reports/vca.md) · [Скрипт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vca/run_vca.py) · [BA662_BEH, выводы 1–9](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vca/model/ba662_beh.lib) · [CSV](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vca/results/vca.csv) · [График](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vca/plots/vca.png)