#!/bin/bash
# SH-101: страж перед действием (PreToolUse). Правила CLAUDE.md, которые нельзя забыть.
# Подключён в .claude/settings.json на Edit|Write|MultiEdit|NotebookEdit|Bash|Agent|Task. Проверки: .claude/hooks/test-guard.sh
# Запрет или вопрос — JSON на stdout (permissionDecision deny / ask), выход 0; молчание — разрешено.
# Чего страж не видит: правки Codex и opencode (они пишут мимо инструментов Claude); сохранение изнутри
# файла .py (видна только сама команда); rm / mv Rev-A как источника; git add и git commit одной командой;
# субагентов, запущенных не инструментом Agent (Workflow, Codex, opencode); уровень effort субагента.
# Правило 9 (замок klock.sh) разбирает команду в guard-klock.pl; чего не видит оно — в шапке того файла.

in=$(cat)
R=$(cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" 2>/dev/null && pwd -P) || exit 0
Re=$(printf '%s' "$R" | sed 's/[][\.*^$(){}?+|/]/\\&/g')
tool=$(jq -r '.tool_name // empty' <<<"$in")

decide() {  # decide deny|ask "причина"
  jq -n --arg d "$1" --arg r "$2" \
    '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:$d,permissionDecisionReason:$r}}'
  exit 0
}
kicad_open() { pgrep -xi 'kicad|eeschema|pcbnew' >/dev/null; }   # имена процессов KiCad.app, PCB Editor, Schematic Editor
has() { grep -Eq -- "$1" <<<"$c"; }

REVA='sh-101\.kicad_(pcb|sch|pro|sym)'                    # synth Rev-A, только в корне репозитория
ROOT="(\./|$Re/|^|[ \"'])"                                 # перед именем: начало слова, ./ или полный путь к корню
WORKF="(^|[ \"'=]|\./|$Re/)sh101-[[:alnum:]_-]+/[^/ \"']+\.kicad_(pcb|sch)"   # файл рабочего проекта sh101-*/
CTRL='sh101-control/sh-101_control_board\.kicad_(pcb|sch)'
SEG='[^;&|]*'                                              # в пределах одной команды цепочки
END="[\"']? *(\$|[;&|)])"                                  # имя — последнее в этой команде
WORD='(^|[ ;&|(])'                                         # начало слова
G="(^|[^[:alnum:]_-])git( +-C +(\"[^\"]*\"|'[^']*'|[^ ]+))*"   # git с необязательным -C <каталог>
RUN='(^|[;&|(]) *([A-Za-z_][A-Za-z0-9_]*=[^ ]* +)*'        # место запуска команды, с переменными окружения
INTERP='("?\$[A-Za-z_][A-Za-z0-9_]*"? +|[^ ;&|]*(python[0-9.]*|bash|sh) +)*'   # "$KPY", .venv/bin/python, bash, klock.sh
SCRIPT='([^ ;&|]*/)?(apply_[[:alnum:]_]+\.(py|sh)|publish_[[:alnum:]_]+\.py)( |$|[;&|)])'
SYNTH=mechanical/roland-copper/synth
KLOCK=tools/klock.sh                                         # замок KiCad / pytest, путь от $SYNTH
KLOCKD=work/task-13b/kicad.lock.d                            # папка замка (pid, what), путь от $SYNTH

case "$tool" in
  Edit|Write|MultiEdit|NotebookEdit)
    f=$(jq -r '.tool_input.file_path // .tool_input.notebook_path // empty' <<<"$in")
    [ -n "$f" ] || exit 0
    d=$(cd "$(dirname "$f")" 2>/dev/null && pwd -P)
    b=$(basename "$f")
    if [ "$d" = "$R" ] && [[ $b =~ ^sh-101\.kicad_(pcb|sch|pro|sym)$ ]]; then
      decide deny "Файлы synth Rev-A ($b) не меняются: плата изготовлена, тег Rev-A = 68f0691 (CLAUDE.md)."
    fi
    if [[ $b =~ \.kicad_(pcb|sch|pro)$ ]] && { [ "$d" = "$R" ] || [[ $d == "$R"/sh101-* && $d != "$R"/sh101-*/* ]]; } && kicad_open; then
      decide deny "KiCad открыт: закройте его, прежде чем менять рабочий файл $b (CLAUDE.md, правила работы с KiCad)."
    fi
    exit 0 ;;
  Agent|Task)
    # 8. Субагент — только с явной моделью (CLAUDE.md, «Агенты и модели»: модель указывать всегда явно)
    m=$(jq -r '.tool_input.model // empty' <<<"$in")
    t=$(jq -r '.tool_input.subagent_type // empty' <<<"$in")
    [ -n "$m" ] && exit 0
    [ "$t" = fork ] && exit 0                       # fork всегда идёт на модели родителя, model у него игнорируется
    if [[ $t =~ ^[A-Za-z0-9_-]+$ ]]; then           # тип, у которого модель задана в его определении
      for a in "$R/.claude/agents/$t.md" "$HOME/.claude/agents/$t.md"; do
        [ -f "$a" ] || continue
        fm=$(awk 'NR==1 && /^---/ {f=1; next} f && /^---/ {exit} f' "$a")
        grep -Eq '^model:[[:space:]]*[^[:space:]]' <<<"$fm" && ! grep -Eq '^model:[[:space:]]*inherit[[:space:]]*$' <<<"$fm" && exit 0
      done
    fi
    decide deny "Субагент без явной модели: укажите model (haiku / sonnet / opus) и effort по задаче (CLAUDE.md, «Агенты и модели»). Без model проходят только fork и типы с моделью в своём определении (.claude/agents/)." ;;
  Bash) ;;
  *) exit 0 ;;
esac

c=$(jq -r '.tool_input.command // empty' <<<"$in")
[ -n "$c" ] || exit 0
# Для правил git (5–7) — команда без текста сообщения коммита: -m "…" / --message=… и тело heredoc
# после git commit (-F - <<EOF, -m "$(cat <<EOF …)"). Это данные, а не команда. Правила 1–4 читают всё.
cg=$c
if has 'git'; then
  cg=$(perl -0777 -pe '
    s/^([^\n]*\bgit(?:\s+-C\s+\S+)*\s+commit\b[^\n]*<<-?\s*(["\x27]?)(\w+)\2[^\n]*\n)(?:.*?\n)??[ \t]*\3[ \t]*(?=\n|\z)/$1/mgs;
    s/(\s-[a-zA-Z]*m|\s--message)(=|\s+)(?:"(?:[^"\\]|\\.)*"|\x27[^\x27]*\x27|\$\x27(?:[^\x27\\]|\\.)*\x27)/$1$2Q/gs;
  ' <<<"$c") || cg=$c
fi
hasg() { grep -Eq -- "$1" <<<"$cg"; }

# 1. Rev-A: запись в файлы корня через оболочку
if has "(>|${WORD}tee( +-a)?) *[\"']?(\./|$Re/)?$REVA" \
   || has "${WORD}(sed|perl) ${SEG}-i${SEG}$ROOT$REVA" \
   || has "${WORD}(cp|mv|rsync|install|ditto) ${SEG}$ROOT$REVA$END"; then
  decide deny "Команда пишет в файл synth Rev-A в корне. Rev-A не меняется (тег Rev-A = 68f0691, CLAUDE.md)."
fi

# 2. Рабочая плата control и Rev-A не сохраняются через pcbnew: сохранять можно только копию в candidate/
if has '\.Save\(|SaveBoard\(' && { has "$CTRL" || has "$ROOT$REVA"; } && ! has 'candidate/'; then
  decide deny "pcbnew Board.Save() рядом с рабочей платой или Rev-A: он переписывает около 10 000 чужих строк. Сохраняйте только копию в mechanical/roland-copper/candidate/, в рабочий файл — tools/splice.py (CLAUDE.md)."
fi

# 3. kicad-cli, который переписывает файл: drc --save-board, pcb upgrade, sch upgrade
if has 'kicad-cli' && has '--save-board| upgrade( |$)' && { has "$WORKF" || has "$ROOT$REVA"; }; then
  decide deny "kicad-cli --save-board / upgrade переписывает рабочий файл или Rev-A. Запускайте на копии (candidate/ или work/) (CLAUDE.md)."
fi

# 4. Замена рабочих файлов при открытом KiCad: запуск apply_*.py / apply_*.sh / publish_*.py
if has "$RUN$INTERP$SCRIPT" && kicad_open; then
  decide deny "KiCad открыт: закройте его перед заменой рабочих файлов (pgrep видит kicad / pcbnew / eeschema)."
fi

# 5. git add и commit — только явными путями
if hasg "$G +add( +$SEG)? +(-A|--all|-u|--update|\.)( |\$|[;&|)\"'])"; then
  decide deny "git add — только явными путями, без -A / --all / -u / . (CLAUDE.md, раздел Git)."
fi
if hasg "$G +commit( +$SEG)? +(-[a-zA-Z]*a[a-zA-Z]*|--all)( |\$|[;&|)\"'])"; then
  decide deny "git commit -a захватит все изменённые файлы. Добавьте нужные явными путями (CLAUDE.md, раздел Git)."
fi

# 6. Новые файлы больше 5 МБ в коммите (уже отслеживаемые платы не трогаем)
if hasg "$G +commit"; then
  big=""
  while IFS= read -r -d '' p; do
    [ -f "$R/$p" ] && [ "$(stat -f %z "$R/$p")" -gt 5242880 ] && big="$big $p"
  done < <(git -C "$R" diff --cached --name-only --diff-filter=A -z 2>/dev/null)
  [ -n "$big" ] && decide deny "Новые файлы больше 5 МБ в коммите:$big. Такие файлы не коммитятся (CLAUDE.md, раздел Git)."
fi

# 9. KiCad, сборка orig и pytest в synth — только через замок klock.sh: один запуск за раз между сессиями.
#    Если файла замка в проекте нет, правило молчит. Старый путь work/task-13b/tools/klock.sh — обёртка, тоже проходит.
if [ -x "$R/$SYNTH/$KLOCK" ] && grep -Eqi 'kicad|pytest|py\.test|sc\.origboard' <<<"$c"; then
  cwd=$(jq -r '.cwd // empty' <<<"$in")
  [ -n "$cwd" ] && [ -d "$cwd" ] && cwd=$(cd "$cwd" 2>/dev/null && pwd -P)
  k=$(GUARD_CWD=$cwd GUARD_ROOT=$R perl "$(dirname "$0")/guard-klock.pl" <<<"$c" 2>/dev/null)
  if [ -n "$k" ]; then
    busy=""
    w="$R/$SYNTH/$KLOCKD/what"
    [ -f "$w" ] && busy=" Замок сейчас занят ($(head -c 160 "$w" | tr '\n' ' ')): команда будет ждать, запускайте её в фоне."
    decide deny "Запуск без замка: $k. KiCad, сборка orig и pytest в synth идут только через klock.sh, по одному запуску за раз. Поставьте перед этой командой $R/$SYNTH/$KLOCK (из synth: $KLOCK).$busy"
  fi
fi

# 7. push — только по просьбе пользователя (последним: запреты выше важнее вопроса)
if hasg "$G +push"; then
  decide ask "git push — только когда пользователь попросил (CLAUDE.md, раздел Git)."
fi

exit 0
