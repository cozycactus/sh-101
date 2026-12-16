#!/bin/bash
# usage: tools/verify.sh <proj_dir> <part1|final>
#        tools/verify.sh --init-baseline <proj_dir>     (writes baseline/erc.json from the project's ERC set)
# Prints ERC / ERC tile / DRC / FIT / COMPARE lines.
# Exit codes: 0 = criteria met, 1 = criteria not met, 2 = could not evaluate (tool failure, missing baseline, bad args).
# part1: ERC set == baseline/erc.json, tile ERC errors=0, parity=0, FIT 51/7/0.000,
#        COMPARE split=2 merged=0 missing=['J7', 'J8', 'S1']
# final: part1 + DRC errors=0 and unconnected=0
# The SW-board tile project (Task 5a) is the sibling folder sh101-sw-1u of <proj_dir> (override: SW1U=<dir>).
# COMPARE runs on one netlist of both projects, side by side (Task 5h: no ribbon between them any more; the tile's
# J1 / J2 are its cables to synth J7 / J8 and are left out).  Declared differences: S1 (wired out), J7 / J8 (the SW-board
# contacts P26-P33 / P49-P56 are on the synth board now, user decision 2026-11-07) and R45 (the sheet has the lower ends of
# VR15 / VR18 swapped; RV15.1 = GNDPWR, RV18.1 = +5V, user decision 2026-12-16): compare_orig.py reads the sheet with it.
# The project is never saved: kicad-cli writes only into a temp dir.
set -u
INIT=0
if [ "${1:-}" = "--init-baseline" ]; then INIT=1; shift; fi
[ $# -ge 1 ] || { echo "usage: verify.sh <proj_dir> <part1|final> | --init-baseline <proj_dir>" >&2; exit 2; }
PROJ_ARG=$1
MODE=${2:-}
if [ $INIT = 0 ]; then
  case "$MODE" in part1|final) ;; *) echo "mode must be part1 or final" >&2; exit 2;; esac
fi
PROJ=$(cd "$PROJ_ARG" 2>/dev/null && pwd) || { echo "ERROR: project dir not found: $PROJ_ARG" >&2; exit 2; }

HERE=$(cd "$(dirname "$0")" && pwd) || exit 2
RC=$(dirname "$HERE")
REPO=$(cd "$RC/../.." && pwd) || exit 2
CLI=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
KPY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
SMC="$REPO/mechanical/service-manual-check"
BASE="$RC/baseline/erc.json"
SCH="$PROJ/sh-101_control_board.kicad_sch"
PCB="$PROJ/sh-101_control_board.kicad_pcb"
TILE_DIR=${SW1U:-$(dirname "$PROJ")/sh101-sw-1u}
TILE_SCH="$TILE_DIR/sh101-sw-1u.kicad_sch"

if [ $INIT = 0 ] && [ ! -f "$BASE" ]; then
  echo "ERROR: ERC baseline missing: $BASE (create it deliberately with: verify.sh --init-baseline <proj_dir>)" >&2
  exit 2
fi

T=$(mktemp -d) || exit 2
trap 'rm -rf "$T"' EXIT
fail=0

# run <tool name> <stdout file> <cmd...>: on non-zero exit print tool name + filtered stderr, exit 2
run() {
  local name=$1 out=$2; shift 2
  "$@" >"$out" 2>"$T/err"
  local rc=$?
  if [ $rc -ne 0 ]; then
    echo "ERROR: $name failed (exit $rc)" >&2
    grep -v -i -e 'fontconfig' -e 'stdpbase' "$T/err" | head -20 >&2
    # error text from kicad-cli may land on stdout
    grep -v -i -e 'fontconfig' -e 'stdpbase' "$out" | head -5 >&2
    exit 2
  fi
}
need() { [ -s "$1" ] || { echo "ERROR: $2 produced no output ($1)" >&2; exit 2; }; }

# --- ERC ---
run "kicad-cli sch erc" "$T/erc.log" "$CLI" sch erc --severity-all --format json -o "$T/erc.json" "$SCH"
need "$T/erc.json" "kicad-cli sch erc"
run "ERC summary" "$T/erc.sum" python3 "$HERE/verify_summary.py" erc "$T/erc.json" "$T/erc-set.json"
cat "$T/erc.sum"
if [ $INIT = 1 ]; then
  mkdir -p "$RC/baseline" && cp "$T/erc-set.json" "$BASE" || exit 2
  echo "baseline written: $BASE"
  exit 0
fi
cmp -s "$T/erc-set.json" "$BASE" || { echo "FAIL: ERC violation set differs from $BASE"; fail=1; }

# --- ERC of the 1U tile (SW board) ---
[ -f "$TILE_SCH" ] || { echo "ERROR: tile schematic not found: $TILE_SCH" >&2; exit 2; }
run "kicad-cli sch erc (tile)" "$T/erct.log" "$CLI" sch erc --severity-all --format json -o "$T/erct.json" "$TILE_SCH"
need "$T/erct.json" "kicad-cli sch erc (tile)"
run "ERC tile summary" "$T/erct.sum" python3 "$HERE/verify_summary.py" erc "$T/erct.json"
ERCT=$(sed 's/^ERC /ERC tile /' "$T/erct.sum"); echo "$ERCT"
echo "$ERCT" | grep -q "ERC tile errors=0 " || { echo "FAIL: tile ERC errors != 0"; fail=1; }

# --- DRC ---
run "kicad-cli pcb drc" "$T/drc.log" "$CLI" pcb drc --refill-zones --schematic-parity --all-track-errors \
  --severity-all --format json -o "$T/drc.json" "$PCB"
need "$T/drc.json" "kicad-cli pcb drc"
run "DRC summary" "$T/drc.sum" python3 "$HERE/verify_summary.py" drc "$T/drc.json"
DRC=$(cat "$T/drc.sum"); echo "$DRC"
val() { echo "$DRC" | sed -E "s/.*[ ]$1=([0-9]+).*/\1/"; }
[ "$(val parity)" = 0 ] || { echo "FAIL: parity != 0"; fail=1; }
if [ "$MODE" = final ]; then
  [ "$(val errors)" = 0 ] || { echo "FAIL: DRC errors != 0"; fail=1; }
  [ "$(val unconnected)" = 0 ] || { echo "FAIL: unconnected != 0"; fail=1; }
fi

# --- FIT ---
run "check_fit.py (pcbnew)" "$T/fit.json" "$KPY" "$HERE/check_fit.py" "$REPO" "$PROJ"
need "$T/fit.json" "check_fit.py"
run "FIT summary" "$T/fit.sum" python3 - "$T/fit.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
holes = {k: v for k, v in d["holes"].items() if "error_mm" in v}
m = max([p.get("max_xy_error_mm", 99) for p in d["pairs"]] + [v["error_mm"] for v in holes.values()])
print(f"FIT contacts={d['contacts']} holes={len(holes)} max={m:.3f}")
PY
FIT=$(cat "$T/fit.sum"); echo "$FIT"
[ "$FIT" = "FIT contacts=51 holes=7 max=0.000" ] || { echo "FAIL: FIT"; fail=1; }
# Contact-to-contact map locked (read by hand against Rev-A in the final review): positions alone miss a swapped pair
run "FIT pin map" "$T/fit.map" python3 - "$T/fit.json" <<'PY'
import hashlib, json, sys
d = json.load(open(sys.argv[1]))
print(hashlib.sha256(json.dumps(sorted((p["synth"], p["control"], p["pin_map"]) for p in d["pairs"])).encode()).hexdigest()[:16])
PY
[ "$(cat "$T/fit.map")" = "c9e7b8a81b18ae93" ] || { echo "FAIL: FIT pin map changed"; fail=1; }

# --- COMPARE (scratch copy, committed cmp/*.json untouched) ---
mkdir -p "$T/cmp" || { echo "ERROR: cannot set up compare scratch dir" >&2; exit 2; }
run "kicad-cli sch export netlist" "$T/net.log" "$CLI" sch export netlist --format kicadxml -o "$T/net.xml" "$SCH"
need "$T/net.xml" "kicad-cli sch export netlist"
run "kicad-cli sch export netlist (tile)" "$T/nett.log" "$CLI" sch export netlist --format kicadxml -o "$T/nett.xml" "$TILE_SCH"
need "$T/nett.xml" "kicad-cli sch export netlist (tile)"
run "netlist conversion" "$T/nl.log" python3 "$HERE/verify_summary.py" netlist "$T/net.xml" "$T/ctl.json"
run "netlist conversion (tile)" "$T/nlt.log" python3 "$HERE/verify_summary.py" netlist "$T/nett.xml" "$T/tile.json"
run "netlist union (control + tile)" "$T/mg.log" python3 "$HERE/verify_summary.py" union "$T/ctl.json" "$T/tile.json" "$T/cmp/control.json"
run "compare.py (R45)" "$T/cmp.out" python3 "$SMC/cmp/compare_orig.py" --contacts current --netlist-in "$T/cmp/control.json" \
  --output "$T/cmp/diff.json"
LINE=$(grep "^scan groups " "$T/cmp.out")
run "COMPARE summary" "$T/cmp.sum" python3 - "$LINE" <<'PY'
import re, sys
l = sys.argv[1]
split = re.search(r"split (\d+)", l).group(1)
merged = re.search(r"merged (\d+)", l).group(1)
m = re.search(r"missing parts (\[.*?\])\s+extra", l)
names = re.findall(r"'([^']*)'", m.group(1)) if m else ["?"]
names = [n for n in names if re.fullmatch(r"[A-Z]+[0-9]+", n)]
print(f"COMPARE split={split} merged={merged} missing={names}")
PY
CMP=$(cat "$T/cmp.sum"); echo "$CMP"
[ "$CMP" = "COMPARE split=2 merged=0 missing=['J7', 'J8', 'S1']" ] || { echo "FAIL: COMPARE"; fail=1; }

if [ $fail = 0 ]; then echo "PASS ($MODE)"; else echo "FAIL ($MODE)"; fi
exit $fail
