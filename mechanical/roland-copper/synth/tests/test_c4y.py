"""Task C4-y (25.11.2026): the places behind the controller (J11-Pin_1 / -2 / -5, the two clearances N_e_t0024 at the J11 bus)
and the user's decision R59 (J6-Pin_4 at RV22) as curation records c4y-* on top of x-5; build work/task-C4/build/y-3."""
import json
import math
import pathlib
import subprocess
import sys

import pytest

SYN = pathlib.Path(__file__).resolve().parents[1]
Y = SYN / "work/task-C4/y"
B = SYN / "work/task-C4/build/y-3"
X5 = SYN / "work/task-C4/build/x-5"
CUR = json.loads((SYN / "data/control/curation.json").read_text())
CFG = json.loads((SYN / "data/control/build.json").read_text())
LOCK_NL = "64ca3b1f3d19ba2539a6c11f9031740c915464a444fd68177fb7f1a057b8fd8b"
BRIDGES = {   # id: (net, width)
    "c4y-j2-seam-350": ("Net-(J11-Pin_2)", 0.5), "c4y-j2-seam-369": ("Net-(J11-Pin_2)", 0.5),
    "c4y-j2-s3-outline-n0": ("Net-(J11-Pin_2)", 0.5), "c4y-j2-s3-outline-n1": ("Net-(J11-Pin_2)", 0.5),
    "c4y-j2-s3-outline-s0": ("Net-(J11-Pin_2)", 0.5), "c4y-j2-s3-outline-s1": ("Net-(J11-Pin_2)", 0.5),
    "c4y-j1-s3-label": ("Net-(J11-Pin_1)", 0.5), "c4y-j1-sh101-label": ("Net-(J11-Pin_1)", 0.6),
    "c4y-j5-s3-outline": ("Net-(J11-Pin_5)", 0.6), "c4y-j5-gate-label": ("Net-(J11-Pin_5)", 0.6),
    "c4y-rv22-gap1-bridge-0": ("Net-(J6-Pin_4)", 0.5), "c4y-rv22-gap1-bridge-1a": ("Net-(J6-Pin_4)", 0.5),   # C4-z (13b): part 1 -> 1a + 1b
    "c4y-rv22-gap1-bridge-1b": ("Net-(J6-Pin_4)", 0.5),
    "c4y-rv22-gap1-bridge-2": ("Net-(J6-Pin_4)", 0.5), "c4y-j3-restore-edge": ("Net-(J11-Pin_3)", 0.5)}
# the builds y-1 .. y-3 and the C4-y check files carry the R59 gap-1 bridge as laid in C4-y (part 1 from (491.45, 231.6))
BRIDGES_Y3 = {k: v for k, v in BRIDGES.items() if k not in ("c4y-rv22-gap1-bridge-1a", "c4y-rv22-gap1-bridge-1b")}
BRIDGES_Y3["c4y-rv22-gap1-bridge-1"] = ("Net-(J6-Pin_4)", 0.5)
GONE = [("clearance", ["N_e_t0024.000", "Net-(J11-Pin_2)"]), ("clearance", ["N_e_r.c4b-rv12-detour-8-0-0", "N_e_t0024.000"]),
        ("unconnected_items", ["Net-(J11-Pin_1)"]), ("unconnected_items", ["Net-(J11-Pin_2)"]),
        ("unconnected_items", ["Net-(J11-Pin_5)"]), ("unconnected_items", ["Net-(J6-Pin_4)"]),
        ("unconnected_items", ["Net-(J6-Pin_4)"])]


def _doc():
    return json.loads((B / "control-orig.doc.json").read_text())


def _live(rows):
    return [r for r in rows if r["severity"] == "error" and not r["excluded"]]


def test_records_last_and_labels():
    rep, nets = CUR["repairs"], CUR["nets"]
    y = [r for r in rep if r["id"].startswith("c4y-")]
    later = ("c4z-", "c4z2-", "r67-", "r67m-", "c4r67-", "c4r72-")                                # C4-z / C4-z2 / C4-r72: c4z-*, c4z2-*, r67*-* come after c4y-*
    rep_ = [r for r in rep if not r["id"].startswith(later)]
    nets_ = [r for r in nets if not r["id"].startswith(later)]
    assert all(r["id"].startswith(later) for r in rep[len(rep_):]) and all(r["id"].startswith(later) for r in nets[len(nets_):])
    assert [r["id"] for r in rep_[-len(y):]] == [r["id"] for r in y] and len(y) == 16          # after the c4x POST group
    # Task C4-r72 (R72): the R59 wire c4y-rv22-gap2-wire went to the B.Cu track r67m-rv22-* -- its record is checked on the copy before R72
    assert not [r for r in nets if r["id"].startswith("c4y-")] and "c4y-rv22-gap2-wire" not in CFG["j_wire_detours"]
    pre = json.loads((SYN / "work/task-C4/r72/ctrl/curation-before-r72.json").read_text())
    cfg_pre = json.loads((SYN / "work/task-C4/r72/ctrl/build-before-r72.json").read_text())
    nets_ = [r for r in pre["nets"] if not r["id"].startswith(later)]
    assert [r["id"] for r in pre["nets"] if r["id"].startswith("c4y-")] == ["c4y-rv22-gap2-wire"] and nets_[-1]["id"] == "c4y-rv22-gap2-wire"
    for r in y:
        assert r.get("what") and r.get("why") and r.get("checked") and r.get("user_ok")
        if r["kind"] == "bridge":
            net, w = BRIDGES[r["id"]]
            assert r["nets"] == [net] and r["width_mm"] == w and r["into_mm"] == 0.15
            assert r["user_ok"] == ("R59 / R23 / R24" if r["id"].startswith("c4y-rv22-") else "R23 / R24")
    assert {r["id"] for r in y if r["kind"] == "bridge"} == set(BRIDGES)
    d = [r for r in y if r["kind"] == "drop"]
    assert len(d) == 1 and d[0]["id"] == "c4y-j3-drop-hook" and d[0]["user_ok"] == "R24"
    assert d[0]["elements"] == ["t0399.006", "t0399.007", "fz229"] and set(d[0]["elements_at"]) == set(d[0]["elements"])
    w = nets_[-1]
    assert w["wire"] and w["width_mm"] == 0.6 and w["user_ok"] == "R59" and w["nets"] == ["Net-(J6-Pin_4)"]
    assert w["a"] == [497.7, 245.8] and w["b"] == [491.0731, 243.7445]
    assert cfg_pre["j_wire_detours"]["c4y-rv22-gap2-wire"]["via_mm"] == [[492.35, 245.3]]
    assert not [e for e in CFG["drc_exclusions"] if str(e.get("id", "")).startswith("X-C4Y")]


def test_writer_roundtrip(tmp_path):
    """--pre takes c4y-* out (the rest of the live files stays as it is -- before C4-z this was x-5 byte for byte), --write puts them
    back = the live files (c4z-* stay last)."""
    for f in ("curation.json", "build.json"):
        (tmp_path / f).write_text((SYN / "data/control" / f).read_text())
    py = [sys.executable, "-I", "-B", str(Y / "c4y.py")]
    subprocess.run(py + ["--pre", "--into", str(tmp_path)], check=True, capture_output=True, cwd=SYN)
    c = json.loads((tmp_path / "curation.json").read_text())
    assert c["repairs"] == [r for r in CUR["repairs"] if not r["id"].startswith("c4y-")]
    assert c["nets"] == [r for r in CUR["nets"] if not r["id"].startswith("c4y-")]
    subprocess.run(py + ["--write", "--into", str(tmp_path)], check=True, capture_output=True, cwd=SYN)
    subprocess.run([sys.executable, "-I", "-B", str(SYN / "work/task-C4/r72/c4r72.py"), "--write", "--into", str(tmp_path)],
                   check=True, capture_output=True, cwd=SYN)        # Task C4-r72: its records last
    for f in ("curation.json", "build.json"):
        assert (tmp_path / f).read_text() == (SYN / "data/control" / f).read_text(), f


def test_chain_records_unchanged():
    # C4-z (R60): the S2 window was re-planned (pin 10 first) -- plan-records S2 and the c4t S2 jumper (t/records/s2s.json) changed
    for sub in ("k/records", "t/records", "v/records"):
        for p in (SYN / "work/task-C4" / sub).glob("*.json"):
            if p.name != "s2s.json":
                assert p.read_bytes() == (Y / "before" / (sub.split("/")[0] + "-records") / p.name).read_bytes(), p
    for p in (SYN / "work/task-C4/panel/plan-records").glob("*.json"):
        if p.name not in ("_summary.json", "_dryrun.json", "S2.json"):   # _summary: the same content, list order not stable (C4-w)
            assert p.read_bytes() == (Y / "before/plan-records" / p.name).read_bytes(), p
    regen = (Y / "regen_y.sh").read_text()
    assert regen.index("c4y.py --pre") < regen.index("c4x.py --pre") and regen.rindex("c4y.py --write") > regen.rindex("c4x.py --write")


@pytest.mark.skipif(not (B / "result.json").exists(), reason="build y-3 not made")
def test_build_y3():
    r = json.loads((B / "result.json").read_text())
    assert r["netlist_sha256"] == LOCK_NL and r["conflicts"] == []
    dr = r["drc"]
    assert (dr["errors"], dr["unconnected"], dr["parity"], dr["excluded"]) == (0, 1, 0, 10)
    assert all(x["applied"] for x in dr["unconnected_exclusions"] + dr["pair_exclusions"])
    nc = r["build"]["net_check"]
    assert nc["touches"] == 0 and nc["mismatches"] == 0
    rows = _live(json.loads((B / "drc-classified.json").read_text()))
    assert [(x["type"], x["nets"]) for x in rows] == [("unconnected_items", ["Net-(S2-COMMON_2)"])]   # S2.10: question (questions-y)
    old = _live(json.loads((X5 / "drc-classified.json").read_text()))
    gone = sorted((x["type"], x["nets"]) for x in old if (x["type"], x["nets"]) not in [(y["type"], y["nets"]) for y in rows])
    assert gone == sorted(GONE)
    # the builder's own opens: + 5V (edge 7, excluded), S2-COMMON_2, J6-Pin_4 (the model does not count a wire end on a pin)
    assert r["opens"] == {"+5V": 2, "Net-(S2-COMMON_2)": 2, "Net-(J6-Pin_4)": 2}


@pytest.mark.skipif(not (B / "result.json").exists(), reason="build y-3 not made")
def test_copper_y3():
    d, d0 = _doc(), json.loads((X5 / "control-orig.doc.json").read_text())
    tr = {t["id"]: t for t in d["tracks"]}
    tr0 = {t["id"]: t for t in d0["tracks"]}
    # no Roland element moved; removed only the hook and the fillet of c4y-j3-drop-hook
    for i, t in tr.items():
        if i in tr0:
            assert t["start"] == tr0[i]["start"] and t["end"] == tr0[i]["end"] and t["width_mm"] == tr0[i]["width_mm"], i
    assert sorted(set(tr0) - set(tr)) == ["t0399.006", "t0399.007"]
    assert sorted(set(tr) - set(tr0)) == sorted(["J:c4y-rv22-gap2-wire", "J:c4y-rv22-gap2-wire~1"] + ["r." + i for i in BRIDGES_Y3])
    z, z0 = {x["id"] for x in d["zones"]}, {x["id"] for x in d0["zones"]}
    assert z0 - z == {"fz229"} and z - z0 == set()
    for i, (net, w) in BRIDGES_Y3.items():
        assert tr["r." + i]["net"] == net and tr["r." + i]["layer"] == "B.Cu" and tr["r." + i]["width_mm"] == w
    want = {"t0401.000": "Net-(J11-Pin_2)", "t0469.000": "Net-(J11-Pin_2)", "t0024.000": "Net-(J11-Pin_2)",
            "t0195.000": "Net-(J11-Pin_2)", "t0399.005": "Net-(J11-Pin_3)", "t0457.001": "Net-(J11-Pin_3)",
            "t0054.000": "Net-(J11-Pin_1)", "t0086.000": "Net-(J11-Pin_1)", "t0048.000": "Net-(J11-Pin_5)",
            "t0144.008": "Net-(J6-Pin_4)"}
    assert {i: tr[i]["net"] for i in want} == want
    # c4y-j3-restore-edge: the J11-Pin_3 line keeps the scan width where fz229 was dropped (scan 300 copper to 234.64 at x 174.0)
    e = tr["r.c4y-j3-restore-edge"]
    t4 = tr["t0399.004"]                                            # (174.239, 234.168) -> (175.2, 234.733), 0.5 mm
    assert e["net"] == "Net-(J11-Pin_3)" and e["width_mm"] == 0.5
    from shapely.geometry import LineString as _L
    edge = _L([e["start"], e["end"]]).buffer(0.25).union(_L([t4["start"], t4["end"]]).buffer(0.25))
    assert edge.intersection(_L([(174.6, 233.5), (174.6, 237.0)])).bounds[3] > 234.95                   # scan copper to 235.0
    w = [tr["J:c4y-rv22-gap2-wire"], tr["J:c4y-rv22-gap2-wire~1"]]
    assert all(t["layer"] == "F.Cu" and t["width_mm"] == 0.6 for t in w)
    assert abs(sum(math.dist(t["start"], t["end"]) for t in w) - 7.39) < 0.02
    v = [x for x in d["vias"] if x.get("of") == "c4y-rv22-gap2-wire"]
    assert len(v) == 1 and v[0]["xy"] == [497.7, 245.8] and (v[0]["d"], v[0]["drill"]) == (1.3, 0.8)
    rv = next(f for f in d["footprints"] if f["ref"] == "RV22")
    p2 = next(p for p in rv["pads"] if p["num"] == "2")
    assert math.dist(p2["xy"], w[1]["end"]) < 1e-3 and p2["net"] == "Net-(J6-Pin_4)"


def test_bridge_checks_file():
    rows = json.loads((Y / "bcheck-all-x5.json").read_text())
    assert {r["id"] for r in rows} == set(BRIDGES_Y3)
    assert all(r["ok"] and r["min_clear"] >= 0.2 for r in rows)
    reader = json.loads((Y / "bridges-for-reader.json").read_text())
    assert {b["id"] for b in reader["bridges"]} >= {"c4y-rv22-gap1-bridge-1"}
