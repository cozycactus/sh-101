"""Measure the isolated transistor OTA and buffer with DC sweeps in ngspice."""

from pathlib import Path
import re
import subprocess
import sys

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
from synthsim import ngrun

HERE = Path(__file__).resolve().parent
MODEL = HERE / "model" / "ba662_clone.lib"
WORK = HERE / "work" / "clone" / "dc"
RESULTS = HERE / "results"

NODES = ("tail", "upper_left", "upper_right", "left_col", "right_col",
         "sink_drive", "lower_mirror", "buf_bias", "buf_drive")
TRANSISTORS = tuple(f"q{pair}{half}" for pair in range(1, 10) for half in ("a", "b")
                    if (pair, half) != (8, "b"))
PIN_V = tuple(f"v(p{pin})" for pin in range(1, 10))
PIN_I = tuple(f"i(v{pin})" for pin in range(1, 10))
BJT_I = tuple(f"@q.xdut.{q}[i{leg}]" for q in TRANSISTORS for leg in ("e", "b", "c"))
OP = (*PIN_V, *PIN_I, *(f"v(xdut.{node})" for node in NODES), *BJT_I)
SWEEP = ("i(v1)", "v(vdiff)", "i(v6)", "v(p6)", "v(p7)", "v(p8)")
SUPPLY = """
V9  rail p9 0
Vrail rail 0 14
V5  0 p5 0
V4  ref p4 0
Vref ref 0 5
V1  ctrl p1 0
Idrive 0 ctrl 526u
V2 in2 p2 0
V3 in3 p3 0
Vdiff vdiff 0 0
E2 in2 ref vdiff 0 -0.5
E3 in3 ref vdiff 0 0.5
V6 load p6 0
V8 out p8 0
Xdut p1 p2 p3 p4 p5 p6 p7 p8 p9 BA662_CLONE
.temp 27
.options abstol=1e-14 reltol=1e-6 vntol=1e-8
"""
CLAMP = "Vload load ref 0\nV7 drive p7 0\nVbuf drive 0 5\n"
LOADED = "Rload load ref 47k\nV7 load p7 0\n"
R1 = "R1 bias_pin buf_bias 47k\n"
GAIN_SWEEP = "dc Vdiff -1m 1m 1m Idrive 0 1m 1u"


def run_fixture(name, topology, model_text, analyses, *, work=WORK,
                subckt="BA662_CLONE", save=BJT_I):
    source = work / f"{name}.cir"
    log = source.with_suffix(".log")
    controls = ["set filetype=ascii", "set numdgt=15"]
    paths = {}
    for output, (command, vectors) in analyses.items():
        path = work / f"{output}.raw"
        path.unlink(missing_ok=True)
        paths[output] = path
        controls.extend((command, f"write {path.name} {' '.join(vectors)}"))
    source.write_text("\n".join((f"BA662 clone / {name}", model_text,
                                 SUPPLY.replace("BA662_CLONE", subckt), topology,
                                 f".save all {' '.join(save)}", ".control", *controls,
                                 "quit", ".endc", ".end", "")), encoding="utf-8")
    with log.open("wb") as stream:
        result = subprocess.run([ngrun.HOMEBREW_NGSPICE, "-n", "-b", source.name], cwd=work,
                                stdout=stream, stderr=subprocess.STDOUT, timeout=60)
    if result.returncode or any(not path.is_file() for path in paths.values()) or re.search(
            r"^\s*(error|fatal)\b", log.read_text(errors="replace"), re.I | re.M):
        raise ngrun.NgspiceError(f"DC {name}: ngspice {result.returncode} ({log})")
    return {name: ngrun.read_raw(path) for name, path in paths.items()}


def gain_sweep(wave):
    iabc = wave["i(v1)"].reshape(-1, 3)
    vdiff = wave["v(vdiff)"].reshape(-1, 3)
    if len(iabc) != 1001 or not np.allclose(iabc[:, 1], np.linspace(0, .001, 1001),
                                          atol=1e-12) or not np.allclose(vdiff, (-.001, 0, .001)):
        raise ValueError("DC gain sweep: unexpected IABC or differential steps")
    current = -wave["i(v6)"].reshape(-1, 3)
    voltage = wave.v("p8").reshape(-1, 3)
    gm = (current[:, 2] - current[:, 0]) / .002
    gain = (voltage[:, 2] - voltage[:, 0]) / .002
    return gm, gain, current[:, 1], voltage[:, 1]


def run_dc():
    from run_vca import Check

    WORK.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    model_text = MODEL.read_text(encoding="utf-8")
    if model_text.count(R1) != 1:
        raise ValueError("DC control: expected one R1 between pin 4 and the Q9 mirror")
    clamped = run_fixture("clamped", CLAMP, model_text, {
        "op": ("op", OP),
        "gm": (GAIN_SWEEP, SWEEP),
        "diff": ("dc Vdiff -0.2 0.2 0.00025", SWEEP),
        "buffer": ("dc Vbuf 0 14 0.01", SWEEP),
    })
    loaded = run_fixture("loaded", LOADED, model_text, {"voltage": (GAIN_SWEEP, SWEEP)})
    broken = run_fixture("open_r1", CLAMP, model_text.replace(R1, ""), {
        "op_open_r1": ("op", OP),
        "buffer_open_r1": ("dc Vbuf 4.95 5.05 .01", SWEEP),
    })
    op, op_broken = clamped["op"], broken["op_open_r1"]
    for point in (op, op_broken):
        if abs(sum(point[vector][0] for vector in PIN_I)) > 1e-9:
            raise ValueError("DC working point: pin currents do not sum to zero")
    gm, _, i6, _ = gain_sweep(clamped["gm"])
    _, gain, _, v8 = gain_sweep(loaded["voltage"])
    v6 = loaded["voltage"].v("p6").reshape(-1, 3)[:, 1]
    indices = (0, 1, 5, 10, 50, 100, 250, 526, 750, 1000)
    gm_per_amp = gm[526] / 526e-6
    ratios = gm[10:] / (1e-6 * np.arange(10, 1001))
    variation = np.max(np.abs(ratios / gm_per_amp - 1))
    ideal = 1 / (2 * .025865)

    diff = clamped["diff"]
    vd = diff["v(vdiff)"]
    delivered = -diff["i(v6)"]
    center = np.argmin(np.abs(vd))
    zero = float(np.interp(0, delivered, vd)) if delivered[0] < 0 < delivered[-1] else None
    linear = np.abs(delivered - delivered[center] - gm[526] * vd) <= (
        .01 * np.abs(gm[526] * vd) + 1e-12)
    # The contiguous interval about the centre avoids distant accidental crossings.
    low, high = np.flatnonzero(~linear[:center]), np.flatnonzero(~linear[center:])
    end_lo = vd[low[-1] + 1] if len(low) else vd[0]
    end_hi = vd[center + high[0] - 1] if len(high) else vd[-1]

    buffer = clamped["buffer"]
    vin, vout = buffer.v("p7"), buffer.v("p8")
    slope = np.gradient(vout, vin)
    offset = vout - vin
    near = np.argmin(np.abs(vin - 5))
    valid = (np.abs(slope - 1) < .05) & (np.abs(offset) < .1)
    low, high = np.flatnonzero(~valid[:near]), np.flatnonzero(~valid[near:])
    start = low[-1] + 1 if len(low) else 0
    end = near + high[0] - 1 if len(high) else len(vin) - 1
    open_buffer = broken["buffer_open_r1"]
    broken_slope = (np.ptp(open_buffer.v("p8")) / np.ptp(open_buffer.v("p7")))
    i4, i4_open = op["i(v4)"][0], op_broken["i(v4)"][0]
    iq9, iq9_open = (wave["@q.xdut.q9a[ic]"][0] for wave in (op, op_broken))
    bias_ok = i4 > 1e-6 and iq9 > 1e-6
    broken_bias_ok = i4_open > 1e-6 and iq9_open > 1e-6
    checks = (
        Check("Транскондуктивность ОТА", "качественно",
              f"gₘ/IABC = {gm_per_amp:.3f} 1/В при 526 мкА, "
              f"изменение на 10–1000 мкА до {100*variation:.3f} %",
              bool(variation < .1 and abs(gm_per_amp / ideal - 1) < .15)),
        Check("Полярность и перегрузка ОТА", "качественно",
              f"линейный участок ±1 %: {end_lo*1e3:.2f}…{end_hi*1e3:.2f} мВ, "
              f"выход {delivered[0]*1e6:.2f}…{delivered[-1]*1e6:.2f} мкА при ±200 мВ",
              bool(zero is not None and gm[526] > 0 and end_lo < 0 < end_hi
                   and max(abs(delivered[0]), abs(delivered[-1])) < gm[526] * .2 * .5)),
        Check("Буфер при входе 5 В", "качественно",
              f"Aᵥ = {slope[near]:.5f}, V8 − V7 = {offset[near]*1e3:+.2f} мВ",
              bool(valid[near])),
        Check("Смещение буфера от вывода 4", "качественно",
              f"I4 = {i4*1e6:.3f} мкА, IC(Q9A) = {iq9*1e6:.3f} мкА, оба > 1 мкА",
              bool(bias_ok)),
        Check("Отрицательный контроль обрывом R1", "качественно",
              f"I4 = {i4_open:.3g} А, IC(Q9A) = {iq9_open:.3g} А, "
              f"Aᵥ ≈ {broken_slope:.4g}; критерий смещения "
              f"{'прошёл' if broken_bias_ok else 'провалился'}",
              bool(bias_ok and not broken_bias_ok and abs(i4_open) < 1e-9
                   and abs(iq9_open) < 1e-9)),
    )
    lines = [
        "# Изолированный BA662_CLONE", "",
        "27 °C, V9 = 14 В, V4 = 5 В, V5 = 0 В, среднее (V2 + V3)/2 = 5 В. "
        "Для ОТА вывод 6 удерживается на 5 В, положительный Iout течёт из вывода 6 в источник. "
        "Для отдельного буфера нагрузка вывода 8 состоит из идеального амперметра с открытым "
        "дальним концом. Нагруженный ОТА проверяется с 47 кОм к +5 В и внешним стыком 6–7.", "",
        "## Рабочая точка, IABC = 526 мкА, V3 − V2 = 0, V6 = V7 = 5 В", "",
        "Положительный ток направлен внутрь вывода или контакта транзистора. "
        "Сумма токов девяти выводов проверена с допуском 1 нА.", "",
        "| Вывод | Напряжение, В | Ток, мкА |", "|---:|---:|---:|",
    ]
    lines += [f"| {pin} | {op[voltage][0]:.7g} | {1e6*op[current][0]:+.7g} |"
              for pin, (voltage, current) in enumerate(zip(PIN_V, PIN_I), 1)]
    lines += ["", "| Внутренний узел | В |", "|---|---:|"]
    lines += [f"| {node} | {op.v('xdut.' + node)[0]:.7g} |" for node in NODES]
    lines += ["", f"R1 от вывода 4: {i4*1e6:.6g} мкА. "
              f"R2 от вывода 9: {(14 - op.v('p8')[0])*100:.6g} мкА.", "",
              "| Транзистор | IE, мкА | IB, мкА | IC, мкА |", "|---|---:|---:|---:|"]
    for q in TRANSISTORS:
        ie, ib, ic = (1e6 * op[f"@q.xdut.{q}[i{leg}]"][0] for leg in ("e", "b", "c"))
        lines.append(f"| {q.upper()} | {ie:+.6g} | {ib:+.6g} | {ic:+.6g} |")
    lines += [
        "", "## Управление током", "",
        "Крутизна и коэффициент по напряжению вычислены центральной разностью при V3 − V2 = ±1 мВ.",
        "Столбцы Iout, V6 и V8 показывают DC для нулевого дифференциального входа.", "",
        "| IABC, мкА | gₘ, мСм | Iout при V6 = 5 В, мкА | V6 с 47 кОм, В | V8 с 47 кОм, В | ΔV8/ΔVdiff |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    lines += [f"| {i} | {gm[i]*1e3:.7g} | {i6[i]*1e6:+.7g} | {v6[i]:.7g} | "
              f"{v8[i]:.7g} | {gain[i]:.7g} |" for i in indices]
    lines += ["", "## Дифференциальный вход и буфер", "",
              f"При IABC = 526 мкА Iout при Vdiff = 0 равен {i6[526]*1e6:+.6g} мкА. "
              f"Входное напряжение для Iout = 0: {zero*1e6:+.6g} мкВ." if zero is not None
              else "На развёртке дифференциального входа Iout не пересёк ноль.",
              f"Диапазон с |Aᵥ − 1| < 0,05 и |V8 − V7| < 100 мВ вокруг 5 В: "
              f"V7 = {vin[start]:.2f}…{vin[end]:.2f} В." if valid[near]
              else "В окрестности 5 В буфер выходит за критерий диапазона.", "",
              "| V7, В | V8, В | V8 − V7, мВ | dV8/dV7 |", "|---:|---:|---:|---:|"]
    for index in sorted({0, 100, start, near, 1000, end, len(vin) - 1}):
        lines.append(f"| {vin[index]:.2f} | {vout[index]:.6f} | {offset[index]*1e3:+.3f} | "
                     f"{slope[index]:.5f} |")
    lines += ["", "## Проверки", ""]
    lines.extend(f"- {'Прошло' if check.passed else 'Провал'} · {check.description}. {check.detail}"
                 for check in checks)
    (RESULTS / "ba662_clone_dc.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for check in checks:
        print(f"DC · {check.description} — {check.detail}")
    return checks


def run_nxp_bias_control():
    from run_vca import Check, MODELS

    library, subckt = MODELS["clone_nxp"]
    work = HERE / "work" / "clone_nxp" / "dc"
    work.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    # Rebase nested includes before embedding a copy of the subcircuit in a bench.
    model_text = re.sub(
        r'^\.include "([^"]+)"$',
        lambda match: f'.include "{(library.parent / match[1]).resolve(strict=True)}"',
        library.read_text(encoding="utf-8"), flags=re.MULTILINE,
    )
    if model_text.count(R1) != 1:
        raise ValueError("DC control: expected one R1 between pin 4 and the Q9 mirror")
    q1 = "@q.xdut.xq9a.q1[ic]"
    q2 = "@q.xdut.xq9a.q2[ic]"
    diode = "@d.xdut.xq9a.d1[id]"
    currents = (q1, q2, diode)
    results = {}
    for name, text in (("intact", model_text), ("open_r1", model_text.replace(R1, ""))):
        op = run_fixture(name, CLAMP, text, {
            f"op_{name}": ("op", (*PIN_I, *currents)),
        }, work=work, subckt=subckt, save=currents)[f"op_{name}"]
        if abs(sum(op[vector][0] for vector in PIN_I)) > 1e-9:
            raise ValueError("DC working point: pin currents do not sum to zero")
        results[name] = (op["i(v4)"][0], op[q1][0] + op[q2][0] - op[diode][0])

    i4, ic = results["intact"]
    i4_open, ic_open = results["open_r1"]
    bias_ok = i4 > 1e-6 and ic > 1e-6
    broken_bias_ok = i4_open > 1e-6 and ic_open > 1e-6
    checks = (
        Check("Смещение буфера от вывода 4", "качественно",
              f"I4 = {i4*1e6:.3f} мкА, IC(Q9A) = {ic*1e6:.3f} мкА, оба > 1 мкА",
              bool(bias_ok)),
        Check("Отрицательный контроль обрывом R1", "качественно",
              f"I4 = {i4_open:.3g} А, IC(Q9A) = {ic_open:.3g} А, штатный критерий "
              f"{'прошёл' if broken_bias_ok else 'провалился'}",
              bool(bias_ok and not broken_bias_ok and abs(i4_open) < 1e-9
                   and abs(ic_open) < 1e-9)),
    )
    lines = [
        f"# Изолированный {subckt}", "",
        "27 °C, V9 = 14 В, V4 = 5 В, V5 = 0 В, V2 = V3 = V6 = V7 = 5 В, IABC = 526 мкА.",
        "Ток коллектора Q9A учитывает обе ветви BJT и диод макромодели Nexperia.", "",
    ]
    for check in checks:
        lines.append(f"- {'Прошло' if check.passed else 'Провал'} · {check.description}. {check.detail}")
        print(f"DC Nexperia · {check.description} — {check.detail}")
    (RESULTS / "ba662_clone_nxp_dc.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return checks


if __name__ == "__main__":
    try:
        raise SystemExit(int(any(not check.passed for check in run_dc())))
    except (OSError, ValueError, KeyError, ngrun.NgspiceError, subprocess.SubprocessError) as error:
        print(f"DC: проверка не выполнена: {error}", file=sys.stderr)
        raise SystemExit(2)
