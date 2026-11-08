#!/usr/bin/env bash
# Build the JLCPCB Gerber + drill zip of a KiCad board.
#   tools/export_fab.sh <project_dir> <board_basename> <out_zip>
# Works on a temporary copy: kicad-cli rewrites .kicad_pro, and the working
# board is saved without zone fills on purpose (R46), so a plain export has no
# pours. --check-zones refills them; the script fails if B.Cu still has none.
# Exit: 0 written and checked, 1 check failed, 2 could not run.
set -u
[ $# -eq 3 ] || { echo "usage: export_fab.sh <project_dir> <board_basename> <out_zip>"; exit 2; }
PROJ=$1; NAME=$2; OUT=$3
CLI=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
[ -f "$PROJ/$NAME.kicad_pcb" ] || { echo "no $PROJ/$NAME.kicad_pcb"; exit 2; }
[ -x "$CLI" ] || { echo "no kicad-cli at $CLI"; exit 2; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
mkdir -p "$T/p" "$T/g"
cp "$PROJ/$NAME".kicad_pcb "$PROJ/$NAME".kicad_pro "$T/p/" || exit 2
B="$T/p/$NAME.kicad_pcb"
"$CLI" pcb export gerbers --check-zones --subtract-soldermask --no-x2 \
  --layers F.Cu,B.Cu,F.Mask,B.Mask,F.Silkscreen,B.Silkscreen,Edge.Cuts \
  -o "$T/g/" "$B" >"$T/g.log" 2>&1 || { cat "$T/g.log"; exit 2; }
"$CLI" pcb export drill --format excellon --excellon-units mm --excellon-zeros-format decimal \
  --excellon-oval-format alternate --excellon-separate-th --drill-origin absolute -o "$T/g/" "$B" >"$T/d.log" 2>&1 \
  || { cat "$T/d.log"; exit 2; }
rm -f "$T"/g/*.gbrjob
n=$(ls "$T"/g | wc -l | tr -d ' ')
[ "$n" -eq 9 ] || { echo "FAIL: expected 7 Gerbers + PTH + NPTH, got $n"; ls "$T/g"; exit 1; }
if [ "$(grep -l '(zone' "$B" | wc -l | tr -d ' ')" -ne 0 ]; then
  r=$(grep -c G36 "$T"/g/*-B_Cu.gbl)
  [ "$r" -gt 0 ] || { echo "FAIL: board has zones but B.Cu has no filled regions"; exit 1; }
  echo "B.Cu filled regions: $r"
fi
mkdir -p "$(dirname "$OUT")"; A=$(cd "$(dirname "$OUT")" && pwd)/$(basename "$OUT"); rm -f "$A"
(cd "$T/g" && zip -q -X "$A" ./*) || exit 2
ls "$T/g"; echo "wrote $A ($(wc -c <"$A") bytes)"
