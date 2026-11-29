#!/bin/bash
# Task 14b / C-5: one command for the pair of original Roland boards (synth 052H398-2 + control 052H398-1, `orig`).
#
#   mechanical/roland-copper/synth/tools/verify_rb.sh [--out DIR] [--pytest]
#
# Exit code: 0 - every check was made and is met, 1 - a check is not met, 2 - a check could not be made.
# It only reads: the two published project boards, their build folders (work/task-13b/publish-synth.json and
# work/task-C4/publish.json name them), the schematics.  Every KiCad call goes through tools/klock.sh; do not start
# this script itself under klock.sh (the lock is not re-entrant).  About 6 minutes, 9 with --pytest.
#
# The plan (Task 14b) wraps mechanical/roland-copper/tools/verify.sh: that script is the check of the Eurorack control
# board (sh101-control).  For the orig boards its counterpart is the acceptance table of the priemka skill (accept.sh),
# and that is what is wrapped here, plus the pair check, the copper metrics and ERC:
#   1 untouched   Rev-A files = tag Rev-A; sh101-control = HEAD
#   2 published   both project boards = their publication records (sha256)
#     current     the published builds are of the current data: every input recorded in result.json has its sha256
#     r67         top layer carries only Roland's J jumpers (R67, user 28.11.2026): NO CHECK YET -> status 2
#   3 accept      accept.sh for each build (DRC, islands, nets against Rev-A and ngspice for synth, pair graph, pytest)
#   4 pair        tools/check_pair_orig.py on the islands of the two published boards
#   5 copper      tools/cover_orig.py for each board: the filled board against the scan
#   6 erc         both orig schematics are not worse than their base (Rev-A; sh101-control)
SYNTH="$(cd "$(dirname "$0")/.." && pwd)" || exit 2
REPO="$(cd "$SYNTH/../../.." && pwd)" || exit 2
OUT=""; PYTEST=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="$2"; shift 2;;
    --pytest) PYTEST="--pytest"; shift;;
    *) echo "usage: verify_rb.sh [--out DIR] [--pytest]" >&2; exit 2;;
  esac
done
[ -n "$OUT" ] || OUT="$SYNTH/work/verify-rb/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT" || exit 2
OUT="$(cd "$OUT" && pwd)"
PY="$SYNTH/../.venv/bin/python"
KPY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
KCLI=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
KLOCK="$SYNTH/tools/klock.sh"
ACCEPT="$REPO/.claude/skills/priemka/scripts/accept.sh"
[ -f "$ACCEPT" ] || ACCEPT="$REPO/.claude/skills-staging/priemka/scripts/accept.sh"
ROWS="$OUT/rows.tsv"; : > "$ROWS"
row() { printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$ROWS"; }          # id, status 0 / 1 / 2, note
cd "$SYNTH" || exit 2

# ---- inputs: the two publications
"$PY" - > "$OUT/inputs.txt" <<'PYEOF'
import json
try:
    s = json.load(open("work/task-13b/publish-synth.json")); c = json.load(open("work/task-C4/publish.json"))
    print(s["build"], c["build"], s["board_sha256"], c["board_sha256"],
          s.get("prev") or s.get("ref") or "-", c.get("prev") or c.get("ref") or "-")
except Exception as e:                      # noqa: BLE001
    print("- - - - - -")
PYEOF
read -r SB CB SSHA CSHA SREF CREF < "$OUT/inputs.txt"
SBOARD="$REPO/sh101-synth-rb-orig/sh101-synth-rb-orig.kicad_pcb"
CBOARD="$REPO/sh101-control-orig/sh101-control-orig.kicad_pcb"
if [ "$SB" = "-" ] || [ ! -d "$SYNTH/$SB" ] || [ ! -d "$SYNTH/$CB" ] || [ ! -f "$SBOARD" ] || [ ! -f "$CBOARD" ]; then
  row published 2 "no publication record, build folder or project board (publish_synth_orig.py / publish_control_orig.py)"
  HAVE=0
else
  HAVE=1
  s1=$(shasum -a 256 "$SBOARD" | cut -c1-64); c1=$(shasum -a 256 "$CBOARD" | cut -c1-64)
  if [ "$s1" = "$SSHA" ] && [ "$c1" = "$CSHA" ]; then
    row published 0 "synth ${s1:0:12} = $SB; control ${c1:0:12} = $CB"
  else
    row published 1 "project board is not the published one: synth ${s1:0:12} / ${SSHA:0:12}, control ${c1:0:12} / ${CSHA:0:12}"
  fi
fi

# ---- current: a publication made before the data changed is not the board of the current data
if [ "$HAVE" = 1 ]; then
  "$PY" - "$REPO" "$SYNTH/$SB" "$SYNTH/$CB" >> "$ROWS" <<'PYEOF'
import hashlib, json, pathlib, sys
repo = pathlib.Path(sys.argv[1])
stale = {}
for name, build in (("synth", sys.argv[2]), ("control", sys.argv[3])):
    ins = json.loads((pathlib.Path(build) / "result.json").read_text()).get("inputs") or {}
    if not ins:
        stale[name] = ["no inputs recorded"]
        continue
    bad = [k for k, v in ins.items() if not (repo / v["path"]).exists()
           or hashlib.sha256((repo / v["path"]).read_bytes()).hexdigest() != v["sha256"]]
    if bad:
        stale[name] = bad
if stale:
    print("current\t1\tinputs changed since the published build (build, accept and publish again): "
          + "; ".join(f"{k}: {', '.join(v)}" for k, v in stale.items()))
else:
    print("current\t0\tevery recorded input of both published builds has its sha256")
PYEOF
fi

# ---- R67: no check yet.  The row keeps the exit code from being 0 while the requirement is neither met nor checked.
row r67 2 "R67 (user 28.11.2026): F.Cu may carry only Roland's J jumpers - no check in this script yet; measured by hand: synth 9 other wires, control 62 (journal, entry R67); power block 6b-2 not decided"

# ---- 1 untouched
if git -C "$REPO" diff --quiet Rev-A -- sh-101.kicad_pcb sh-101.kicad_sch sh-101.kicad_pro 2>/dev/null \
   && git -C "$REPO" diff --quiet HEAD -- sh101-control 2>/dev/null; then
  row untouched 0 "Rev-A files = tag Rev-A; sh101-control = HEAD"
else
  row untouched 1 "Rev-A files or sh101-control differ (git diff Rev-A -- sh-101.kicad_*; git diff HEAD -- sh101-control)"
fi

if [ "$HAVE" = 1 ]; then
  # ---- 3 accept (accept.sh takes the KiCad lock itself).  PREV = the accepted build the publication was checked
  # against (its "ref"): a DRC error counts when it is new against that build -- the errors a decision of the user
  # left in the accepted build (R41 on synth) are in the note, with the numbers, and do not fail the row.
  SPREV=""; [ "$SREF" != "-" ] && [ -d "$SYNTH/$SREF" ] && [ "$SREF" != "$SB" ] && SPREV="--prev $SYNTH/$SREF"
  CPREV=""; [ "$CREF" != "-" ] && [ -d "$SYNTH/$CREF" ] && [ "$CREF" != "$CB" ] && CPREV="--prev $SYNTH/$CREF"
  bash "$ACCEPT" "$SYNTH/$SB" synth --other "$SYNTH/$CB" $SPREV --out "$OUT/accept-synth" $PYTEST > "$OUT/accept-synth.out" 2>&1
  bash "$ACCEPT" "$SYNTH/$CB" control --other "$SYNTH/$SB" $CPREV --out "$OUT/accept-control" > "$OUT/accept-control.out" 2>&1
  "$PY" - "$OUT" "$PYTEST" >> "$ROWS" <<'PYEOF'
import json, pathlib, sys
out, with_pytest = pathlib.Path(sys.argv[1]), bool(sys.argv[2])
# rows of accept.sh that say nothing about this board in this run (not failures of the board):
#   control "pytest": the suite is one, run with synth (control "spice" counts since 29.11.2026: accept.sh compares the
#   netlist with the copper islands, tools/compare_control_orig.py);
#   "pytest" without --pytest: not asked for
for prof in ("synth", "control"):
    p = out / f"accept-{prof}" / "summary.json"
    if not p.exists():
        print(f"accept_{prof}\t2\taccept.sh wrote no summary.json (see accept-{prof}.out)")
        continue
    doc = json.loads(p.read_text())
    rows = doc["checks"]
    skip = {"pytest"} if (prof == "control" or not with_pytest) else set()
    bad = {k: v for k, v in rows.items() if k not in skip and v["status"] in (1, 2)}
    st = max([v["status"] for v in bad.values()], default=0)
    d, f = rows.get("build_drc", {}), rows.get("full_drc", {})
    drc = (f"DRC {d.get('errors')} / {d.get('unconnected')} / {d.get('parity')}, excluded {d.get('excluded')}; "
           f"full DRC errors {f.get('errors')}; PREV {pathlib.Path(doc['prev']).name if doc.get('prev') else 'none'}")
    note = drc + " / " + ("; ".join(f"{k}: {' '.join(v['note'].split())[:160]}" for k, v in bad.items()) or
                          "rows met: " + ", ".join(k for k, v in rows.items() if v["status"] == 0))
    if skip:
        note += " / not counted: " + ", ".join(sorted(skip))
    print(f"accept_{prof}\t{st}\t{note}")
PYEOF

  # ---- dumps of the two published boards (read-only)
  "$KLOCK" "$KPY" tools/board_islands.py --board "$SBOARD" --out "$OUT/synth-islands.json" > "$OUT/dump-synth-islands.log" 2>&1
  "$KLOCK" "$KPY" tools/board_islands.py --board "$CBOARD" --out "$OUT/control-islands.json" > "$OUT/dump-control-islands.log" 2>&1
  "$KLOCK" "$KPY" tools/board_copper.py --board "$SBOARD" --out "$OUT/synth.copper.json" > "$OUT/dump-synth-copper.log" 2>&1
  "$KLOCK" "$KPY" tools/board_copper.py --board "$CBOARD" --out "$OUT/control.copper.json" > "$OUT/dump-control-copper.log" 2>&1

  # ---- 4 pair
  if [ -s "$OUT/synth-islands.json" ] && [ -s "$OUT/control-islands.json" ]; then
    "$PY" tools/check_pair_orig.py --synth-islands "$OUT/synth-islands.json" --control-islands "$OUT/control-islands.json" \
      --synth-netlist "$SYNTH/$SB/orig-netlist.xml" --control-netlist "$SYNTH/$CB/control-orig-netlist.xml" \
      --out "$OUT/pair" > "$OUT/pair.out" 2>&1
    rc=$?; [ $rc -le 2 ] || rc=2
    row pair $rc "tools/check_pair_orig.py: table in pair.out"
  else
    row pair 2 "no islands dump (dump-*-islands.log)"
  fi

  # ---- 5 copper against the scan
  for p in synth control; do
    if [ "$p" = synth ]; then bj="$SYNTH/$SB/orig.build.json"; else bj="$SYNTH/$CB/control-orig.build.json"; fi
    if [ -s "$OUT/$p.copper.json" ]; then
      "$PY" tools/cover_orig.py $p --copper "$OUT/$p.copper.json" --build "$bj" --out "$OUT/cover" > "$OUT/cover-$p.out" 2>&1
      rc=$?; [ $rc -le 2 ] || rc=2
      row "copper_$p" $rc "tools/cover_orig.py: table in cover-$p.out"
    else
      row "copper_$p" 2 "no copper dump (dump-$p-copper.log)"
    fi
  done
fi

# ---- 6 ERC: orig not worse than its base
mkdir -p "$OUT/erc"
for pair in "synth-orig:$REPO/sh101-synth-rb-orig/sh101-synth-rb-orig.kicad_sch" "reva:$REPO/sh-101.kicad_sch" \
            "control-orig:$REPO/sh101-control-orig/sh101-control-orig.kicad_sch" "control-base:$REPO/sh101-control/sh-101_control_board.kicad_sch"; do
  n=${pair%%:*}; f=${pair#*:}
  "$KLOCK" "$KCLI" sch erc --format json --severity-all -o "$OUT/erc/$n.json" "$f" > "$OUT/erc/$n.log" 2>&1
done
"$PY" - "$OUT" >> "$ROWS" <<'PYEOF'
import json, pathlib, sys
out = pathlib.Path(sys.argv[1]) / "erc"


def count(n):
    d = json.loads((out / f"{n}.json").read_text())
    items = [v for s in d.get("sheets", []) for v in s.get("violations", [])]
    return sum(v["severity"] == "error" for v in items), len(items)


try:
    so, rv, co, cb = (count(n) for n in ("synth-orig", "reva", "control-orig", "control-base"))
    ok = so[0] <= rv[0] and so[1] <= rv[1] and co[0] <= cb[0] and co[1] <= cb[1]
    print(f"erc\t{0 if ok else 1}\tsynth orig {so[1]} (errors {so[0]}) / Rev-A {rv[1]} ({rv[0]}); "
          f"control orig {co[1]} ({co[0]}) / sh101-control {cb[1]} ({cb[0]})")
except Exception as e:                      # noqa: BLE001
    print(f"erc\t2\tno ERC report: {type(e).__name__}: {e}")
PYEOF

# ---- the table and the exit code
"$PY" - "$ROWS" "$OUT" <<'PYEOF'
import json, pathlib, sys
names = {"published": "Опубликованные платы", "current": "Сборки собраны из нынешних данных",
         "r67": "R67: на F.Cu только перемычки Roland", "untouched": "Rev-A и sh101-control не тронуты",
         "accept_synth": "Приёмка synth", "accept_control": "Приёмка control", "pair": "Пара по готовым платам",
         "copper_synth": "Медь synth против скана", "copper_control": "Медь control против скана", "erc": "ERC не хуже базы"}
rows = [ln.split("\t", 2) for ln in pathlib.Path(sys.argv[1]).read_text().splitlines() if ln.strip()]
code = max([int(r[1]) for r in rows], default=2)
print("| Проверка | Состояние | Результат |")
print("|---|---:|---|")
for k, st, note in rows:
    print(f"| {names.get(k, k)} | {st} | {note.replace('|', chr(92) + '|')} |")
print(f"\nкод {code} / {sys.argv[2]}")
pathlib.Path(sys.argv[2], "summary.json").write_text(json.dumps(
    {"exit_code": code, "checks": {k: {"status": int(st), "note": note} for k, st, note in rows}}, indent=1, ensure_ascii=False))
sys.exit(code)
PYEOF
