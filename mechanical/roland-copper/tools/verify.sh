#!/bin/bash
# usage: tools/verify.sh <proj_dir> <part1|final>
# Prints ERC / DRC / FIT / COMPARE lines; exit 0 only when the mode's criteria hold.
# part1: ERC set == baseline, parity=0, FIT 67/7/0.000, COMPARE split=2 merged=0 missing=['S1']
# final: part1 + DRC errors=0 and unconnected=0
# The project is never saved: kicad-cli writes only into a temp dir.
set -u
PROJ=$(cd "${1:?proj_dir}" && pwd)
MODE=${2:?mode part1|final}
case "$MODE" in part1|final) ;; *) echo "mode must be part1 or final" >&2; exit 2;; esac

HERE=$(cd "$(dirname "$0")" && pwd)
RC=$(dirname "$HERE")
REPO=$(cd "$RC/../.." && pwd)
CLI=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
KPY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
SMC="$REPO/mechanical/service-manual-check"
BASE="$RC/work/baseline-erc.json"
SCH="$PROJ/sh-101_control_board.kicad_sch"
PCB="$PROJ/sh-101_control_board.kicad_pcb"
SWAPS='{"26":"J8.1","27":"J8.2","28":"J8.3","29":"J8.4","30":"J8.5","31":"J8.6","32":"J8.7","33":"J8.8"}'

T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
mkdir -p "$RC/work"
fail=0

# --- ERC ---
"$CLI" sch erc --severity-all --format json -o "$T/erc.json" "$SCH" >/dev/null 2>&1
python3 "$HERE/verify_summary.py" erc "$T/erc.json" "$T/erc-set.json"
if [ ! -f "$BASE" ]; then
  cp "$T/erc-set.json" "$BASE"; echo "NOTE: baseline-erc.json did not exist, written from this run"
elif ! cmp -s "$T/erc-set.json" "$BASE"; then
  echo "FAIL: ERC violation set differs from $BASE"; fail=1
fi

# --- DRC ---
"$CLI" pcb drc --refill-zones --schematic-parity --all-track-errors --severity-all --format json \
  -o "$T/drc.json" "$PCB" >/dev/null 2>&1
DRC=$(python3 "$HERE/verify_summary.py" drc "$T/drc.json"); echo "$DRC"
val() { echo "$DRC" | sed -E "s/.*[ ]$1=([0-9]+).*/\1/"; }
[ "$(val parity)" = 0 ] || { echo "FAIL: parity != 0"; fail=1; }
if [ "$MODE" = final ]; then
  [ "$(val errors)" = 0 ] || { echo "FAIL: DRC errors != 0"; fail=1; }
  [ "$(val unconnected)" = 0 ] || { echo "FAIL: unconnected != 0"; fail=1; }
fi

# --- FIT ---
"$KPY" "$HERE/check_fit.py" "$REPO" "$PROJ" >"$T/fit.json" 2>/dev/null
FIT=$(python3 - "$T/fit.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
holes = {k: v for k, v in d["holes"].items() if "error_mm" in v}
nh = len(holes)
m = max([p.get("max_xy_error_mm", 99) for p in d["pairs"]] + [v["error_mm"] for v in holes.values()])
print(f"FIT contacts={d['contacts']} holes={nh} max={m:.3f}")
PY
)
echo "$FIT"
[ "$FIT" = "FIT contacts=67 holes=7 max=0.000" ] || { echo "FAIL: FIT"; fail=1; }

# --- COMPARE (scratch copy, committed cmp/*.json untouched) ---
mkdir -p "$T/cmp"; cp "$SMC/cmp/compare.py" "$T/cmp/"; ln -s "$SMC/scan" "$T/scan"
"$CLI" sch export netlist --format kicadxml -o "$T/net.xml" "$SCH" >/dev/null 2>&1
python3 "$HERE/verify_summary.py" netlist "$T/net.xml" "$T/cmp/control.json"
LINE=$(cd "$T/cmp" && python3 compare.py "$SWAPS" --swap17 . | tail -1)
CMP=$(python3 - "$LINE" <<'PY'
import re, sys
l = sys.argv[1]
split = re.search(r"split (\d+)", l).group(1)
merged = re.search(r"merged (\d+)", l).group(1)
m = re.search(r"missing parts (\[.*?\])\s+extra", l)
names = re.findall(r"'([^']*)'", m.group(1)) if m else ["?"]
names = [n for n in names if re.fullmatch(r"[A-Z]+[0-9]+", n)]
print(f"COMPARE split={split} merged={merged} missing={names}")
PY
)
echo "$CMP"
[ "$CMP" = "COMPARE split=2 merged=0 missing=['S1']" ] || { echo "FAIL: COMPARE"; fail=1; }

if [ $fail = 0 ]; then echo "PASS ($MODE)"; else echo "FAIL ($MODE)"; fi
exit $fail
