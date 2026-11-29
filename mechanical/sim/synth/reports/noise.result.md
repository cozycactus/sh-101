Узел `noise` проверен в ngspice 46. Итоговый прогон занял около минуты и завершился с кодом 0.

- **U12A при 100 Гц** даёт 22,93 В/В при расчётных 23 В/В. Отрицательный контроль с R86 = 22 кОм снизил усиление до 3,20 В/В, и проверка выявила расхождение.
- **Ненагруженный P60** даёт 0,0465 В RMS при смещении 5,096 В. Полоса по −3 дБ составляет 2,4 Гц–1,43 кГц. Спектр близок к белому в середине полосы и спадает на верхних частотах.
- **Рабочая точка Q22** составляет 0 В на эмиттере, 0,620 В на базе и 1,643 В на коллекторе. Оба входа U12A находятся около 5,005 В.
- **Главная заглушка** — обратный пробой Э–Б Q23 с `TRNOISE`. Приняты 8,5 В и около 200 мкВ RMS на источнике, поэтому уровень и полоса P60 приведены как оценки. Два отладочных сбоя и их исправления описаны в отчёте.

[Отчёт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/reports/noise.md) · [Скрипт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/noise/run_noise.py) · [Подключение моделей](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/noise/README.md) · [CSV](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/noise/results/noise.csv) · [АЧХ](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/noise/plots/noise.png) · [Спектр](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/noise/plots/noise_psd.png)