Стенд `io` собран по XML. [run_io.py](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/io/run_io.py) завершился с кодом **0** за 1,5 с. Отрицательный контроль с R47 = 100 кОм снизил GATE OUT до 7,00 В и ожидаемо провалил проверку.

- **GATE OUT:** 0,0454 В в OFF и 11,4754 В в ON при 100 кОм. Ток КЗ на землю — 0,6785 мА в OFF и 0,6364 мА в ON.
- **GATE IN и EXT CLK** срабатывают при +2,5 В. Расчётные точки переключения — 2,319 В и 2,285 В соответственно.
- **CV IN:** на участке P98 → P18 входные шаги 1 В дали 0,999757–0,999760 В, со смещением +1,215 мВ при нуле. Для сквозной проверки 1 В/окт нужен нетлист платы бендера.
- **CV OUT:** буфер U9B передал заданный диапазон 0,415–5 В на P96 с ошибкой до 0,200 мВ. Формирование этих уровней из кодов CPU относится к узлу DAC.

По XML Q7 относится к сбросу LFO, Q10 — к матрице, Q13–Q14 — к RESET, D15 — к резервному питанию, D30/D31 — к VCF. Q12 проверен как вход HOLD.

[Подробный отчёт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/reports/io.md) · [CSV](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/io/results/io.csv) · [График](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/io/plots/io.png) · [Подсхемы](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/io/model/cv_buffers.lib)