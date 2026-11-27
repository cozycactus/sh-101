#!/bin/bash
# Сводка проверки посадки выводов из run_fit.sh.
# Коды: 0 — новых проблем нет; 1 — есть новые проблемы; 2 — ошибка проверки.
if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    echo "usage: fit_summary.sh NEW-fit2.json [OLD-fit2.json]" >&2
    exit 2
fi
if ! command -v jq >/dev/null; then
    echo "jq отсутствует" >&2
    exit 2
fi

previous=${2-/dev/null}
output=$(jq -nr --arg new "$1" --arg old "$previous" --argjson argc "$#" \
    --slurpfile current "$1" --slurpfile previous "$previous" '
    def id: "\(.ref).\(.idx)";
    def holes($file):
        if length != 1 or (.[0].holes | type) != "array" or (.[0].holes | length) == 0 then
            error($file + ": .holes должен быть непустым массивом")
        elif any(.[0].holes[];
            (.n_leads | type) != "number" or .n_leads < 0 or
            (.n_leads > 0 and (.margin | type) != "number"))
        then
            error($file + ": некорректные n_leads или margin")
        else
            .[0].holes | map(select(.npth | not))
        end;
    def issues:
        {bad: map(select(.n_leads > 0 and .margin < 0)),
         missing: map(select(.n_leads == 0))};
    def ids: map(id) | unique;
    def summary($file; $h; $i):
        "== \($file)",
        "отверстий \($h | length); вывод найден \([$h[] | select(.n_leads > 0)] | length); входит \([$h[] | select(.n_leads > 0 and .margin >= 0)] | length); не входит \($i.bad | length); вывода нет \($i.missing | length)",
        "  не входит: \($i.bad | map("\(id) \(.margin)") | join(", "))",
        "  вывода нет: \($i.missing | ids | join(", "))";
    def changes($label; $new; $old):
        "  новые «\($label)»: \(($new - $old) | join(", "))",
        "  исчезли «\($label)»: \(($old - $new) | join(", "))";
    ($current | holes($new)) as $new_holes
    | ($new_holes | issues) as $n
    | (if $argc == 2 then $previous | holes($old) else [] end) as $old_holes
    | ($old_holes | issues) as $o
    | ($n.bad | ids) as $new_bad
    | ($n.missing | ids) as $new_missing
    | ($o.bad | ids) as $old_bad
    | ($o.missing | ids) as $old_missing
    | (if (($new_bad - $old_bad) + ($new_missing - $old_missing) | length) > 0 then 1 else 0 end),
      summary($new; $new_holes; $n),
      (if $argc == 2 then
          summary("прошлый: " + $old; $old_holes; $o),
          changes("не входит"; $new_bad; $old_bad),
          changes("вывода нет"; $new_missing; $old_missing)
       else empty end)
') || exit 2

status=${output%%$'\n'*}
printf '%s\n' "${output#*$'\n'}" || exit 2
exit "$status"
