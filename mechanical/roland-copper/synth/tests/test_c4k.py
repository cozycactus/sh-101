"""Task C4-k (user R48 / R49): the held cuts of the panel plan are made with F.Cu jumpers over them --
the per-wire width of a hand J wire (sc.winboard.hand_wires -> sc.origboard / winboard track), the records of
work/task-C4/k/jumpers.py in the live control curation (cuts keep comps, wires clear of our pads and of each other, vias in
the window), the idempotent write, f_merge.py keeping the c4k-* records after the plan, plan.py marking the held cuts the
curation makes (held_c4k)."""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest
from shapely.geometry import LineString, Point, box

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN))
sys.path.insert(0, str(SYN / "work" / "task-C4" / "panel"))
sys.path.insert(0, str(SYN / "work" / "task-C4" / "k"))
import plan as PLN  # noqa: E402
from sc import winboard as W  # noqa: E402

CUR = json.loads((SYN / "data/control/curation.json").read_text())
CFG = json.loads((SYN / "data/control/build.json").read_text())
REC = SYN / "work/task-C4/k/records"
KCUTS = [r for r in CUR["repairs"] if r["id"].startswith("c4k-")]
KWIRES = [r for r in CUR["nets"] if r["id"].startswith("c4k-")]


# ---------------------------------------------------------------- builder: width per wire
def test_hand_wire_width_is_carried_only_when_given():
    cur = {"nets": [{"id": "w1", "kind": "link", "wire": True, "a": [0, 0], "b": [5, 0]},
                    {"id": "w2", "kind": "link", "wire": True, "a": [0, 2], "b": [5, 2], "width_mm": 1.0}]}
    js = {j["id"]: j for j in W.hand_wires(cur, [])}
    assert "width_mm" not in js["w1"]                     # synth / older wires: J_WIDTH_MM as before
    assert js["w2"]["width_mm"] == 1.0


def test_built_doc_wire_widths():
    doc_p = SYN / "work/task-C4/build/t-2/control-orig.doc.json"     # Task C4-u: the build with today's c4k wires (was p-3,
    #   k-2; C4-u re-routed the c4k jumpers of RV14 after its plan wires moved: j2pin2-jw0 / j2pin4-jw3 new)
    if not doc_p.exists():
        pytest.skip("no C4-k build")
    doc = json.loads(doc_p.read_text())
    want = {w["id"]: w.get("width_mm", W.J_WIDTH_MM) for w in KWIRES}
    segs = [t for t in doc["tracks"] if t["id"].startswith("J:c4k-")]
    assert {t["id"][2:].split("~")[0] for t in segs} == set(want)
    assert all(t["width_mm"] == want[t["id"][2:].split("~")[0]] and t["layer"] == "F.Cu" for t in segs)
    other = [t for t in doc["tracks"] if t["id"].startswith("J:") and not t["id"].startswith("J:c4k-")]
    assert other and all(t["width_mm"] == W.J_WIDTH_MM for t in other)          # every other J wire unchanged


# ---------------------------------------------------------------- the records
PLAN = SYN / "work/task-C4/panel/plan-records"


def _held(pred):
    return {(ref, h["id"].split("-cut-", 1)[1].split("-held-")[0], h["held_net"]): h
            for ref in PLN.ORDER for h in json.loads((PLAN / f"{ref}.json").read_text())["held"] if pred(h)}


def test_c4k_records_in_the_curation():
    # Task C4-t: a held row marked "held_c4t" (g-04, RV21 3-6) is made by a c4t-* record, not c4k (tests/test_c4t.py)
    todo = _held(lambda h: h.get("held_r48") in ("R48", "R49") and not h.get("held_wait") and not h.get("held_c4t"))
    made = {(r["c4k_held"]["ref"], r["c4k_held"]["pad"], r["c4k_held"]["net"]): r for r in KCUTS}
    assert set(made) == set(todo) and len(KCUTS) == len(made)          # one c4k cut per held R48 / R49 cut, no other
    assert all(made[k]["user_ok"] == todo[k]["held_r48"] and made[k]["comps"] == todo[k]["comps"] for k in made)
    assert KWIRES
    for r in KCUTS:                                       # a cut without comps would cut every piece in the disc
        assert r["kind"] == "cut" and r["comps"] and r["pads_ok"] and r["c4k_held"]["net"] == r["nets"][0]
    for w in KWIRES:
        assert w["kind"] == "link" and w["wire"] and w["width_mm"] in (0.6, 0.8, 1.0, 1.27, 1.5, 2.0)
        assert w["id"] in CFG["j_wire_detours"] or len(w.get("via_mm", [])) == 0
    # the c4k records come after every c4b record (their cuts act after the c4b bridges)
    ids = [r["id"] for r in CUR["repairs"]]
    assert max(i for i, x in enumerate(ids) if x.startswith("c4b-")) < min(i for i, x in enumerate(ids) if x.startswith("c4k-"))


def test_no_held_wait_cut_is_made():
    wait = set(_held(lambda h: h.get("held_wait")))
    made = {(r["c4k_held"]["ref"], r["c4k_held"]["pad"], r["c4k_held"]["net"]) for r in KCUTS}
    assert not wait & made            # Task C4-x: the last waiting cut (qC4-c-01, RV22.2) is made by the plan itself -- wait may be empty


def _wire_geom(w):
    pts = [w["a"]] + CFG["j_wire_detours"].get(w["id"], {}).get("via_mm", []) + [w["b"]]
    return LineString(pts).buffer(w["width_mm"] / 2)


def test_wires_clear_each_other_and_our_pads():
    PLN.DOC_PATH = SYN / "work/task-C4/k/base-doc.json"
    PLN.NETLIST = SYN / "work/task-C4/k/base-netlist.xml"
    if not PLN.DOC_PATH.exists():
        pytest.skip("no C4-k base doc")
    B = PLN.Board()
    ours = [p["geom"] for lst in B.ours.values() for p in lst]
    gs = {w["id"]: _wire_geom(w) for w in KWIRES}
    vias = {w["id"]: [Point(w[e]).buffer(0.65) for e in ("a", "b")] for w in KWIRES}
    for wid, g in gs.items():
        assert min(g.distance(p) for p in ours) >= 0.2 - 1e-3
        assert min(v.distance(p) for v in vias[wid] for p in ours) >= 0.2 - 1e-3
        for o, h in gs.items():
            if o != wid:
                assert g.distance(h) >= 0.2 - 1e-3 and min(v.distance(h) for v in vias[wid]) >= 0.2 - 1e-3


def test_vias_in_the_part_window():
    for p in REC.glob("*.json"):
        rec = json.loads(p.read_text())
        win = box(*rec["window_mm"]).buffer(1e-6)
        for w in rec["wires"]:
            inside = all(win.contains(Point(w[e])) for e in ("a", "b"))
            assert inside or w["c4k"]["via_outside_window"]           # the fallback is flagged (RV12 J11-Pin_5)
            if not inside:
                assert all(box(*rec["window_mm"]).buffer(1.5 + 1e-6).contains(Point(w[e])) for e in ("a", "b"))


# ---------------------------------------------------------------- write / merge / plan
def test_write_is_idempotent(tmp_path):
    import jumpers as JM
    c, b = tmp_path / "c.json", tmp_path / "b.json"
    shutil.copyfile(SYN / "data/control/curation.json", c)
    shutil.copyfile(SYN / "data/control/build.json", b)
    JM.write(c, b)
    one = (c.read_text(), b.read_text())
    JM.write(c, b)
    assert (c.read_text(), b.read_text()) == one
    sys.path.insert(0, str(SYN / "work/task-C4/r72"))
    import c4r72                                                      # Task C4-r72: its records last, the wires it drops dropped
    c4r72.write_files(c, b)
    assert json.loads(c.read_text()) == CUR and json.loads(b.read_text()) == CFG     # the live files are this write


def _merge(tmp_path, cur):
    c, b = tmp_path / "c.json", tmp_path / "b.json"
    c.write_text(json.dumps(cur))
    shutil.copyfile(SYN / "data/control/build.json", b)
    out = tmp_path / "out"
    r = subprocess.run([sys.executable, "-I", "-B", str(SYN / "work/task-C4/build/f_merge.py"), "--curation", str(c),
                        "--build", str(b), "--out", str(out)], capture_output=True, text=True, cwd=SYN, check=True)
    return json.loads((out / "curation.json").read_text()), r.stdout


def test_f_merge_keeps_c4k_after_the_plan(tmp_path):
    cur = json.loads(json.dumps(CUR))
    k = [r for r in cur["repairs"] if r["id"].startswith("c4k-")]
    cur["repairs"] = k + [r for r in cur["repairs"] if not r["id"].startswith("c4k-")]       # c4k first on purpose
    got, out = _merge(tmp_path, cur)
    ids = [r["id"] for r in got["repairs"]]
    assert [r["id"] for r in got["repairs"] if r["id"].startswith("c4k-")] == [r["id"] for r in k]
    assert max(i for i, x in enumerate(ids) if x.startswith("c4b-")) < min(i for i, x in enumerate(ids) if x.startswith("c4k-"))
    assert {w["id"] for w in got["nets"] if w["id"].startswith("c4k-")} == {w["id"] for w in KWIRES}
    assert "WARNING" not in out and '"held_without_c4k": []' in out


def test_f_merge_warns_when_a_held_cut_has_no_c4k(tmp_path):
    cur = json.loads(json.dumps(CUR))
    gone = next(r for r in cur["repairs"] if r["id"].startswith("c4k-"))
    cur["repairs"] = [r for r in cur["repairs"] if r["id"] != gone["id"]]
    _, out = _merge(tmp_path, cur)
    assert "WARNING (C4-k)" in out and gone["c4k_held"]["pad"] in out


def test_mark_held_names_the_c4k_cut(tmp_path, monkeypatch):
    p = tmp_path / "cur.json"
    p.write_text(json.dumps({"repairs": [{"id": "c4k-px-cut-1-0-nx", "kind": "cut",
                                          "c4k_held": {"ref": "PX", "pad": "1-0", "net": "NX"}}]}))
    monkeypatch.setattr(PLN, "CURATION", p)

    class B_:
        def comp_eff(self, c):
            return {7: "NX", 8: "NW"}[c]
    res = {"ref": "PX", "held": [{"id": "c4b-px-cut-1-0-held-7", "comps": [7]}, {"id": "c4b-px-cut-2-1-held-8", "comps": [8]}]}
    PLN.mark_held(B_(), [res])
    assert res["held"][0]["held_c4k"] == "c4k-px-cut-1-0-nx" and "held_c4k" not in res["held"][1]


def test_jumpers_refuses_a_stale_base_doc():
    """R50 moves RV10 / RV15 / RV16 / RV18: routing their jumpers on the g2-3 doc would use the old pads."""
    import jumpers as JM
    PLN.DOC_PATH, PLN.NETLIST = JM.DOC, JM.NETLIST
    if not JM.DOC.exists():
        pytest.skip("no C4-k base doc")
    B = JM.KBoard()
    assert JM.stale_parts(B) == []
    B.PL = dict(B.PL, RV15=dict(B.PL["RV15"], x=B.PL["RV15"]["x"] + 0.22))
    assert JM.stale_parts(B) == ["RV15"]


def test_plan_questions_c4k_done():
    """the detour questions whose held cuts C4-k made are "done-C4-k"; the user detour questions left are the held_wait places."""
    d = json.loads((SYN / "work/task-C4/panel/plan-questions.json").read_text())
    done = [q for q in d["questions"] if q["cls"] == "done-C4-k"]
    assert done and all(q["kind"] == "detour" for q in done)
    wait = {(k[0], k[2]) for k in _held(lambda h: h.get("held_wait"))}
    left = [(q["ref"], q["net"]) for q in d["questions"] if q["cls"] == "user" and q["kind"] == "detour"]
    assert set(left) <= wait | {(r, "Net-(J4-Pin_1)") for r, _ in wait}   # Task C4-x: no waiting detour question is left
