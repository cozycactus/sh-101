Симуляция VCO по XML завершена за **96 с**. Скрипт вернул **код 1** из-за двух расхождений со спецификацией Roland.

- **Высота.** После настройки VR-7 A4 на 8′ в транспозиции M составила **441,983 Гц**. F3 и F5 отклонились от эталона меньше чем на 0,5 цента. На декаде получено **1,000425 окт/В**, все четыре диапазона прошли проверку.
- **Тракт CV.** KCV, RANGE, TUNE и LFO высоты меняют ток на выводе 15. PWM от LFO и ENV меняет заполнение через вывод 5. При контрольном обрыве R104 прибавка 1 В KCV перестала менять частоту.
- **Расхождения.** На упорах VR-9 получено **−63,15/+64,00 цента** при заявленных ±50. PWM в режиме MAN изменяется с **49,95 до 4,18 %** при цели 0 %. Остаточное заполнение зависит от принятого порога компаратора.

[CEM3340_BEH](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vco/model/cem3340_beh.lib) — главная поведенческая заглушка с портами 1–16. Уровни выходов и оба режима sync проверены в пределах этой модели.

[Отчёт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/reports/vco.md) · [Скрипт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vco/run_vco.py) · [CSV](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vco/results/vco.csv) · [Осциллограмма](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vco/plots/vco.png)