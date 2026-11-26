#!/bin/bash
# Проверки хука .claude/hooks/after-bash.sh: подают ему JSON, как Claude Code, и сверяют ответ.
#   bash .claude/hooks/test-after-bash.sh        (код 0 — всё совпало, 1 — есть расхождения)
# Случаи с изменённым Rev-A идут во временном репозитории с тегом Rev-A; настоящие файлы Rev-A не трогаются.
H=$(cd "$(dirname "$0")" && pwd)/after-bash.sh
R=$(cd "$(dirname "$0")/../.." && pwd -P)
S=$(mktemp -d) || exit 2
trap 'rm -rf "$S"' EXIT
fail=0

check() {  # check <ожидание silent|context|block> <название> <json> [текст, который должен быть в ответе]
  local exp=$1 label=$2 json=$3 want=$4 out got rc
  out=$(CLAUDE_PROJECT_DIR=${PROJ:-$R} "$H" <<<"$json"); rc=$?
  if [ -z "$out" ]; then got=silent
  else got=$(jq -r 'if .decision == "block" then "block" elif (.hookSpecificOutput.additionalContext // "") != "" then "context" else "silent" end' <<<"$out" 2>/dev/null || echo badjson); fi
  [ $rc -ne 0 ] && got="rc$rc"
  if [ "$got" = "$exp" ] && { [ -z "$want" ] || grep -qF -- "$want" <<<"$out"; }; then echo "ok    $exp  $label"
  else echo "FAIL  want $exp${want:+ with \"$want\"} got $got  $label  :: $out"; fail=1; fi
}
bash_() { jq -nc --arg c "$1" '{tool_name:"Bash",tool_input:{command:$c},tool_response:{stdout:"",stderr:""}}'; }

echo "--- настоящий репозиторий (Rev-A сейчас совпадает с тегом)"
check silent "ls"                                   "$(bash_ "ls")"
check silent "Edit tool ignored"                    '{"tool_name":"Edit","tool_input":{"file_path":"x"}}'

echo "--- временный репозиторий: Rev-A против тега"
T=$S/repo; mkdir -p "$T/sh101-control-orig"
git -C "$T" init -q && git -C "$T" config user.email t@t && git -C "$T" config user.name t
for e in pcb sch pro sym; do echo "rev-a $e" > "$T/sh-101.kicad_$e"; done
echo "(model \"models-fit/x.step\")" > "$T/sh101-control-orig/sh101-control-orig.kicad_pcb"
git -C "$T" add -- . && git -C "$T" commit -qm a && git -C "$T" tag Rev-A
export PROJ=$T
check silent "clean"                                "$(bash_ "ls")"
echo x >> "$T/sh-101.kicad_pcb"
check block  "modified pcb in worktree"             "$(bash_ "ls")" "M sh-101.kicad_pcb"
git -C "$T" checkout -q Rev-A -- sh-101.kicad_pcb; rm "$T/sh-101.kicad_sym"
check block  "deleted sym (rm)"                     "$(bash_ "rm sh-101.kicad_sym")" "D sh-101.kicad_sym"
git -C "$T" checkout -q Rev-A -- sh-101.kicad_sym
echo y >> "$T/sh-101.kicad_sch"; git -C "$T" add sh-101.kicad_sch
git -C "$T" show Rev-A:sh-101.kicad_sch > "$T/sh-101.kicad_sch"     # в индексе изменение, в рабочей копии Rev-A
check block  "staged change, worktree restored"     "$(bash_ "ls")" "M sh-101.kicad_sch"
git -C "$T" reset -q -- sh-101.kicad_sch
echo z >> "$T/sh-101.kicad_pro"; git -C "$T" commit -qam "change pro"
[ -z "$(git -C "$T" status --porcelain -- sh-101.kicad_pro)" ] && echo "      (git status clean after commit)"
check block  "committed change (git status clean)"  "$(bash_ "git log -1")" "M sh-101.kicad_pro"
check block  "block also carries build reminder"    "$(bash_ "python -m sc.origboard build")" "apply_model_fit.sh"
git -C "$T" reset -q --hard Rev-A
check silent "back to Rev-A"                        "$(bash_ "ls")"
PROJ=$S/norepo; mkdir -p "$PROJ"
check silent "not a git repo"                       "$(bash_ "ls")"
PROJ=$T

echo "--- напоминание после сборки orig"
check context "sc.origboard build"                  "$(bash_ "cd mechanical/roland-copper/synth && ../.venv/bin/python -m sc.origboard build --out work/task-13b/v-9")" "apply_model_fit.sh <плата>.kicad_pcb synth"
check context "sc.origboard build via klock, control" "$(bash_ "work/task-13b/tools/klock.sh ../.venv/bin/python -m sc.origboard build --profile control")" "kicad_pcb control"
check context "\"\$KPY\" -u -m sc.origboard build"   "$(bash_ "\"\$KPY\" -u -m sc.origboard build --no-drc")" "compare_reva_orig.py"
check context "origboard.build() in heredoc"        "$(bash_ $'../.venv/bin/python - <<EOF\nfrom sc import origboard\norigboard.build(None)\nEOF')"
check context "build_pcb.py --board"                "$(bash_ "\"\$KPY\" tools/build_pcb.py --board work/doc.json --out work/v-9/orig.kicad_pcb")" "(work/v-9/orig.kicad_pcb)"
check silent  "build_pcb.py --window"               "$(bash_ "python3 tools/build_pcb.py --tracks t.json --copper c.json --window 1 2 3 4 --out w.kicad_pcb")"
check silent  "build_pcb.py --board-doc"            "$(bash_ "python3 tools/build_pcb.py --board-doc d.json --out w.kicad_pcb")"
check silent  "build && apply_model_fit.sh"         "$(bash_ "../.venv/bin/python -m sc.origboard build --out x && tools/apply_model_fit.sh x/orig.kicad_pcb synth")"
check silent  "sc.origboard pictures"               "$(bash_ "../.venv/bin/python -m sc.origboard pictures")"
check silent  "grep for the build command"          "$(bash_ "grep -n 'python -m sc.origboard build' docs/x.md")"
check silent  "pytest test_build.py"                "$(bash_ "../.venv/bin/python -m pytest tests/test_build.py -q")"

echo "--- после publish_control_orig.py"
check silent  "publish, board has models-fit"       "$(bash_ "work/task-13b/tools/klock.sh ../.venv/bin/python tools/publish_control_orig.py --ref work/task-C4/build/w-2")"
echo "(no models)" > "$T/sh101-control-orig/sh101-control-orig.kicad_pcb"
check context "publish, board without models-fit"   "$(bash_ "work/task-13b/tools/klock.sh ../.venv/bin/python tools/publish_control_orig.py --ref work/task-C4/build/w-2")" "3D-модели не подогнаны"
check silent  "publish --dry-run"                   "$(bash_ "../.venv/bin/python tools/publish_control_orig.py --dry-run")"
check silent  "publish && apply_model_fit.sh"       "$(bash_ "python3 tools/publish_control_orig.py && tools/apply_model_fit.sh $T/sh101-control-orig/sh101-control-orig.kicad_pcb control")"
check silent  "grep for publish script"             "$(bash_ "grep -n publish_control_orig.py docs/x.md")"

echo "--- result: $([ $fail = 0 ] && echo ALL OK || echo FAILURES)"
exit $fail
