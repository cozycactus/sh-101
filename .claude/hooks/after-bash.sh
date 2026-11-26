#!/bin/bash
# SH-101: проверка после команды (PostToolUse на Bash). Дополняет страж .claude/hooks/guard.sh.
# 1. Файлы synth Rev-A в корне сверяются с тегом Rev-A после каждой команды: рабочая копия и индекс, около 20 мс.
#    Ловит то, чего страж не видит: rm / mv, запись из Python, правки Codex и opencode (к следующей команде),
#    и коммит с изменённым Rev-A (git status его уже не покажет, сравнение с тегом покажет).
# 2. После сборки orig (python -m sc.origboard build, build_pcb.py --board) — напоминание про 3D-модели и ngspice.
# 3. После publish_control_orig.py — если в опубликованной плате нет models-fit/, 3D-модели не подогнаны.
# Ответ — JSON на stdout, выход 0; молчание — всё в порядке. Проверки: .claude/hooks/test-after-bash.sh

in=$(cat)
R=$(cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" 2>/dev/null && pwd -P) || exit 0
[ "$(jq -r '.tool_name // empty' <<<"$in")" = Bash ] || exit 0
c=$(jq -r '.tool_input.command // empty' <<<"$in")
has() { grep -Eq -- "$1" <<<"$c"; }

RUN='(^|[;&|(]) *([A-Za-z_][A-Za-z0-9_]*=[^ ]* +)*'                          # место запуска команды
INTERP='("?\$\{?[A-Za-z_][A-Za-z0-9_]*\}?"? +|[^ ;&|]*(python[0-9.]*|bash|sh) +)*'   # "$KPY", .venv/bin/python, klock.sh
PY='(python[0-9.]*|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?)"? +(-[A-Za-z]+ +)*'        # интерпретатор и его ключи перед -m
E='( |$|[;&|)])'
SYNTH=mechanical/roland-copper/synth
PUB=sh101-control-orig/sh101-control-orig.kicad_pcb

# 2–3. Напоминания после сборки и публикации orig (не нужны, если подгонка в той же команде)
ctx=""
if ! has 'apply_model_fit\.sh'; then
  if has "${PY}-m +sc\.origboard +build$E" || has 'origboard\.build\(' \
     || has "$RUN$INTERP([^ ;&|]*/)?build_pcb\.py [^;&|]*--board[ =]"; then
    prof=synth; has '--profile[ =]+control' && prof=control
    out=$(grep -Eo -- '--out[ =]+[^ ;&|]+' <<<"$c" | head -1 | sed -E 's/^--out[ =]+//')
    ctx="Собрана плата orig${out:+ ($out)}. Перед приёмкой и публикацией: (1) 3D-модели — $SYNTH/tools/apply_model_fit.sh <плата>.kicad_pcb $prof, после каждой сборки и публикации orig; (2) если менялась медь — ngspice со связью как есть и разорванной, по нетлисту Rev-A и по меди orig ($SYNTH/work/task-13b/sim/compare_reva_orig.py, только synth)."
  fi
  if has "$RUN$INTERP([^ ;&|]*/)?publish_control_orig\.py$E" && ! has 'publish_control_orig\.py[^;&|]*--dry-run' \
     && [ -f "$R/$PUB" ] && ! grep -q 'models-fit' "$R/$PUB"; then
    ctx="${ctx:+$ctx }В опубликованной плате $PUB нет ссылок на models-fit/: 3D-модели не подогнаны. Запустите $SYNTH/tools/apply_model_fit.sh $R/$PUB control (KiCad закрыт)."
  fi
fi

# 1. Rev-A против тега (рабочая копия и индекс)
REVA="sh-101.kicad_pcb sh-101.kicad_sch sh-101.kicad_pro sh-101.kicad_sym"
ch=""
if git -C "$R" rev-parse -q --verify 'refs/tags/Rev-A^{commit}' >/dev/null 2>&1; then
  # shellcheck disable=SC2086
  ch=$( { git -C "$R" diff --name-status Rev-A -- $REVA; git -C "$R" diff --cached --name-status Rev-A -- $REVA; } 2>/dev/null \
        | sort -u | awk -F'\t' '{printf "%s%s %s", (NR>1?", ":""), $1, $2}')
fi

if [ -n "$ch" ]; then
  jq -n --arg ch "$ch" --arg ctx "$ctx" '{
    decision: "block",
    reason: ("Файлы synth Rev-A отличаются от тега Rev-A (68f0691): " + $ch + ". Rev-A не меняется (CLAUDE.md). Остановитесь и скажите пользователю; посмотрите git diff --stat Rev-A -- sh-101.kicad_pcb sh-101.kicad_sch sh-101.kicad_pro sh-101.kicad_sym. Вернуть — git checkout Rev-A -- <файл>, только с согласия пользователя: изменение мог сделать Codex или другая сессия."),
    systemMessage: ("Внимание: файлы synth Rev-A изменены (" + $ch + "). Проверка после команды, .claude/hooks/after-bash.sh."),
    hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $ctx}
  }'
elif [ -n "$ctx" ]; then
  jq -n --arg ctx "$ctx" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $ctx}}'
fi
exit 0
