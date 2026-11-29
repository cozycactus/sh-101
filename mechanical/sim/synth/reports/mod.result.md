[Отчёт с маршрутами, таблицами переключателей и коэффициентами](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/reports/mod.md) · [Скрипт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/mod/run_mod.py) · [CSV](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/mod/results/mod.csv) · [График](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/mod/plots/mod.png)

**U4B передал 0,99976 В/окт на P18.** RV11 ведёт выбранную форму к VCO через внешний сумматор бендера, RV20 ведёт её к VCF. ENV управляет VCF, PWM и VCA в соответствующих положениях. `control Net-(J1-Pin_8)` — движок RATE.

Прогон вернул **код 1**. Прошли 474 критерия, включая развязку. U4A остался в нижнем состоянии при работе U3: на его входе максимум **7,034 В** при пороге **9,000 В**. Нарочная замена R192 дала два ожидаемых провала. Допуск **0 ± 2 мВ** относится к внешней плате бендера и в этом стенде не проверялся.
