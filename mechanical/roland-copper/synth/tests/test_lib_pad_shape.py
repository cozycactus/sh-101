"""Task C4-r72 (R73, user 29.11.2026): sc.origboard.lib_pad_shape -- data/control/build.json "lib_pad_shape" makes a library pad
placed by the library (no drawing pad) round; builds without the key are unchanged (checked once: synth v-13-check = v-12 and
control r72-9-check = r72-9 byte for byte, work/reports/task-C4-r72.md)."""
import json
import pathlib
import re

import pytest

SYN = pathlib.Path(__file__).resolve().parents[1]
from sc import origboard as O  # noqa: E402

B = SYN / "work/task-C4/build/r72-11"


def test_lib_pad_shape_record():
    cfg = {"lib_pad_shape": {"RV9.1": {"shape": "circle", "user_ok": "R73"}}}
    assert O.lib_pad_shape(cfg, "RV9", "1") == "circle"
    assert O.lib_pad_shape(cfg, "RV9", "2") is None and O.lib_pad_shape({}, "RV9", "1") is None
    with pytest.raises(ValueError):
        O.lib_pad_shape({"lib_pad_shape": {"RV9.1": {"shape": "oval"}}}, "RV9", "1")


def test_control_and_synth_data():
    c = json.loads((SYN / "data/control/build.json").read_text())
    assert list(c["lib_pad_shape"]) == ["RV9.1"] and c["lib_pad_shape"]["RV9.1"]["user_ok"] == "R73"
    assert "lib_pad_shape" not in json.loads((SYN / "data/build.json").read_text())        # synth: no record


@pytest.mark.skipif(not (B / "result.json").exists(), reason="build r72-11 not made")
def test_build_r72_11_rv9_pin1_round():
    doc = json.loads((B / "control-orig.doc.json").read_text())
    shaped = [(f["ref"], p["num"]) for f in doc["footprints"] for p in f["pads"] if p.get("shape") == "circle" and p.get("no_drawing_pad")]
    assert shaped == [("RV9", "1")]
    txt = (B / "control-orig.kicad_pcb").read_text()
    i = txt.index('(property "Reference" "RV9"')
    fp = txt[txt.rindex("\n\t(footprint ", 0, i):txt.index("\n\t(footprint ", i)]
    pads = dict(re.findall(r'\(pad "(\d)" thru_hole (\w+)', fp))
    assert pads == {"1": "circle", "2": "circle", "3": "circle"}
