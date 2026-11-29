"""Run the mechanical orig checks and write the table and its machine-readable evidence."""
import argparse
from collections import Counter
from contextlib import redirect_stdout
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import subprocess
import sys


REPO = Path(__file__).resolve().parents[4]
SYNTH = REPO / "mechanical/roland-copper/synth"
TASK = SYNTH / "work/task-13b"
DEFAULT_OUT = SYNTH / "work/priemka"
KICAD = Path("/Applications/KiCad/KiCad.app/Contents")
CLI = KICAD / "MacOS/kicad-cli"
KPY = KICAD / "Frameworks/Python.framework/Versions/Current/bin/python3"
NGSPICE = (Path("/opt/homebrew/opt/ngspice/bin/ngspice"), Path("/usr/local/opt/ngspice/bin/ngspice"))
STEM = {"synth": "orig", "control": "control-orig"}
DRC_FIELDS = ("errors", "warnings", "unconnected", "parity", "excluded")
PYTEST_FIELDS = ("passed", "failed", "errors", "skipped", "deselected")
KLOCK = SYNTH / "tools/klock.sh"   # the shared KiCad lock of all executors (lock folder: work/task-13b/kicad.lock.d)
LABELS = {
    "reva": "Rev-A",
    "inputs": "inputs",
    "build_drc": "DRC сборки",
    "full_drc": "DRC полный",
    "islands": "Острова",
    "spice": "ngspice и цепи против Rev-A",
    "pair": "Граф пары",
    "geometry": "Геометрия против PREV",
    "pytest": "pytest",
    "fit": "3D-подгонка",
    "gui": "KiCad открыт",
    "integrity": "Целостность SHA-256",
}


class CheckError(Exception):
    pass


def read_json(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def inside(path, directory):
    return path == directory or directory in path.parents


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest(directory):
    hashes = {}

    def walk(folder):
        for path in sorted(folder.iterdir()):
            name = str(path.relative_to(directory))
            if path.is_symlink():
                hashes[name] = {"link": os.readlink(path)}
                if path.is_file():
                    hashes[name]["sha256"] = sha256(path)
            elif path.is_dir():
                walk(path)
            elif path.is_file():
                hashes[name] = sha256(path)

    walk(directory)
    return hashes


def changed(before, after):
    return sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))


def row(status, note, **data):
    return {"status": status, "note": note, **data}


def exit_status(statuses):
    statuses = set(statuses)
    return 1 if 1 in statuses else 2 if 2 in statuses else 0


def numbers(values):
    return ", ".join(f"{key}={value}" for key, value in values.items())


def delta_text(delta):
    return ", ".join(f"{key}={value:+d}" for key, value in delta.items())


def board_path(directory, profile):
    return directory / f"{STEM[profile]}.kicad_pcb"


def resolve_build(arg):
    path = Path(arg).expanduser()
    if path.is_absolute() or path.exists():
        return path.resolve()
    # The build commands and the journal report paths relative to synth/.
    for base in (REPO, SYNTH):
        if (base / path).exists():
            return (base / path).resolve()
    return path.resolve()


def result(directory, profile):
    data = read_json(directory / "result.json")
    recorded = data.get("profile")
    if isinstance(recorded, dict):
        recorded = recorded["name"]
    if recorded and recorded != profile:
        raise CheckError(f"{directory}: профиль {recorded}, запрошен {profile}")
    if data.get("board") and Path(data["board"]).name != board_path(directory, profile).name:
        raise CheckError(f"{directory}: result.json относится к {data['board']}")
    return data


def recorded_drc(directory, profile):
    board_mtime = board_path(directory, profile).stat().st_mtime
    result_mtime = (directory / "result.json").stat().st_mtime
    if board_mtime - result_mtime > 60:
        raise CheckError(f"плата новее result.json ({directory})")
    data = result(directory, profile)["drc"]
    if data.get("returncode", 0) != 0:
        raise CheckError(f"{directory}: DRC сборки завершился с кодом {data['returncode']}")
    counts = {key: data[key] for key in DRC_FIELDS}
    by_type = data["by_type"]
    if not all(type(n) is int and n >= 0 for n in (*counts.values(), *by_type.values())):
        raise CheckError(f"{directory}: некорректные счётчики DRC")
    return counts, by_type


def net_names(item):
    return [
        re.sub(r"^Net-\((.*)\)$", r"\1", match[1]) if
        (match := re.search(r"\[([^\]]+)\]", part["description"])) else None
        for part in item["items"]
    ]


def open_names(report, *, excluded=False):
    return sorted({net for item in report["unconnected_items"] if bool(item.get("excluded")) == excluded
                   for net in net_names(item) if net})


def drc_entry(item, section):
    description = item["description"]
    distance = re.search(r"\bactual\s+([\d.]+)\s*mm\b", description)
    items = item["items"]
    return {
        "section": section,
        "type": item["type"],
        "severity": item["severity"],
        "nets": sorted(net_names(item), key=lambda net: net or ""),
        "mm": float(distance[1]) if distance else None,
        "first_position": items[0].get("pos") if items else None,
        "description": description,
    }


def drc_entries(report):
    errors, exclusions = [], []
    for section in ("violations", "unconnected_items", "schematic_parity"):
        for item in report[section]:
            if item.get("excluded"):
                exclusions.append(drc_entry(item, section))
            elif section != "violations" or item["severity"] == "error":
                errors.append(drc_entry(item, section))
    return errors, exclusions


def drc_signature(entry):
    distance = entry["mm"]
    nets = tuple(net for net in entry["nets"] if net)
    return entry["type"], nets, round(distance, 3) if distance is not None else None


def new_drc_entries(current, previous):
    remaining = Counter(map(drc_signature, previous))
    new = []
    for entry in current:
        signature = drc_signature(entry)
        if remaining[signature]:
            remaining[signature] -= 1
        else:
            new.append(entry)
    return new


def describe_drc(entry):
    parts = [entry["type"]]
    if entry["nets"]:
        parts.append(" × ".join(net or "без цепи" for net in entry["nets"]))
    if entry["mm"] is not None:
        parts.append(f"{entry['mm']:.3f} мм")
    if position := entry["first_position"]:
        parts.append(f"x={position['x']:.4f}, y={position['y']:.4f} мм")
    return " ".join(parts)


def classify_full_drc(report, previous=None):
    errors, exclusions = drc_entries(report)
    by_section = Counter(entry["section"] for entry in errors)
    by_type = dict(sorted(Counter(entry["type"] for entry in errors).items()))
    clearances = sorted((entry for entry in errors if "clearance" in entry["type"]),
                        key=lambda entry: entry["mm"] if entry["mm"] is not None else float("inf"))
    counts = {"errors": by_section["violations"], "unconnected": by_section["unconnected_items"],
              "parity": by_section["schematic_parity"]}
    details = [numbers(counts)]
    if by_type:
        details.append("по типам: " + numbers(by_type))
    details.extend(describe_drc(entry) for entry in clearances)
    names = open_names(report)
    if names:
        details.append("обрывы: " + ", ".join(names))
    excluded_names = open_names(report, excluded=True)
    excluded_unconnected = sum(entry["section"] == "unconnected_items" for entry in exclusions)
    if excluded_unconnected:
        details.append(f"исключено проектом обрывов: {excluded_unconnected}" +
                       (f" ({', '.join(excluded_names)})" if excluded_names else ""))
    data = {}
    status = int(bool(counts["unconnected"] or counts["parity"]))
    if previous is not None:
        prev_errors, prev_exclusions = drc_entries(previous)
        new_errors = new_drc_entries(errors, prev_errors)
        new_exclusions = new_drc_entries(exclusions, prev_exclusions)
        details.extend(f"новая: {describe_drc(entry)}" for entry in new_errors)
        details.extend(f"новое исключение: {describe_drc(entry)}" for entry in new_exclusions)
        if not new_errors and not new_exclusions:
            details.append("новых ошибок и исключений нет")
        status = status or int(bool(new_errors or new_exclusions))
        data.update(new_errors=new_errors, new_exclusions=new_exclusions)
    elif counts["errors"]:
        status = status or 2
        details.append("сверить ошибки с решениями вручную")
    return row(status, " / ".join(details), **counts, by_type=by_type, error_details=errors,
               exclusions=exclusions, clearances=clearances, unconnected_nets=names,
               excluded_unconnected=excluded_unconnected, excluded_unconnected_nets=excluded_names, **data)


def pytest_counts(path):
    ansi = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
    pattern = r"no tests ran|\d+ (?:passed|failed|skipped|deselected|errors?|xfailed|xpassed|warnings?)(?:, \d+ \w+)*"
    for line in reversed(path.read_text(encoding="utf-8", errors="replace").splitlines()):
        if not (match := re.fullmatch(r"=*\s*(" + pattern + r") in [0-9.]+s(?: \([0-9:]+\))?\s*=*", ansi.sub("", line))):
            continue
        counts = {key: int(value) for value, key in re.findall(r"(\d+) (\w+)", match[1])}
        counts["errors"] = counts.get("errors", 0) + counts.get("error", 0)
        return {key: counts.get(key, 0) for key in PYTEST_FIELDS}
    raise CheckError(f"{path.name}: итоговая строка pytest отсутствует")


def merge_windows(boxes):
    # Nearby changed elements belong to the same inspection window.
    windows = []
    for x0, y0, x1, y1 in sorted(boxes):
        index = 0
        while index < len(windows):
            u0, v0, u1, v1 = windows[index]
            if x0 <= u1 + 1 and u0 <= x1 + 1 and y0 <= v1 + 1 and v0 <= y1 + 1:
                x0, y0, x1, y1 = min(x0, u0), min(y0, v0), max(x1, u1), max(y1, v1)
                windows.pop(index)
                index = 0
            else:
                index += 1
        windows.append((x0, y0, x1, y1))
    return sorted(windows)


def geometry_details(tool, before, after, log):
    # Reuse the tool's normalized track geometry and its per-zone change detection.
    args = sys.argv
    try:
        sys.argv = [str(tool), str(before), str(after)]
        with log.open("w", encoding="utf-8") as stream, redirect_stdout(stream):
            diff = runpy.run_path(str(tool))
    except SystemExit as exc:
        raise CheckError(f"{tool.name} завершился с кодом {exc.code}, см. {log.name}") from exc
    finally:
        sys.argv = args

    def box(points):
        x, y = zip(*points)
        return min(x), min(y), max(x), max(y)

    def track_boxes(geometries):
        boxes = []
        for geometry in geometries:
            points = [tuple(map(float, coords.split()[:2])) for kind, coords in geometry[2]
                      if kind in {"start", "mid", "end", "at"}]
            if points:
                boxes.append(box(points))
        return boxes

    boxes = track_boxes(geometry for geometry, _ in diff["pure_a"] + diff["pure_b"])
    renetted_boxes = track_boxes(diff["ga"].keys() & diff["gb"].keys())
    renetted_items = sum(diff["renet"].values())
    zone_changes = changed(diff["za"], diff["zb"])
    renetted_zones = []
    if zone_changes:
        # Zone windows use the polygons reported by KiCad, including changed fills.
        zones = []
        for path in (before, after):
            polygons = {}
            for zone in re.finditer(r"\n\t\(zone\n(.*?)\n\t\)", path.read_text(encoding="utf-8"), re.S):
                body = zone[1]
                name = re.search(r'\(name "([^"]*)"\)', body)
                key = name[1] if name else body[:40]
                if key in zone_changes:
                    polygons[key] = Counter(re.findall(r"\(xy ([^ )]+) ([^ )]+)\)", body))
            zones.append(polygons)
        for key in zone_changes:
            old = diff["za"].get(key)
            new = diff["zb"].get(key)
            a, b = (data.get(key, Counter()) for data in zones)
            if old is not None and new is not None and old[1:] == new[1:]:
                renetted_zones.append(key)
                if a:
                    renetted_boxes.append(box([(float(x), float(y)) for x, y in a]))
            else:
                points = (a - b) + (b - a) or a or b
                if points:
                    boxes.append(box([(float(x), float(y)) for x, y in points]))
    return {
        "windows_xyxy_mm": merge_windows(boxes),
        "zones": zone_changes,
        "renetted_items": renetted_items,
        "renetted_zones": renetted_zones,
        "renetted_windows_xyxy_mm": merge_windows(renetted_boxes),
    }


def describe_windows(windows):
    text = [f"x {x0:.2f}–{x1:.2f}, y {y0:.2f}–{y1:.2f} мм" for x0, y0, x1, y1 in windows[:12]]
    if len(windows) > len(text):
        text.append(f"ещё {len(windows) - len(text)} окон в summary.json")
    return "; ".join(text) or "нет"


class Acceptance:
    def __init__(self, args, out):
        self.build = args.build
        self.prev = args.prev
        self.profile = args.profile
        self.pytest = args.pytest
        self.out = out
        self.rows = {}
        self.board = board_path(self.build, self.profile)
        self.env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", PYTHONDONTWRITEBYTECODE="1")
        for env_var, name in (("TMPDIR", "tmp"), ("XDG_CACHE_HOME", "cache"),
                              ("XDG_CONFIG_HOME", "config")):
            path = out / name
            path.mkdir()
            self.env[env_var] = str(path)
        self.other = args.other
        self.other_error = args.other_error
        self.islands_doc = None

    def run(self, cmd, log, cwd=None, env=None, accepted=(0,)):
        path = self.out / log
        with path.open("w", encoding="utf-8") as stream:
            process = subprocess.run(cmd, cwd=cwd or self.out, env=env or self.env,
                                     stdout=stream, stderr=subprocess.STDOUT)
        if process.returncode not in accepted:
            lines = path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            if process.returncode < 0:
                reason = f"сигнал {-process.returncode}"
            else:
                reason = f"код {process.returncode}"
            tail = " / ".join(lines[-2:])
            raise CheckError(f"{Path(cmd[0]).name}: {reason}, {log}" + (f" ({tail})" if tail else ""))
        return process.returncode

    def reva(self):
        files = [f"sh-101.kicad_{ext}" for ext in ("pcb", "sch", "pro", "sym")]
        ref = "refs/tags/Rev-A"
        self.run(["git", "rev-parse", "--verify", ref + "^{tree}"], "reva-tag.log", cwd=REPO)
        diffs = {}
        for area, opts in (("worktree", []), ("index", ["--cached"])):
            log = f"reva-{area}.log"
            self.run(["git", "diff", "--no-ext-diff", "--no-textconv", "--name-status",
                      *opts, ref, "--", *files], log, cwd=REPO)
            diffs[area] = (self.out / log).read_text(encoding="utf-8").splitlines()
        details = [f"{area}: {', '.join(lines)}" for area, lines in diffs.items() if lines]
        return row(int(bool(details)), " / ".join(details) or "рабочая копия и индекс совпали с Rev-A", **diffs)

    def inputs(self):
        if self.prev is None:
            return row(None, "PREV не задан")
        current = {key: data["sha256"] for key, data in result(self.build, self.profile)["inputs"].items()}
        baseline = {key: data["sha256"] for key, data in result(self.prev, self.profile)["inputs"].items()}
        keys = changed(baseline, current)
        return row(None, ", ".join(keys) or "все SHA-256 совпали", changed=keys,
                   differences={key: {"prev": baseline.get(key), "build": current.get(key)} for key in keys})

    def build_drc(self):
        counts, types = recorded_drc(self.build, self.profile)
        status = int(bool(counts["unconnected"] or counts["parity"]))
        data = {**counts, "by_type": types}
        note = numbers(counts) + " / by_type: " + (numbers(types) or "пусто")
        if counts["unconnected"]:
            try:
                opens = open_names(read_json(self.build / "drc.json"))
                data["unconnected_nets"] = opens
                if opens:
                    note += " / обрывы по drc.json: " + ", ".join(opens)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                note += f" / цепи обрывов недоступны: {exc}"
        if self.prev is None:
            if counts["errors"]:
                return row(status or 2, note + " / сверить ошибки с решениями вручную", **data)
            return row(status, note + " / PREV не задан", **data)
        try:
            previous, prev_types = recorded_drc(self.prev, self.profile)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, CheckError) as exc:
            return row(status or 2, note + f" / PREV: {exc}", **data)
        delta = {key: counts[key] - previous[key] for key in DRC_FIELDS}
        type_delta = {key: types.get(key, 0) - prev_types.get(key, 0) for key in changed(prev_types, types)}
        note += f" / Δ PREV: {delta_text(delta)} / Δ by_type: {delta_text(type_delta) or 'без изменений'}"
        return row(status or int(delta["errors"] > 0), note, **data, delta=delta, by_type_delta=type_delta)

    def run_full_drc(self, directory, suffix=""):
        project = self.out / f"drc-project{suffix}"
        project.mkdir()
        board = board_path(directory, self.profile)
        for ext in (".kicad_pcb", ".kicad_pro", ".kicad_sch", ".kicad_dru"):
            src = board.with_suffix(ext)
            if ext != ".kicad_dru" or src.is_file():
                shutil.copyfile(src, project / src.name)
        for name in ("fp-lib-table", "sym-lib-table"):
            src = directory / name
            if src.is_file():
                shutil.copyfile(src, project / name)
        report = self.out / f"drc-all{suffix}.json"
        cli = CLI if CLI.is_file() else shutil.which("kicad-cli")
        if cli is None:
            raise CheckError("kicad-cli отсутствует")
        self.run(["bash", KLOCK, cli, "pcb", "drc", "--all-track-errors", "--schematic-parity", "--severity-all",
                  "--format", "json", "-o", report, project / board.name], f"drc-all{suffix}.log", cwd=project)
        return read_json(report)

    def full_drc(self):
        current = self.run_full_drc(self.build)
        if self.prev is not None:
            try:
                return classify_full_drc(current, self.run_full_drc(self.prev, "-prev"))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, CheckError) as exc:
                checked = classify_full_drc(current)
                checked["status"] = exit_status((checked["status"], 2))
                checked["note"] += f" / полный DRC PREV не проверен: {exc}"
                return checked
        return classify_full_drc(current)

    def islands_command(self, board, destination):
        return ["bash", KLOCK, KPY, TASK / "ctrl/islands_dump.py", board, destination]

    def islands(self):
        target = self.out / "islands.json"
        self.run(self.islands_command(self.board, target), "islands.log")
        data = read_json(target)
        unconnected = data["unconnected"]
        mixed = [{"id": island["id"], "nets": nets, "pads": island["pads"]}
                 for island in data["islands"] if len(nets := sorted(set(island["nets"]) - {""})) >= 2]
        details = [f"#{item['id']}: " + " × ".join(item["nets"]) + " (" +
                   ", ".join(f"{pad[0]}.{pad[1]}" for pad in item["pads"]) + ")" for item in mixed]
        note = f"unconnected={unconnected}, островов с несколькими цепями={len(mixed)}"
        self.islands_doc = target
        return row(int(bool(mixed)), " / ".join([note, *details]), unconnected=unconnected, mixed=mixed)

    def spice_control(self):
        """Control has no Rev-A board: the netlist of the build against the copper islands of its board
        (tools/compare_control_orig.py: DC operating points through the real parts, plus the mutation run)."""
        tool = SYNTH / "tools/compare_control_orig.py"
        if not tool.exists():
            return row(2, "нет tools/compare_control_orig.py")
        if self.islands_doc is None:
            return row(2, "нет свежих островов")
        if not any(os.access(path, os.X_OK) for path in NGSPICE):
            return row(2, "локальный ngspice отсутствует")
        root = self.out / "spice"
        root.mkdir()
        tag = self.build.name
        python = SYNTH.parent / ".venv/bin/python"
        cmd = [python if python.exists() else sys.executable, tool,
               "--netlist", self.build / "control-orig-netlist.xml", "--islands", self.islands_doc,
               "--doc", self.build / "control-orig.doc.json", "--tag", tag, "--out", root, "--mutations"]
        code = self.run(cmd, "spice.log", accepted=(0, 1, 2))
        result_path = root / f"results-compare-control-{tag}.json"
        if code == 2 or not result_path.exists():
            lines = (self.out / "spice.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()
            return row(2, "сравнение не выполнено / " + (lines[-1] if lines else "см. spice.log"))
        result = read_json(result_path)
        count = result["mismatch_count"]
        note = (f"control: нетлист против островов меди / выводов {result['compared_pads']}, "
                f"состояний {len(result['states'])}, расхождений {count}")
        if count:
            pads = list(dict.fromkeys(item["pad"] for item in result["voltage_mismatches"]))
            note += " / " + ", ".join(pads[:6]) + (" …" if len(pads) > 6 else "")
        mutations_path = root / f"mutations-control-{tag}.json"
        mutations = read_json(mutations_path) if mutations_path.exists() else {}
        if code == 0 and mutations.get("splits") and mutations.get("merges"):
            note += " / мутации: " + ", ".join(
                f"{name} {mutations[key]['detected']} из {mutations[key]['total']}"
                for key, name in (("splits", "разрывы"), ("merges", "слияния")))
        return row(int(code == 1 or count > 0), note, mismatches=count,
                   mutations={key: {k: v for k, v in mutations[key].items() if not isinstance(v, list)}
                              for key in ("splits", "merges") if key in mutations})

    def spice(self):
        if self.profile == "control":
            return self.spice_control()
        if self.profile != "synth":
            return row(2, "только synth")
        tag = self.build.name
        existing = [path for kind in ("compare", "board")
                    if (path := TASK / "sim" / f"results-{kind}-{tag}.json").exists()]
        backup = self.out / "backup"
        if existing:
            backup.mkdir()
            for path in existing:
                shutil.copyfile(path, backup / path.name)
        if self.islands_doc is None:
            return row(2, "нет свежих островов" + (" / исходные результаты в backup/" if existing else ""))
        # The historical NG points at a shim that writes to a shared cache and can submit decks remotely.
        # Use the installed local solver and change only the executable path in the staged copy.
        solver = next((path for path in NGSPICE if os.access(path, os.X_OK)), None)
        if solver is None:
            return row(2, "локальный ngspice отсутствует" + (" / исходные результаты в backup/" if existing else ""))
        root = self.out / "spice"
        task = root / "work/task-13b"
        sim = task / "sim"
        sources = {
            sim / "compare_reva_orig.py": TASK / "sim/compare_reva_orig.py",
            task / "reva/reva.json": TASK / "reva/reva.json",
            root / "data/wire_pads_mm.json": SYNTH / "data/wire_pads_mm.json",
            task / f"pair/synth-islands-{tag.replace('-', '')}.json": self.islands_doc,
            task / tag / "orig-netlist.xml": self.build / "orig-netlist.xml",
        }
        for dst, src in sources.items():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
        script = sim / "compare_reva_orig.py"
        source = script.read_text(encoding="utf-8")
        source, count = re.subn(r"^NG = .+$", lambda _: f"NG = {str(solver)!r}", source, flags=re.M)
        if count != 1:
            raise CheckError("настройка NG в compare_reva_orig.py изменилась")
        script.write_text(source, encoding="utf-8")
        try:
            self.run([sys.executable, script, tag], "spice.log", cwd=root)
        except CheckError:
            lines = (self.out / "spice.log").read_text(encoding="utf-8", errors="replace").splitlines()
            stop = next((line.strip() for line in reversed(lines) if re.search(r"\bStop\b", line)), None)
            if stop:
                return row(1, f"{stop} / см. spice.log", stop=stop)
            raise
        cases = read_json(sim / f"results-compare-{tag}.json")
        whole = read_json(sim / f"results-board-{tag}.json")
        if not cases:
            raise CheckError("пустой результат ngspice")
        mismatches, stopped, unassessed = [], {}, []
        for name, case in cases.items():
            if isinstance(case, dict) and case.get("match") is False:
                mismatches.append(name)
            if isinstance(case, dict) and "stopped" in case:
                stopped[name] = case["stopped"]
            elif not isinstance(case, dict) or type(case.get("match")) is not bool:
                unassessed.append(name)
        counts = {key: len(whole[key]) for key in ("opens", "merged", "schematic_split", "schematic_merge")}
        comparisons = {}
        comparison_failed = False
        for path in existing:
            fresh = sim / path.name
            try:
                comparisons[path.name] = ("совпало" if read_json(fresh) == read_json(backup / path.name)
                                           else "отличается")
            except (OSError, ValueError) as exc:
                comparison_failed = True
                comparisons[path.name] = f"не удалось сравнить ({exc})"
        details = ["несовпадений: " + (", ".join(mismatches) or "нет"), numbers(counts)]
        if whole["opens"]:
            details.append("обрывы: " + ", ".join(sorted(whole["opens"])))
        for key in ("merged", "schematic_split", "schematic_merge"):
            if whole[key]:
                details.append(f"{key}: " + ", ".join(f"{name} ({' × '.join(sorted(nets))})"
                                                     for name, nets in sorted(whole[key].items())))
        if stopped:
            details.append("остановы: " + " / ".join(f"{key}: {value}" for key, value in stopped.items()))
        details.extend(f"{name}: не оценён" for name in unassessed)
        details.extend(f"{name}: {value}" for name, value in comparisons.items())
        status = exit_status((int(bool(mismatches or any(counts.values()))),
                              2 if stopped or unassessed or comparison_failed else 0))
        return row(status, " / ".join(details), mismatches=mismatches, stopped=stopped, unassessed=unassessed,
                   whole_board=counts, whole_board_details={key: whole[key] for key in counts},
                   backups=comparisons, solver=str(solver))

    def pair(self):
        if self.other is None:
            return row(2, self.other_error)
        workspace = self.out / "pair"
        inputs = workspace / "work/task-13b/pair"
        inputs.mkdir(parents=True)
        other = "control" if self.profile == "synth" else "synth"
        counterpart = self.other
        boards = {self.profile: self.build, other: counterpart}
        env = dict(self.env)
        variables = {}
        for profile, directory in boards.items():
            key = "PAIR_NL_" + profile.upper()
            variables[key] = str(directory / f"{STEM[profile]}-netlist.xml")
        env.update(variables)
        command = [sys.executable, TASK / "ctrl/pair_graph.py", "--json", self.out / "pair-graph.json"]
        manual = f"cd {shlex.quote(str(workspace))} && " + shlex.join(["env", *(
            f"{key}={value}" for key, value in variables.items()), *map(str, command)])
        try:
            for profile, directory in boards.items():
                target = inputs / f"{profile}-islands.json"
                if profile == self.profile and self.islands_doc:
                    shutil.copyfile(self.islands_doc, target)
                else:
                    dump = self.islands_command(board_path(directory, profile), target)
                    try:
                        self.run(dump, f"pair-{profile}-islands.log")
                    except (CheckError, OSError) as exc:
                        raise CheckError(f"{exc} / подготовка: {shlex.join(map(str, dump))}") from exc
            self.run(command, "pair-graph.log", cwd=workspace, env=env)
            splits = read_json(self.out / "pair-graph.json")
            if not isinstance(splits, list):
                raise CheckError("неожиданный формат pair-graph.json")
        except (OSError, ValueError, CheckError) as exc:
            return row(2, f"{exc} / ручной запуск: {manual}", command=manual)
        names = [f"{item['board']}: {item['net']}" for item in splits]
        note = f"разрывов={len(splits)}, вторая плата {other} {counterpart.name}"
        return row(int(bool(splits)), " / ".join([note, *names]), splits=splits, counterpart=str(counterpart))

    def geometry(self):
        if self.prev is None:
            return row(None, "PREV не задан")
        previous = board_path(self.prev, self.profile)
        data = geometry_details(TASK / "ctrl/board_geo_diff.py", previous, self.board,
                                self.out / "board-geo-diff.log")
        details = ["окна изменения геометрии: " + describe_windows(data["windows_xyxy_mm"]),
                   f"зон изменено: {len(data['zones'])}",
                   f"переназначение цепей при прежней геометрии: дорожек/переходов={data['renetted_items']}, "
                   f"зон={len(data['renetted_zones'])}, окна: " + describe_windows(data["renetted_windows_xyxy_mm"])]
        return row(None, " / ".join(details), **data)

    def check_pytest(self):
        log = self.build.with_name(f"{self.build.name}-pytest.log")
        rc = 0
        if self.pytest:
            log = self.out / "pytest.log"
            # The controller's own run: in place, the whole tests/ folder, under the shared KiCad lock, the normal
            # environment.  tests/ is named because synth/ has no pytest config and work/ keeps archived old tests.
            rc = self.run(["bash", KLOCK, "../.venv/bin/python", "-m", "pytest", "-q", "tests"],
                          log.name, cwd=SYNTH, env=dict(os.environ), accepted=(0, 1, 2, 5))
        elif not log.is_file():
            return row(2, f"не проверено: нет {log}")
        counts = pytest_counts(log)
        details = [numbers(counts)]
        status = int(bool(counts["failed"] + counts["errors"] or counts["passed"] == 0))
        if rc and not status:
            status = 2
            details.append(f"pytest завершился с кодом {rc}, см. {log.name}")
        delta = None
        if self.prev is not None:
            previous = self.prev.with_name(f"{self.prev.name}-pytest.log")
            if previous.is_file():
                try:
                    baseline = pytest_counts(previous)
                except (OSError, CheckError) as exc:
                    return row(exit_status((status, 2)), " / ".join([*details, f"PREV: {exc}"]),
                               **counts, log=str(log))
                delta = {key: counts[key] - baseline[key] for key in PYTEST_FIELDS}
                details.append("Δ PREV: " + delta_text(delta))
                status = exit_status((status, int(delta["passed"] < 0)))
            else:
                details.append(f"лог PREV отсутствует: {previous.name}")
        return row(status, " / ".join(details), **counts, delta=delta, log=str(log))

    def fit(self):
        paths = sorted(set(re.findall(r'\(model "([^"\n]*models-fit/[^"\n]+)"',
                                      self.board.read_text(encoding="utf-8"))))
        return row(None, f"есть, уникальных ссылок: {len(paths)}" if paths else "ссылок на models-fit/ нет",
                   models_fit=paths)

    def gui(self):
        code = self.run(["pgrep", "-xi", "kicad|eeschema|pcbnew"], "pgrep.log", accepted=(0, 1))
        pids = (self.out / "pgrep.log").read_text(encoding="utf-8").split()
        return row(None, "открыт, PID " + ", ".join(pids) if code == 0 else "закрыт", pids=pids)

    def execute(self):
        actions = {"reva": self.reva, "inputs": self.inputs, "build_drc": self.build_drc, "full_drc": self.full_drc,
                   "islands": self.islands, "spice": self.spice, "pair": self.pair, "geometry": self.geometry,
                   "pytest": self.check_pytest, "fit": self.fit, "gui": self.gui}
        for key, action in actions.items():
            try:
                self.rows[key] = action()
            except (Exception, SystemExit) as exc:
                self.rows[key] = row(2, f"не удалось проверить: {str(exc) or type(exc).__name__}")


def validate_out(path, sources, parser):
    for source in sources.values():
        if inside(path, source) or inside(source, path):
            parser.error(f"OUT и входная сборка пересекаются: {source}")
    if inside(REPO, path) or any(inside(path, REPO / name) for name in (".git", ".agents", ".codex", ".aws")):
        parser.error(f"недопустимый OUT: {path}")
    protected = (REPO / ".claude/skills", REPO / ".claude/hooks",
                 *(SYNTH / name for name in ("sc", "tools", "data", "tests")))
    if any(inside(path, directory) for directory in protected):
        parser.error(f"OUT попадает в защищённый каталог: {path}")


def output_dir(args, sources, parser):
    try:
        if args.out is None:
            base = DEFAULT_OUT.resolve()
            name = f"{args.build.name}-{datetime.now():%Y%m%d-%H%M}"
            serial = 1
            while True:
                path = base / (name if serial == 1 else f"{name}-{serial}")
                validate_out(path, sources, parser)
                try:
                    path.mkdir(parents=True, exist_ok=False)
                except FileExistsError:
                    serial += 1
                else:
                    return path

        path = args.out.expanduser().resolve()
        validate_out(path, sources, parser)
        path.mkdir(parents=True, exist_ok=True)
        generated = {"backup", "board-geo-diff.log", "cache", "config", "drc-all.json", "drc-all.log",
                     "drc-project", "drc-all-prev.json", "drc-all-prev.log", "drc-project-prev",
                     "islands.json", "islands.log", "pair", "pair-graph.json",
                     "pair-graph.log", "pair-control-islands.log", "pair-synth-islands.log", "pgrep.log",
                     "pytest.log", "reva-index.log", "reva-tag.log", "reva-worktree.log", "sha256-after.json",
                     "sha256-before.json", "spice", "spice.log", "summary.json", "tmp"}
        if collisions := sorted(entry.name for entry in path.iterdir() if entry.name in generated):
            parser.error(f"OUT уже содержит файлы приёмки: {', '.join(collisions)}")
    except OSError as exc:
        parser.error(str(exc))
    return path


def input_sources(args, parser):
    args.other_error = "вторая плата synth не задана: --other <принятая сборка synth>"
    if args.other is None and args.profile == "synth":
        publish = SYNTH / "work/task-C4/publish.json"
        try:
            args.other = (SYNTH / read_json(publish)["build"]).resolve()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            args.other_error = f"не удалось определить OTHER по {publish.name}: {exc}"
    sources = {"BUILD": args.build}
    if args.prev is not None:
        sources["PREV"] = args.prev
    if args.other is not None:
        sources["OTHER"] = args.other
    for label, source in sources.items():
        if not source.is_dir():
            parser.error(f"{label}: нет каталога {source}")
    return sources


def snapshot(sources, out, phase):
    records, errors = {}, {}
    for label, source in sources.items():
        try:
            records[label] = manifest(source)
        except OSError as exc:
            errors[label] = str(exc)
    try:
        write_json(out / f"sha256-{phase}.json", records)
    except OSError as exc:
        for label in sources:
            errors.setdefault(label, str(exc))
    return records, errors


def check_integrity(sources, before, after):
    old, old_errors = before
    new, new_errors = after
    integrity, details = {}, []
    for label in sources:
        keys = changed(old[label], new[label]) if label in old and label in new else []
        reasons = [f"снимок {phase}: {errors[label]}" for phase, errors in
                   (("до", old_errors), ("после", new_errors)) if label in errors]
        status = 1 if keys or label in new_errors else 2 if label in old_errors else 0
        integrity[label] = {"status": status, "changed": keys}
        note = label
        if label in new:
            integrity[label]["files"] = len(new[label])
            note += f" ({len(new[label])} файлов)"
        if keys:
            note += ", изменились: " + ", ".join(keys)
        if reasons:
            integrity[label]["reason"] = " / ".join(reasons)
            note += ", " + integrity[label]["reason"]
        if status == 0:
            note += ", совпали"
        details.append(note)
    return row(exit_status(info["status"] for info in integrity.values()), " / ".join(details)), integrity


def main():
    parser = argparse.ArgumentParser(prog="accept.sh")
    parser.add_argument("build", type=resolve_build, metavar="BUILD_DIR")
    parser.add_argument("profile", choices=STEM)
    parser.add_argument("--prev", type=resolve_build, metavar="PREV_DIR")
    parser.add_argument("--out", type=Path, metavar="OUT_DIR")
    parser.add_argument("--pytest", action="store_true")
    parser.add_argument("--other", type=resolve_build, metavar="OTHER_DIR",
                        help="the other board of the pair for the pair graph (default for synth: work/task-C4/publish.json)")
    args = parser.parse_args()
    sources = input_sources(args, parser)
    out = output_dir(args, sources, parser)
    acceptance = Acceptance(args, out)
    before = snapshot(sources, out, "before")
    acceptance.execute()
    after = snapshot(sources, out, "after")
    acceptance.rows["integrity"], integrity = check_integrity(sources, before, after)
    code = exit_status(value["status"] for value in acceptance.rows.values())
    write_json(out / "summary.json", {"exit_code": code, "profile": args.profile, "build": str(args.build),
                                     "prev": str(args.prev) if args.prev else None,
                                     "other": str(args.other) if args.other else None, "out": str(out),
                                     "checks": acceptance.rows, "integrity": integrity})
    print("| Проверка | Состояние | Результат |")
    print("|---|---:|---|")
    for key, value in acceptance.rows.items():
        note = " ".join(value["note"].splitlines()).replace("|", r"\|")
        status = value["status"] if value["status"] is not None else "—"
        if key == "integrity":
            note += f" / код {code} / {out / 'summary.json'}"
        print(f"| {LABELS[key]} | {status} | {note} |")
    return code


if __name__ == "__main__":
    sys.exit(main())
