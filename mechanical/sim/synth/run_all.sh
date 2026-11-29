#!/bin/sh
# Последовательный прогон общей основы, всех узлов и цепочки. Параллельно не запускать: у power тайм-ауты 45 с на сценарий,
# при загруженной машине он выдаёт код 2. Из любого места: sh mechanical/sim/synth/run_all.sh [каталог для логов]
# Регрессия генератора огибающей и триггера (mechanical/sim/env) входит в common/selftest.py и здесь не перезапускается.
cd "$(dirname "$0")/../../.." || exit 2
LOG="${1:-/tmp}"
python3 mechanical/sim/synth/common/selftest.py > "$LOG/common.log" 2>&1; echo "common rc=$?"
for n in power lfo dac vco sub noise mix vcf vca io mod chain; do
  python3 mechanical/sim/synth/$n/run_$n.py > "$LOG/$n.log" 2>&1; echo "$n rc=$?"
done
