Симуляция VCF по обоим XML завершена. `run_vcf.py` отработал за 14 секунд и вернул **код 1** из-за двух расхождений на упорах FREQ.

- **Отсечка** при нулевых RES, Key Follow, ENV и MOD составила **0,168 Гц – 7,382 кГц** при паспортных 10 Гц – 20 кГц. На выводе U14.9 получено 5,144 → 4,869 В, ток через R128 изменился с −175,6 до +159,4 мкА. Эти пределы получены с некалиброванной поведенческой моделью IR3109.
- **Key Follow и резонанс.** После настройки RV8 получено 1,000 окт/В на полном Key Follow, отношение частот F5/F4 **1,998** и самоколебание **985,5 Гц** на A4. При увеличении R129 в копии данных генерация исчезла.
- **АЧХ и модуляция.** Спад составил **−23,88 дБ/окт**. Увеличение RES до 75 % ослабило сигнал на 100 Гц на **8,55 дБ**. ENV и MOD сдвигают отсечку в ожидаемом направлении.

[Отчёт](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/reports/vcf.md) · [Токи и измерения CSV](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vcf/results/vcf.csv) · [АЧХ](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vcf/plots/vcf.png) · [IR3109_BEH, выводы 1–16](/Users/ruslanmigirov/cozycactus/sh-101/mechanical/sim/synth/vcf/model/ir3109_beh.lib)