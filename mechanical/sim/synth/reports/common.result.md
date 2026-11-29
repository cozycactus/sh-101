Общая основа SH‑101 готова. В [README](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/common/README.md) описаны API, соглашения об именах и моделях и быстрый старт. [Пример делителя R19–R10](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/common/example_node.py) по деталям из XML дал **2,163934 В** при входе 12 В.

`selftest.py` завершился с кодом 0 за **4,17 с** на ngspice 46. Все **20 тестов** `unittest` прошли.

- **Нетлисты:** 482 детали synth, 143 control, 51 пара площадок, 48 объединённых цепей.
- **ENV:** 8,410568 В на 600 мс при допустимом диапазоне 8,411 ± 0,005 В.
- **TRIG и CLK:** пик P7 при шаге на полутон — 6,989569 В. CLK при разомкнутом ключе — 4,803925 В.
- **Отрицательный контроль:** сверка отклонила замену R148 с 220 Ом на 1 МОм в копии XML. При отдельном расчёте ENV вырос до 8,744741 В и вышел из допуска.

Для TL062 и M5218L используется общая макромодель, для D4 принято `BV=4.6`, ход RV моделируется линейно. [Подробный отчёт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/reports/common.md) · [CSV](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/common/results/common.csv) · [Осциллограмма ENV](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/common/plots/common.png) · [Импульс P7](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/common/plots/trig.png)