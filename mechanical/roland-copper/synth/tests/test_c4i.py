"""Task C4-i (R46, user 24.11): synth edges 19 (/GATE_IN P20.1 <-> P97.1) and 48 (Net-(J13-Pin_2) P5.1 <-> P103.1) are
joined off the synth board -- documented exceptions of the copper-vs-netlist check: curation "nets" kind "exception"
(sc.nets) and data/build.json "drc_exclusions" type "unconnected_items" (KiCad 10 exclusion keys, keyed on the filled
board by sc.origboard.unconnected_exclusions).  The ref-keyed exclusions (RV8) are unchanged.
R56 / R57 (25.11): no conductor off the boards joins either pair (harness, service manual p. 7); edge 48 is Roland copper again
and its exclusion is removed; R58: edge 19 is copper under the C15 label, its exclusion is removed too (see test_r46_records)."""
import json
import pathlib
import uuid

import pytest

from sc import origboard as O

SYN = pathlib.Path(__file__).resolve().parents[1]
NS = "8f3c2a61-13a0-5b0d-9e4f-052a398b2001"
NIL = "00000000-0000-0000-0000-000000000000"


def _track_uuid(tid):
    return str(uuid.uuid5(uuid.UUID(NS), f"orig:track:{tid}/1"))


def _board():
    """A tiny board text in the layout KiCad 10 saves: a footprint (rotated 90) with pad 1, an arc, a filled zone."""
    return (
        "(kicad_pcb\n"
        '\t(footprint "lib:P_wire"\n\t\t(layer "F.Cu")\n\t\t(uuid "fp-uuid")\n\t\t(at 20 10 90)\n'
        '\t\t(property "Reference" "P9"\n\t\t\t(at 0 -2 0)\n\t\t)\n'
        '\t\t(pad "1" thru_hole circle\n\t\t\t(at 1 0)\n\t\t\t(size 1.1 1.1)\n\t\t\t(net "N")\n'
        '\t\t\t(uuid "pad-uuid")\n\t\t)\n\t)\n'
        '\t(arc\n\t\t(start 10 10)\n\t\t(mid 11 10.5)\n\t\t(end 12 10)\n\t\t(width 0.6)\n\t\t(layer "B.Cu")\n'
        f'\t\t(net "N")\n\t\t(uuid "{_track_uuid("t1.000")}")\n\t)\n'
        '\t(zone\n\t\t(net "N")\n\t\t(layer "B.Cu")\n\t\t(uuid "zone-uuid")\n\t\t(name "pz1")\n'
        "\t\t(polygon\n\t\t\t(pts\n\t\t\t\t(xy 0 0) (xy 1 0) (xy 1 1)\n\t\t\t)\n\t\t)\n"
        '\t\t(filled_polygon\n\t\t\t(layer "B.Cu")\n\t\t\t(pts\n\t\t\t\t(xy 0.1 0.1) (xy 5.5 9.5) (xy 0.2 3)\n'
        "\t\t\t)\n\t\t)\n\t)\n)\n")


def _cfg(*entries):
    return {"uuid_namespace": NS, "drc_exclusions": list(entries)}


def test_exclusions_for_skips_unconnected(tmp_path):
    b = tmp_path / "b.kicad_pcb"
    b.write_text(_board())
    cfg = _cfg({"ref": "P9", "type": "net_conflict", "why": "w"},
               {"type": "unconnected_items", "a": "zone:pz1", "b": "track:t1.000", "net": "N", "why": "w"})
    assert O.exclusions_for(b, cfg) == [[f"net_conflict|20000000|10000000|fp-uuid|{NIL}", "P9: w"]]


def test_unconnected_keys_nearest_anchor_of_a():
    txt = _board()
    # zone -> track: the fill vertex nearest to a track end (the polygon outline is not an anchor)
    ex, rows = O.unconnected_exclusions(txt, _cfg(
        {"type": "unconnected_items", "id": "X1", "a": "zone:pz1", "b": "track:t1.000", "net": "N", "why": "w"}))
    assert ex == [[f"unconnected_items|5500000|9500000|zone-uuid|{_track_uuid('t1.000')}", "X1: w"]]
    assert rows[0]["uuids"] == ["zone-uuid", _track_uuid("t1.000")]
    # track -> pad: the track end nearest to the pad centre; pad (1, 0) of a footprint at (20, 10) rot 90 -> (20, 9)
    assert O.board_item(txt, "pad:P9.1", NS)[1] == [(20000000, 9000000)]
    ex, _ = O.unconnected_exclusions(txt, _cfg(
        {"type": "unconnected_items", "a": "track:t1.000", "b": "pad:P9.1", "net": "N", "why": "w"}))
    assert ex[0][0] == f"unconnected_items|12000000|10000000|{_track_uuid('t1.000')}|pad-uuid" and ex[0][1] == "N: w"


def test_unconnected_missing_item_is_reported_not_keyed():
    ex, rows = O.unconnected_exclusions(_board(), _cfg(
        {"type": "unconnected_items", "id": "X2", "a": "zone:nope", "b": "pad:P9.1", "net": "N", "why": "w"}))
    assert ex == [] and rows[0]["missing"] == ["zone:nope"] and "key" not in rows[0]
    with pytest.raises(ValueError):
        O.board_item(_board(), "via:1,2", NS)


def test_unconnected_applied():
    rows = [{"uuids": ["a", "b"]}, {"uuids": ["c", "d"]}, {"missing": ["zone:x"]}]
    drc = {"unconnected_items": [{"items": [{"uuid": "a"}, {"uuid": "b"}], "excluded": True},
                                 {"items": [{"uuid": "c"}, {"uuid": "d"}]}]}
    assert [r["applied"] for r in O.unconnected_applied(drc, rows)] == [True, False, False]


def test_r46_records():
    """build.json: the R46 edges still open on the synth as unconnected exclusions, each with a curation exception of
    the same id whose pins cover the edge (R46); nothing else is excepted from the unconnected count.  R56 (user,
    25.11) put R46 back to work: edge 48 (P5.1 <-> P103.1) is Roland copper again (records t13b-r46-*, 25.11), its
    exclusion X-R46-J13P2 is gone.  R58 (user, 25.11, variant A): edge 19 (P20.1 <-> P97.1) is Roland copper under the C15
    label (13b-3g records applied), X-D5-GATE is gone: no R46 exclusion is left, the list below is empty."""
    cfg = O.cfg_load()
    un = [e for e in cfg["drc_exclusions"] if e.get("type") == "unconnected_items"]
    assert sorted((e["edge"], e["net"]) for e in un) == []      # 25.11 (R58): edge 19 is copper too (records t13b3g-*-e19-*)
    assert all("R46" in e["why"] for e in un)
    cur = {e["id"]: e for e in json.loads((SYN / "data" / "curation.json").read_text())["nets"]
           if e.get("kind") == "exception"}
    pins = {19: {"P20.1", "P97.1"}, 48: {"P5.1", "P103.1"}}
    for e in un:
        assert pins[e["edge"]] <= set(cur[e["id"]]["pins"]) and "R46" in cur[e["id"]]["why"]


def test_r46_keys_on_the_r2_board():
    """The keys derived from the filled r-2 board (frozen) are the two KiCad 10.0.7 accepted in the probe
    (task-C4-i.md).  The pairs are inlined: build.json a / b may be renamed when the copper changes, r-2 does not."""
    b = SYN / "work" / "task-13b" / "r-2" / "orig.kicad_pcb"
    if not b.exists():
        pytest.skip("work/task-13b/r-2 not here")
    ex, rows = O.unconnected_exclusions(b.read_text(), _cfg(
        {"type": "unconnected_items", "a": "zone:pz20", "b": "track:t1444.000", "net": "/GATE_IN", "why": "R46"},
        {"type": "unconnected_items", "a": "track:t0065.016", "b": "pad:P103.1", "net": "Net-(J13-Pin_2)", "why": "R46"}))
    assert sorted(k for k, _ in ex) == sorted([
        "unconnected_items|139410055|267001080|1328aa81-1274-5f73-ab4a-7cd4eda93744|60852acc-9907-54d6-9633-e8a90973c25a",
        "unconnected_items|93528724|290312782|082b1d51-a44f-54f9-bf14-6401d72094d4|2451ed1c-97f3-5cbf-a067-d661fbfc17fe"])
