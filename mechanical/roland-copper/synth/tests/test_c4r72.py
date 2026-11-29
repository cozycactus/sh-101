"""Task C4-r72 (R72, user 28.11.2026): F.Cu wires of the control orig go to new B.Cu tracks -- all five groups are in:
A (U18A-- at RV19), B (RV17.1 to the pour pz21), C (RV22: 0.3 mm track, into_mm 0 at the joint, R24 bridge under '2'), D (S1: 0.3 mm
track, into_mm 0 at the joints -- the Roland pour pz96 unchanged), E (RV9 turned 180 deg: cuts on the GNDPWR piece only, RV9.1 round
by R73 -- build.json lib_pad_shape -- so the D36-A strip stays 0.6 mm, two short F.Cu pin wires).  Writer work/task-C4/r72/c4r72.py;
build work/task-C4/build/r72-11."""
import json
import pathlib
import sys

import pytest

SYN = pathlib.Path(__file__).resolve().parents[1]
R72 = SYN / "work/task-C4/r72"
CUR = json.loads((SYN / "data/control/curation.json").read_text())
CFG = json.loads((SYN / "data/control/build.json").read_text())
B = SYN / "work/task-C4/build/r72-11"
LOCK_NL = "64ca3b1f3d19ba2539a6c11f9031740c915464a444fd68177fb7f1a057b8fd8b"
ADDED = (["r67-u18a-bcu"] + [f"r67-c4v-rv17p1-pz21-{k}" for k in range(3)] + ["r67m-rv22-n-0", "r67m-rv22-n-1", "r67m-rv22-b-t0604-t0610"]
         + [f"r67m-s1-p6-n-{k}" for k in range(10)] + ["c4r67-rv9-cut-2", "c4r67-rv9-cut-1"])
BRIDGES = ADDED[:17]
GONE_NETS = {"c4x-q11-5-u18a-wire", "c4v-rv17-pin1-wire", "c4y-rv22-gap2-wire", "c4e-s1-p6-jwire", "c4x-rv9-pin1-wire",
             "c4x-rv9-pin2-wire", "c4b-rv9-pin3-4-wire"}
STUBS = ["c4r67-rv9-pin2-stub", "c4r67-rv9-pin1-stub"]

pytestmark = pytest.mark.skipif(not (R72 / "c4r72.py").exists(), reason="no C4-r72 work folder")


def _w():
    sys.path.insert(0, str(R72))
    import c4r72
    return c4r72


def test_records_last_and_normalised():
    rep = CUR["repairs"]
    assert [r["id"] for r in rep[-len(ADDED):]] == ADDED
    by = {r["id"]: r for r in rep}
    for r in [by[i] for i in BRIDGES]:
        assert r["kind"] == "bridge" and "R72" in r["why"] and r.get("user_ok") in (None, "R23 / R24")   # new copper: R23 kind
        assert not {"needs_user_ok", "second_reader", "forecast"} & set(r)
    assert [by[i]["width_mm"] for i in BRIDGES] == [0.4] * 4 + [0.3, 0.3, 0.5] + [0.3] * 10
    assert [by[f"r67m-s1-p6-n-{k}"]["into_mm"] for k in range(10)] == [0.15] + [0.0] * 8 + [0.15]      # D: no overreach at the joints
    for i in ("c4r67-rv9-cut-1", "c4r67-rv9-cut-2"):
        assert by[i]["kind"] == "cut" and by[i]["comps"] == [35] and by[i]["user_ok"] == "R72" and by[i]["r_mm"] == 1.17   # E
    assert not [r for r in rep if r["kind"] == "narrow" or r["id"].startswith("c4r72-")]          # R73: no narrowing of D36-A
    assert CFG["lib_pad_shape"] == {"RV9.1": CFG["lib_pad_shape"]["RV9.1"]} and CFG["lib_pad_shape"]["RV9.1"]["shape"] == "circle"
    assert [n["id"] for n in CUR["nets"][-2:]] == STUBS and all(n["user_ok"] == "R72" and n["width_mm"] == 0.6 for n in CUR["nets"][-2:])
    assert by["r67m-rv22-n-1"]["into_mm"] == 0.0 and "controller" in by["r67m-rv22-n-1"]["why"]          # C4-r72 controller
    assert by["r67m-rv22-n-0"]["into_mm"] == 0.15 and by["r67m-rv22-b-t0604-t0610"]["user_ok"] == "R23 / R24"
    assert CUR["net_assign"][-1]["comp"] == 317 and CUR["net_assign"][-1]["net"] == "Net-(J6-Pin_4)"
    assert not GONE_NETS & {n["id"] for n in CUR["nets"]}
    # R72 question 3: the two wires stay
    assert {"c4x-rv16-pin1-wire", "c4z-s2-com2-wire"} <= {n["id"] for n in CUR["nets"]}
    assert "c4e-s1-9v_on-0" not in {r["id"] for r in rep}
    assert not {"c4e-s1-p6-jwire", "c4y-rv22-gap2-wire", "c4x-rv9-pin1-wire", "c4x-rv9-pin2-wire"} & set(CFG["j_wire_detours"])
    pl = json.loads((SYN / "data/control/placement.json").read_text())
    rv = next(p for p in pl["parts"] if p["ref"] == "RV9")
    assert (rv["kicad_rot"], rv["rot_cw"], rv["board_kicad_rot"]) == (90.0, 270.0, 270.0) and rv["r72"]
    assert {q["num"]: (q["x"], q["y"]) for q in rv["pins"] if q["num"]} == {"1": (69.9949, 226.216), "2": (69.9949, 223.716),
                                                                          "3": (69.9949, 221.216)}


def test_writer_gives_the_live_files(tmp_path):
    W = _w()
    assert W.LIVE == ("A", "B", "C", "D", "E")
    before = R72 / "ctrl"
    if not (before / "curation-before-r72.json").exists():
        pytest.skip("no copies before R72")
    c, b = tmp_path / "curation.json", tmp_path / "build.json"
    c.write_text((before / "curation-before-r72.json").read_text())
    b.write_text((before / "build-before-r72.json").read_text())
    W.write_files(c, b)
    assert c.read_text() == (SYN / "data/control/curation.json").read_text()
    assert b.read_text() == (SYN / "data/control/build.json").read_text()
    W.write_files(c, b)                                   # idempotent
    assert c.read_text() == (SYN / "data/control/curation.json").read_text()
    pl, va = tmp_path / "placement.json", tmp_path / "variants.json"     # group E: RV9 in placement.json + its SHA in variants.json
    pl.write_text((before / "placement-before-r72.json").read_text())
    va.write_text((before / "variants-before-r72.json").read_text())
    W.write_placement(pl, va)
    assert pl.read_text() == (SYN / "data/control/placement.json").read_text()
    v = json.loads(va.read_text())
    assert v["inputs"] == json.loads((SYN / "data/control/variants.json").read_text())["inputs"]


@pytest.mark.skipif(not (B / "result.json").exists(), reason="build r72-11 not made")
def test_build_r72_11():
    r = json.loads((B / "result.json").read_text())
    d = r["drc"]
    assert (d["errors"], d["unconnected"], d["parity"], d["excluded"]) == (0, 0, 0, 10)
    assert r["netlist_sha256"] == LOCK_NL and r["conflicts"] == []
    nc = r["build"]["net_check"]
    assert (nc["touches"], nc["mismatches"], nc["open"]) == (0, 0, [])
    doc = json.loads((B / "control-orig.doc.json").read_text())
    tr = {t["id"]: t for t in doc["tracks"]}
    want = {"r67-u18a-bcu": "Net-(U18A--)", "r67-c4v-rv17p1-pz21-0": "GNDPWR", "r67m-rv22-n-1": "Net-(J6-Pin_4)",
            "r67m-rv22-b-t0604-t0610": "Net-(J6-Pin_4)", "r67m-s1-p6-n-0": "/POWER_9V_ON"}
    assert all(tr["r." + i]["net"] == n and tr["r." + i].get("layer") == "B.Cu" for i, n in want.items())
    fj = {t["id"][2:].split("~")[0] for t in doc["tracks"] if t.get("layer") == "F.Cu" and t["id"].startswith("J:")}
    assert not GONE_NETS & fj and set(STUBS) <= fj
    assert tr["t0006.032"]["width_mm"] == 0.6 and tr["t0006.032"]["net"] == "Net-(D36-A)"          # R73: not narrowed
    fp = next(f for f in doc["footprints"] if f["ref"] == "RV9")
    assert fp["rot"] == 90.0 and {p["num"]: [round(v, 4) for v in p["xy"]] for p in fp["pads"]} == {
        "1": [69.9949, 226.216], "2": [69.9949, 223.716], "3": [69.9949, 221.216]}
    assert not [v for v in doc["vias"] if str(v.get("of", "")).startswith("c4y-rv22-gap2")]
