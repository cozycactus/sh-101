"""Task C4-t (25.11): the decided places g-04 (RV21.3 on the J11-Pin_2 bus, R48) and g-07 (NPTH S2 / S3) in the control
orig copper -- plan.py NPTH holes as obstacles of the plan's own copper (S2 / S3 replanned, the S2.7 wire kept),
plan.mark_held "held_c4t" (g-04 no longer waits, not a jumpers.py row), work/task-C4/t/c4t.py records (cut + F.Cu jumper,
vias in the window, <= 12 mm), f_merge keeping c4t-* last with a WARNING when a held_c4t cut is missing, the bases without
c4t, sc.origboard board_item "npth:" + pair_exclusions of non-footprint items (X-C4T-* hole_clearance), the build t-1."""
import json
import pathlib
import subprocess
import sys

import pytest
from shapely.geometry import LineString, Point, box

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN))
sys.path.insert(0, str(SYN / "work" / "task-C4" / "panel"))
sys.path.insert(0, str(SYN / "work" / "task-C4" / "k"))
import plan as PLN  # noqa: E402
from sc import origboard as O  # noqa: E402

CUR = json.loads((SYN / "data/control/curation.json").read_text())
CFG = json.loads((SYN / "data/control/build.json").read_text())
PLAN = SYN / "work/task-C4/panel/plan-records"
TCUTS = {r["id"]: r for r in CUR["repairs"] if r["id"].startswith("c4t-")}
TWIRES = {r["id"]: r for r in CUR["nets"] if r["id"].startswith("c4t-")}
BUILD = SYN / "work/task-C4/build/t-1"
# NPTH holes of S2 / S3 (Grayhill 56DP30 locating pegs, drill 1.0) at the library place
NPTH = {"S2": [(122.688, 218.889), (120.518, 227.929)], "S3": [(181.174, 218.939), (179.004, 227.978)]}


def _plan(ref):
    return json.loads((PLAN / f"{ref}.json").read_text())


def _hole_gap(g):
    return min(g.distance(Point(xy)) - 0.5 for lst in NPTH.values() for xy in lst)


# ---------------------------------------------------------------- g-04: held_c4t, not a c4k row
def test_g04_held_row_is_made_by_c4t_not_waiting():
    h = next(h for h in _plan("RV21")["held"] if h["id"] == "c4b-rv21-cut-3-6-held-15")
    assert not h.get("held_wait") and h["held_r48"] == "R48" and h["held_net"] == "Net-(J11-Pin_2)"
    assert h["held_c4t"] == "c4t-rv21-cut-3-6-j11pin2" == PLN.c4t_cut_id("RV21", "3-6", "Net-(J11-Pin_2)")
    c = TCUTS[h["held_c4t"]]
    assert c["kind"] == "cut" and c["comps"] == h["comps"] == [15] and c["at"] == h["at"] and c["r_mm"] == h["r_mm"]
    assert c["user_ok"] == "R48" and c["c4t_held"] == {"ref": "RV21", "pad": "3-6", "net": "Net-(J11-Pin_2)",
                                                       "plan_id": "c4b-rv21-cut-3-6-held-15"}
    import jumpers as JM
    rows, _ = JM.held_rows("RV21")                     # jumpers.py (c4k) leaves the held_c4t row to c4t.py
    assert {r["tag"] for r in rows} == {"1-4", "2-5"}
    assert not [r for r in CUR["repairs"] if r["id"].startswith("c4k-rv21-cut-3-6")]
    # Task C4-x: qC4-c-01 (RV22) no longer waits -- the plan makes the cut + detour at RV22.2 (C4W_HOLD taken out)
    assert not any(h.get("held_wait") == "qC4-c-01" for h in _plan("RV22")["held"])


def test_plan_questions_g04_done_c4t():
    d = json.loads((SYN / "work/task-C4/panel/plan-questions.json").read_text())
    q = [q for q in d["questions"] if q["ref"] == "RV21" and "c4b-rv21-cut-3-6" in (q.get("held_cuts") or [])]
    assert q and all(x["cls"] == "done-C4-t" for x in q)


# ---------------------------------------------------------------- c4t records
def test_c4t_records_cut_and_jumper():
    assert set(TCUTS) == {"c4t-rv21-cut-3-6-j11pin2", "c4t-s2-cut-npth-s-j1pin11"}
    assert set(TWIRES) == {"c4t-rv21-j11pin2-jw0", "c4t-s2-j1pin11-jw0"}
    s2 = TCUTS["c4t-s2-cut-npth-s-j1pin11"]
    assert s2["user_ok"] == "R44-npth" and s2["comps"] == [179] and abs(s2["r_mm"] - 0.77) < 1e-9
    assert Point(s2["at"]).distance(Point(NPTH["S2"][1])) < 0.002
    win = {"RV21": box(*_plan("RV21")["window_mm"]), "S2": box(*_plan("S2")["window_mm"])}
    for w in TWIRES.values():
        ref = "RV21" if "rv21" in w["id"] else "S2"
        assert w["kind"] == "link" and w["wire"] and w["width_mm"] == 0.6 and w["nets"][0] == TCUTS[w["c4t"]["cuts"][0]]["nets"][0]
        assert w["user_ok"] == TCUTS[w["c4t"]["cuts"][0]]["user_ok"]
        pts = [w["a"]] + CFG["j_wire_detours"].get(w["id"], {}).get("via_mm", []) + [w["b"]]
        assert LineString(pts).length <= 12.0 and abs(LineString(pts).length - w["c4t"]["length_mm"]) < 0.01
        assert all(win[ref].contains(Point(p)) for p in (w["a"], w["b"]))          # vias in the part window
        cut = TCUTS[w["c4t"]["cuts"][0]]
        disc = Point(cut["at"]).buffer(cut["r_mm"])
        assert all(Point(p).distance(disc) >= 0.65 for p in (w["a"], w["b"]))   # vias outside the cut disc
        # the jumper body clears the NPTH holes by the hole clearance
        assert _hole_gap(LineString(pts).buffer(w["width_mm"] / 2)) >= 0.25
        assert all(_hole_gap(Point(p).buffer(0.65)) >= 0.25 for p in (w["a"], w["b"]))


def test_c4t_records_last_and_write_idempotent(tmp_path):
    ids = [r["id"] for r in CUR["repairs"]]
    assert max(i for i, x in enumerate(ids) if x.startswith("c4k-")) < min(i for i, x in enumerate(ids) if x.startswith("c4t-"))
    nids = [r["id"] for r in CUR["nets"]]
    assert max(i for i, x in enumerate(nids) if x.startswith("c4k-")) < min(i for i, x in enumerate(nids) if x.startswith("c4t-"))
    sys.path.insert(0, str(SYN / "work" / "task-C4" / "t"))
    import c4t as CT
    import jumpers as JM
    cur, bld = tmp_path / "curation.json", tmp_path / "build.json"
    cur.write_text((SYN / "data/control/curation.json").read_text())
    bld.write_text((SYN / "data/control/build.json").read_text())
    JM.write(cur, bld)                                  # c4k written again: c4t stay last
    CT.write(cur, bld, [json.loads(p.read_text()) for p in sorted(CT.REC.glob("*.json"))])
    sys.path.insert(0, str(SYN / "work/task-C4/r72"))
    import c4r72                                        # Task C4-r72: its records last, the wires it drops dropped
    c4r72.write_files(cur, bld)
    assert cur.read_text() == (SYN / "data/control/curation.json").read_text()
    assert json.loads(bld.read_text()) == CFG                     # (j_wire_detours key order: jumpers.write puts c4k last)


def test_f_merge_keeps_c4t_and_warns_without_it(tmp_path):
    def run(cur):
        p = tmp_path / "in.json"
        p.write_text(json.dumps(cur))
        r = subprocess.run([sys.executable, "-I", "-B", str(SYN / "work/task-C4/build/f_merge.py"), "--curation", str(p),
                            "--build", str(SYN / "data/control/build.json"), "--out", str(tmp_path / "o")],
                           capture_output=True, text=True, cwd=SYN)
        assert r.returncode == 0, r.stderr
        return r.stdout, json.loads((tmp_path / "o/curation.json").read_text())
    out, merged = run(CUR)
    assert "WARNING" not in out and '"held_without_c4t": []' in out
    assert [r["id"] for r in merged["repairs"] if r["id"].startswith("c4t-")] == [r for r in TCUTS]
    # last before the c4v-* records (Task C4-v: the plan's own wires laid after c4t stay last of all)
    _xp = lambda i: (i.startswith("c4x-") and not i.startswith("c4x-q1-")) or i.startswith(("c4y-", "c4z-", "c4z2-"))      # noqa: E731   (Task C4-x: POST group after c4w; C4-y / C4-z after it)
    assert [r["id"] for r in merged["repairs"] if not r["id"].startswith(("c4v-", "c4w-")) and not _xp(r["id"])][-len(TCUTS):] == list(TCUTS)   # C4-w: c4w-* after c4v
    out, _ = run(dict(CUR, repairs=[r for r in CUR["repairs"] if r["id"] != "c4t-rv21-cut-3-6-j11pin2"]))
    assert "WARNING (C4-t)" in out and "c4t-rv21-cut-3-6-j11pin2" in out


def test_bases_have_no_c4t():
    """the docs the plan (plan-doc) and the routers (k/base-doc.json) read carry neither c4k nor c4t copper."""
    for p in (SYN / "work/task-C4/build/plan-doc/control/control-orig.doc.json", SYN / "work/task-C4/k/base-doc.json"):
        d = json.loads(p.read_text())
        assert not [t for t in d["tracks"] if t["id"].startswith(("J:c4t-", "J:c4k-"))], p
        assert not [v for v in d["vias"] if str(v.get("of", "")).startswith(("c4t-", "c4k-"))], p
        ids = {t["id"] for t in d["tracks"]}
        assert "t0036.011" in ids and ("t0348.001~0~0" in ids or "t0348.001" in ids), p      # not cut by c4t
    src = (SYN / "work/task-C4/build/f_trial.py").read_text() + (SYN / "work/task-C4/k/trial.py").read_text()
    assert '"c4t-"' in src


# ---------------------------------------------------------------- plan: NPTH as obstacles
def test_plan_npth_obstacles_s2_s3():
    assert PLN.NPTH_OBST and abs(PLN.NPTH_R_EXTRA - (PLN.HOLE_CLR - PLN.CLR - PLN.MARGIN_CLR + PLN.NPTH_MARGIN)) < 1e-12
    for ref in ("S2", "S3"):
        d = _plan(ref)
        for r in d["repairs"]:
            if r["kind"] == "bridge":
                assert _hole_gap(LineString([r["a"], r["b"]]).buffer(r["width_mm"] / 2)) >= 0.25, r["id"]
        for l_ in d["nets"]:
            pts = [l_["a"]] + l_.get("via_mm", []) + [l_["b"]]            # a = via, b = pin (as f_merge / the build)
            assert _hole_gap(LineString(pts).buffer(0.3)) >= 0.25, l_["id"]
            assert _hole_gap(Point(l_["a"]).buffer(0.65)) >= 0.25, l_["id"]
    assert "c4b-s2-pin7-6-wire" in {l_["id"] for l_ in _plan("S2")["nets"]}     # kept (0.259 mm from the north NPTH)
    assert not [q for q in _plan("S2")["questions"] if q.get("pad") == "7"]


# ---------------------------------------------------------------- builder: npth items, pair exclusions
_FP = '''
	(footprint "x:SW"
		(layer "F.Cu")
		(uuid "fp-uuid")
		(at 10 20 90)
		(property "Reference" "S9"
		)
		(pad "1" thru_hole circle
			(at 1 0)
			(size 1.6 1.6)
			(uuid "pad-1")
		)
		(pad "" np_thru_hole circle
			(at 2 0)
			(size 1 1)
			(drill 1)
			(uuid "np-0")
		)
		(pad "" np_thru_hole circle
			(at -2 0.5)
			(size 1 1)
			(drill 1)
			(uuid "np-1")
		)
	)
'''


def test_board_item_npth_and_pair_exclusion_of_items():
    import uuid
    ns = "2dcff712-726c-5962-b85b-97fd5b8096f7"
    u = str(uuid.uuid5(uuid.UUID(ns), "control-orig:track:t9.000/1"))
    txt = "(kicad_pcb\n" + _FP + f'\t(segment\n\t\t(start 1 2)\n\t\t(end 3 4)\n\t\t(width 0.6)\n\t\t(uuid "{u}")\n\t)\n)\n'
    u0, p0 = O.board_item(txt, "npth:S9.0", ns, "control-orig")
    u1, p1 = O.board_item(txt, "npth:S9.1", ns, "control-orig")
    assert (u0, u1) == ("np-0", "np-1")
    assert p0 == [(10000000, 18000000)] and p1 == [(10500000, 22000000)]      # rot 90: (x, y) -> (x + dy, y - dx)
    assert O.board_item(txt, "npth:S9.2", ns, "control-orig") is None
    cfg = {"uuid_namespace": ns, "drc_exclusions": [
        {"id": "X", "type": "hole_clearance", "a": "track:t9.000", "b": "npth:S9.1", "at_nm": [5, 6], "why": "w"}]}
    ex, rows = O.pair_exclusions(txt, cfg, "control-orig")
    assert ex == [[f"hole_clearance|5|6|{u}|np-1", "X: w"]] and rows[0]["uuids"] == [u, "np-1"]
    ex, rows = O.pair_exclusions(txt, cfg)                         # default variant "orig": the track is not found
    assert ex == [] and rows[0]["missing"]


def test_x_c4t_exclusions():
    xs = [e for e in CFG["drc_exclusions"] if str(e.get("id", "")).startswith("X-C4T-")]
    assert {(e["a"], e["b"]) for e in xs} == {("track:t0249.000", "npth:S2.0"), ("track:t0249.001", "npth:S2.0"),
                                             ("track:t0332.002~0", "npth:S3.1")}
    for e in xs:
        assert e["type"] == "hole_clearance" and all(isinstance(v, int) for v in e["at_nm"]) and "0.25" in e["why"]


# ---------------------------------------------------------------- the build
def test_build_t1():
    r_p = BUILD / "result.json"
    if not r_p.exists():
        pytest.skip("no C4-t build")
    r = json.loads(r_p.read_text())
    d = r["drc"]
    assert (d["errors"], d["unconnected"], d["parity"], d["excluded"]) == (25, 33, 0, 8)
    assert all(p["applied"] for p in d["pair_exclusions"]) and len(d["pair_exclusions"]) == 8
    rows = json.loads((BUILD / "drc-classified.json").read_text())
    live = [x for x in rows if not x.get("excluded") and (x["severity"] == "error" or x["section"] == "unconnected_items")]
    assert not [x for x in live if x["type"] == "hole_clearance" and any("NPTH" in i for i in x["items"])]
    win = {r: box(*_plan(r)["window_mm"]).buffer(1.6) for r in ("RV21", "S2", "S3")}
    assert not [x for x in live if any(w.contains(Point(x["place"])) for w in win.values())
                and set(x.get("nets") or []) & {"Net-(J11-Pin_2)", "Net-(J5-Pin_6)", "Net-(J1-Pin_11)", "Net-(J11-Pin_5)"}]
    assert r["seeds"]["net_assign"]["ok"] == r["seeds"]["net_assign"]["records"]          # comp 15 all J11-Pin_2 now
    doc = json.loads((BUILD / "control-orig.doc.json").read_text())
    segs = [t for t in doc["tracks"] if t["id"].startswith("J:c4t-")]
    assert {t["id"][2:].split("~")[0] for t in segs} == set(TWIRES)
    assert all(t["layer"] == "F.Cu" and t["width_mm"] == 0.6 for t in segs)
    assert sum(1 for v in doc["vias"] if str(v.get("of", "")).startswith("c4t-")) == 4
    ids = {t["id"] for t in doc["tracks"]}
    assert "t0036.011" not in ids and "t0036.011~0" in ids and "t0348.001~0~0" not in ids
    # S2.1 / S2.8 (J1-Pin_11) stay on one group with the rest of J1-Pin_11: no unconnected / conflict on it (above) and
    # the new copper at the NPTH keeps the hole clearance
    new = [t for t in doc["tracks"] if t["id"].startswith(("r.c4b-s2-", "r.c4b-s3-", "J:c4t-", "J:c4b-s2-", "J:c4b-s3-"))]
    for t in new:
        g = LineString([t["start"], t["end"]]).buffer(t["width_mm"] / 2)
        assert _hole_gap(g) >= 0.25, t["id"]
