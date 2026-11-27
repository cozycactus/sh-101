#!/usr/bin/env bash
# Markdown format strings intentionally contain literal backticks.
# shellcheck disable=SC2016
set -eo pipefail

usage() {
    printf 'Использование: bash collect.sh [--journal PATH ...] [--check BRIEF.md]\n'
}

caller=$PWD
journals=()
brief=
while (( $# )); do
    case $1 in
        --journal|--check)
            if [[ -z ${2-} || $2 == --* ]]; then
                usage >&2
                exit 2
            fi
            if [[ $1 == --journal ]]; then
                journals+=("$2")
            else
                brief=$2
            fi
            shift 2
            ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

export GIT_OPTIONAL_LOCKS=0 GIT_NO_LAZY_FETCH=1
git_read() {
    git -c core.fsmonitor=false "$@"
}

script_dir=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root=$(git_read -C "$script_dir" rev-parse --show-toplevel)
cd -- "$root"

input_file() {
    if [[ $1 == /* ]]; then
        printf '%s\n' "$1"
    elif [[ -f $caller/$1 ]]; then
        printf '%s\n' "$caller/$1"
    else
        printf '%s\n' "$root/$1"
    fi
}

# Git paths are NUL-delimited. Perl also lets us check sizes without a stat process per file.
path_report() {
    perl - "$@" 3<&0 <<'PERL'
use strict;
use warnings;

sub code_span {
    my ($path) = @_;
    $path =~ s/([\x00-\x1f\x7f])/sprintf '\\x%02x', ord $1/ge;
    my $ticks = '`';
    while ($path =~ /(`+)/g) {
        $ticks = '`' x (length($1) + 1) if length($1) >= length($ticks);
    }
    return $ticks . ' ' . $path . ' ' . $ticks if $path =~ /^[` ]|[` ]$/;
    return $ticks . $path . $ticks;
}

my $mode = shift;
if ($mode eq 'check') {
    my $brief = shift;
    open my $input, '<', $brief or do { warn "$brief: $!\n"; exit 2 };
    my %missing;
    while (<$input>) {
        while (/(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)/g) {
            my $path = $2;
            $path =~ s/^ (.*\S.*) $/$1/;
            # A path has a slash and no spaces (a command has spaces); globs and bare names are not checked.
            next if $path =~ /\s/ || $path =~ /[*?\[]/;
            next unless $path =~ m{/};
            $path =~ s{^~(?=/)}{$ENV{HOME}};
            next if -e $path || $missing{$path}++;
            print '- ', code_span($path), "\n";
        }
    }
    exit(keys(%missing) ? 1 : 0);
}

open my $input, '<&=3' or die "stdin: $!\n";
local $/ = "\0";
my %groups;
my %totals;
my @staged;
while (my $record = <$input>) {
    chomp $record;
    my ($kind, $path) = ('staged', $record);
    if ($mode eq 'status') {
        my $xy = substr($record, 0, 2);
        next if $xy eq '!!';
        $kind = $xy eq '??' ? 'new' : 'tracked';
        $path = substr($record, 3);
        scalar <$input> if $xy =~ /[RC]/;  # Skip the source of a rename/copy in porcelain -z.
    }
    my $large = lstat($path) && -f _ && -s _ > 5_000_000;
    my $name = code_span($path) . ($large ? ' (> 5 МБ)' : '');
    if ($mode eq 'cached') {
        push @staged, $name;
        next;
    }
    my @dirs = split m{/}, $path;
    pop @dirs;
    splice @dirs, 2 if @dirs > 2;
    my $group = @dirs ? join('/', @dirs) . '/' : '';
    my $entry = $groups{$kind}{$group} //= { count => 0, large => 0, names => [] };
    $entry->{count}++;
    $totals{$kind}++;
    if (@{$entry->{names}} < 10) {
        push @{$entry->{names}}, $name;
    } elsif ($large) {
        $entry->{large}++;
    }
}

if ($mode eq 'cached') {
    print '### Индекс (', scalar @staged, ")\n\n";
    print @staged ? map("- $_\n", @staged) : "- нет\n";
    exit;
}
my %labels = (tracked => 'Изменённые отслеживаемые', new => 'Неотслеживаемые');
for my $kind ('tracked', 'new') {
    print '### ', $labels{$kind}, ' (', $totals{$kind} // 0, ")\n\n";
    print "- нет\n" unless $totals{$kind};
    for my $group (sort keys %{$groups{$kind}}) {
        my $entry = $groups{$kind}{$group};
        print '- ', length($group) ? code_span($group) : '(корень)', ' — ', $entry->{count}, ': ',
            join(', ', @{$entry->{names}});
        my $hidden = $entry->{count} - @{$entry->{names}};
        print "; ещё $hidden" if $hidden;
        print " (из них > 5 МБ: $entry->{large})" if $entry->{large};
        print "\n";
    }
    print "\n";
}
PERL
}

if [[ -n $brief ]]; then
    file=$(input_file "$brief")
    if [[ ! -f $file || ! -r $file ]]; then
        printf 'Бриф отсутствует или недоступен: %s\n' "$brief" >&2
        exit 2
    fi
    path_report check "$file"
    exit
fi

branch=$(git_read symbolic-ref --quiet --short HEAD || printf '(detached HEAD)')
head=$(git_read log -1 --no-show-signature --format='%h — %s')
printf '## Ветка\n\n- Имя: `%s`\n- HEAD: %s\n' "$branch" "$head"
if git_read rev-parse --verify --quiet 'refs/heads/main^{commit}' >/dev/null; then
    printf -- '- Коммитов поверх `main`: %s\n' "$(git_read rev-list --count refs/heads/main..HEAD)"
else
    printf -- '- Коммитов поверх `main`: ветки `main` нет\n'
fi
if upstream=$(git_read rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null); then
    printf -- '- Upstream: `%s`; не отправлено: %s\n' "$upstream" "$(git_read rev-list --count '@{upstream}..HEAD')"
else
    printf -- '- Upstream: нет\n'
fi

printf '\n## Незакоммиченное\n\n'
git_read status --porcelain=v1 -z --untracked-files=all | path_report status
git_read diff --cached --name-only -z --no-ext-diff | path_report cached

printf '\n## Журналы\n'
if (( ${#journals[@]} == 0 )); then
    journals=(
        .superpowers/sdd/2026-11-15-synth-board-rev-b/progress.md
        .superpowers/sdd/2026-11-06-control-board-roland-copper/progress.md
    )
fi
for journal in "${journals[@]}"; do
    file=$(input_file "$journal")
    printf '\n### `%s`\n\n' "$journal"
    if [[ ! -f $file || ! -r $file ]]; then
        printf -- '- Журнал отсутствует или недоступен\n'
        continue
    fi
    modified=$(stat -f '%Sm' -t '%Y-%m-%d %H:%M:%S %z' "$file" 2>/dev/null ||
        stat -c '%y' "$file" 2>/dev/null || printf 'недоступно')
    lines=$(wc -l < "$file")
    printf -- '- Изменён: %s; строк: %s\n' "$modified" "${lines//[[:space:]]/}"
    LC_ALL=C awk '
        { sub(/\r$/, "") }
        /^###([ \t]|$)/ {
            headings[++count] = $0
            in_entry = 1
            rest = $0
            while (match(rest, /(^|[^[:alnum:]_])R[0-9]+([^[:alnum:]_]|$)/)) {
                decision = substr(rest, RSTART, RLENGTH)
                sub(/^[^R]*/, "", decision)
                number = substr(decision, 2) + 0
                if (!found || number > max) max = number
                found = 1
                # Keep the trailing separator for adjacent tokens such as R2/R3.
                rest = substr(rest, RSTART + RLENGTH - 1)
            }
        }
        /^##?([ \t]|$)/ { in_entry = 0 }
        /^- \*\*Состояние/ { state = $0 }
        in_entry && /\*\*Не решено/ { open_items[count] = open_items[count] $0 "\n" }
        /: errors —/ { errors = $0 }
        END {
            print "- Последние заголовки `###`:"
            if (!count) print "  - нет"
            for (i = count > 3 ? count - 2 : 1; i <= count; i++) print "  - " headings[i]
            print "- Последнее решение: " (found ? "R" max : "нет")
            print "- Последняя строка «Состояние»:"
            print (length(state) ? state : "  - нет")
            print "- Строки «Не решено» из двух последних записей:"
            if (count > 1) printf "%s", open_items[count - 1]
            if (count > 0) printf "%s", open_items[count]
            if (!length(open_items[count - 1] open_items[count])) print "  - нет"
            print "- Последняя строка `errors`:"
            print (length(errors) ? errors : "  - нет")
        }
    ' "$file"
done

printf '\n## Что идёт или удержано\n\n'
if pgrep -xi 'kicad|eeschema|pcbnew' >/dev/null 2>&1; then
    printf -- '- KiCad открыт: да\n'
elif [[ $? == 1 ]]; then
    printf -- '- KiCad открыт: нет\n'
else
    printf -- '- KiCad открыт: проверка недоступна (`pgrep`)\n'
fi

work=mechanical/roland-copper/synth/work
lock=$work/task-13b/kicad.lock.d
if [[ -d $lock ]]; then
    printf -- '- Замок KiCad: есть (`%s`)\n' "$lock"
    if [[ -f $lock/what ]] && what=$(cat "$lock/what" 2>/dev/null); then
        printf '  - `what`\n'
        printf '%s\n' "$what" | sed 's/^/    /'
    else
        printf '  - `what` отсутствует или недоступен\n'
    fi
else
    printf -- '- Замок KiCad: нет\n'
fi

printf -- '- Процессы `codex exec`, `opencode run`, `agy`:\n'
agent_pattern='^([^[:space:]]*/)?(codex[[:space:]]+exec|opencode[[:space:]]+run|agy)([[:space:]]|$)'
if processes=$(pgrep -fl "$agent_pattern" 2>/dev/null); then
    # With procps, -l displays names even when -f matches the full command line.
    if [[ $(uname -s) == Linux ]]; then
        processes=$(pgrep -fa "$agent_pattern" 2>/dev/null || :)
    fi
    if [[ -n $processes ]]; then
        printf '%s\n' "$processes" | perl -CSD -ne 'chomp; print "  - ", substr($_, 0, 120), "\n"'
    else
        printf '  - нет\n'
    fi
elif [[ $? == 1 ]]; then
    printf '  - нет\n'
else
    printf '  - проверка недоступна (`pgrep`)\n'
fi

if [[ -d $work/skill/hold/pcb-copper-from-scan ]]; then
    printf -- '- навык pcb-copper-from-scan на проверке; вернуть — bash mechanical/roland-copper/synth/work/skill/RESTORE.sh, только по решению пользователя\n'
fi
shopt -s nullglob dotglob
for dir in .claude/skills-staging/*/; do
    printf -- '- `%s` — ждут установки\n' "$dir"
done

printf '\n## Rev-A\n\n'
if rev_a=$(git_read rev-parse --verify --quiet 'refs/tags/Rev-A^{tree}'); then
    for ext in pcb sch pro sym; do
        file=sh-101.kicad_$ext
        worktree='не совпадает'
        index='не совпадает'
        if reference=$(git_read rev-parse --verify --quiet "$rev_a:$file"); then
            if [[ -f $file && ! -L $file ]] && actual=$(git_read hash-object --no-filters -- "$file"); then
                if [[ $actual == "$reference" ]]; then
                    worktree='совпадает'
                fi
            fi
            if git_read diff --cached --quiet --no-ext-diff "$rev_a" -- "$file"; then
                index='совпадает'
            elif [[ $? != 1 ]]; then
                index='проверка недоступна'
            fi
        else
            worktree='файла нет в теге'
            index=$worktree
        fi
        printf -- '- `%s` — рабочая копия: %s; индекс: %s\n' "$file" "$worktree" "$index"
    done
else
    printf -- '- Тег `Rev-A` недоступен\n'
fi
