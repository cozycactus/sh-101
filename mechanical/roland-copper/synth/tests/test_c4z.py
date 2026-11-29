"""Task C4-z (25.11.2026): S2.10 (S2-COMMON_2) by the user's answer R60 (option A of work/task-C4/questions-y/s2-10.md) and the R59
gap-1 bridge relaid by 13b; records c4z-* on top of y-3, the S2 window re-planned (plan.py --pin-first S2:10,8); build z-2."""
import json
import math
import pathlib
import subprocess
import sys

import pytest

SYN = pathlib.Path(__file__).resolve().parents[1]
Z = SYN / "work/task-C4/z"
B = SYN / "work/task-C4/build/z-2"
Y3 = SYN / "work/task-C4/build/y-3"
CUR = json.loads((SYN / "data/control/curation.json").read_text())
CFG = json.loads((SYN / "data/control/build.json").read_text())
NET = "Net-(S2-COMMON_2)"
LOCK_NL = "64ca3b1f3d19ba2539a6c11f9031740c915464a444fd68177fb7f1a057b8fd8b"
REP = ["c4z-s2-r172-0", "c4z-s2-r172-1", "c4z-s2-cut-j", "c4z-s2-u18-seam"]   # C4-z2: c4z-s2-sub-b0 / -b1 -> c4z2-s2-sub-straight
REP2 = ["c4z2-q8-trim-stub", "c4z2-s2-sub-straight"]
B2 = SYN / "work/task-C4/build/z2-1"


def _live(rows):
    return [r for r in rows if r["severity"] == "error" and not r["excluded"]]


def test_records_last():
    rep, nets = CUR["repairs"], CUR["nets"]
    n72 = sum(1 for r in rep if r["id"].startswith(("r67-", "r67m-", "c4r67-", "c4r72-")))     # C4-r72: r67*-* last of all, after c4z2-*
    assert n72 and all(r["id"].startswith(("r67-", "r67m-", "c4r67-", "c4r72-")) for r in rep[len(rep) - n72:])
    rep = rep[:len(rep) - n72]
    assert [r["id"] for r in rep[-len(REP2):]] == REP2                      # C4-z2: c4z2-* last, after c4z-*
    rep = rep[:-len(REP2)]
    assert [r["id"] for r in rep[-len(REP):]] == REP and [r["id"] for r in rep if r["id"].startswith("c4z-")] == REP
    nets = [r for r in nets if not r["id"].startswith("c4r67-")]          # C4-r72: the RV9 pin stubs come after
    assert nets[-1]["id"] == "c4z-s2-com2-wire" and [r["id"] for r in nets if r["id"].startswith("c4z-")] == ["c4z-s2-com2-wire"]
    for r in rep[-len(REP):]:
        assert r["user_ok"] == "R23 / R24 / R60" and r.get("what") and r.get("why") and r.get("checked") and NET in r["nets"]
        if r["kind"] == "bridge":
            assert r["width_mm"] == (0.4 if r["id"] == "c4z-s2-u18-seam" else 0.5) and r["into_mm"] == 0.15
    cut = next(r for r in rep if r["id"] == "c4z-s2-cut-j")
    assert cut["kind"] == "cut" and cut["comps"] == [126] and cut["r_mm"] == 0.3 and cut["at"] == [141.48, 216.27]
    w = nets[-1]
    assert w["wire"] and w["width_mm"] == 0.6 and w["user_ok"] == "R60" and w["nets"] == [NET]
    assert w["a"] == [382.35, 200.4] and w["b"] == [382.0, 209.0] and "c4z-s2-com2-wire" not in CFG["j_wire_detours"]
    assert not [e for e in CFG["drc_exclusions"] if str(e.get("id", "")).startswith("X-C4Z")]


def test_s2_replanned_pin10_first():
    sys.path.insert(0, str(SYN / "work/task-C4/panel"))
    import plan as PLN
    assert PLN.PIN_FIRST == {}                                       # off unless --pin-first (older regens unchanged)
    assert "--pin-first S2:10,8 " in (Z / "regen_z.sh").read_text()
    d = json.loads((SYN / "work/task-C4/panel/plan-records/S2.json").read_text())
    assert d["questions"] == [] and d["net_assign"] == [{"comp": 134, "net": NET, "why": "a bridge / wire of the pin reaches this bare piece"}]
    ids = {r["id"] for r in d["repairs"]}
    assert {f"c4b-s2-pin10-9-{k}" for k in range(5)} <= ids and not {"c4b-s2-pin8-7-0", "c4b-s2-pin8-7-1"} & ids
    assert {n["id"] for n in d["nets"]} == {"c4b-s2-pin6-5-wire", "c4b-s2-pin7-6-wire", "c4b-s2-pin8-7-wire", "c4b-s2-pin9-8-wire"}
    assert {"comp": 134, "net": NET, "why": "a bridge / wire of the pin reaches this bare piece", "ref": "S2"} in CUR["net_assign"]
    q = json.loads((SYN / "work/task-C4/panel/plan-questions.json").read_text())
    assert "S2.10" not in json.dumps(q, ensure_ascii=False)
    # the other parts' plans as before C4-z
    for p in (Z / "before/plan-records").glob("*.json"):
        if p.name not in ("S2.json", "_summary.json", "_dryrun.json"):
            assert p.read_bytes() == (SYN / "work/task-C4/panel/plan-records" / p.name).read_bytes(), p


def test_writer_roundtrip(tmp_path):
    for f in ("curation.json", "build.json"):
        (tmp_path / f).write_text((SYN / "data/control" / f).read_text())
    py = [sys.executable, "-I", "-B", str(Z / "c4z.py")]
    subprocess.run(py + ["--pre", "--into", str(tmp_path)], check=True, capture_output=True, cwd=SYN)
    c = json.loads((tmp_path / "curation.json").read_text())
    assert c["repairs"] == [r for r in CUR["repairs"] if not r["id"].startswith("c4z-")]
    subprocess.run(py + ["--write", "--into", str(tmp_path)], check=True, capture_output=True, cwd=SYN)
    subprocess.run([sys.executable, "-I", "-B", str(SYN / "work/task-C4/r72/c4r72.py"), "--write", "--into", str(tmp_path)],
                   check=True, capture_output=True, cwd=SYN)        # Task C4-r72: its records last
    for f in ("curation.json", "build.json"):
        assert (tmp_path / f).read_text() == (SYN / "data/control" / f).read_text(), f


@pytest.mark.skipif(not (B / "result.json").exists(), reason="build z-2 not made")
def test_build_z2():
    r = json.loads((B / "result.json").read_text())
    assert r["netlist_sha256"] == LOCK_NL and r["conflicts"] == []
    dr = r["drc"]
    assert (dr["errors"], dr["unconnected"], dr["parity"], dr["excluded"]) == (0, 0, 0, 10)
    assert all(x["applied"] for x in dr["unconnected_exclusions"] + dr["pair_exclusions"])
    nc = r["build"]["net_check"]
    assert nc["touches"] == 0 and nc["mismatches"] == 0
    assert _live(json.loads((B / "drc-classified.json").read_text())) == []
    old = _live(json.loads((Y3 / "drc-classified.json").read_text()))
    assert [(x["type"], x["nets"]) for x in old] == [("unconnected_items", [NET])]
    assert "Net-(S2-COMMON_2)" not in r["opens"] and "Net-(C61-Pad1)" not in r["opens"]


@pytest.mark.skipif(not (B / "result.json").exists(), reason="build z-2 not made")
def test_copper_z2():
    d, d0 = (json.loads((b / "control-orig.doc.json").read_text()) for b in (B, Y3))
    tr = {t["id"]: t for t in d["tracks"]}
    tr0 = {t["id"]: t for t in d0["tracks"]}
    roland = lambda i: i.startswith("t")                               # noqa: E731
    gone = sorted(i for i in tr0 if roland(i) and i not in tr)
    assert gone == ["t0224.001", "t0224.002"]                          # the cut under 'J' only
    for i, t in tr.items():
        if roland(i) and i in tr0:
            assert t["start"] == tr0[i]["start"] and t["end"] == tr0[i]["end"] and t["width_mm"] == tr0[i]["width_mm"], i
    assert {x["id"] for x in d["zones"]} == {x["id"] for x in d0["zones"]}
    want = {"t0284.000": NET, "t0275.000": NET, "t0223.000": NET, "t0221.000": NET, "t0224.000": NET, "J:J-1158-1681": NET,
            "t0020.000": NET, "t0032.000": NET, "t0148.000": NET, "r.c4b-s2-pin10-9-0": NET, "J:c4z-s2-com2-wire": NET,
            "t0224.003": "Net-(C61-Pad1)", "t0225.000": "Net-(C61-Pad1)", "J:c4b-s2-pin8-7-wire": "Net-(J1-Pin_11)"}
    assert {i: tr[i]["net"] for i in want} == want
    w = tr["J:c4z-s2-com2-wire"]
    assert w["layer"] == "F.Cu" and w["width_mm"] == 0.6 and abs(math.dist(w["start"], w["end"]) - 8.61) < 0.01
    v = sorted(x["xy"] for x in d["vias"] if x.get("of") == "c4z-s2-com2-wire")
    assert v == [[382.0, 209.0], [382.35, 200.4]] and all(x["net"] == NET for x in d["vias"] if x.get("of") == "c4z-s2-com2-wire")
    # R59 gap 1 relaid (13b): parts 0 / 1a / 1b / 2, still one J6-Pin_4
    g = [tr[f"r.c4y-rv22-gap1-bridge-{k}"] for k in ("0", "1a", "1b", "2")]
    assert all(t["net"] == "Net-(J6-Pin_4)" and t["width_mm"] == 0.5 for t in g) and "r.c4y-rv22-gap1-bridge-1" not in tr


def test_bridge_checks_file():
    rows = json.loads((Z / "bcheck-all-y3.json").read_text())
    assert {r["id"] for r in rows} == {"c4z-s2-r172-0", "c4z-s2-r172-1", "c4z-s2-sub-b0", "c4z-s2-sub-b1", "c4z-s2-u18-seam",
                                       "c4y-rv22-gap1-bridge-0", "c4y-rv22-gap1-bridge-1a", "c4y-rv22-gap1-bridge-1b", "c4y-rv22-gap1-bridge-2"}
    assert all(r["ok"] and r["min_clear"] >= 0.2 for r in rows)
    reader = json.loads((Z / "bridges-for-reader.json").read_text())
    assert len(reader["bridges"]) == 9


def test_z2_records():
    rep = {r["id"]: r for r in CUR["repairs"]}
    cut, br = rep["c4z2-q8-trim-stub"], rep["c4z2-s2-sub-straight"]
    assert cut["kind"] == "cut" and cut["comps"] == [27] and cut["r_mm"] == 0.05 and cut["user_ok"] == "R24" and not cut.get("elements")
    assert br["kind"] == "bridge" and br["width_mm"] == 0.5 and br["a"] == [292.673, 196.447] and br["b"] == [294.656, 197.48]
    assert br["user_ok"] == "R23 / R24 / R60" and br["nets"] == [NET] and "c4z-s2-sub-b0" not in rep and "c4z-s2-sub-b1" not in rep
    assert "c4z2.py --pre" in (SYN / "work/task-C4/z2/regen_z2.sh").read_text()


@pytest.mark.skipif(not (B2 / "result.json").exists(), reason="build z2-1 not made")
def test_build_z21():
    r = json.loads((B2 / "result.json").read_text())
    dr = r["drc"]
    assert r["netlist_sha256"] == LOCK_NL and r["conflicts"] == [] and (dr["errors"], dr["unconnected"], dr["parity"], dr["excluded"]) == (0, 0, 0, 10)
    assert r["build"]["net_check"]["touches"] == 0 and r["build"]["net_check"]["mismatches"] == 0
    d, d0 = (json.loads((b / "control-orig.doc.json").read_text()) for b in (B2, B))
    tr, tr0 = {t["id"]: t for t in d["tracks"]}, {t["id"]: t for t in d0["tracks"]}
    assert sorted(set(tr0) - set(tr)) == ["r.c4z-s2-sub-b0", "r.c4z-s2-sub-b1", "t0022.000~0", "t0022.001"]
    assert sorted(set(tr) - set(tr0)) == ["r.c4z2-s2-sub-straight", "t0022.001~0"]
    for i, t in tr.items():
        if i in tr0:
            assert t["start"] == tr0[i]["start"] and t["end"] == tr0[i]["end"], i
    st, b = tr["t0022.001~0"], tr["r.c4z2-s2-sub-straight"]
    assert st["net"] == "Net-(R190-Pad2)" and min(st["start"][1], st["end"][1]) - st["width_mm"] / 2 > 197.35   # top 197.10 -> 197.39
    assert b["net"] == NET
    rows = json.loads((SYN / "work/task-C4/z2/bcheck-z21.json").read_text())
    assert rows[0]["ok"] and rows[0]["min_clear"] >= 0.25
