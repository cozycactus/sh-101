#!/usr/bin/env python3
"""Run the actual SH-101 power/1U circuits with ngspice batch.

Component values: ../values.json. Device model manifest: ../parts.json.
GATE sample times and cv_step_ms are in milliseconds, independently specified.
A model/measurement failure raises; it is never represented by a passing zero.
"""
from __future__ import annotations

import json
import math
import pathlib
import re
import shutil
import subprocess
import tempfile

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
CIRCUITS = HERE / "circuits"
MODELS = HERE / "models"
WORK = HERE / "work"
NGSPICE = "/opt/homebrew/bin/ngspice"
JFET_MODELS = ("2SK208_GR_MIN", "2SK208_GR_TYP", "2SK208_GR_MAX")
_PLACEHOLDER = re.compile(r"\{\{([A-Z0-9_]+)\}\}")


class MeasurementError(RuntimeError):
    """The simulated waveform does not contain the expected physical response."""


def values() -> dict:
    return json.loads((ROOT / "values.json").read_text())


def _fmt(value) -> str:
    if isinstance(value, str):
        return value
    return f"{float(value):.12g}"


def _pwl(points):
    if not points or any(b[0] < a[0] for a, b in zip(points, points[1:])):
        raise ValueError("PWL samples must have increasing time")
    return "PWL(" + " ".join(f"{_fmt(t)} {_fmt(v)}" for t, v in points) + ")"


def _cv_step_time(params: dict) -> float:
    return float(params.get("cv_step_ms", 1.0)) / 1000.0


def _model_files(name):
    parts = json.loads((ROOT / "parts.json").read_text())
    devices = {
        "psu": ("LM317", "UA78L15ACLP", "TPS7A3001DGNR"),
        "portamento": ("2SK208-GR", "TL074CN"),
        "vco_mod": ("TL074CN",),
        "vcf_in": ("TL074CN",),
        "audio": ("TL074CN",),
    }[name]
    files = [parts[part]["simulation_model"]["file"] for part in devices]
    if name in ("audio", "portamento"):
        files.append("roland.lib")
    return files


def _render(name: str, params: dict):
    env = values()
    # Component variations for feedback/LC sensitivity checks; not target voltages.
    env.update(params.get("components", {}))
    if name == "psu":
        env["VIN"] = float(params.get("vin", 12.0))
        env["R_FUSE_M"] = json.loads((ROOT / "parts.json").read_text())["37202000411"]["cold_r_ohm"]
        ip, im = float(params.get("ip", 0)), float(params.get("im", 0))
        env["RLP"] = 17.5 / (ip / 1000) if ip > 0 else 1e12
        env["RLM"] = 10.0 / (im / 1000) if im > 0 else 1e12
        for rail, failure in (("P", "u_pos"), ("M", "u_neg"), ("9", "u_9")):
            env["SHORT_" + rail] = int(params.get("short") == failure)
        env["R_RAW_TRIM_EFFECTIVE"] = max(
            1e-6, env["R_RAW_TRIM"] * env["RAW_TRIM_FRACTION"]
        )
        if not params.get("ptc", True):
            for key in ("PTC_IN", "PTC_RAW_P", "PTC_RAW_M", "PTC_9"):
                env[key + "_RMIN"] = env[key + "_RHOT"] = 0.001
        if not params.get("tvs", True):
            env["TVS_P_VBR"] = env["TVS_M_VBR"] = env["TVS_9_VBR"] = 1000
        if not params.get("preload", True):
            env["R_PRELOAD"] = 1e12
        control = (
            "tran 20u 500m\nwrdata {DAT} "
            "v(rawp_p) v(rawm_m) v(v9) v(v15) v(v24) v(vmraw) "
            "i(Vfaultp) i(Vfaultm) i(Vfault9) "
            "i(Vmi1) i(Vmi2) i(Vmo1) i(Vmo2) i(Vadapter) "
            "i(Vup_in) i(Vum_in) i(Vu9_in) i(Vu15_in) "
            "v(p_lc) v(m_lc) v(p12s) v(up_out,adjp) v(u9_out,adj9) "
            "v(m1_f,mi1) v(m2_f,mi2) v(v9in)"
        )
    elif name == "portamento":
        mode = params.get("mode", "on")
        model = params.get("model", "2SK208_GR_TYP")
        if model not in JFET_MODELS or mode not in ("off", "on", "auto"):
            raise ValueError("unknown JFET model or S3 mode")
        tcv, cv = _cv_step_time(params), float(params.get("cv", 0.4))
        initial = float(params.get("cv_initial", 0))
        env["JFET_MODEL"] = model
        env["CV_PWL"] = _pwl([(0, initial), (tcv, initial), (tcv + 1e-6, cv)])
        gate = params.get("gate", [(0, 0)])
        env["GATE_PWL"] = _pwl([(t / 1000, v) for t, v in gate])
        env["PORTA_OFF_V"] = 5.0 if params.get("porta_off", 0) else 0.0
        for switch in ("off", "on", "auto"):
            env["S3_" + switch.upper()] = 5 if mode == switch else 0
        # Physical open-circuit mutation of the R15/C11 branch for sensitivity.
        env["AUTO_C11"] = "" if params.get("disconnect_auto_edge") else "C11 n1 nauto {{C11}}"
        control = "tran 1m 7\nwrdata {DAT} v(out) v(op_plus) v(gate) v(b5) v(gsig) v(c4)"
    elif name == "vco_mod":
        env["V13"] = float(params.get("v13", 5))
        control = "tran 10u 2m\nwrdata {DAT} v(v72)"
    elif name == "vcf_in":
        # No plug: the jack's switch ties the tip to GND. With a plug: a low-impedance CV source.
        if params.get("vcv") is None:
            env["VCF_JACK"] = "Rswitch tip 0 0.05"
        else:
            env["VCF_JACK"] = f"Vcv tip 0 {_fmt(params['vcv'])}"
        control = "tran 10u 2m\nwrdata {DAT} v(v70) v(plus) v(minus)"
    elif name == "audio":
        vca, amp = float(params.get("vca", 5)), float(params.get("ac", 0))
        vol = float(params.get("volume", 1))
        if not 0 <= vol <= 1:
            raise ValueError("volume must be between 0 and 1")
        env["RTOP"] = max(1e-3, env["R_VOLUME"] * (1 - vol))
        env["RBOT"] = max(1e-3, env["R_VOLUME"] * vol)
        # Physical removal of TR7 for the otherwise identical mute comparison.
        env["AUDIO_TR7"] = "" if params.get("remove_tr7") else "Q7 n3 b7 0 Q2SC1815"
        tr7_current = "" if params.get("remove_tr7") else "@q7[ic]"
        if params.get("power_step"):
            # All supplies and the +5V VCA bias actually start from zero.
            # Their relative timing is an explicit bench assumption, not a mute control.
            rise = float(params.get("power_rise_ms", 1)) / 1000
            sources = []
            for source, node, target in (("Vp", "p15", 15), ("Vm", "m10", -10),
                                         ("V9", "p9", 9), ("V5m", "m5", -5),
                                         ("Vbot", "bot", 5), ("Vvca", "vca", vca)):
                if params.get("prepowered_opamp") and node in ("p15", "m10"):
                    sources.append(f"{source} {node} 0 {target}")
                else:
                    sources.append(f"{source} {node} 0 " + _pwl([(0, 0), (.01, 0), (.01 + rise, target)]))
            env["AUDIO_SOURCES"] = "\n".join(sources)
            control = "tran 100u 12 0 100u\nwrdata {DAT} v(out) v(b7) v(timing) v(hold) v(p9) " + tr7_current
        else:
            env["AUDIO_SOURCES"] = (
                f"Vvca vca 0 DC {_fmt(vca)} SIN({_fmt(vca)} {_fmt(amp)} 1k)\n"
                "Vbot bot 0 5\nVp p15 0 15\nVm m10 0 -10\nV9 p9 0 9\nVm5 m5 0 -5"
            )
            control = "tran 10u 1\nwrdata {DAT} v(out) v(b7) v(timing) v(hold) v(p9) " + tr7_current
    else:
        raise ValueError(f"unknown simulation: {name!r}")

    template = (CIRCUITS / f"{name}.cir").read_text()
    for _ in range(4):
        template = _PLACEHOLDER.sub(
            lambda m: m[0] if m[1] == "CONTROL" else _fmt(env[m[1]]), template
        )
    WORK.mkdir(parents=True, exist_ok=True)
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix=f"{name}_", dir=WORK))
    try:
        for filename in _model_files(name):
            shutil.copy(MODELS / filename, tmpdir / filename)
        # PSpice parsing for the unmodified TI TPS7A30 E TABLE / VSWITCH syntax.
        (tmpdir / ".spiceinit").write_text("set ngbehavior=ps\n")
        dat = tmpdir / "c.dat"
        template = template.replace("{{CONTROL}}", ".control\nset numdgt=12\n" +
                                    control.replace("{DAT}", str(dat)) + "\nquit\n.endc")
        if "{{" in template:
            raise ValueError("unresolved netlist parameters")
        cir = tmpdir / "c.cir"
        cir.write_text(template)
        return tmpdir, cir, dat
    except Exception:
        shutil.rmtree(tmpdir)
        raise


def _metrics(name, params, time, vectors):
    if name == "psu":
        steady = (time >= .05) & (time <= .09)
        fault = time >= .101
        result = {key: float(np.mean(vectors[i][steady])) for i, key in
                  enumerate(("vp", "vm", "v9", "v15", "v24", "vmraw"))}
        result.update(vp_max=float(max(vectors[0])), vm_min=float(min(vectors[1])),
                      v9_max=float(max(vectors[2])), v24_max=float(max(vectors[4])),
                      vmraw_min=float(min(vectors[5])))
        for i, key in enumerate(("fault_p", "fault_m", "fault_9"), start=6):
            result[key + "_peak_a"] = float(max(abs(vectors[i])))
            result[key + "_end_a"] = float(vectors[i][-1])
        for i, key in enumerate(("m1_input", "m2_input", "m1_output", "m2_output",
                                 "adapter", "u_pos_input", "u_neg_input", "u_9_input", "u15_input"), start=9):
            result[key + "_a"] = float(np.mean(vectors[i][steady]))
            result[key + "_peak_a"] = float(max(abs(vectors[i])))
            result[key + "_fault_a"] = float(np.mean(vectors[i][fault]))
        result["p_lc"], result["m_lc"], result["p12s"] = (float(np.mean(vectors[i][steady])) for i in (18, 19, 20))
        result["v9in"] = float(np.mean(vectors[25][steady]))
        # Fuse F_M1 and F_M2 current is the module input current; drop measured across each fuse.
        result["fuse_m1_a"] = abs(result["m1_input_a"])
        result["fuse_m2_a"] = abs(result["m2_input_a"])
        result["fuse_m1_drop_v"] = float(np.mean(vectors[23][steady]))
        result["fuse_m2_drop_v"] = float(np.mean(vectors[24][steady]))
        # Regulator headroom (input minus output, in the direction of the rail).
        result["headroom_p_v"] = result["p_lc"] - float(np.mean(vectors[0][steady]))
        result["headroom_m_v"] = float(np.mean(vectors[1][steady])) - result["m_lc"]
        result["headroom_9_v"] = result["v9in"] - float(np.mean(vectors[2][steady]))
        result["lm317_raw_vref"] = float(np.mean(vectors[21][steady]))
        result["lm317_9_vref"] = float(np.mean(vectors[22][steady]))
        result["m1_overrated"] = result["m1_output_peak_a"] > values()["MODULE_RATED"]
        result["m2_overrated"] = result["m2_output_peak_a"] > values()["MODULE_RATED"]
        return result
    if name == "portamento":
        out, _, gate, b5, gsig, c4 = vectors
        tcv, cv = _cv_step_time(params), float(params.get("cv", .4))
        initial = float(out[np.searchsorted(time, tcv, side="left") - 1])
        final = float(out[-1])
        if not math.isfinite(final) or abs(final - cv) > .01:
            raise MeasurementError(f"CV never settled: requested {cv:.6g} V, output {final:.6g} V")
        if abs(cv - initial) < 1e-6:
            raise MeasurementError("no measurable CV step at the output")
        progress = (out - initial) / (cv - initial)
        crossing = np.flatnonzero((time >= tcv) & (progress >= 1 - math.exp(-1)))
        if not len(crossing):
            raise MeasurementError("CV did not cross 63.2% of the requested step")
        i = int(crossing[0])
        target = 1 - math.exp(-1)
        fraction = (target - progress[i - 1]) / (progress[i] - progress[i - 1])
        crossing_time = time[i - 1] + fraction * (time[i] - time[i - 1])
        tau_ms = float((crossing_time - tcv) * 1000)
        # Measure the actual differentiator response around GATE, independently
        # of the CV tau. A missing R15/C11 branch cannot satisfy this check.
        edge = np.flatnonzero((gsig[1:] > 2.5) & (gsig[:-1] <= 2.5)) + 1
        pulse = False
        gate_swing = 0.
        b5_peak = 0.
        if len(edge):
            te = time[edge[0]]
            pre = (time >= max(0, te - .0009)) & (time < te - .0001)
            window = (time >= te) & (time < te + .004)
            if np.any(pre) and np.any(window):
                gate_swing = float(max(gate[window]) - np.mean(gate[pre]))
                b5_peak = float(max(b5[window]))
                pulse = b5_peak > .5 and gate_swing > 1 and max(c4[window]) > 5
        return dict(tau_ms=tau_ms, vout_end=final,
                    gate_edge_response=bool(pulse), gate_swing_v=gate_swing,
                    tr5_base_peak_v=b5_peak,
                    glide_on_gate_edge=bool(pulse and abs(time[edge[0]] - tcv) < .002 and tau_ms > 5))
    if name == "vco_mod":
        return {"v72": float(vectors[0][-1])}
    if name == "vcf_in":
        return {"v70": float(vectors[0][-1]), "v_plus": float(vectors[1][-1]), "v_minus": float(vectors[2][-1])}
    out = vectors[0]
    if params.get("power_step"):
        # Include the entire startup and release, not a permanently active mute.
        b7 = vectors[1]
        active = np.flatnonzero((time > .01) & (b7 > .5))
        released = np.flatnonzero((time > (time[active[-1]] if len(active) else .01)) & (b7 < .1))
        return dict(vout_peak=float(max(abs(out))),
                    mute_base_peak_v=float(max(b7)),
                    mute_release_s=float(time[released[0]]) if len(released) else math.inf,
                    mute_released=bool(len(active) and len(released) and time[released[0]] < time[-1] - 1),
                    vout_end=float(out[-1]))
    late = time > time[-1] - .002
    return {"vout_ac": float(np.ptp(out[late]) / 2), "vout_dc": float(np.mean(out[late]))}


def run(name: str, params: dict) -> dict:
    params = dict(params or {})
    tmpdir, cir, dat = _render(name, params)
    log = tmpdir / "c.log"
    try:
        with log.open("w") as fh:
            proc = subprocess.run([NGSPICE, "-b", str(cir)], cwd=tmpdir,
                                  stdout=fh, stderr=subprocess.STDOUT,
                                  timeout=180, check=False)
        output = log.read_text(errors="replace")
        if proc.returncode or not dat.exists() or re.search(r"(?im)^Error|simulation.*aborted|timestep too small", output):
            raise RuntimeError(f"ngspice failed for {name}:\n" + "\n".join(output.splitlines()[-40:]))
        data = np.loadtxt(dat)
        if data.ndim != 2 or len(data) < 2 or not np.all(np.isfinite(data)):
            raise MeasurementError("invalid or incomplete ngspice data")
        return _metrics(name, params, data[:, 0], data[:, 1::2].T)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
