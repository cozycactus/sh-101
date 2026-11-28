#!/bin/bash
# Проверки стража .claude/hooks/guard.sh: подают ему JSON, как Claude Code, и сверяют решение.
#   bash .claude/hooks/test-guard.sh        (код 0 — всё совпало, 1 — есть расхождения)
#   GUARD_SH=<копия guard.sh> bash .claude/hooks/test-guard.sh   — проверить копию до замены рабочего стража:
#   рабочий guard.sh действует сразу во всех открытых сессиях проекта.
# Случаи «KiCad открыт» запускают поддельный процесс с именем kicad (копия /bin/sleep) на 30 с.
# Перед запуском закройте настоящий KiCad, иначе случаи «KiCad закрыт» не сойдутся.
H=${GUARD_SH:-$(cd "$(dirname "$0")" && pwd)/guard.sh}
R=$(cd "$(dirname "$0")/../.." && pwd -P)
S=$(mktemp -d) || exit 2
trap 'rm -rf "$S"' EXIT
fail=0

check() {  # check <ожидание allow|deny|ask> <название> <json>
  local exp=$1 label=$2 json=$3 out got rc
  out=$(CLAUDE_PROJECT_DIR=${PROJ:-$R} "$H" <<<"$json"); rc=$?
  got=$(jq -r '.hookSpecificOutput.permissionDecision // empty' <<<"$out" 2>/dev/null)
  [ -z "$got" ] && got=allow
  [ $rc -ne 0 ] && got="rc$rc"
  if [ "$got" = "$exp" ]; then echo "ok    $exp  $label"; else echo "FAIL  want $exp got $got  $label  :: $out"; fail=1; fi
}
edit() { jq -nc --arg t "$1" --arg f "$2" '{tool_name:$t,tool_input:{file_path:$f}}'; }
bash_() { jq -nc --arg c "$1" '{tool_name:"Bash",tool_input:{command:$c}}'; }
bashc() { jq -nc --arg d "$1" --arg c "$2" '{tool_name:"Bash",cwd:$d,tool_input:{command:$c}}'; }   # bashc <каталог> <команда>
KL=mechanical/roland-copper/synth/tools/klock.sh   # случаи правил 1–8 с KiCad и pytest идут через замок: правило 9 их не решает

if pgrep -xi 'kicad|eeschema|pcbnew' >/dev/null; then echo "KiCad открыт — закройте его и повторите"; exit 2; fi

echo "--- Edit / Write"
check deny  "Edit Rev-A pcb"                    "$(edit Edit "$R/sh-101.kicad_pcb")"
check deny  "Write Rev-A sym via ./"            "$(edit Write "$R/./sh-101.kicad_sym")"
check deny  "MultiEdit Rev-A pro"               "$(edit MultiEdit "$R/sh-101.kicad_pro")"
check allow "Edit control sch (KiCad closed)"   "$(edit Edit "$R/sh101-control/sh-101_control_board.kicad_sch")"
check allow "Write copy named sh-101 elsewhere" "$(edit Write "$R/mechanical/roland-copper/before/sh-101.kicad_pcb")"
check allow "Edit CLAUDE.md"                    "$(edit Edit "$R/CLAUDE.md")"
check allow "Read tool ignored"                 '{"tool_name":"Read","tool_input":{"file_path":"'"$R"'/sh-101.kicad_pcb"}}'

echo "--- Bash: Rev-A writes"
check deny  "cp into Rev-A"                     "$(bash_ "cp /tmp/x.kicad_pcb sh-101.kicad_pcb")"
check deny  "cp into Rev-A abs path"            "$(bash_ "cp a \"$R/sh-101.kicad_sch\"")"
check deny  "sed -i Rev-A pro"                  "$(bash_ "sed -i '' 's/a/b/' sh-101.kicad_pro")"
check deny  "redirect into ./Rev-A sym"         "$(bash_ "echo x > ./sh-101.kicad_sym")"
check allow "cp Rev-A to before/"               "$(bash_ "cp sh-101.kicad_pcb mechanical/roland-copper/before/")"
check allow "kicad-cli DRC on Rev-A"            "$(bash_ "$KL /Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli pcb drc -o /tmp/d.json sh-101.kicad_pcb > /dev/null 2>&1")"
check allow "git diff Rev-A"                    "$(bash_ "git diff --stat Rev-A -- sh-101.kicad_pcb sh-101.kicad_sch")"
check allow "git checkout restores Rev-A"       "$(bash_ "git checkout Rev-A -- sh-101.kicad_pro")"
check allow "cp into copy elsewhere"            "$(bash_ "cp x mechanical/roland-copper/before/sh-101.kicad_pcb")"

echo "--- Bash: pcbnew Save"
check deny  "Save in place of control board"    "$(bash_ $'python3 - <<EOF\nimport pcbnew\nb=pcbnew.LoadBoard("sh101-control/sh-101_control_board.kicad_pcb")\nb.Save(b.GetFileName())\nEOF')"
check deny  "SaveBoard Rev-A"                   "$(bash_ $'python3 -c \'import pcbnew; b=pcbnew.LoadBoard("sh-101.kicad_pcb"); pcbnew.SaveBoard("sh-101.kicad_pcb", b)\'')"
check allow "Save a candidate copy"             "$(bash_ $'python3 - <<EOF\nb=pcbnew.LoadBoard("mechanical/roland-copper/candidate/sh101-control/sh-101_control_board.kicad_pcb")\nb.Save(b.GetFileName())\nEOF')"
check allow "Load control board, no save"       "$(bash_ $'python3 -c \'import pcbnew; b=pcbnew.LoadBoard("sh101-control/sh-101_control_board.kicad_pcb"); print(len(b.GetFootprints()))\'')"

echo "--- Bash: kicad-cli that rewrites files"
K=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
check deny  "drc --save-board on control board" "$(bash_ "$K pcb drc --refill-zones --save-board -o /tmp/d.json sh101-control/sh-101_control_board.kicad_pcb")"
check deny  "pcb upgrade Rev-A"                 "$(bash_ "$K pcb upgrade sh-101.kicad_pcb")"
check deny  "sch upgrade tile 1U"               "$(bash_ "$K sch upgrade sh101-sw-1u/sh101-sw-1u.kicad_sch")"
check allow "drc --save-board on work/ copy"    "$(bash_ "$KL $K pcb drc --refill-zones --save-board -o d.json mechanical/roland-copper/synth/work/task-13b/v-8/b.kicad_pcb")"
check allow "drc --save-board on candidate/"    "$(bash_ "$KL $K pcb drc --refill-zones --save-board -o d.json mechanical/roland-copper/candidate/sh101-control/sh-101_control_board.kicad_pcb")"
check allow "drc --all-track-errors, no save"   "$(bash_ "$KL $K pcb drc --all-track-errors -o d.json sh101-control/sh-101_control_board.kicad_pcb")"

echo "--- Bash: git"
check deny  "git add -A"                        "$(bash_ "git add -A")"
check deny  "git -C dir add ."                  "$(bash_ "git -C $R add .")"
check deny  "git add -- ."                      "$(bash_ "git add -- .")"
check deny  "git add --all after cd"            "$(bash_ "cd $R && git add --all")"
check deny  "git add -u"                        "$(bash_ "git add -u")"
check allow "git add explicit paths"            "$(bash_ "git add .claude/hooks/guard.sh sh101-control/x.kicad_sch")"
check allow "git add ./file"                    "$(bash_ "git add ./CLAUDE.md")"
check allow "git add then ls ."                 "$(bash_ "git add a.py && ls .")"
check deny  "git commit -am"                    "$(bash_ "git commit -am \"x\"")"
check deny  "git commit -m then -a"             "$(bash_ "git commit -m x -a")"
check allow "git commit -m with Rev-A text"     "$(bash_ "git commit -m \"Rev-A fit: J1 -> P5\"")"
check allow "git commit --amend"                "$(bash_ "git commit --amend --no-edit")"
check allow "git commit heredoc"                "$(bash_ $'git commit -F - <<\'EOF\'\nOrig boards: add -a note\nEOF')"
echo "--- Bash: текст сообщения коммита не читается правилами git"
check allow "heredoc message names add -A, -a, push" "$(bash_ $'git commit -F - <<\'EOF\'\nGuard: denies git add -A / . / -u, git commit -a;\nasks before git push.\nEOF')"
check allow "-m \"\$(cat <<EOF)\" message"       "$(bash_ $'git commit -m "$(cat <<\'EOF\'\nNo git push yet; git add -A is banned\nEOF\n)"')"
check allow "-m \"…git add -A…\""                "$(bash_ "git commit -m \"docs: never git add -A\"")"
check allow "-m '…git commit -a…'"               "$(bash_ "git commit -m 'note: git commit -a is banned'")"
check allow "--message=\"…git push…\""           "$(bash_ "git commit --message=\"no git push until asked\"")"
check deny  "-m \"x\" -a (flag outside message)" "$(bash_ "git commit -m \"x\" -a")"
check deny  "-am with quoted message"           "$(bash_ "git commit -am \"git add explicit\"")"
check deny  "git add -A after commit heredoc"   "$(bash_ $'git commit -F - <<EOF\nmsg\nEOF\ngit add -A')"
check deny  "bash -c \"git add -A\""             "$(bash_ "bash -c \"git add -A\"")"
check deny  "sh -c 'git commit -a'"             "$(bash_ "sh -c 'git commit -a'")"
check allow "git add 'file with space.md'"      "$(bash_ "git add 'docs/a b.md'")"
check deny  "git -C \"dir with space\" add ."    "$(bash_ "git -C \"/tmp/a b\" add .")"
check ask   "commit -m \"…\" && git push"        "$(bash_ "git commit -m \"fix\" && git push")"
check deny  "Save in heredoc still read (rule 2)" "$(bash_ $'git status; python3 - <<EOF\nb=pcbnew.LoadBoard("sh101-control/sh-101_control_board.kicad_pcb")\nb.Save(b.GetFileName())\nEOF')"
check ask   "git push"                          "$(bash_ "git push origin roland-orig-boards")"
check ask   "git -C dir push"                   "$(bash_ "git -C $R push")"
check allow "git status / log"                  "$(bash_ "git status --short && git log --oneline -3")"
check allow "ls"                                "$(bash_ "ls")"
check allow "digit add (not git)"               "$(bash_ "echo digit add -A")"

echo "--- KiCad open (fake process named kicad)"
cp /bin/sleep "$S/kicad" && codesign -s - -f "$S/kicad" 2>/dev/null
"$S/kicad" 30 & fake=$!; sleep 0.3
pgrep -xi kicad >/dev/null && echo "      (fake kicad running)" || { echo "      (fake kicad NOT running)"; fail=1; }
check deny  "Edit control sch"                  "$(edit Edit "$R/sh101-control/sh-101_control_board.kicad_sch")"
check deny  "Edit tile 1U sch"                  "$(edit Edit "$R/sh101-sw-1u/sh101-sw-1u.kicad_sch")"
check deny  "run apply_5h.py with venv python"  "$(bash_ "cd mechanical/roland-copper && .venv/bin/python tools/apply_5h.py")"
check deny  "run apply_5h.py with \"\$KPY\""     "$(bash_ "\"\$KPY\" tools/apply_5h.py")"
check deny  "run apply_model_fit.sh"            "$(bash_ "synth/tools/apply_model_fit.sh sh101-control-orig/sh101-control-orig.kicad_pcb control")"
check deny  "run publish via klock.sh"          "$(bash_ "tools/klock.sh ../.venv/bin/python tools/publish_control_orig.py")"
check allow "Edit candidate/ copy"              "$(edit Edit "$R/mechanical/roland-copper/candidate/sh101-control/sh-101_control_board.kicad_sch")"
check allow "Edit work/ build"                  "$(edit Write "$R/mechanical/roland-copper/synth/work/task-13b/v-8/b.kicad_pcb")"
check allow "Edit CLAUDE.md"                    "$(edit Edit "$R/CLAUDE.md")"
check allow "read splice.py"                    "$(bash_ "sed -n 1,25p mechanical/roland-copper/tools/splice.py")"
check allow "pytest test_publish_control.py"    "$(bash_ "cd mechanical/roland-copper/synth && tools/klock.sh ../.venv/bin/python -m pytest tests/test_publish_control.py -q")"
check allow "git add apply_5h.py"               "$(bash_ "git add mechanical/roland-copper/tools/apply_5h.py")"
check allow "grep for publish script"           "$(bash_ "grep -n publish_control_orig.py docs/x.md")"
check allow "commit message names apply_5h.py"  "$(bash_ "git commit -m \"apply_5h.py: fix\"")"
check allow "build_pcb into work/"              "$(bash_ "python3 tools/build_pcb.py --variant orig --out work/v-9/x.kicad_pcb")"
kill "$fake"; wait "$fake" 2>/dev/null; sleep 0.2
check allow "run apply_5h.py, KiCad closed"     "$(bash_ "python3 tools/apply_5h.py")"

echo "--- New files > 5 MB in commit (temp repo)"
T=$S/repo; mkdir -p "$T"
git -C "$T" init -q && git -C "$T" config user.email t@t && git -C "$T" config user.name t
head -c 6000000 /dev/zero > "$T/big.bin"; head -c 100 /dev/zero > "$T/small.bin"
git -C "$T" add small.bin
PROJ=$T check allow "commit small new file"     "$(bash_ "git commit -m small")"
git -C "$T" add big.bin
PROJ=$T check deny  "commit new 6 MB file"      "$(bash_ "git commit -m big")"
PROJ=$T check deny  "commit new 6 MB file && push" "$(bash_ "git commit -m big && git push")"
git -C "$T" commit -qm big && echo extra >> "$T/big.bin" && git -C "$T" add big.bin
PROJ=$T check allow "commit modified tracked 6 MB file" "$(bash_ "git commit -m mod")"

echo "--- Bash: klock.sh (temp project with a lock script)"
KP=$S/kproj; mkdir -p "$KP/mechanical/roland-copper/synth/tools" "$KP/mechanical/roland-copper/tests" "$S/out" "$S/noklock/mechanical/roland-copper/synth"
KP=$(cd "$KP" && pwd -P); OUT=$(cd "$S/out" && pwd -P); NK=$(cd "$S/noklock" && pwd -P)
KS=$KP/mechanical/roland-copper/synth; KC=$KP/mechanical/roland-copper
L=tools/klock.sh
printf '#!/bin/bash\n"$@"\n' > "$KS/$L"; chmod +x "$KS/$L"
KY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
PY=../.venv/bin/python
kd() { PROJ=$KP check deny  "$1" "$(bashc "$2" "$3")"; }   # kd <название> <каталог> <команда>
ka() { PROJ=$KP check allow "$1" "$(bashc "$2" "$3")"; }
kd "kicad-cli drc, repo root"                "$KP" "$K pcb drc -o /tmp/d.json sh101-control-orig/x.kicad_pcb"
kd "bare kicad-cli"                          "$KP" "kicad-cli sch export netlist -o n.net x.kicad_sch"
kd "KiCad Python through \$KPY"              "$KP" "KPY=$KY; \"\$KPY\" tools/x.py board.kicad_pcb"
kd "kicad-cli through \$CLI"                 "$KP" "CLI=$K; \$CLI pcb drc b.kicad_pcb"
kd "command line in a variable"              "$KP" "M=/x; RR=\"$K pcb render -D A=\$M\" && \$RR --side top -o f.png b.kicad_pcb"
kd "KiCad Python reads a heredoc"            "$KP" "$KY - <<'EOF' 2>&1 | grep -v warning"$'\nimport pcbnew\nEOF'
kd "KiCad Python -c"                         "$KP" "$KY -c \"import pcbnew; print(pcbnew.Version())\""
kd "python -m pytest in synth"               "$KS" "$PY -m pytest -q tests/test_x.py 2>&1 | tail -3"
kd "bare pytest in synth"                    "$KS" "pytest -q"
kd "cd synth && pytest"                      "$KP" "cd mechanical/roland-copper/synth && $PY -m pytest tests -q"
kd "pytest of synth tests from the root"     "$KP" "mechanical/roland-copper/.venv/bin/python -m pytest mechanical/roland-copper/synth/tests -q"
kd "sc.origboard build"                      "$KS" "$PY -m sc.origboard build --out work/x"
kd "(time … build) > log"                    "$KS" "(time $PY -m sc.origboard build) > /tmp/b.log 2>&1; echo \"exit \$?\""
kd "lock on the build, not on pytest after"  "$KS" "$L $PY -m sc.origboard build --out work/x && $PY -m pytest -q"
kd "nohup caffeinate pytest &"               "$KS" "nohup caffeinate -i $PY -m pytest -q > log 2>&1 &"
kd "env, timeout and options before pytest"  "$KS" "SIGMA=1 timeout 600 $PY -I -B -m pytest -q"
kd "kicad-cli outside, board inside repo"    "$OUT" "kicad-cli pcb drc $KP/sh101-x/x.kicad_pcb"
kd "if …; then pytest; fi"                   "$KS" "if true; then pytest -q; fi"
kd "cd in a subshell does not leak"          "$KP" "(cd $OUT && true); kicad-cli pcb drc b.kicad_pcb"
kd "kicad-cli in \$( )"                      "$KP" "v=\$(kicad-cli pcb drc b.kicad_pcb)"
kd "line continuation before pytest"         "$KS" "$PY \\"$'\n'"  -m pytest -q"
PROJ=$KP check deny "no cwd in the input: kicad-cli"        "$(bash_ "kicad-cli pcb drc b.kicad_pcb")"
PROJ=$KP check deny "no cwd in the input: cd synth, pytest" "$(bash_ "cd mechanical/roland-copper/synth && $PY -m pytest -q")"
ka "pytest through the lock"                 "$KS" "$L $PY -m pytest -q 2>&1 | tail -3"
ka "old path of the lock (a wrapper) passes"  "$KS" "work/task-13b/tools/klock.sh $PY -m pytest -q"
ka "cd synth && lock build > log"            "$KP" "cd mechanical/roland-copper/synth && $L $PY -m sc.origboard build --out work/x > work/x.log 2>&1"
ka "lock and KiCad Python in variables"      "$KS" "KPY=$KY; KLK=$L; \"\$KLK\" \"\$KPY\" work/task-13b/ctrl/islands_dump.py a b"
ka "bash klock.sh kicad-cli"                 "$KP" "bash $KS/$L $K pcb drc -o d.json x.kicad_pcb"
ka "(time lock build) > log"                 "$KS" "(time $L $PY -m sc.origboard build) > /tmp/b.log 2>&1"
ka "lock, KiCad Python reads a heredoc"      "$KS" "$L $KY - <<'EOF'"$'\nimport pcbnew\nEOF'
ka "kicad-cli --help"                        "$KP" "$K pcb drc --help 2>&1 | head -20"
ka "kicad-cli version"                       "$KP" "kicad-cli version"
ka "sc.origboard --help"                     "$KS" "$PY -m sc.origboard --help"
ka "grep for pytest"                         "$KS" "grep -rn 'pytest' tests | head"
ka "pgrep kicad-cli"                         "$KS" "pgrep -fl \"kicad-cli\" | head -3"
ka "tail of a pytest log"                    "$KS" "tail -3 work/task-13b/v-8-pytest.log; cat work/task-13b/kicad.lock.d/what"
ka "echo names the tools"                    "$KS" "echo \"run kicad-cli; pytest -q\""
ka "text in a variable, echoed"              "$KS" "MSG=\"run pytest; kicad-cli x\"; echo \$MSG"
ka "commit message with tool names"          "$KS" "git commit -q -F - <<'EOF'"$'\nGuard\n\npytest 613 passed\nkicad-cli pcb drc\nEOF'
ka "journal entry with a build command"      "$KS" "cat >> progress.md <<'EOF'"$'\n- pytest: 613\n../.venv/bin/python -m sc.origboard build\nEOF'
ka "plain python heredoc"                    "$KS" "python3 - <<'EOF'"$'\nimport subprocess\npytest = 1\nEOF'
ka "comment line"                            "$KS" "# pytest -q"$'\n'"ls"
ka "python -c imports pytest"                "$KS" "$PY -c \"import pytest; print(pytest.__version__)\""
ka "<< inside quotes is not a heredoc"       "$KS" "python3 -c \"print(1 << n)\""$'\n'"$L $PY -m pytest -q"
ka "-m \"\$(cat <<EOF)\": odd quote in body"  "$KS" $'git commit -q -m "$(cat <<\'EOF\'\nGuard: one " quote\n\npytest 613 passed\nkicad-cli pcb drc\nEOF\n)"'
ka "-m \"\$(cat <<EOF)\": quoted && in body"  "$KS" $'git commit -q -m "$(cat <<\'EOF\'\nsay "a && pytest -q" here\npytest -q\nEOF\n)"'
ka "text of \"\$(cat <<EOF)\" in a variable"  "$KS" $'MSG="$(cat <<\'EOF\'\npytest\nEOF\n)"; tools/klock.sh ../.venv/bin/python -m pytest -q'
kd "pytest after -m \"\$(cat <<EOF)\""        "$KS" $'git commit -q -m "$(cat <<\'EOF\'\nfix (a) and b) too\npytest -q\nEOF\n)" && pytest -q'
kd "pytest after quotes nested in \"\$( )\""  "$KS" $'echo "$(printf \'%s\' "x")"; pytest -q'
ka "pytest of control tests from the root"   "$KP""mechanical/roland-copper/.venv/bin/python -m pytest mechanical/roland-copper/tests -q"
ka "pytest in roland-copper, own tests"      "$KC" ".venv/bin/python -m pytest tests -q"
ka "cd out of synth, control tests"          "$KS" "cd $KP && mechanical/roland-copper/.venv/bin/python -m pytest mechanical/roland-copper/tests -q"
ka "cd outside the repo, kicad-cli"          "$KP" "cd $OUT && kicad-cli pcb drc b.kicad_pcb"
ka "cd outside the repo, KiCad Python"       "$KP" "cd $OUT && $KY probe.py local.kicad_pcb"
PROJ=$NK check allow "project without klock.sh: kicad-cli" "$(bashc "$NK" "kicad-cli pcb drc b.kicad_pcb")"
PROJ=$NK check allow "project without klock.sh: pytest"    "$(bashc "$NK/mechanical/roland-copper/synth" "pytest -q")"
mkdir -p "$KS/work/task-13b/kicad.lock.d" && echo "01:02:03 build (pid 1)" > "$KS/work/task-13b/kicad.lock.d/what"
out=$(CLAUDE_PROJECT_DIR=$KP "$H" <<<"$(bashc "$KS" "pytest -q")")
if grep -q 'Замок сейчас занят (01:02:03 build' <<<"$out" && grep -qF "$KS/$L" <<<"$out"; then echo "ok    deny  reason names the lock path and the holder"; else echo "FAIL  reason without the lock path or the holder :: $out"; fail=1; fi

echo "--- Agent: explicit model"
agent_() {  # agent_ <tool> <subagent_type|""> <model|"">
  jq -nc --arg n "$1" --arg t "$2" --arg m "$3" \
    '{tool_name:$n,tool_input:({description:"d",prompt:"p"} + (if $t=="" then {} else {subagent_type:$t} end) + (if $m=="" then {} else {model:$m} end))}'
}
A=$S/agents; mkdir -p "$A/.claude/agents"
printf -- '---\nname: withmodel\ndescription: x\nmodel: sonnet\n---\n\nmodel: none in the body\n' > "$A/.claude/agents/withmodel.md"
printf -- '---\nname: nomodel\ndescription: x\ntools: Read\n---\n\nmodel: opus in the body only\n' > "$A/.claude/agents/nomodel.md"
printf -- '---\nname: inherits\ndescription: x\nmodel: inherit\n---\n' > "$A/.claude/agents/inherits.md"
check deny  "general-purpose, no model"         "$(agent_ Agent general-purpose "")"
check allow "general-purpose, model opus"       "$(agent_ Agent general-purpose opus)"
check deny  "no type, no model"                 "$(agent_ Agent "" "")"
check allow "no type, model haiku"              "$(agent_ Agent "" haiku)"
check allow "fork, no model"                    "$(agent_ Agent fork "")"
check deny  "Explore, no model"                 "$(agent_ Agent Explore "")"
check allow "tool named Task, model sonnet"     "$(agent_ Task general-purpose sonnet)"
check deny  "tool named Task, no model"         "$(agent_ Task general-purpose "")"
check allow "project agent copper-reviewer"     "$(agent_ Agent copper-reviewer "")"
check allow "project agent stock-checker"       "$(agent_ Agent stock-checker "")"
PROJ=$A HOME=$S check allow "definition with model"       "$(agent_ Agent withmodel "")"
PROJ=$A HOME=$S check deny  "definition without model"    "$(agent_ Agent nomodel "")"
PROJ=$A HOME=$S check deny  "definition with model: inherit" "$(agent_ Agent inherits "")"
PROJ=$A HOME=$S check deny  "unknown type, no model"      "$(agent_ Agent no-such-agent "")"
PROJ=$A HOME=$S check deny  "path-like type, no model"    "$(agent_ Agent ../agents/withmodel "")"
PROJ=$A HOME=$S check allow "plugin type, model given"    "$(agent_ Agent plugin:reviewer sonnet)"

echo "--- result: $([ $fail = 0 ] && echo ALL OK || echo FAILURES)"
exit $fail
