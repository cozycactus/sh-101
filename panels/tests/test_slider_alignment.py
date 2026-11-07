"""Task 8: the control board's Task 5h slider alignment (every lever mid-travel point moved along its own axis to
RV24's level, y = 186.70199 mm) reaches the panel: all 16 slider slots and their 0-10 scales at one height, and the
standoff holes SO1-SO8 / the other mounting holes still pass check_panel.

The panel is generated from the working control board, as make_panel.main does, into a temporary directory."""
import json
from pathlib import Path

import pytest

import check_panel
import controls
import graphics
import make_panel
import panel_geom

ROOT = Path(__file__).resolve().parents[2]
PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
STANDOFFS = ROOT / "panels" / "standoffs.json"
FAB = ROOT / "panels" / "sh101-panel-3u" / "fab"

SPREAD = 0.01                 # brief step 1: slider slots / scales level within this
LEVEL = 186.70199             # Task 5h: every slider mid-travel point on RV24's level


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    ol, holes, ops, _ = make_panel.build()
    cs = controls.read_controls(PCB, plan=controls.load_plan())
    lay = graphics.layout(cs, graphics.load_labels(), ops, graphics.load_fab(), board_pcb=PCB, outline=ol,
                          holes=holes)
    out = tmp_path_factory.mktemp("panel") / "panel.kicad_pcb"
    make_panel.write(out, ol, holes, ops, graphics=graphics.render(lay, out.stem))
    sliders = sorted(c.ref for c in cs if c.kind == "slider")
    return {"cs": {c.ref: c for c in cs}, "ops": {o.ref: o for o in ops}, "lay": lay, "out": out,
            "holes": holes, "sliders": sliders}


def test_sixteen_slider_slots_at_one_height(built):
    """The panel slots follow the board's mid-travel points: all 16 slot centres level with RV24, spread <= 0.01."""
    sliders = built["sliders"]
    assert len(sliders) == 16
    mid_y = [built["cs"][r].mid[1] for r in sliders]
    slot_y = [built["ops"][r].cy for r in sliders]
    assert max(mid_y) - min(mid_y) <= SPREAD, mid_y
    assert max(slot_y) - min(slot_y) <= SPREAD, slot_y
    assert all(abs(y - LEVEL) <= SPREAD for y in mid_y), mid_y
    assert all(abs(y - LEVEL) <= SPREAD for y in slot_y), slot_y


def test_sixteen_slider_scales_at_one_height(built):
    """Every 0-10 scale sits on its slider: tick v of all 16 sliders at one height (spread <= 0.01) and the
    mid-travel tick (5) level with the slot centre."""
    sliders, ticks = built["sliders"], built["lay"].ticks
    assert set(ticks) == set(sliders)
    for v in range(11):
        ys = [ticks[r][v][1] for r in sliders]
        assert max(ys) - min(ys) <= SPREAD, (v, ys)
    for r in sliders:
        assert abs(ticks[r][5][1] - built["ops"][r].cy) <= SPREAD, r


def test_standoffs_and_mounting_holes_pass_check(built):
    """SO1-SO8 unchanged (3.2 mm holes at standoffs.json) and the generated panel still passes check_panel: rail and
    standoff holes, the 1.5 mm rule and the silkscreen around the moved slots."""
    so = json.loads(STANDOFFS.read_text())
    assert [s["id"] for s in so] == [f"SO{i}" for i in range(1, 9)]
    pnl = check_panel.read_panel(built["out"])
    for s in so:
        hit = [h for h in pnl.holes if abs(h.cx - s["x"]) <= 1e-6 and abs(h.cy - s["y"]) <= 1e-6]
        assert len(hit) == 1 and abs(2 * hit[0].r - s["d"]) <= 1e-6, s["id"]
    assert check_panel.run(PCB, built["out"]) == []
    # the same holds for the committed panel: its slots / graphics were regenerated with this geometry
    assert check_panel.run(PCB, ROOT / "panels" / "sh101-panel-3u" / "sh101-panel-3u.kicad_pcb") == []
    assert (FAB / "README.md").is_file()               # fab outputs regenerated (checked by test_outputs)
