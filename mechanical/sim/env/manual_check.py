#!/usr/bin/env python3
"""Compare the simulated SH-101 envelope with the Roland specification.

Roland (Service Notes, first edition, 1 Nov 1982, page 1; the same figures on Roland's support page):
    Attack Time 1.5 ms - 4 s, Decay Time 2 ms - 10 s, Sustain Level 0 - 100 %, Release Time 2 ms - 10 s.
The specification names no threshold, so every phase is measured by several definitions.

The circuit is the KiCad SPICE export that run_env.py left in work/ (the text before `.control`);
only the gate source, the `.tran` line and the four wiper positions are changed here.
Writes results/manual_check.csv, results/manual_check.md and plots/manual_check.png.
"""
import csv
import re
import shutil
import subprocess
import sys
from bisect import bisect_left
from html import escape
from math import log
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
NGSPICE = Path("/opt/homebrew/opt/ngspice/bin/ngspice")
BASE = WORK / "all_short.cir"
POTS = ("arv22", "arv23", "arv24", "arv25")          # attack, decay, sustain, release
TRACES = ("/gate_in", "/env_d_r_wiper", "net-_j1-pin_3_")
C59, R_POT = 4.7e-6, 1e6
SPEC = {"attack": (1.5e-3, 4.0), "decay": (2e-3, 10.0), "release": (2e-3, 10.0)}
DELAY = 0.010
FAIL = re.compile(r"\b(error|fatal|panic|aborted)\b|timestep too small|singular matrix", re.I)

# name: (A, D, S, R, gate segments [(on, off), ...], stop, step, max step, edge)
FAST = dict(stop=0.12, step=2e-6, tmax=5e-6, edge=1e-5)
LONG = dict(step=1e-3, tmax=1e-3, edge=1e-3)
MIN = 1e-3
RUNS = {
    # end stops of one slider, the other two times at 0.1 % (1 kOhm)
    "attack_0": dict(pos=(0, MIN, .5, MIN), gates=[(DELAY, .06)], **FAST),
    "attack_100ohm": dict(pos=(1e-4, MIN, .5, MIN), gates=[(DELAY, .06)], **FAST),
    "attack_1k": dict(pos=(1e-3, MIN, .5, MIN), gates=[(DELAY, .06)], **FAST),
    "attack_max": dict(pos=(1, MIN, .5, MIN), gates=[(DELAY, 6.0)], stop=6.5, **LONG),
    "decay_0": dict(pos=(MIN, 0, 0, MIN), gates=[(DELAY, .09)], **FAST),
    "decay_100ohm": dict(pos=(MIN, 1e-4, 0, MIN), gates=[(DELAY, .09)], **FAST),
    "decay_1k": dict(pos=(MIN, 1e-3, 0, MIN), gates=[(DELAY, .09)], **FAST),
    "decay_max_s0": dict(pos=(MIN, 1, 0, MIN), gates=[(DELAY, 40.0)], stop=40.5, **LONG),
    "decay_max_s50": dict(pos=(MIN, 1, .5, MIN), gates=[(DELAY, 40.0)], stop=40.5, **LONG),
    "release_0": dict(pos=(MIN, MIN, 1, 0), gates=[(DELAY, .06)], **FAST),
    "release_100ohm": dict(pos=(MIN, MIN, 1, 1e-4), gates=[(DELAY, .06)], **FAST),
    "release_1k": dict(pos=(MIN, MIN, 1, 1e-3), gates=[(DELAY, .06)], **FAST),
    "release_max": dict(pos=(MIN, MIN, 1, 1), gates=[(DELAY, .2)], stop=40.0, **LONG),
    # sustain level
    **{f"sustain_{int(s * 100)}": dict(pos=(MIN, MIN, s, MIN), gates=[(DELAY, .4)], stop=.6,
                                       step=1e-4, tmax=1e-4, edge=1e-3)
       for s in (0, .25, .5, .75, 1)},
    # behaviour
    "key_up_in_attack": dict(pos=(1, .2, .5, .05), gates=[(DELAY, 1.0)], stop=3.0, **LONG),
    "key_up_in_decay": dict(pos=(MIN, 1, 0, .05), gates=[(DELAY, 1.0)], stop=3.0, **LONG),
    "s100_decay_0": dict(pos=(MIN, 0, 1, MIN), gates=[(DELAY, 2.0)], stop=2.5, **LONG),
    "s100_decay_max": dict(pos=(MIN, 1, 1, MIN), gates=[(DELAY, 2.0)], stop=2.5, **LONG),
    "key_again_in_release": dict(pos=(.2, MIN, .5, 1), gates=[(DELAY, .3), (1.3, 3.5)], stop=4.0, **LONG),
}


def base_netlist():
    text = BASE.read_text(encoding="utf-8").split(".control")[0]
    if not re.search(r"^\.tran .*$", text, re.M) or not re.search(r"^V4 .*PULSE\(.*\)\s*$", text, re.M):
        sys.exit(f"{BASE}: the gate source or the .tran line is not where it is expected")
    for pot in POTS:
        if not re.search(rf"^{pot}\s", text, re.M | re.I):
            sys.exit(f"{BASE}: {pot} is missing")
    return text


def deck(text, run):
    edge = run["edge"]
    points = ["0 0"]
    for on, off in run["gates"]:
        points += [f"{on:.9g} 0", f"{on + edge:.9g} 12", f"{off:.9g} 12", f"{off + edge:.9g} 0"]
    text = re.sub(r"^(V4 \S+ \S+) PULSE\(.*\)\s*$", rf"\1 PWL( {' '.join(points)} )", text, flags=re.M)
    text = re.sub(r"^\.tran .*$", f".tran {run['step']:g} {run['stop']:g} 0 {run['tmax']:g}", text, flags=re.M)
    return text


def simulate(text, name, run):
    cir, log_file, dat = (WORK / f"mc-{name}.{ext}" for ext in ("cir", "log", "dat"))
    dat.unlink(missing_ok=True)
    alter = [f"altermod @{pot}[position]={max(p, 1e-9):g}" for pot, p in zip(POTS, run["pos"])]
    control = [".control", *alter, "run", "set wr_singlescale", "set wr_vecnames", "set numdgt=12",
               f"wrdata {dat.name} " + " ".join(f"v({t})" for t in TRACES), "quit", ".endc", ".end"]
    cir.write_text(deck(text, run) + "\n".join(control) + "\n", encoding="utf-8")
    with log_file.open("w", encoding="utf-8") as out:
        code = subprocess.run([NGSPICE, "-n", "-b", cir.name], cwd=WORK, stdout=out,
                              stderr=subprocess.STDOUT).returncode
    report = log_file.read_text(encoding="utf-8", errors="replace")
    bad = [line for line in report.splitlines() if FAIL.search(line)]
    if code or bad or not dat.is_file():
        sys.exit(f"{name}: ngspice failed, see {log_file}\n" + "\n".join(bad[:5]))
    rows = [tuple(map(float, line.split())) for line in dat.read_text().splitlines()[1:] if line.strip()]
    if len(rows) < 10 or rows[-1][0] < run["stop"] * (1 - 1e-6):
        sys.exit(f"{name}: incomplete data, see {log_file}")
    t, _gate, _cap, out = (list(col) for col in zip(*rows))
    return t, out


def at(t, v, when):
    i = bisect_left(t, when)
    if i <= 0:
        return v[0]
    if i >= len(t):
        return v[-1]
    f = (when - t[i - 1]) / (t[i] - t[i - 1])
    return v[i - 1] + f * (v[i] - v[i - 1])


def cross(t, v, start, level, rising, stop=None):
    """First time after `start` at which v passes `level` in the given direction."""
    i = max(1, bisect_left(t, start))
    for k in range(i, len(t)):
        if stop is not None and t[k] > stop:
            return None
        a, b = v[k - 1], v[k]
        if (rising and a < level <= b) or (not rising and a > level >= b):
            return t[k - 1] + (level - a) / (b - a) * (t[k] - t[k - 1])
    return None


def fall_metrics(t, v, start, stop, asymptote):
    """Times of a fall that begins at `start` (value v0) towards `asymptote`."""
    v0 = at(t, v, start)
    span = v0 - asymptote
    def left(frac):
        hit = cross(t, v, start, asymptote + frac * span, False, stop)
        return None if hit is None else hit - start
    t90, t10 = left(.9), left(.1)
    return dict(start_v=v0, end_v=asymptote, t_half=left(.5), tau=left(0.36788),
                t_90_10=None if t90 is None or t10 is None else t10 - t90,
                t_to_10pct=t10, t_to_5pct=left(.05), t_to_1pct=left(.01))


def measure(name, run, t, v):
    on, off = run["gates"][0]
    edge = run["edge"]
    t_on, t_off = on + edge / 2, off + edge / 2
    rest = at(t, v, on)
    i0, i1 = bisect_left(t, t_on), bisect_left(t, t_off)
    peak = max(v[i0:i1 + 1])
    t_peak = t[i0 + v[i0:i1 + 1].index(peak)]
    swing = peak - rest
    m = dict(run=name, rest_v=rest, peak_v=peak, final_v=v[-1], level_end_of_gate_v=at(t, v, off),
             attack_gate_to_peak=t_peak - t_on)
    moved = cross(t, v, t_on, rest + 0.01 * swing, True, t_off)
    a10 = cross(t, v, t_on, rest + 0.1 * swing, True, t_off)
    a90 = cross(t, v, t_on, rest + 0.9 * swing, True, t_off)
    m["attack_start_to_peak"] = None if moved is None else t_peak - moved
    m["attack_10_90"] = None if a10 is None or a90 is None else a90 - a10
    m["gate_to_first_move"] = None if moved is None else moved - t_on
    for key, value in fall_metrics(t, v, t_peak, off, at(t, v, off)).items():
        m[f"decay_{key}"] = value
    for key, value in fall_metrics(t, v, off + edge, None, v[-1]).items():
        m[f"release_{key}"] = value
    m["settled_gate"] = abs(at(t, v, off) - at(t, v, off - 0.1 * (off - t_peak))) < 0.002 * max(swing, 1e-9)
    m["settled_end"] = abs(v[-1] - at(t, v, t[-1] - 0.1 * (t[-1] - off))) < 0.002 * max(swing, 1e-9)
    return m


def fmt(seconds):
    if seconds is None:
        return "-"
    return f"{seconds * 1e3:.2f} ms" if seconds < 0.1 else f"{seconds:.2f} s"


def plot(waves):
    width, height = 1500, 900
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}"><rect width="{width}" height="{height}" fill="#f4f7fa"/>']

    def text(x, y, s, size=14, color="#22303f", anchor="start"):
        svg.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="Helvetica,Arial,sans-serif" font-size="{size}" '
                   f'fill="{color}" text-anchor="{anchor}">{escape(s)}</text>')

    text(30, 34, "SH-101 ENV: simulation at the slider end stops against the Roland specification", 20)
    panels = [  # run, title, t0, t1, spec marker (seconds after the phase start), phase start getter
        ("attack_max", "ATTACK at 1 MOhm (spec 4 s)", "attack", 0, 6.0),
        ("decay_max_s0", "DECAY at 1 MOhm, sustain 0 % (spec 10 s)", "decay", 0, 25.0),
        ("release_max", "RELEASE at 1 MOhm (spec 10 s)", "release", 0, 25.0),
        ("attack_0", "ATTACK at 0 Ohm (spec 1.5 ms)", "attack", 0, 0.008),
        ("decay_0", "DECAY at 0 Ohm (spec 2 ms)", "decay", 0, 0.008),
        ("release_0", "RELEASE at 0 Ohm (spec 2 ms)", "release", 0, 0.008),
    ]
    for n, (name, title, phase, _t0, span) in enumerate(panels):
        t, v, run, m = waves[name]
        x0, y0 = 70 + (n % 3) * 480, 90 + (n // 3) * 410
        w, h = 400, 300
        on, off = run["gates"][0]
        start = {"attack": on + run["edge"] / 2,
                 "decay": on + run["edge"] / 2 + m["attack_gate_to_peak"],
                 "release": off + run["edge"]}[phase]
        svg.append(f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" fill="#ffffff" stroke="#c3ccd6"/>')
        text(x0, y0 - 10, title, 15)
        lo, hi = 4.5, 10.5
        for volt in (5, 6, 7, 8, 9, 10):
            y = y0 + h * (1 - (volt - lo) / (hi - lo))
            svg.append(f'<line x1="{x0}" y1="{y:.1f}" x2="{x0 + w}" y2="{y:.1f}" stroke="#e3e8ee"/>')
            text(x0 - 8, y + 5, f"{volt} V", 12, "#5b6b7c", "end")
        unit, scale = ("ms", 1e3) if span < 0.1 else ("s", 1)
        for k in range(5):
            x = x0 + w * k / 4
            svg.append(f'<line x1="{x:.1f}" y1="{y0}" x2="{x:.1f}" y2="{y0 + h}" stroke="#eef1f5"/>')
            text(x, y0 + h + 18, f"{span * k / 4 * scale:g} {unit}", 12, "#5b6b7c", "middle")
        lo_spec, hi_spec = SPEC[phase]
        mark = hi_spec if span > 0.1 else lo_spec
        xm = x0 + w * mark / span
        svg.append(f'<line x1="{xm:.1f}" y1="{y0}" x2="{xm:.1f}" y2="{y0 + h}" stroke="#d2452f" '
                   f'stroke-width="2" stroke-dasharray="6 4"/>')
        text(xm + 5, y0 + 16, "Roland", 12, "#d2452f")
        pts = []
        i0 = max(0, bisect_left(t, start - 0.02 * span) - 1)
        stride = max(1, (bisect_left(t, start + span) - i0) // 1500)
        for k in range(i0, len(t), stride):
            rel = t[k] - start
            if rel > span:
                break
            if rel >= -0.02 * span:
                pts.append(f"{x0 + w * max(rel, 0) / span:.1f},{y0 + h * (1 - (v[k] - lo) / (hi - lo)):.1f}")
        svg.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="#1f6fb5" stroke-width="2.5"/>')
    svg.append("</svg>")
    source = WORK / "manual_check.svg"
    source.write_text("\n".join(svg), encoding="utf-8")
    rsvg = shutil.which("rsvg-convert")
    if not rsvg:
        print("rsvg-convert not found: plot left as", source)
        return
    subprocess.run([rsvg, str(source), "-o", str(HERE / "plots/manual_check.png")], check=True)


def main():
    text = base_netlist()
    waves, rows = {}, []
    for name, run in RUNS.items():
        t, v = simulate(text, name, run)
        m = measure(name, run, t, v)
        waves[name] = (t, v, run, m)
        rows.append(m)
        print(f"{name:22s} rest {m['rest_v']:.3f}  peak {m['peak_v']:.3f}  end of gate "
              f"{m['level_end_of_gate_v']:.3f}  final {m['final_v']:.3f}")
    (HERE / "results").mkdir(exist_ok=True)
    with (HERE / "results/manual_check.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        for m in rows:
            writer.writerow({k: (f"{x:.6g}" if isinstance(x, float) else x) for k, x in m.items()})

    by = {m["run"]: m for m in rows}
    out = ["# SH-101 ENV: simulation against the Roland specification", "",
           "| Phase | Slider | gate/start to end | 10-90 % | tau | to 10 % left | to 5 % left | to 1 % left |"
           " Roland |", "|---|---|---|---|---|---|---|---|---|"]
    for label, name in (("0 Ohm", "attack_0"), ("100 Ohm", "attack_100ohm"), ("1 kOhm", "attack_1k"),
                        ("1 MOhm", "attack_max")):
        m = by[name]
        out.append(f"| attack | {label} | {fmt(m['attack_gate_to_peak'])} from the gate, "
                   f"{fmt(m['attack_start_to_peak'])} from first movement | {fmt(m['attack_10_90'])} | - | - | - | - |"
                   f" {'1.5 ms' if label != '1 MOhm' else '4 s'} |")
    for phase, names in (("decay", (("0 Ohm", "decay_0"), ("100 Ohm", "decay_100ohm"), ("1 kOhm", "decay_1k"),
                                    ("1 MOhm, S 0 %", "decay_max_s0"), ("1 MOhm, S 50 %", "decay_max_s50"))),
                         ("release", (("0 Ohm", "release_0"), ("100 Ohm", "release_100ohm"),
                                      ("1 kOhm", "release_1k"), ("1 MOhm", "release_max")))):
        for label, name in names:
            m = by[name]
            g = lambda k: fmt(m[f"{phase}_{k}"])
            out.append(f"| {phase} | {label} | - | {g('t_90_10')} | {g('tau')} | {g('t_to_10pct')} | "
                       f"{g('t_to_5pct')} | {g('t_to_1pct')} | {'2 ms' if 'MOhm' not in label else '10 s'} |")
    out += ["", "| Sustain slider | level at the end of the gate | % of rest-to-peak swing |", "|---|---|---|"]
    for s in (0, 25, 50, 75, 100):
        m = by[f"sustain_{s}"]
        pct = 100 * (m["level_end_of_gate_v"] - m["rest_v"]) / (m["peak_v"] - m["rest_v"])
        out.append(f"| {s} % | {m['level_end_of_gate_v']:.3f} V | {pct:.1f} % |")
    (HERE / "results/manual_check.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))

    # behaviour checks
    print()
    t, v, run, m = waves["key_up_in_attack"]
    off = run["gates"][0][1] + run["edge"]
    after = [x for tt, x in zip(t, v) if tt >= off]
    print(f"key up during attack: level at key-up {at(t, v, off):.3f} V (peak threshold not reached), "
          f"highest value afterwards {max(after):.3f} V, final {v[-1]:.3f} V")
    t, v, run, m = waves["key_up_in_decay"]
    off = run["gates"][0][1] + run["edge"]
    print(f"key up during decay: level at key-up {at(t, v, off):.3f} V, 0.5 s later {at(t, v, off + .5):.3f} V, "
          f"final {v[-1]:.3f} V")
    a, b = waves["s100_decay_0"][3], waves["s100_decay_max"][3]
    print(f"sustain 100 %: level at the end of a 2 s gate with decay 0 Ohm {a['level_end_of_gate_v']:.3f} V, "
          f"with decay 1 MOhm {b['level_end_of_gate_v']:.3f} V (peak {a['peak_v']:.3f} / {b['peak_v']:.3f} V)")
    t, v, run, m = waves["key_again_in_release"]
    on2, off2 = run["gates"][1]
    i0, i1 = bisect_left(t, on2), bisect_left(t, off2)
    peak2 = max(v[i0:i1])
    low = min(v[bisect_left(t, on2 - .05):bisect_left(t, on2 + .05)])
    print(f"key pressed again during a slow release: level at the second key-down {at(t, v, on2):.3f} V "
          f"(lowest nearby {low:.3f} V, rest {m['rest_v']:.3f} V), second peak {peak2:.3f} V "
          f"{t[i0 + v[i0:i1].index(peak2)] - on2:.3f} s later")
    unsettled = [m["run"] for m in rows if not m["settled_end"]]
    print("runs not settled at the end:", unsettled or "none")
    k = log((13.9 - 5.0) / (13.9 - 9.945))
    print(f"hand estimate: attack {k:.3f} RC = {k * R_POT * C59:.2f} s at 1 MOhm; decay / release tau = RC = "
          f"{R_POT * C59:.2f} s, 2.2 RC = {2.2 * R_POT * C59:.2f} s")
    plot(waves)


if __name__ == "__main__":
    main()
