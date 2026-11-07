"""tools/join_report.py: joins are checked against the Task 9b net sources (R33), not every today pad (Task 9c)."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import join_report as jr  # noqa: E402
from rc.vectorize import Copper, Track  # noqa: E402


def pad(ref, num, net, x, y):
    return {"ref": ref, "num": num, "net": net, "x": x, "y": y, "w": 1.6, "h": 1.6, "shape": "circle"}


PADS = [pad("R1", "1", "A", 0.0, 0.0), pad("RV12", "1", "+5V", 10.0, 0.0), pad("RV12", "2", "W", 20.0, 0.0),
        pad("J2", "1", "C", 50.0, 50.0), pad("H1", "1", "", 60.0, 60.0),
        pad("J1", "1", "unconnected-(J1-Pin_1-Pad1)", 70.0, 70.0)]
CUR = {"contacts": {"P1": [30.0, 0.0], "P57": [40.0, 0.0]}}


def test_net_sources_are_kept_pads_and_netted_contacts():
    src = jr.net_sources(PADS, CUR)
    assert [(s["ref"], s["num"], s["net"]) for s in src] == [("R1", "1", "A"), ("P", "57", "C")]


def test_a_join_between_replaced_part_pads_is_not_different_nets():
    # two pieces, each touching only one of RV12's today pads: not a net conflict (RV12 is no net source)
    cu = Copper([Track([[9.0, 0.0], [11.0, 0.0]], 0.6, 1), Track([[19.0, 0.0], [21.0, 0.0]], 0.6, 2),
                 Track([[-1.0, 0.0], [1.0, 0.0]], 0.6, 3), Track([[39.0, 0.0], [41.0, 0.0]], 0.6, 4)], [])
    every = jr.touched_nets(cu, PADS)
    assert jr.net_class(every.get(1, []), every.get(2, [])) == "different_nets"       # the old rule
    src = jr.touched_nets(cu, jr.net_sources(PADS, CUR))
    assert jr.net_class(src.get(1, []), src.get(2, [])) == "floating"
    assert jr.net_class(src.get(3, []), src.get(4, [])) == "different_nets"          # a kept pad vs a contact
