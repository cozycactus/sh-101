#!/bin/bash
set -eu
here=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "$here/../../../.." && pwd)
base="$repo/mechanical/roland-copper/synth/work/priemka"
mkdir -p "$base"
out=$(mktemp -d "$base/test-accept.XXXXXX")

run_case() {
    local name=$1 rc=0
    shift
    bash "$here/accept.sh" "$@" --out "$out/$name" > "$out/$name.table.md" || rc=$?
    printf '%s\n' "$rc" > "$out/$name.exit"
}

cd "$repo"
run_case v8 work/task-13b/v-8 synth --prev work/task-13b/v-7 --pytest
run_case v5 work/task-13b/v-5 synth --prev work/task-13b/v-4
run_case pub11 work/task-C4/build/pub-11 control --other work/task-13b/v-8

python3 - "$out" <<'PY'
import json
from pathlib import Path
import sys

out = Path(sys.argv[1])
failures = []


def expect(label, actual, expected):
    if actual != expected:
        failures.append(f"{label}: ожидалось {expected!r}, получено {actual!r}")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def checks(name, expected_code, expected_sources):
    case = out / name
    actual_code = int((out / f"{name}.exit").read_text())
    expect(f"{name}: код процесса", actual_code, expected_code)
    summary = load(case / "summary.json")
    expect(f"{name}: код summary", summary["exit_code"], actual_code)
    statuses = {row["status"] for row in summary["checks"].values()}
    calculated = min(statuses & {1, 2}, default=0)
    expect(f"{name}: код по строкам", calculated, actual_code)
    before = load(case / "sha256-before.json")
    after = load(case / "sha256-after.json")
    expect(f"{name}: SHA-256 до/после", before == after, True)
    for label, records in (("до", before), ("после", after), ("summary", summary["integrity"])):
        expect(f"{name}: источники SHA-256 ({label})", set(records), expected_sources)
    expect(f"{name}: статусы SHA-256", set(row["status"] for row in summary["integrity"].values()), {0})
    expect(f"{name}: строка SHA-256", summary["checks"].get("integrity", {}).get("status"), 0)
    expect(f"{name}: Rev-A", summary["checks"]["reva"]["status"], 0)
    return summary["checks"]


def counts(row, *fields):
    return tuple(row.get(key) for key in fields)


v8 = checks("v8", 0, {"BUILD", "PREV", "OTHER"})
expect("v8: inputs", v8["inputs"].get("changed"), ["curation"])
expect("v8: DRC сборки", counts(v8["build_drc"], "status", "errors", "unconnected", "parity"), (0, 2, 0, 0))
expect("v8: полный DRC", counts(v8["full_drc"], "status", "errors", "unconnected"), (0, 3, 0))
gaps = v8["full_drc"].get("clearances", [])
expect("v8: зазоры", [(gap["nets"], round(gap["mm"], 3)) for gap in gaps],
       [(["+15V", "J14-Pin_6"], mm) for mm in (0.136, 0.188, 0.189)])
expect("v8: острова", counts(v8["islands"], "status", "unconnected", "mixed"), (0, 0, []))
expect("v8: ngspice", counts(v8["spice"], "status", "mismatches", "stopped"), (0, [], {}))
expect("v8: сверка цепей", v8["spice"].get("whole_board"),
       dict.fromkeys(("opens", "merged", "schematic_split", "schematic_merge"), 0))
expect("v8: граф пары", counts(v8["pair"], "status", "splits"), (0, []))
expect("v8: pytest", counts(v8["pytest"], "status", "failed", "errors"), (0, 0, 0))
pytest_delta = (v8["pytest"].get("delta") or {}).get("passed")
expect("v8: pytest Δ passed ≥ 0", pytest_delta is not None and pytest_delta >= 0, True)

v5 = checks("v5", 1, {"BUILD", "PREV", "OTHER"})
expect("v5: DRC сборки", counts(v5["build_drc"], "status", "unconnected", "unconnected_nets"),
       (1, 2, ["+14V", "Q7-B"]))
expect("v5: полный DRC", counts(v5["full_drc"], "status", "unconnected", "unconnected_nets"),
       (1, 2, ["+14V", "Q7-B"]))
expect("v5: ngspice", v5["spice"]["status"], 1)
expect("v5: граф пары", v5["pair"]["status"], 1)

control = checks("pub11", 2, {"BUILD", "OTHER"})
expect("pub11: ngspice", counts(control["spice"], "status", "note"), (2, "только synth"))
expect("pub11: DRC сборки", counts(control["build_drc"], "status", "errors", "unconnected", "parity", "excluded"),
       (0, 0, 0, 0, 10))
expect("pub11: полный DRC",
       counts(control["full_drc"], "status", "errors", "unconnected", "excluded_unconnected_nets"),
       (0, 0, 0, ["+5V"]))   # the +5V open is a project DRC exclusion
expect("pub11: острова", counts(control["islands"], "status", "unconnected", "mixed"), (0, 1, []))
expect("pub11: граф пары", counts(control["pair"], "status", "splits"), (0, []))
expect("pub11: pytest без лога", control["pytest"]["status"], 2)
for failure in failures:
    print(failure, file=sys.stderr)
print(f"Три сборки, расхождений с ожидаемыми итогами: {len(failures)}. {out}")
sys.exit(int(bool(failures)))
PY
