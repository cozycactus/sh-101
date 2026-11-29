Симуляция узла `dac` по XML завершена. ngspice выполнил **47 проверок успешно**, одна проверка регулятора **RV1** вернула отказ. Полный прогон занял 3,4 с и завершился кодом `1`.

- При уставке питания ±4,931813 В совпали все пять тестовых режимов Roland. На `CV_OUT` получены 0 В в LOAD, 2,750000 В в PLAY и 2,500000 В в DOWN. Точки транспозиции L/M/H и верхнее C в H уложились в ±1 мВ.
- Все 63 перехода монотонны. Максимальная ошибка шага 1/12 В на `CV_OUT` составила 4,8 мкВ. U10 с идеальными ключами удержал KCV, Range и Random при изменении кода. Отрицательный контроль с удвоенным R57 обнаружил потерю монотонности на обоих выходах.
- По схеме Roland **RV2 — D/A TUNE, RV3 — D/A LINEARITY, RV1 — D/A WIDTH**. С общей моделью D4 штатный регулятор дал в PLAY максимум **2,081456 В** в трёх измеренных положениях RV1 при цели **2,750 В ± 1 мВ**.
- DB0–DB5 задают код ЦАП, DB6–DB7 выбирают канал хранения, P20–P22 управляют U8. Q15–Q21 шунтируют светодиоды D40–D46.

Запуск `python3 mechanical/sim/synth/dac/run_dac.py`

[Отчёт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/reports/dac.md) · [Подключение моделей](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/dac/README.md) · [CSV](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/dac/results/dac.csv) · [Осциллограмма](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/dac/plots/dac.png)