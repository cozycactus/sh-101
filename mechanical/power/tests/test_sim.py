"""Acceptance limits from Task 2, plus physical-path and meter regressions.

Failures of the real circuit remain ordinary failures: no xfail or relaxed limits.
"""
import json
import pathlib
import sys

import numpy as np
import pytest

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "sim"))
import sim  # noqa: E402


def values():
    return json.loads((HERE / "values.json").read_text())


@pytest.mark.parametrize("vin", [11.4, 12.0, 12.6])
@pytest.mark.parametrize("i_ma", [5, 45, 60])
def test_rails_regulate(vin, i_ma):
    r = sim.run("psu", dict(vin=vin, ip=i_ma, im=15))
    assert r["vp"] == pytest.approx(17.5, abs=0.5), r
    assert r["vm"] == pytest.approx(-10.0, abs=0.5), r
    assert r["v9"] == pytest.approx(9.06, abs=0.3), r


@pytest.mark.parametrize("vin", [11.0, 13.0])
def test_no_damage_out_of_range(vin):
    r = sim.run("psu", dict(vin=vin, ip=0, im=0, preload=False))
    assert 0 < r["vp_max"] < 25.0
    assert -16.0 < r["vm_min"] < 0


@pytest.mark.parametrize("vin", [12.6, 13.0])
@pytest.mark.parametrize("short", ["u_pos", "u_neg", "u_9"])
def test_regulator_short_with_ptc_and_tvs(short, vin):
    r = sim.run("psu", dict(vin=vin, short=short, ptc=True, tvs=True))
    rail = {"u_pos": "p", "u_neg": "m", "u_9": "9"}[short]
    print(f"{short} vin={vin}: raw+={r['vp_max']:.6f} V, "
          f"raw-={r['vm_min']:.6f} V, +9={r['v9_max']:.6f} V, "
          f"fault Ipeak={r['fault_' + rail + '_peak_a']:.6g} A, "
          f"Iend={r['fault_' + rail + '_end_a']:.6g} A, "
          f"M1/M2 Ipeak={r['m1_output_peak_a']:.6g}/{r['m2_output_peak_a']:.6g} A")
    assert r["fault_" + rail + "_peak_a"] > 1e-4
    assert abs(r["fault_" + rail + "_end_a"]) > 1e-5  # external dividers remain on the failed rail
    # Disabled regulator cannot continue feeding the fault from an ideal source.
    assert abs(r[short + "_input_fault_a"]) < 1e-6
    assert r["vp_max"] < 25.0
    assert -16.0 < r["vm_min"]
    if short == "u_9":
        assert r["v9_max"] < 16.0


def test_regulator_load_reaches_modules_and_ptcs():
    low = sim.run("psu", dict(ip=5, im=5))
    high = sim.run("psu", dict(ip=60, im=15))
    assert high["m1_output_a"] - low["m1_output_a"] > .045
    assert abs(high["m2_output_a"]) - abs(low["m2_output_a"]) > .009
    components = values()
    v9 = 1.25 * (1 + components["R_9_BOT"] / components["R_9_TOP"])
    expected_input_a = v9 / components["R_9_LOAD"] + 1.25 / components["R_9_TOP"]
    assert high["u_9_input_a"] > .9 * expected_input_a
    assert high["u15_input_a"] > high["v15"] / values()["R_15_LOAD"]
    assert abs(high["adapter_a"]) > abs(low["adapter_a"]) + .08


def test_lm317_dividers_and_trim_control_feedback():
    base = sim.run("psu", {})
    changed = sim.run("psu", {"components": {"R_9_BOT": 680}})
    trim_min = sim.run("psu", {"components": {"RAW_TRIM_FRACTION": 0}})
    trim_max = sim.run("psu", {"components": {"RAW_TRIM_FRACTION": 1}})
    assert changed["v9"] < base["v9"] - .5
    assert trim_max["vp"] > trim_min["vp"] + .8


@pytest.mark.parametrize("i_ma", [5, 37, 45])
def test_module_rated_current(i_ma):
    r = sim.run("psu", dict(vin=12, ip=i_ma, im=15))
    assert r["m1_output_a"] < values()["MODULE_RATED"], r
    assert abs(r["m2_output_a"]) <= values()["MODULE_RATED"], r


@pytest.mark.parametrize("vin", [11.0, 12.0, 12.6])
@pytest.mark.parametrize("ip,module_output", [(45, "m1_output_a"), (5, "m1_output_a")])
def test_module_fuses_carry_only_the_module_input_current(vin, ip, module_output):
    r = sim.run("psu", dict(vin=vin, ip=ip, im=15))
    cold = json.loads((HERE / "parts.json").read_text())["37202000411"]["cold_r_ohm"]
    assert r["fuse_m1_drop_v"] == pytest.approx(r["fuse_m1_a"] * cold, rel=.02)
    assert r["fuse_m2_drop_v"] == pytest.approx(r["fuse_m2_a"] * cold, rel=.02)
    # M1's -Vo is ahead of the fuse: only the module input current passes through it, not the stacked load current.
    input_power = abs(r[module_output]) * (r["v24"] - r["p12s"]) / values()["MODULE_EFFICIENCY"]
    assert r["fuse_m1_a"] == pytest.approx(input_power / r["p12s"], rel=.05)
    assert max(r["fuse_m1_a"], r["fuse_m2_a"]) < 0.6 * 0.2


@pytest.mark.parametrize("vin,headroom_m", [(12.0, 1.5), (11.0, .8)])
def test_regulators_keep_headroom_with_fuses(vin, headroom_m):
    r = sim.run("psu", dict(vin=vin, ip=45, im=15))
    assert r["headroom_p_v"] > 2.0
    assert r["headroom_9_v"] > 2.0
    assert r["headroom_m_v"] > headroom_m


def test_module_fuses_are_in_the_simulated_circuit():
    cir = (HERE / "sim/circuits/psu.cir").read_text()
    assert "Rfuse1 m1_f mi1" in cir and "Rfuse2 m2_f mi2" in cir
    assert "Xm1 m1o p12s mi1 0 dcdc" in cir, "M1 -Vo must stay ahead of the fuse"
    assert "C9in v9in 0" in cir


def test_vco_mod():
    assert sim.run("vco_mod", dict(v13=5.0))["v72"] == pytest.approx(5.0, abs=.01)
    assert (sim.run("vco_mod", dict(v13=6.5))["v72"] - 5.0) / 1.5 == pytest.approx(-.667, rel=.02)


@pytest.mark.parametrize("vcv", [0, 1, -1, 5, -5, 10, -10])
def test_vcf_in_output(vcv):
    r = sim.run("vcf_in", dict(vcv=vcv))
    print(f"VCF IN {vcv:+} V: pad 70 = {r['v70']:.4f} V")
    assert r["v70"] == pytest.approx(5.0 + 0.47 * vcv, abs=.02), r


def test_vcf_in_open_jack_is_five_volts():
    v = sim.run("vcf_in", {})["v70"]
    print(f"VCF IN open jack: pad 70 = {v:.4f} V")
    assert v == pytest.approx(5.0, abs=.05)


def test_vcf_in_clipping_limits():
    # Output limits with +15 / -10 V rails: reported, and outside the usual +/-10 V CV.
    hi = sim.run("vcf_in", dict(vcv=40))["v70"]
    lo = sim.run("vcf_in", dict(vcv=-40))["v70"]
    print(f"VCF IN clip: high {hi:.3f} V (CV {(hi - 5) / 0.47:+.1f} V), low {lo:.3f} V (CV {(lo - 5) / 0.47:+.1f} V)")
    assert 10 < hi < 15
    assert -10 < lo < 0


@pytest.mark.parametrize("model", sim.JFET_MODELS)
def test_portamento_modes(model):
    ideal = values()["VR2"] * values()["C10"] * 1e3
    for cv in (.4, 2.5, 7):
        for mode, porta_off in (("off", 0), ("on", 0), ("auto", 1)):
            r = sim.run("portamento", dict(mode=mode, cv=cv, model=model,
                                          porta_off=porta_off, cv_step_ms=1))
            assert r["vout_end"] == pytest.approx(cv, abs=.01)
            if mode == "on":
                assert r["tau_ms"] == pytest.approx(ideal, rel=.2)
            else:
                assert r["tau_ms"] < 5


EDGE = [(0, 0), (1, 0), (1.001, 5)]


@pytest.mark.parametrize("model,cv", [
    (model, cv) for cv in (.4, 2.5, 7) for model in sim.JFET_MODELS
])
def test_auto_no_glide_on_gate_edge(model, cv):
    r = sim.run("portamento", dict(mode="auto", model=model, cv=cv,
                                  gate=EDGE, cv_step_ms=1.001, porta_off=0))
    assert r["vout_end"] == pytest.approx(cv, abs=.01)
    assert r["gate_edge_response"] is True, r
    # The GATE pulse opens the JFET to bypass VR2 for a new note.
    # MIN/7V has a finite-pulse limit but must still respond faster than legato.
    if (model, cv) == ("2SK208_GR_MIN", 7):
        legato = sim.run("portamento", dict(mode="auto", model=model, cv=cv,
                                           gate=EDGE, cv_step_ms=20, porta_off=0))
        assert r["tau_ms"] < legato["tau_ms"], (r, legato)
    else:
        assert r["tau_ms"] < 5, r


@pytest.mark.parametrize("model", sim.JFET_MODELS)
def test_auto_legato_separate_from_gate_edge(model):
    for cv in (.4, 2.5, 7):
        r = sim.run("portamento", dict(mode="auto", model=model, cv=cv,
                                      gate=EDGE, cv_step_ms=20, porta_off=0))
        assert r["vout_end"] == pytest.approx(cv, abs=.01)
        assert r["tau_ms"] == pytest.approx(values()["VR2"] * values()["C10"] * 1e3, rel=.2)
        assert r["gate_edge_response"] is True
        assert r["glide_on_gate_edge"] is False  # no CV change at the GATE edge


def _require_auto_edge(r):
    assert r["gate_edge_response"] is True, r


def test_auto_edge_check_detects_disconnected_r15_c11():
    args = dict(mode="auto", cv=.4, gate=EDGE, cv_step_ms=1.001, porta_off=0)
    intact = sim.run("portamento", args)
    opened = sim.run("portamento", dict(args, disconnect_auto_edge=True))
    _require_auto_edge(intact)
    with pytest.raises(AssertionError):
        _require_auto_edge(opened)
    # The opened branch produces an ordinary RC glide, exposing the old false pass.
    assert opened["tau_ms"] > 5
    assert intact["tau_ms"] < 5


@pytest.mark.parametrize("level", [0, .1])
def test_tau_meter_rejects_missing_or_incomplete_cv(level):
    t = np.array([0, .0009, .002, 1, 7])
    out = np.array([0, 0, level, level, level])
    vectors = np.array([out, out, t * 0, t * 0, t * 0, t * 0])
    with pytest.raises(sim.MeasurementError, match="CV never settled"):
        sim._metrics("portamento", {"cv": .4, "cv_step_ms": 1}, t, vectors)


def test_audio():
    assert abs(sim.run("audio", dict(vca=5))["vout_dc"]) < .005
    full = sim.run("audio", dict(vca=5, ac=1, volume=1))["vout_ac"]
    assert .4 < full < 1.1
    assert sim.run("audio", dict(vca=5, ac=1, volume=0))["vout_ac"] < .01


def test_audio_mute_with_opamp_rails_already_established():
    # Staged startup: zero-supply operation is outside this TL074 model's range.
    args = dict(power_step=True, prepowered_opamp=True)
    r = sim.run("audio", args)
    unmuted = sim.run("audio", dict(args, remove_tr7=True))
    print(f"staged startup: OUT peak={r['vout_peak']:.9f} V, "
          f"without TR7={unmuted['vout_peak']:.9f} V, "
          f"reduction={unmuted['vout_peak'] / r['vout_peak']:.6f}x, "
          f"mute release={r['mute_release_s']:.9f} s")
    assert r["mute_released"] is True, r
    assert r["vout_peak"] < .5, r
    assert r["vout_peak"] <= unmuted["vout_peak"] / 10, (r, unmuted)
