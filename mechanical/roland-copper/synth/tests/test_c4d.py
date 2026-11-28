"""Task C4-d: the board profile of the whole-board builder (sc.origboard; synth = Task 13a by default, control orig from
data/control/build.json).  One test per change; the ones that read the control build output skip without it."""
import json
import pathlib
import uuid

import pytest

from sc import board as B, nets as N, origboard as O, winboard as W

SYNTH = pathlib.Path(__file__).resolve().parents[1]
CBUILD = SYNTH / "work" / "task-C4" / "build" / "control"
PANEL = ["RV%d" % i for i in range(9, 26)] + ["S2", "S3", "SW4", "SW5", "S6", "S7"]


def test_profile_synth_default_is_13a():
    p = O.profile()
    assert p == O.profile("synth")
    assert (p["build"], p["schematic"], p["rules"], p["out"], p["curation"]) == (O.BUILD, O.SCH, B.RULES_PROJECT, O.OUT,
                                                                                 W.CURATION)
    assert (p["variants"], p["placement"], p["outline"]) == (O.DATA / "variants.json", O.DATA / "placement.json",
                                                             O.DATA / "outline_mm.json")
    assert (p["variant"], p["var_key"], p["stem"], p["lock_key"], p["task"]) == ("orig", "orig", "orig", "orig", "13a")
    assert p["power"] and p["copper"] is None and p["off_drawing"] == {} and p["groups"] == {}


def test_profile_control_from_build_json():
    p = O.profile("control")
    assert p["build"] == O.DATA / "control" / "build.json"
    assert p["schematic"] == O.REPO / "sh101-control-orig" / "sh101-control-orig.kicad_sch"
    assert p["rules"] == O.REPO / "sh101-control-orig" / "sh101-control-orig"
    assert p["lock_key"] == "control_orig" and p["var_key"] == "control-orig" and not p["power"]
    assert p["out"] == SYNTH / "work" / "task-C4" / "build" / "control"
    # Task C4-c2 freeze (24.11): the copper of the C4-c chain (was work/control-c4)
    assert p["copper"]["nets"] == SYNTH / "work" / "control-c4c" / "nets" / "nets-control-c4c.json"
    assert sorted(p["groups"]["panel"]) == sorted(PANEL) and p["groups"]["S1"] == ["S1"]
    assert list(p["groups"]) == ["panel", "S1"]                      # panel is tested first (ref_group)
    assert sorted(p["off_drawing"]["panel"]["refs"]) == sorted(PANEL)
    cfg = O.cfg_load(p["build"])
    assert cfg["net_touches"]["mode"] == "report" and cfg["uuid_namespace"] != O.cfg_load()["uuid_namespace"]
    assert not cfg.get("power_block") and not cfg.get("draft_parts") and not cfg["footprint_override"]


def _w(p, d):
    p.write_text(json.dumps(d))
    return p


def test_load_items_paths_and_curation(tmp_path, monkeypatch):
    t = _w(tmp_path / "t.json", {"frame": "roland_mm", "elements": [], "tapers": []})
    c = _w(tmp_path / "c.json", {"frame": "roland_mm", "zones": [], "pads": [{"id": "h1", "xy": [0, 0], "d": 1.5,
                                                                            "drill": 0.8}]})
    n = _w(tmp_path / "n.json", {"frame": "roland_mm", "pads": {"h1": {"keys": ["R1.1"], "nets": ["X"]}}, "jumpers": []})
    cur = _w(tmp_path / "cur.json", {"nets": [{"id": "hw", "kind": "link", "wire": True, "a": [0, 0], "b": [5, 0]}]})
    monkeypatch.setattr(W, "CURATION", tmp_path / "none.json")
    items, ps = W.load_items(paths={"tracks": t, "copper": c, "nets": n}, curation=cur)
    assert ps["tracks"] == t and ps["copper"] == c and ps["nets"] == n
    assert ps["graph"] == W.WORK / "graph.json"                    # paths not given stay under `work`
    assert items["pads"][0]["keys"] == ["R1.1"] and [j["id"] for j in items["jumpers"]] == ["hw"]
    assert items["jumpers"][0]["via_needed"] == ["b"]               # a on the hole h1, b off any pad
    items, _ = W.load_items(paths={"tracks": t, "copper": c, "nets": n})    # default curation: W.CURATION (missing)
    assert items["jumpers"] == []
    # the default call: the files under `work` as before
    work = tmp_path / "w"
    work.mkdir()
    for nm_, src in (("tracks", t), ("copper", c), ("nets", n)):
        (work / f"{nm_}.json").write_text(src.read_text())
    _, ps = W.load_items(work)
    assert list(ps) == ["tracks", "copper", "nets", "graph", "graph_npz"]
    assert ps == {"tracks": work / "tracks.json", "copper": work / "copper.json", "nets": work / "nets.json",
                  "graph": work / "graph.json", "graph_npz": work / "graph.npz"}


def test_parts_off_drawing():
    items = {"pads": [
        {"id": "RV10.1", "status": "predicted/unmatched", "keys": ["RV10.1"], "pin_nets": ["A"]},
        {"id": "RV10.#1", "status": "predicted/unmatched", "keys": ["RV10."], "pin_nets": []},
        {"id": "k1", "status": "hole/paper", "keys": ["RV11.2"], "pin_nets": ["B"]},
        {"id": "k2", "status": "hole/paper", "keys": ["RV12.3#2", "R5.1"], "pin_nets": ["C", "D"]},
        {"id": "k3", "status": "hole/paper", "keys": ["R5.2"], "pin_nets": ["E"]},
        {"id": "C162.1", "status": "predicted/auto", "keys": ["C162.1"], "pin_nets": ["F"]}]}
    off = {"panel": {"refs": ["RV10", "RV11", "RV12"], "why": "panel"}}
    n = O.parts_off_drawing(items, off, {"R5.1": "D", "R5.2": "E", "C162.1": "F"})
    assert n == {"panel: keys taken off": 4, "panel: predicted pads left out": 2, "panel: Roland holes left bare": 1,
                 "panel: pads keeping other keys": 1}
    pads = {p["id"]: p for p in items["pads"]}
    assert set(pads) == {"k1", "k2", "k3", "C162.1"}
    assert pads["k1"]["keys"] == [] and pads["k1"]["pin_nets"] == []          # a Roland hole stays, bare
    assert pads["k2"]["keys"] == ["R5.1"] and pads["k2"]["pin_nets"] == ["D"]
    assert pads["k3"]["keys"] == ["R5.2"] and pads["C162.1"]["keys"] == ["C162.1"]   # other parts untouched
    assert [p["id"] for p in items["left_out_pads"]] == ["RV10.1", "RV10.#1"]


def test_ref_group_leaves_out_net_names():
    groups = {"panel": ["RV12", "S2"], "S1": ["S1"]}

    def v(*d):
        return {"items": [{"description": x} for x in d]}
    assert O.ref_group(v("Track [Net-(RV12-Pad2)] on B.Cu", "Track [GNDPWR] on B.Cu"), groups) == "main"
    assert O.ref_group(v("Track [X] on B.Cu", "PTH pad 1 [Net-(RV12-Pad2)] of RV12"), groups) == "panel"
    assert O.ref_group(v("Footprint S1", "Footprint CMH1"), groups) == "S1"
    assert O.ref_group(v("Footprint S1", "Footprint S2"), groups) == "panel"      # first group wins
    assert O.ref_group(v("PTH pad 1 [Y] of RV1"), groups) == "main"               # RV1 is no RV12
    assert O.ref_group(v("PTH pad 2 [Y] of S10"), groups) == "main"


def test_classify_and_drc_classes_profile_groups():
    ns = "2dcff712-726c-5962-b85b-97fd5b8096f7"
    doc = {"uuid_ns": ns, "variant": "control-orig", "edge_poly": [[0, 0], [10, 0], [10, 10], [0, 10]],
           "tracks": [{"id": "t1", "type": "seg", "start": [1, 1], "mid": [2, 1], "end": [3, 1], "width_mm": 0.5}],
           "zones": [], "footprints": [{"ref": "RV12", "pads": [{"num": "1", "xy": [3.2, 1], "d": 1.5}]}]}
    tu = str(uuid.uuid5(uuid.UUID(ns), "control-orig:track:t1/1"))
    drc = {"violations": [
        {"type": "shorting_items", "severity": "error", "description": "short", "items": [
            {"description": "Track [A] on B.Cu", "uuid": tu}, {"description": "PTH pad 1 [B] of RV12"}]},
        {"type": "clearance", "severity": "error", "description": "clearance (actual 0.1 mm)", "items": [
            {"description": "Track [Net-(RV12-Pad1)] on B.Cu", "uuid": tu}, {"description": "Track [C] on B.Cu"}]},
        {"type": "courtyards_overlap", "severity": "error", "description": "cy", "items": [
            {"description": "Footprint S1"}, {"description": "Footprint CMH1"}]}],
        "unconnected_items": [{"type": "unconnected_items", "severity": "error", "description": "u", "items": [
            {"description": "PTH pad 2 [D] of RV12", "pos": {"x": 5, "y": 5}}]}]}
    rows, summ = O.classify(drc, doc, {}, prof="control")
    assert [r["group"] for r in rows] == ["panel", "main", "S1", "panel"]
    assert rows[0]["place"] is not None and 3.0 <= rows[0]["place"][0] <= 3.0 + 0.5   # track geometry by uuid
    assert summ["panel"] == {"error": 1, "unconnected": 1} and summ["S1"] == {"error": 1} and "power" not in summ
    assert summ["errors"] == 3 and summ["unconnected"] == 1
    cls = O.drc_classes(rows, [{"refs": ["S1", "CMH1"]}], groups=["main", "panel", "S1"])
    assert list(cls) == ["main", "panel", "S1"]
    assert cls["panel"]["short (two nets on one copper)"]["n"] == 1 and cls["main"]["courtyards_overlap (all pairs)"]["n"] == 1
    assert list(O.drc_classes([], ())) == ["main", "power"]                       # the synth default


def test_counts_mounting_refs():
    doc = {"footprints": [{"ref": r, "path": "/x", "kind": "part", "pads": []} for r in ("R1", "P3", "CMH1", "MH2")],
           "tracks": [], "vias": [], "zones": [], "nets": []}
    c = O.counts(doc, {"stats": {}}, mounting=["CMH1"])
    assert (c["parts"], c["wire_pads_P"], c["mounting_MH"]) == (2, 1, 1)          # MH2 is a part here
    c = O.counts(doc, {"stats": {}})
    assert (c["parts"], c["wire_pads_P"], c["mounting_MH"]) == (2, 1, 1)          # default: MH<n>; CMH1 a part


def test_main_profile_argument(monkeypatch):
    seen = []
    monkeypatch.setattr(O, "build", lambda out, run_drc=True, underlay=True, prof="synth": seen.append((out, run_drc,
                                                                                                        underlay, prof)))
    O.main(["build"])
    O.main(["build", "--profile", "control", "--no-drc", "--out", "work/x"])
    assert seen == [(None, True, True, "synth"), (pathlib.Path("work/x"), False, True, "control")]


def test_write_project_rules_of_profile(tmp_path):
    board = tmp_path / "control-orig.kicad_pcb"
    p = O.profile("control")
    O.write_project(board, O.cfg_load(p["build"]), (), prof=p)
    assert (tmp_path / "control-orig.kicad_dru").read_bytes() == pathlib.Path(str(p["rules"]) + ".kicad_dru").read_bytes()
    pro = json.loads((tmp_path / "control-orig.kicad_pro").read_text())
    assert pro["meta"]["filename"] == "sh101-control-orig.kicad_pro"
    assert B._sha(tmp_path / "control-orig.kicad_sch") == json.loads((O.DATA / "netlists.lock").read_text())[
        "control_orig"]["schematic_sha256"]


def _need_build():
    if not (CBUILD / "control-orig.doc.json").exists():
        pytest.skip("python -m sc.origboard build --profile control not run")


def test_schematic_netlist_profile(monkeypatch, tmp_path):
    _need_build()
    seen = []

    def fake(sch, xml):
        seen.append(pathlib.Path(sch))
        pathlib.Path(xml).write_text((CBUILD / "control-orig-netlist.xml").read_text())
    monkeypatch.setattr(N, "export_netlist", fake)
    p2n, nl, sha = O.schematic_netlist(tmp_path, "control")
    assert seen == [O.profile("control")["schematic"]] and (tmp_path / "control-orig-netlist.xml").exists()
    lock = json.loads((O.DATA / "netlists.lock").read_text())["control_orig"]
    assert sha == lock["netlist_sha256"] and len(nl["nets"]) == lock["nets"]


def test_control_board_doc():
    """The built control document: 143 schematic objects, S1 on its restored pose, panel pads on library places with
    schematic nets, CMH, no power block items, own variant / sheet file."""
    _need_build()
    doc = json.loads((CBUILD / "control-orig.doc.json").read_text())
    res = json.loads((CBUILD / "result.json").read_text())
    assert (doc["variant"], doc["task"], doc["sheetfile"]) == ("control-orig", "C4-d", "control-orig.kicad_sch")
    assert res["counts"]["schematic_objects"] == 143 and res["profile"]["schematic_not_on_board"] == []
    assert (res["counts"]["parts"], res["counts"]["wire_pads_P"], res["counts"]["mounting_MH"]) == (74, 51, 18)
    fp = {f["ref"]: f for f in doc["footprints"]}
    s1 = json.loads((O.DATA / "control" / "placement.json").read_text())["restored"]["S1"]
    assert fp["S1"]["xy"] == [s1["x"], s1["y"]] and fp["S1"]["lib"] == "sh101-rb:SW_CK_L202"
    for r in PANEL:                                  # Task C4-w (R54 Q3-A): an NPTH lug (build.json lug_npth) has no net
        assert all(q.get("no_drawing_pad") for q in fp[r]["pads"] if not q.get("npth")), r
    assert all(q["net"] for r in PANEL for q in fp[r]["pads"] if not q.get("npth"))
    assert [(r, q["drill"]) for r in PANEL for q in fp[r]["pads"] if q.get("npth")] == [("RV17", 1.7)]
    assert not [t for t in doc["tracks"] if t["id"].startswith("6b2:")]
    assert not [f for f in doc["footprints"] if "not drilled" in str(f.get("value"))]
    assert res["netlist_sha256"] == json.loads((O.DATA / "netlists.lock").read_text())["control_orig"]["netlist_sha256"]


def test_control_scan_underlay_uuid():
    _need_build()
    p = CBUILD / "control-orig-scan.kicad_pcb"
    if not p.exists():
        pytest.skip("built without the underlay")
    ns = O.cfg_load(O.profile("control")["build"])["uuid_namespace"]
    assert str(uuid.uuid5(uuid.UUID(ns), "orig:scan-underlay")) in p.read_text()
