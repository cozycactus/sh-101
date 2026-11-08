"""ngspice acceptance tests for the SH-101 power / 1U board (task 2).

Thresholds are the ones fixed by the plan/spec.  Component values come from
``mechanical/power/values.json`` so that the 1 MOhm / 0.68 uF portamento
fallback is checked against the schematic values later (task 3).
"""
import json
import pathlib
import sys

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
    assert r["vp"] == pytest.approx(17.5, abs=0.5)
    assert r["vm"] == pytest.approx(-10.0, abs=0.5)
    assert r["v9"] == pytest.approx(9.06, abs=0.3)


@pytest.mark.parametrize("vin", [11.0, 13.0])
def test_no_damage_out_of_range(vin):
    # No external load and no module preload: the MEE1 rises towards 1.25x
    # open circuit (the board bias still loads it).  Limit check only.
    r = sim.run("psu", dict(vin=vin, ip=0, im=0, preload=False))
    assert 0 < r["vp_max"] < 25.0
    assert -16.0 < r["vm_min"] < 0


@pytest.mark.parametrize("vin", [12.6, 13.0])
@pytest.mark.parametrize("short", ["u_pos", "u_neg", "u_9"])
def test_regulator_short_with_ptc_and_tvs(short, vin):
    r = sim.run("psu", dict(vin=vin, short=short, ptc=True, tvs=True))
    print(
        f"{short} vin={vin}: raw+ peak {r['vp_max']:.3f} V, "
        f"raw- peak {r['vm_min']:.3f} V"
    )
    assert r["vp_max"] < 25.0
    assert -16.0 < r["vm_min"]


def test_vco_mod():
    assert sim.run("vco_mod", dict(v13=5.0))["v72"] == pytest.approx(5.0, abs=0.01)
    assert (sim.run("vco_mod", dict(v13=6.5))["v72"] - 5.0) / 1.5 == pytest.approx(
        -0.667, rel=0.02
    )


@pytest.mark.parametrize("model", ["2SK208_GR_MIN", "2SK208_GR_TYP", "2SK208_GR_MAX"])
def test_portamento_modes(model):
    v = values()  # values.json: VR2 and C10
    ideal_ms = v["VR2"] * v["C10"] * 1e3
    for cv in (0.4, 2.5, 7.0):
        # JFET must stay on (no glide) across the whole CV range.
        assert sim.run("portamento", dict(mode="off", cv=cv, model=model))[
            "tau_ms"
        ] < 5
    for cv in (0.4, 2.5, 7.0):
        # JFET off: the glide is VR2 * C10.
        assert sim.run("portamento", dict(mode="on", cv=cv, model=model))[
            "tau_ms"
        ] == pytest.approx(ideal_ms, rel=0.2)
    for cv in (0.4, 2.5, 7.0):
        auto = sim.run(
            "portamento",
            dict(
                mode="auto",
                cv=cv,
                gate=[(0, 0), (1, 5)],
                porta_off=0,
                model=model,
            ),
        )
        assert auto["glide_on_gate_edge"] is True
        assert sim.run(
            "portamento", dict(mode="auto", cv=cv, porta_off=1, model=model)
        )["tau_ms"] < 5


def test_audio():
    assert abs(sim.run("audio", dict(vca=5.0))["vout_dc"]) < 0.005
    full = sim.run("audio", dict(vca=5.0, ac=1.0, volume=1.0))["vout_ac"]
    assert 0.4 < full < 1.1
    assert sim.run("audio", dict(vca=5.0, ac=1.0, volume=0.0))["vout_ac"] < 0.01
    assert sim.run("audio", dict(power_step=True))["vout_peak"] < 0.1
