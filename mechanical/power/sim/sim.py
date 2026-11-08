#!/usr/bin/env python3
"""ngspice driver for the SH-101 power / 1U board (task 2).

Public interface:
    run(name: str, params: dict) -> dict[str, float]

``name`` is one of psu, portamento, vco_mod, audio.  Circuit templates live
in ``circuits/`` and use ``{{NAME}}`` placeholders; component values come from
``../values.json``.  Each run writes its scratch netlist, log and data into
``work/`` (not committed).
"""
from __future__ import annotations

import json
import math
import pathlib
import re
import shutil
import subprocess
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
CIRCUITS = HERE / "circuits"
MODELS = HERE / "models"
WORK = HERE / "work"
NGSPICE = "/opt/homebrew/bin/ngspice"

# AUTO portamento: the gate edge charges C11 and turns the JFET on for a
# few ms.  The CV step is placed after that transient so the test models a
# legato note (gate already high) rather than a staccato key press, which
# the real circuit deliberately does not glide.
AUTO_CV_DELAY = 10e-3
JFET_MODELS = ("2SK208_GR_MIN", "2SK208_GR_TYP", "2SK208_GR_MAX")

_PLACEHOLDER = re.compile(r"\{\{([A-Z0-9_]+)\}\}")


def values() -> dict:
    """Return mechanical/power/values.json."""
    return json.loads((ROOT / "values.json").read_text())


def _fmt(value) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, str):
        return value
    return f"{float(value):.12g}"


def _read_dat(path: pathlib.Path):
    """Read an ngspice wrdata file (interleaved time/value pairs)."""
    rows = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append([float(x) for x in line.split()])
    if not rows:
        raise RuntimeError(f"empty ngspice data file: {path}")
    ncols = len(rows[0])
    if ncols < 2 or ncols % 2:
        raise RuntimeError(f"unexpected ngspice data shape {ncols} in {path}")
    nvec = ncols // 2
    time = [row[0] for row in rows]
    vectors = [[row[2 * i + 1] for row in rows] for i in range(nvec)]
    return time, vectors


def _mean(seq):
    return sum(seq) / len(seq) if seq else 0.0


def _cv_step_time(name: str, params: dict) -> float:
    """Time of the CV step used by the portamento metric."""
    if name != "portamento":
        return 0.0
    gate = params.get("gate")
    if gate:
        t_edge = min(float(t) for t, v in gate if float(v) > 2.5) / 1000.0
    else:
        t_edge = 1e-3
    return t_edge + (AUTO_CV_DELAY if params.get("mode", "on") == "auto" else 0.0)


def _render(name: str, params: dict):
    """Build a netlist and its control block for one simulation."""
    env = values()
    env.update({k: v for k, v in params.items() if k not in ("gate", "short", "ptc", "tvs")})

    if name == "psu":
        vin = float(params.get("vin", 12.0))
        ip = float(params.get("ip", 0.0))  # mA
        im = float(params.get("im", 0.0))  # mA
        env["VIN"] = vin
        env["IP"] = ip
        env["IM"] = im
        env["RLP"] = 17.5 / (ip / 1000.0) if ip > 0 else 1e12
        env["RLM"] = 10.0 / (im / 1000.0) if im > 0 else 1e12
        short = params.get("short")
        env["SHORT_P"] = 1 if short == "u_pos" else 0
        env["SHORT_M"] = 1 if short == "u_neg" else 0
        env["SHORT_9"] = 1 if short == "u_9" else 0
        if not params.get("ptc", True):
            for key in ("PTC_RAW_P", "PTC_RAW_M", "PTC_9"):
                env[f"{key}_RMIN"] = 0.001
                env[f"{key}_RHOT"] = 0.001
        if not params.get("tvs", True):
            env["TVS_P_VBR"] = 1000.0
            env["TVS_M_VBR"] = 1000.0
        if not params.get("preload", True):
            env["R_PRELOAD"] = 1e12
        control = (
            "tran 10u 100m\n"
            f"wrdata {{DAT}} v(rawp_p) v(rawm_m) v(v9) v(v15) v(v24) v(vmraw) v(rawp)"
        )

    elif name == "portamento":
        mode = params.get("mode", "on")
        model = params.get("model", "2SK208_GR_TYP")
        if model not in JFET_MODELS:
            raise ValueError(f"unknown JFET model: {model!r}")
        cv = float(params.get("cv", 0.4))
        porta_off = int(params.get("porta_off", 0))
        gate = params.get("gate")
        if gate:
            t_edge = min(float(t) for t, v in gate if float(v) > 2.5) / 1000.0
            pts = " ".join(f"{float(t) / 1000.0:.12g} {_fmt(v)}" for t, v in gate)
            gate_pwl = f"PWL({pts})"
        else:
            t_edge = 1e-3
            gate_pwl = "0"
        t_cv = t_edge + (AUTO_CV_DELAY if mode == "auto" else 0.0)
        env["JFET_MODEL"] = model
        env["CV_PWL"] = f"PWL(0 0 {t_cv:.12g} 0 {t_cv + 1e-6:.12g} {_fmt(cv)})"
        env["GATE_PWL"] = gate_pwl
        env["PORTA_OFF_V"] = 5.0 if porta_off else 0.0
        env["S3_OFF"] = 5.0 if mode == "off" else 0.0
        env["S3_ON"] = 5.0 if mode == "on" else 0.0
        env["S3_AUTO"] = 5.0 if mode == "auto" else 0.0
        control = "tran 50u 5\nwrdata {DAT} v(out) v(op_plus) v(gate) v(b5)"

    elif name == "vco_mod":
        env["V13"] = float(params.get("v13", 5.0))
        control = "tran 10u 1m\nwrdata {DAT} v(v72)"

    elif name == "audio":
        vca = float(params.get("vca", 5.0))
        amp = float(params.get("ac", 0.0))
        volume = float(params.get("volume", 1.0))
        power_step = bool(params.get("power_step", False))
        rvol = float(env["R_VOLUME"])
        env["RTOP"] = max(1e-3, rvol * (1.0 - volume))
        env["RBOT"] = max(1e-3, rvol * volume)
        env["VCA"] = vca
        env["AMP"] = amp
        if power_step:
            env["AUDIO_SOURCE"] = (
                f"Vvca vca 0 PWL(0 0 1m 0 1.001m {_fmt(vca)})"
            )
            env["AUDIO_MUTE"] = (
                "Vmute ctrl 0 PWL(0 5 100m 5)\nSmute out 0 ctrl 0 SWM"
            )
            control = "tran 10u 100m\nwrdata {DAT} v(out)"
        else:
            env["AUDIO_SOURCE"] = (
                f"Vvca vca 0 DC {_fmt(vca)} SIN({_fmt(vca)} {_fmt(amp)} 1k)"
            )
            env["AUDIO_MUTE"] = "Vmute ctrl 0 0\nSmute out 0 ctrl 0 SWM"
            if amp > 0:
                control = "tran 10u 1\nwrdata {DAT} v(out)"
            else:
                control = "tran 20u 2\nwrdata {DAT} v(out)"

    else:
        raise ValueError(f"unknown simulation: {name!r}")

    template = (CIRCUITS / f"{name}.cir").read_text()

    def repl(match):
        key = match.group(1)
        if key == "CONTROL":
            return match.group(0)
        if key not in env:
            raise KeyError(f"no value for {{{{{key}}}}} in {name}.cir")
        return _fmt(env[key])

    netlist = _PLACEHOLDER.sub(repl, template)
    # Resolve placeholders inside generated blocks (none currently nest).
    for _ in range(4):
        expanded = _PLACEHOLDER.sub(repl, netlist)
        if expanded == netlist:
            break
        netlist = expanded

    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix=f"{name}_", dir=str(WORK)))
    if name == "portamento":
        shutil.copy(MODELS / "2sk208.lib", tmpdir / "2sk208.lib")
    dat = tmpdir / "c.dat"
    control = (
        ".control\nset filetype=ascii\n"
        + control.replace("{DAT}", str(dat))
        + "\nquit\n.endc"
    )
    netlist = netlist.replace("{{CONTROL}}", control)
    if "{{" in netlist:
        missing = _PLACEHOLDER.findall(netlist)
        raise KeyError(f"unresolved placeholders in {name}.cir: {missing}")
    cir = tmpdir / "c.cir"
    cir.write_text(netlist)
    return tmpdir, cir, dat


def _metrics(name: str, params: dict, time, vectors):
    if name == "psu":
        vp, vm, v9 = vectors[0], vectors[1], vectors[2]
        steady = [i for i, t in enumerate(time) if 0.02 <= t <= 0.09]
        if not steady:
            steady = list(range(len(time)))
        after_start = [i for i, t in enumerate(time) if t >= 0.001]
        if not after_start:
            after_start = list(range(len(time)))
        return {
            "vp": _mean([vp[i] for i in steady]),
            "vm": _mean([vm[i] for i in steady]),
            "v9": _mean([v9[i] for i in steady]),
            "vp_max": max(vp[i] for i in after_start),
            "vm_min": min(vm[i] for i in after_start),
            "v24": _mean([vectors[4][i] for i in steady]),
            "v24_max": max(vectors[4][i] for i in after_start),
            "vmraw_min": min(vectors[5][i] for i in after_start),
        }

    if name == "portamento":
        out = vectors[0]
        t_cv = _cv_step_time(name, params)
        before = [i for i, t in enumerate(time) if t < t_cv]
        idx0 = before[-1] if before else 0
        v0 = out[idx0]
        vf = out[-1]
        span = vf - v0
        if abs(span) < 1e-9:
            tau = 0.0
        else:
            target = v0 + 0.632 * span
            crossing = [i for i in range(idx0 + 1, len(out)) if out[i] >= target]
            if crossing:
                tau = (time[crossing[0]] - t_cv) * 1e3
            else:
                tau = (time[-1] - t_cv) * 1e3
        return {
            "tau_ms": tau,
            "glide_on_gate_edge": bool(tau > 5.0),
            "vout_end": vf,
        }

    if name == "vco_mod":
        return {"v72": vectors[0][-1]}

    if name == "audio":
        out = vectors[0]
        if params.get("power_step"):
            return {"vout_peak": max(abs(v) for v in out)}
        if float(params.get("ac", 0.0)) > 0:
            late = [v for t, v in zip(time, out) if t > time[-1] - 0.002]
            return {
                "vout_ac": (max(late) - min(late)) / 2.0,
                "vout_dc": _mean(late),
            }
        return {"vout_dc": out[-1], "vout_ac": 0.0}

    raise ValueError(f"unknown simulation: {name!r}")


def run(name: str, params: dict) -> dict:
    """Run one ngspice simulation and return its named metrics."""
    params = dict(params or {})
    WORK.mkdir(parents=True, exist_ok=True)
    tmpdir, cir, dat = _render(name, params)
    log = tmpdir / "c.log"
    try:
        with open(log, "w") as fh:
            proc = subprocess.run(
                [NGSPICE, "-b", str(cir)],
                stdout=fh,
                stderr=subprocess.STDOUT,
                timeout=180,
                check=False,
            )
        if proc.returncode != 0 or not dat.exists():
            tail = "\n".join(log.read_text(errors="replace").splitlines()[-25:])
            raise RuntimeError(f"ngspice failed for {name}:\n{tail}")
        time, vectors = _read_dat(dat)
        return _metrics(name, params, time, vectors)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
