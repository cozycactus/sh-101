#!/usr/bin/env python3
"""Simulate the SH-101 VCO XML slice and its behavioral CEM3340."""
import csv
from dataclasses import dataclass, replace
from functools import partial
import json
from math import log2
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import numpy as np

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "common"))

from synthsim import Board, Deck, meas, ngrun, plot
from synthsim.deck import MODELS_DIR

LIB = HERE / "model/cem3340_beh.lib"
F3 = 17 / 12
A4 = 33 / 12
F5 = 41 / 12
REFERENCE = 442
SAW_LEVEL = 2.5


@dataclass(frozen=True)
class Settings:
    kcv: float = A4
    range_cv: float = 2
    width: float = .5
    tune: float = .5
    range_width: float = .5
    pw_trim: float = .5
    panel_tune: float = .5
    pwm_depth: float = 0
    pwm_mode: str = "man"
    pitch_mod: float = 0
    lfo: float = 5
    env: float = 5
    lfo_step: bool = False
    env_step: bool = False
    sync: tuple[str, float] | None = None


def validate(board):
    expected = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    for side, parts in expected.items():
        board.expect({ref: tuple(spec) for ref, spec in parts.items()}, board=side)


def add_section(deck, ref, side, *, pin_order, section):
    deck.include(MODELS_DIR / "tl022.lib")
    deck.add_subckt(ref, "TL022C", side, pins=pin_order, reason=f"TI TL022C, section {section} only")


def board_deck(board, settings, name, *, broken=False):
    deck = Deck(board, f"SH-101 VCO: {name}")
    deck.include(LIB)
    deck.directive(".options method=gear reltol=1e-4 vntol=1e-5 abstol=1e-9")
    sn = partial(board.net_of, board="synth")
    cn = partial(board.net_of, board="control")
    gnd = sn("U13", 12)
    deck.stub_v("ground", gnd, "0", 0, reason="SPICE reference")
    for voltage in (-5, 5, 9, 14, 15):
        deck.stub_v(f"rail_{voltage:+d}".replace("+", "p").replace("-", "m"),
                    f"{voltage:+d}V", gnd, voltage, reason="ideal board rail")

    deck.add("D13 D14 Q24 Q25 C28 C35 C37 C38 C39 C40 C41 C42 C43 C44 "
             "R39 R89 R90 R91 R92 R93 R94 R95 R96 R97 R98 R99 R100 "
             "R101 R102 R103 R105 R106 R107 R108 R199", "synth")
    # The negative control opens the XML keyboard feed in this deck only.
    if not broken:
        deck.add_part("R104", "synth")
    else:
        deck.directive("* Negative control: XML R104 removed from this in-memory deck")
    deck.add("C162 R170 R176 R177 R178 R188 R190 RV13 RV14", "control")
    for side, pots in (
        ("synth", {"RV4": settings.pw_trim, "RV5": settings.range_width,
                   "RV6": settings.width, "RV7": settings.tune}),
        ("control", {"RV9": settings.panel_tune, "RV11": settings.pitch_mod,
                     "RV12": settings.pwm_depth}),
    ):
        for ref, position in pots.items():
            deck.add_part(ref, side, position=position)

    add_section(deck, "U4", "synth", pin_order=(5, 6, 8, 4, 7), section="B")
    add_section(deck, "U12", "synth", pin_order=(5, 6, 8, 4, 7), section="B")
    add_section(deck, "U18", "control", pin_order=(3, 2, 8, 4, 1), section="A")
    deck.add("U11", "synth")
    deck.stub_v("u11a_idle", sn("U11", 3), gnd, 0, reason="park unused RANDOM input at ground")
    deck.stub_v("u11a_feedback", sn("U11", 1), sn("U11", 2), 0,
                reason="park unused U11A as a follower")
    deck.add_subckt("U13", "CEM3340_BEH", "synth", reason="main behavioral stand-in")

    deck.stub_v("kcv", sn("R39", 1), gnd, settings.kcv,
                reason="CV at normalled jack boundary from keyboard DAC")
    deck.stub_v("range", sn("U11", 5), gnd, settings.range_cv,
                reason="held RANGE CV, U10.5")
    deck.directive("* Stub: ideal portamento-off through connection on omitted bender board")
    deck.directive(f"Eport {sn('P73', 1)} {gnd} {sn('P18', 1)} {gnd} 1")
    deck.directive("* Stub: off-board VCO MOD stage, gain -2/3 around +5V, no grip modulation")
    deck.directive(f"Bmod {sn('P72', 1)} {gnd} V=V(+5V,{gnd})-"
                   f"2/3*(V({sn('P13', 1)},{gnd})-V(+5V,{gnd}))")

    # Contacts on the triangle pitch-modulation position of S2 and on SW4.
    for label, ref, common, contact in (
        ("s2_triangle", "S2", 10, 9),
        ("sw4_pwm", "SW4", 3, {"lfo": 1, "man": 2, "env": 4}[settings.pwm_mode]),
    ):
        deck.stub_v(label, cn(ref, common), cn(ref, contact), 0, reason="closed selector contact")

    for label, node, level, stepped, low in (
        ("lfo", sn("P10", 1), settings.lfo, settings.lfo_step, 3.5),
        ("env", sn("P85", 1), settings.env, settings.env_step, 5),
    ):
        if stepped:
            deck.stub_pwl(label, node, gnd, [(0, low), (.016, low), (.018, level)],
                          reason="external stimulus through actual XML PWM network")
        else:
            deck.stub_v(label, node, gnd, level, reason="fixture level from neighboring node")
    if settings.sync:
        mode, when = settings.sync
        pin = {"hard": 6, "soft": 9}[mode]
        deck.stub_pwl(mode, sn("U13", pin), gnd,
                      [(0, 0), (when, 0), (when + .2e-6, 2),
                       (when + 2e-6, 2), (when + 2.2e-6, 0)],
                      reason="direct pulse at model sync input for behavioral test")
    return deck


def simulate(board, name, settings, *, stop=.036, step=1e-6, broken=False, only=None):
    deck = board_deck(board, settings, name, broken=broken)
    path = deck.write(WORK / f"{name}.cir")
    traces = {
        key: board.net_of(ref, pin, "synth") for key, (ref, pin) in {
            "kcv_in": ("R39", 1), "kcv": ("P73", 1), "range": ("U11", 7),
            "mod_send": ("P13", 1), "mod_return": ("P72", 1), "sum": ("U12", 7),
            "pin15": ("U13", 15), "pwm": ("U13", 5), "cf": ("U13", 11),
            "pulse_pin": ("U13", 4), "pulse": ("Q24", 2), "saw": ("U13", 8),
            "tri": ("U13", 10), "saw_mix": ("P66", 1), "pulse_mix": ("P67", 1),
            "pw_base": ("Q25", 3),
        }.items()
    }
    vectors = {key: f"v({node})" for key, node in traces.items()} | {"cv_current": "i(v.xu13.vcv)"}
    if only:
        vectors = {key: vectors[key] for key in only}
    w = ngrun.run(path, tran=(step, stop), vectors=vectors.values(), timeout=12, work_dir=WORK)
    return w.time, {key: w[vector] for key, vector in vectors.items()}


def frequency(wave, start=None, stop=None):
    t, y = wave
    f = meas.frequency(t, y["saw"], level=SAW_LEVEL,
                       start=t[-1]/2 if start is None else start, stop=stop)
    if f is None:
        raise ValueError("fewer than two settled saw crossings")
    return f


def mean(wave, key, start=None, stop=None):
    t, y = wave
    return meas.stats(t, y[key], t[-1]/2 if start is None else start, stop).mean


def duty(wave, key, level, start=None, stop=None):
    t, y = wave
    start = t[-1]/2 if start is None else start
    edges = meas.crossings(t, y["saw"], level=SAW_LEVEL, edge="rising", start=start, stop=stop)
    if len(edges) < 2:
        raise ValueError("fewer than two saw crossings for duty measurement")
    start, stop = edges[0], edges[-1]
    crossings = meas.crossings(t, y[key], level=level, start=start, stop=stop)
    times = np.concatenate(([start], crossings, [stop]))
    midpoints = (times[:-1] + times[1:]) / 2
    return float(np.diff(times)[np.interp(midpoints, t, y[key]) > level].sum() / (stop - start))


def trim(label, target, evaluate, *, tolerance):
    """Adjust a physical potentiometer only. Return the nearest end if out of travel."""
    low, high = 0., 1.
    ylow, yhigh = evaluate(low), evaluate(high)
    if abs(target - ylow) <= tolerance:
        return low, ylow
    if abs(target - yhigh) <= tolerance:
        return high, yhigh
    if (target - ylow) * (target - yhigh) > 0:
        return (low, ylow) if abs(target - ylow) < abs(target - yhigh) else (high, yhigh)
    for _ in range(14):
        # Most scales are close to linear in this observable.
        x = low + (high - low) * (target - ylow) / (yhigh - ylow)
        y = evaluate(x)
        if abs(y - target) <= tolerance:
            return x, y
        if (target - ylow) * (target - y) <= 0:
            high, yhigh = x, y
        else:
            low, ylow = x, y
    print(f"{label}: trimmer search ended at {x:.7g}, measured {y:.7g}")
    return x, y


def cents(freq, target):
    return 1200 * log2(freq / target)


def write_results(rows):
    header = ("Проверка", "Сверка", "Измерено", "Критерий", "Статус")
    with (HERE / "results/vco.csv").open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(header)
        writer.writerows(rows)
    md = ["# SH-101 VCO · ngspice", "", "| " + " | ".join(header) + " |",
          "|---|---|---|---|---|"]
    md.extend("| " + " | ".join(row) + " |" for row in rows)
    (HERE / "results/vco.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def main():
    board = Board.load()
    validate(board)
    for directory in (WORK, HERE / "results", HERE / "plots"):
        directory.mkdir(exist_ok=True)
    rows = []

    def check(name, kind, observed, criterion, passed=None):
        status = "измерено" if passed is None else "прошла" if passed else "расхождение"
        rows.append((name, kind, observed, criterion, status))
        print(f"{name} — {observed} [{status}]", flush=True)

    roland = "по цифре Roland"
    numeric = "по ожидаемому закону"
    qualitative = "качественно"
    magnitude = "порядок величины"

    # Compare pin-15 currents for the two Roland test-mode combinations, with
    # the same trim positions and settled control voltages in both simulations.
    def test_mode_current(x, kcv, range_cv, label):
        wave = simulate(board, f"{label}_{x:.6f}",
                        Settings(kcv=kcv, range_cv=range_cv, range_width=x),
                        stop=.008, step=8e-6, only=("cv_current",))
        return mean(wave, "cv_current")

    ud = test_mode_current(.5, 4.75, 0, "test_ud")
    rw, up = trim("VR5", ud, lambda x: test_mode_current(x, 0, 4.75, "test_up"),
                  tolerance=2e-9)
    base = Settings(range_width=rw)

    def width_log_ratio(x):
        f3, f5 = (frequency(simulate(board, f"width_{name}_{x:.6f}",
                                     replace(base, width=x, kcv=key), only=("saw",)))
                  for name, key in (("f3", F3), ("f5", F5)))
        return log2(f5 / f3)

    width, _ = trim("VR6", 2., width_log_ratio, tolerance=.00025)
    base = replace(base, width=width)

    def pitch_error(x):
        f = frequency(simulate(board, f"tune_{x:.6f}", replace(base, tune=x),
                               stop=.022, only=("saw",)))
        return cents(f, REFERENCE)

    tune, _ = trim("VR7", 0., pitch_error, tolerance=.25)
    base = replace(base, tune=tune)

    def width_duty(x):
        w = simulate(board, f"pw_trim_{x:.6f}", replace(base, pw_trim=x),
                     stop=.022, only=("saw", "pulse"))
        return duty(w, "pulse", 5)

    pw, _ = trim("VR4", .5, width_duty, tolerance=.0008)
    base = replace(base, pw_trim=pw)
    check("Положения VR-5 / VR-6 / VR-7 / VR-4", qualitative,
          " / ".join(f"{x:.4f}" for x in (rw, width, tune, pw)),
          "доля сопротивления между выводами 1 и 2")

    nominal = simulate(board, "a4_8ft", base)
    fa = frequency(nominal)
    check("A4, 8′, M, VR-9 в центре", roland, f"{fa:.3f} Гц",
          "442 Гц ±1 цент в стенде", abs(cents(fa, REFERENCE)) <= 1)
    ud_wave = simulate(board, "test_ud_final", replace(base, kcv=4.75, range_cv=0))
    up_wave = simulate(board, "test_up_final", replace(base, kcv=0, range_cv=4.75))
    f_ud, f_up = frequency(ud_wave), frequency(up_wave)
    check("Тест Roland U&D / UP", roland,
          f"{f_ud:.3f} / {f_up:.3f} Гц, ΔI15 {(up-ud)*1e6:+.4f} мкА",
          "обе частоты 442 Гц ±2 цента в стенде",
          max(abs(cents(f, REFERENCE)) for f in (f_ud, f_up)) <= 2)

    for name, key, semitones in (("F3", F3, -16), ("F5", F5, 8)):
        f = frequency(simulate(board, name.lower(), replace(base, kcv=key), only=("saw",)))
        expected = REFERENCE * 2**(semitones/12)
        check(f"VR-6, {name}", roland, f"{f:.3f} Гц, {cents(f, expected):+.2f} цента",
              f"{expected:.3f} Гц ±2 цента в стенде", abs(cents(f, expected)) <= 2)

    cv = np.linspace(F3, F3 + log2(10), 9)
    sweep_hz, sweep_current = [], []
    for idx, key in enumerate(cv):
        wave = simulate(board, f"decade_{idx}", replace(base, kcv=key),
                        only=("saw", "cv_current"))
        sweep_hz.append(frequency(wave))
        sweep_current.append(mean(wave, "cv_current"))
    slope, offset = np.polyfit(cv, np.log2(sweep_hz), 1)
    residual = max(abs(np.log2(sweep_hz) - (slope*cv + offset))) * 1200
    ratio = sweep_hz[-1] / sweep_hz[0]
    check("KCV, декада частот", numeric,
          f"{sweep_hz[0]:.2f} → {sweep_hz[-1]:.2f} Гц, ×{ratio:.5f}, "
          f"{slope:.6f} окт/В, остаток {residual:.2f} цента",
          "1 окт/В ±0.003, остаток ≤2 центов",
          abs(slope-1) <= .003 and residual <= 2)
    key_gain = (sweep_current[-1] - sweep_current[0]) * 1e6 / (cv[-1]-cv[0])
    check("KCV → U4B → P73 → R104 → pin 15", qualitative,
          f"P73 {mean(nominal, 'kcv'):.5f} В, pin 15 {mean(nominal, 'pin15'):.6f} В, "
          f"I15 {mean(nominal, 'cv_current')*1e6:.3f} мкА, {key_gain:+.4f} мкА/В",
          "положительный уклон 10 мкА/В ±0.05", abs(key_gain-10) <= .05)

    for rng, feet in enumerate((16, 8, 4, 2), start=1):
        wave = nominal
        if rng != 2:
            # Resolve comparator transitions more finely at the fastest octave.
            timing = {"stop": .025, "step": .5e-6} if feet == 2 else {}
            wave = simulate(board, f"range_{feet}ft", replace(base, range_cv=rng),
                            only=("saw", "range", "cv_current"), **timing)
        f = frequency(wave)
        expected = REFERENCE * 2**(rng-2)
        check(f"Range {feet}′", roland,
              f"U11.7 {mean(wave, 'range'):.4f} В, I15 {mean(wave, 'cv_current')*1e6:.3f} мкА, {f:.3f} Гц",
              f"{rng} В, {expected:.3f} Гц ±3 цента в стенде", abs(cents(f, expected)) <= 3)

    for x, target in ((0, -50), (1, 50)):
        wave = simulate(board, f"panel_tune_{x}", replace(base, panel_tune=x),
                        only=("saw", "sum", "cv_current"))
        delta = cents(frequency(wave), fa)
        shift = (mean(wave, "cv_current") - mean(nominal, "cv_current")) * 1e6
        check(f"TUNE VR-9, упор {x}", roland,
              f"{delta:+.2f} цента, ΔI15 {shift:+.3f} мкА",
              f"{target:+d} центов ±5 у упора", abs(delta-target) <= 5)

    for label, field, level in (("U13.4", "pulse_pin", 6), ("P58", "pulse", 5)):
        value = duty(nominal, field, level)
        check(f"PWM минимум MAN, {label}", roland,
              f"высокая полка {value:.2%}, pin 5 {mean(nominal, 'pwm'):.3f} В",
              "50 % ±1 п. п.", abs(value-.5) <= .01)
    manual = simulate(board, "manual_pwm_max", replace(base, pwm_depth=1))
    middle = simulate(board, "manual_pwm_middle", replace(base, pwm_depth=.5),
                      only=("saw", "pulse", "pwm"))
    min_duty = duty(manual, "pulse", 5)
    middle_duty = duty(middle, "pulse", 5)
    check("PWM середина MAN, P58", qualitative,
          f"{middle_duty:.2%}, pin 5 {mean(middle, 'pwm'):.3f} В",
          "между двумя упорами", min_duty < middle_duty < duty(nominal, "pulse", 5))
    check("PWM максимум MAN, P58", roland,
          f"{min_duty:.2%}, pin 5 {mean(manual, 'pwm'):.3f} В",
          "0 % (≤1 п. п. в стенде)", min_duty <= .01)

    for mode, high in (("lfo", 6.5), ("env", 9.9)):
        settings = replace(base, pwm_mode=mode, pwm_depth=1,
                           **{mode: high, f"{mode}_step": True})
        wave = simulate(board, f"pwm_{mode}", settings, stop=.052)
        windows = ((.003, .016), (.038, .052))
        d0, d1 = (duty(wave, "pulse", 5, a, b) for a, b in windows)
        p0, p1 = (mean(wave, "pwm", a, b) for a, b in windows)
        i0, i1 = (mean(wave, "cv_current", a, b) for a, b in windows)
        f0, f1 = (frequency(wave, a, b) for a, b in windows)
        drift = cents(f1, f0)
        check(f"PWM от {mode.upper()} → pin 5 и контроль pin 15", qualitative,
              f"pin 5 {p0:.3f} → {p1:.3f} В, P58 {d0:.2%} → {d1:.2%}, "
              f"ΔI15 {(i1-i0)*1e6:+.4f} мкА, Δf {drift:+.2f} цента",
              "ширина уменьшается, |ΔI15| ≤0.01 мкА, |Δf| ≤2 центов",
              p1 > p0 and d1 < d0 and abs(i1-i0) <= 1e-8 and abs(drift) <= 2)

    wave = simulate(board, "pitch_lfo", replace(base, pitch_mod=1, lfo=6.5, lfo_step=True), stop=.055)
    windows = ((.002, .016), (.040, .055))
    f0, f1 = (frequency(wave, a, b) for a, b in windows)
    mod0, mod1 = (mean(wave, "mod_return", a, b) for a, b in windows)
    sum0, sum1 = (mean(wave, "sum", a, b) for a, b in windows)
    i0, i1 = (mean(wave, "cv_current", a, b) for a, b in windows)
    check("LFO высоты → P72 → U12B → R103 → pin 15", qualitative,
          f"P72 {mod0:.3f} → {mod1:.3f} В, U12.7 {sum0:.3f} → {sum1:.3f} В, "
          f"ΔI15 {(i1-i0)*1e6:+.3f} мкА, {f0:.2f} → {f1:.2f} Гц",
          "P72 падает, I15 и частота растут",
          mod1 < mod0 and i1 > i0 and f1 > f0)

    t, y = nominal
    for label, field in (("U13.10", "tri"), ("U13.8 / P57", "saw"), ("U13.4", "pulse_pin"),
                         ("Q24.2 / P58", "pulse"), ("RV14.2 / P66", "saw_mix"),
                         ("RV13.2 / P67", "pulse_mix"), ("U13.11 / C41", "cf")):
        s = meas.stats(t, y[field], t[-1]/2)
        check(label, magnitude, f"{s.minimum:.3f}…{s.peak:.3f} В, {s.peak_to_peak:.3f} Вpp",
              "уровни модели и обвязки при A4, 8′, движки микшера в середине")

    sync_time = meas.crossings(t, y["cf"], 1., edge="rising", start=.006)[0]
    for mode in ("hard", "soft"):
        wave = simulate(board, f"sync_{mode}", replace(base, sync=(mode, sync_time)),
                        stop=.012, only=("cf",))
        st, sy = wave
        before, during, after = (meas.at(st, sy["cf"], sync_time+offset)
                                 for offset in (-2e-6, 1.8e-6, 26e-6))
        passed = during < .02 < after if mode == "hard" else (
            abs(during-before) < .03 and after < during-.025)
        criterion = "Cf сбрасывается и заряжается снова" if mode == "hard" else (
            "напряжение Cf непрерывно, наклон меняется")
        check(f"{mode} sync на модели", qualitative,
              f"Cf {before:.4f} → {during:.4f} → {after:.4f} В", criterion, passed)

    broken_waves = [simulate(board, f"broken_r104_{delta}", replace(base, kcv=A4+delta), broken=True,
                             stop=.13, step=10e-6, only=("cv_current", "saw"))
                    for delta in (0, 1)]
    delta = (mean(broken_waves[1], "cv_current") - mean(broken_waves[0], "cv_current")) * 1e6
    broken_cents = cents(frequency(broken_waves[1]), frequency(broken_waves[0]))
    check("Отрицательный контроль, обрыв R104", qualitative,
          f"ΔI15 {delta:+.5f} мкА, Δf {broken_cents:+.2f} цента на +1 В KCV",
          "проверка 1 В/окт должна провалиться, |Δf| ≤2 центов",
          abs(delta) <= .05 and abs(broken_cents) <= 2)

    write_results(rows)
    plots = HERE / "plots"
    curves = {label: meas.window(t*1e3, y[field], 20, 28) for label, field in (
        ("Пила P57", "saw"), ("Треугольник U13.10", "tri"), ("Импульс P58", "pulse"))}
    plot.chart(plots / "vco.svg", curves, title="SH-101 VCO · A4, 8′", xlabel="Время, мс", ylabel="В")
    plot.chart(plots / "tracking.svg", {"ngspice": (cv, sweep_hz),
                                     "442 Гц · 2^(KCV − 2.75)": (cv, REFERENCE * 2**(cv-A4))},
               title="Высота VCO на декаде частот", xlabel="KCV, В", ylabel="Частота, Гц", yscale="log")
    curves = {}
    for label, (pt, py) in (("MAN, минимум", nominal), ("MAN, максимум", manual)):
        edge = meas.crossings(pt, py["saw"], SAW_LEVEL, edge="rising", start=.020)[0]
        tx, pulse = meas.window(pt, py["pulse"], edge, edge+.005)
        curves[label] = ((tx-edge)*1e3, pulse)
    plot.chart(plots / "pwm.svg", curves, title="PWM на P58 · упоры MAN", xlabel="Время, мс", ylabel="В")
    return int(any(row[-1] == "расхождение" for row in rows))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as error:
        if isinstance(error.code, int):
            raise
        print(error.code, file=sys.stderr)
        sys.exit(2)
    except (OSError, ValueError, KeyError, IndexError, ET.ParseError, RuntimeError) as error:
        print(f"VCO: проверка не выполнена: {error}", file=sys.stderr)
        sys.exit(2)
