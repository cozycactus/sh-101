"""tools/fit_models.py: per-instance model transform that puts the model leads into the Roland holes (25.11.2026).
The numbers of C162 / R174 were measured on real STEP exports of the board (section check work/task-13b/ctrl/fit_check2.py):
rotate z +1.624, scale 1.1248, offset 0 puts both leads of C162 exactly on the holes; R174 with offset (-0.023, +0.148), rotate +0.835."""
import json
import math
import pathlib
import sys

import pytest

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN / "tools"))
import fit_models as fm  # noqa: E402

LIB = '(footprint "Test:Axial"\n\t(pad "1" thru_hole circle\n\t\t(at 0 0)\n\t\t(size 1.6 1.6)\n\t\t(drill 0.8)\n\t)\n\t(pad "2" thru_hole circle\n\t\t(at {p} 0)\n\t\t(size 1.6 1.6)\n\t\t(drill 0.8)\n\t)\n)\n'


def fp(ref, q1, q2, side="F.Cu", entry=(0, 0, 0)):
    return (f'\t(footprint "Test:Axial"\n\t\t(layer "{side}")\n\t\t(at 100 50 90)\n'
            f'\t\t(property "Reference" "{ref}"\n\t\t\t(at 0 -2 0)\n\t\t\t(layer "F.SilkS")\n\t\t)\n'
            f'\t\t(descr "text with ( unbalanced paren")\n'
            f'\t\t(pad "1" thru_hole circle\n\t\t\t(at {q1[0]} {q1[1]} 90)\n\t\t\t(size 1.6 1.6)\n\t\t\t(drill 0.8)\n\t\t)\n'
            f'\t\t(pad "2" thru_hole circle\n\t\t\t(at {q2[0]} {q2[1]} 90)\n\t\t\t(size 1.6 1.6)\n\t\t\t(drill 0.8)\n\t\t)\n'
            f'\t\t(model "x/Axial.step"\n\t\t\t(offset\n\t\t\t\t(xyz {entry[0]} {entry[1]} 0)\n\t\t\t)\n\t\t\t(scale\n\t\t\t\t(xyz 1 1 1)\n\t\t\t)\n'
            f'\t\t\t(rotate\n\t\t\t\t(xyz 0 0 {entry[2]})\n\t\t\t)\n\t\t)\n\t)\n')


@pytest.fixture
def libfile(tmp_path, monkeypatch):
    def make(pitch):
        p = tmp_path / "Axial.kicad_mod"
        p.write_text(LIB.format(p=pitch))
        monkeypatch.setattr(fm, "lib_path", lambda fpid: p)
    return make


def test_c162_numbers_measured_on_the_board():
    t = fm.two_lead_transform((0, 0), (2.5, 0), (0, 0), (2.8109, 0.0797))
    assert t["scale"][0] == pytest.approx(1.1248, abs=1e-3)
    assert t["rotate"][2] == pytest.approx(1.624, abs=2e-3)
    assert t["offset"][0] == pytest.approx(0, abs=1e-9) and t["offset"][1] == pytest.approx(0, abs=1e-9)


def test_r174_numbers_measured_on_the_board():
    t = fm.two_lead_transform((0, 0), (10.16, 0), (-0.023, -0.148), (10.16, 0.0))
    assert t["offset"][0] == pytest.approx(-0.023, abs=2e-3) and t["offset"][1] == pytest.approx(0.148, abs=2e-3)
    assert t["rotate"][2] == pytest.approx(0.835, abs=4e-3)
    assert t["scale"][0] == pytest.approx(1.0024, abs=1e-3)


def test_identity_when_the_holes_are_nominal():
    t = fm.two_lead_transform((0, 0), (10.16, 0), (0, 0), (10.16, 0))
    assert t["scale"] == (1.0, 1.0, 1.0) and t["rotate"] == (0.0, 0.0, 0.0) and t["offset"] == (0.0, 0.0, 0.0)


def test_leads_land_on_the_holes():
    """apply the stored convention (scale, rotate = -alpha, offset in the y-up frame) to the model leads: they must reach the holes"""
    n1, n2, q1, q2 = (0, 0), (10.16, 0), (0.79, -2.38), (-0.5, 10.3)
    t = fm.two_lead_transform(n1, n2, q1, q2)
    a = -math.radians(t["rotate"][2])
    for n, q in ((n1, q1), (n2, q2)):
        px, py = t["scale"][0] * n[0], -n[1]
        x = t["offset"][0] + math.cos(a) * px - math.sin(a) * py
        y = t["offset"][1] + math.sin(a) * px + math.cos(a) * py
        assert (x, y) == pytest.approx((q[0], -q[1]), abs=1e-9)


def test_set_model_entry_changes_only_its_three_values():
    text = fp("R1", (0, 0), (10.16, 0))
    new = fm.set_model_entry(text, (0.1, 0.2, 0), (1.1, 1, 1), (0, 0, 3.5))
    assert new != text
    assert new.replace("(xyz 0.1 0.2 0)", "(xyz 0 0 0)").replace("(xyz 1.1 1 1)", "(xyz 1 1 1)").replace("(xyz 0 0 3.5)", "(xyz 0 0 0)") == text


def test_fit_board_edits_only_the_listed_footprints_and_is_idempotent(libfile):
    libfile(10.16)
    a, b = fp("R1", (0, 0), (9.5, 0.3)), fp("R2", (0, 0), (9.0, 0.0))
    board = '(kicad_pcb\n' + a + b + ')\n'
    new, man = fm.fit_board(board, ["R1"])
    assert [m["ref"] for m in man] == ["R1"]
    assert b in new and a not in new                       # R2 untouched, R1 edited
    again, _ = fm.fit_board(new, ["R1"])
    assert again == new                                    # absolute values: same result every build
    assert man[0]["pitch_actual"] == pytest.approx(math.hypot(9.5, 0.3), abs=1e-3)


def test_refusals(libfile):
    libfile(10.16)
    with pytest.raises(ValueError, match="back side"):
        fm.fit_board('(kicad_pcb\n' + fp("R1", (0, 0), (9.5, 0), side="B.Cu") + ')', ["R1"])
    with pytest.raises(ValueError, match="scaled by"):
        fm.fit_board('(kicad_pcb\n' + fp("R1", (0, 0), (20.0, 0)) + ')', ["R1"])
    with pytest.raises(KeyError):
        fm.fit_board('(kicad_pcb\n' + fp("R1", (0, 0), (9.5, 0)) + ')', ["R9"])


def test_config_file():
    cfg = json.load(open(SYN / "data" / "model_fit.json"))
    assert set(cfg["profiles"]) >= {"synth", "control"}
    for prof, c in cfg["profiles"].items():
        refs = c.get("two_lead", [])
        assert len(refs) == len(set(refs)), prof
    assert "R199" in cfg["profiles"]["synth"]["two_lead"] and "C162" in cfg["profiles"]["control"]["two_lead"]
