import json, pathlib
P = json.loads((pathlib.Path(__file__).parents[1] / "parts.json").read_text())

def of_kind(k):
    return {m: v for m, v in P.items() if v.get("kind") == k}

def has(prefix):
    return [m for m in P if prefix in m]

def test_every_part_has_source():
    for need in ("MEE1S1212SC", "GST18A12-P1J", "TL074", "SMAJ18A", "SMAJ13A", "78L15"):
        assert has(need), need
    for m, v in P.items():
        assert v.get("source"), m
    assert "cord" in {v.get("kind") for v in P.values()}  # pending user decision, not checked further

def test_dcdc_min_load_filled():
    d = of_kind("dcdc")
    assert d
    for m, v in d.items():
        assert v.get("min_load_ma") is not None, m
        assert set(v.get("pins", {})) >= {"+Vin", "-Vin", "+Vo", "-Vo"}, m

def test_jacks_and_pots_clear_the_panel():
    jacks = of_kind("jack")
    assert jacks
    for m, v in jacks.items():
        assert v["height_from_pcb"] >= 11, m
        assert v["bushing_top"] >= 11 + 1.6 + 2, m
    for m, v in of_kind("pot").items():
        assert v["bushing_top"] >= 11 + 1.6 + 2, m
