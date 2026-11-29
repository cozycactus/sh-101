Узел 14 проверен в ngspice на связанной колоде обеих плат. Прогон занял **231 с**, вернул **код 0**: 57 проверок прошли, обрыв C45.1 дал ожидаемый `XFAIL`.
На **P111 (`/VCA_OUT`)** получено **442,139 Гц** для A4. В последовательности F4–A4–C5–A4 максимальная ошибка составила **0,56 цента** в двух режимах S7.
При закрытом FREQ линия A4 ослабла на **153 дБ**. При максимальном RES фильтр самовозбудился на **960,7 Гц**. Громкость следовала ENV, после затухания при среднем R остаток составил **−76,6 дБ**.
Запуск `python3 mechanical/sim/synth/chain/run_chain.py`. [Отчёт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/reports/chain.md) · [CSV](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/chain/results/chain.csv) · [Осциллограмма](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/chain/plots/chain.png) · [README и заглушки](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/chain/README.md).

