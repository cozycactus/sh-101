"""Copper of different nets touching (sc.netcheck, tools/build_pcb.py copper_touches): KiCad merges the nets of touching
copper on Save / load / DRC, so the build must find the touches itself and stop.  KiCad tests need KiCad closed."""
import pathlib

import pytest

from sc import netcheck as N, origboard as O

SYN = pathlib.Path(__file__).resolve().parents[1]
TW = SYN / "work" / "test-netcheck"
T1 = {"layer": "B.Cu", "a": ["track", "t1", "GNDPWR"], "b": ["track", "t2", "+15V"], "at": [10.0, 20.0]}
FAIL = {"mode": "fail", "exceptions": []}


def test_fail_mode_names_every_touch():
    with pytest.raises(N.NetTouchError) as e:
        N.check({"net_touches": [T1]}, cfg=FAIL)
    s = str(e.value)
    assert "t1" in s and "t2" in s and "[GNDPWR]" in s and "[+15V]" in s and "(10.0000, 20.0000)" in s and "B.Cu" in s


def test_report_mode_and_exceptions():
    logs = []
    r = N.check({"net_touches": [T1]}, cfg={"mode": "report", "exceptions": []}, log=logs.append)
    assert r["touches"] == 1 and r["excused"] == 0 and len(logs) == 1
    exc = {"mode": "fail", "exceptions": [{"a": "t2", "b": "t1", "why": "test"}]}
    assert N.check({"net_touches": [T1]}, cfg=exc)["excused"] == 1                # either order


def _doc(net2):
    return {"tracks": [{"id": "t1", "start": [1, 1], "end": [2, 1], "net": "A"},
                       {"id": "t2", "start": [3, 1], "end": [4, 1], "net": net2}],
            "vias": [{"xy": [5, 5], "net": "A"}]}


TXT = ('\n\t(segment\n\t\t(start 1 1)\n\t\t(end 2 1)\n\t\t(width 0.5)\n\t\t(layer "B.Cu")\n\t\t(net "A")\n\t)'
       '\n\t(arc\n\t\t(start 3 1)\n\t\t(mid 3.5 1.2)\n\t\t(end 4 1)\n\t\t(width 0.5)\n\t\t(layer "B.Cu")\n\t\t(net "A")\n\t)'
       '\n\t(via\n\t\t(at 5 5)\n\t\t(size 1)\n\t\t(drill 0.5)\n\t\t(net "B")\n\t)\n')


def test_file_mismatches_and_the_second_guard():
    mis = N.file_mismatches(_doc("B"), TXT)
    assert [(m["kind"], m["name"], m["doc"], m["board"]) for m in mis] == [("track", "t2", "B", "A"),
                                                                           ("via", "via@5.0000,5.0000", "A", "B")]
    assert N.file_mismatches(_doc("A"), TXT)[0]["name"] == "via@5.0000,5.0000"
    with pytest.raises(N.NetTouchError, match="no found touch explains"):          # a touch the detector missed
        N.check({"net_touches": []}, _doc("B"), TXT, cfg=FAIL)
    t = {"layer": "B.Cu", "a": ["track", "t1", "A"], "b": ["track", "t2", "B"], "at": [2.5, 1]}
    r = N.check({"net_touches": [t]}, _doc("B"), TXT, cfg={"mode": "report", "exceptions": []}, log=lambda s: None)
    assert r["mismatches"] == 2                                                     # explained by the touch


def test_bare_merges_report_is_opt_in():
    """Task C4-c2: a mismatch of two bare nets (N_*) raises unless net_touches "bare_merges": "report" (control)."""
    doc = {"tracks": [{"id": "t1", "start": [1, 1], "end": [2, 1], "net": "N_e_t1"}], "vias": []}
    txt = '\n\t(segment\n\t\t(start 1 1)\n\t\t(end 2 1)\n\t\t(width 0.5)\n\t\t(layer "B.Cu")\n\t\t(net "N_e_t2")\n\t)\n'
    with pytest.raises(N.NetTouchError, match="no found touch explains"):
        N.check({"net_touches": []}, doc, txt, cfg={"mode": "report", "exceptions": []})
    logs = []
    r = N.check({"net_touches": []}, doc, txt, cfg={"mode": "report", "exceptions": [], "bare_merges": "report"},
                log=logs.append)
    assert r["bare_merges"] == 1 and r["bare_merge_rows"][0]["name"] == "t1" and logs
    named = dict(doc, tracks=[dict(doc["tracks"][0], net="GNDPWR")])           # a named net still raises
    with pytest.raises(N.NetTouchError):
        N.check({"net_touches": []}, named, txt, cfg={"mode": "report", "exceptions": [], "bare_merges": "report"})


# ---------------------------------------------------------------- KiCad
def kicad_ready():
    if not pathlib.Path(O.B.KICAD_PY).exists():
        return "KiCad Python not installed"
    from sc import kicadproc
    busy = kicadproc.busy()
    return ("KiCad is busy: " + "\n".join(busy)) if busy else None


def small(tracks, vias=()):
    nets = sorted({t["net"] for t in tracks} | {v["net"] for v in vias})
    return {"frame": "roland_mm", "variant": "orig", "uuid_ns": O.cfg_load()["uuid_namespace"], "libs": O.LIBDIRS,
            "edge_poly": [[0, 0], [20, 0], [20, 20], [0, 20]], "nets": nets, "footprints": [], "tracks": tracks,
            "vias": list(vias), "zones": []}


def seg(i, a, b, w, net, layer="B.Cu"):
    return {"id": i, "type": "segment", "start": a, "mid": None, "end": b, "width_mm": w, "net": net, "layer": layer}


def test_build_finds_touches_on_one_layer_only():
    why = kicad_ready()
    if why:
        pytest.skip(why)
    doc = small([seg("tA", [2, 5], [10, 5], 0.6, "A"),
                 seg("tB", [6, 5.5], [6, 12], 0.6, "B"),                         # its 0.3 mm end overlaps tA
                 seg("tC", [2, 8], [10, 8], 0.6, "C", "F.Cu"),                    # crosses tB, other layer
                 seg("tD", [2, 15], [10, 15], 0.6, "D"),
                 seg("tE", [2, 15.9], [10, 15.9], 0.6, "E")],                     # 0.3 mm gap to tD
                [{"xy": [14, 5], "d": 0.8, "drill": 0.4, "net": "F", "of": "test"}])
    doc["tracks"].append(seg("tF", [10, 5], [14, 5], 0.6, "A"))                # ends on the via of net F
    TW.mkdir(parents=True, exist_ok=True)
    b = O.kicad_build(doc, TW / "touch.kicad_pcb", touch_cfg={"mode": "report", "exceptions": []})
    with pytest.raises(N.NetTouchError, match="tB"):                              # data/build.json mode "fail"
        O.kicad_build(doc, TW / "touch.kicad_pcb", touch_cfg=FAIL)
    got = sorted((t["layer"], t["a"][1], t["b"][1]) for t in b["net_touches"])
    assert got == [("B.Cu", "tA", "tB"), ("B.Cu", "tF", "via@14.0000,5.0000")], got
    at = [t["at"] for t in b["net_touches"] if t["a"][1] == "tA"][0]
    assert abs(at[0] - 6) < 0.31 and abs(at[1] - 5.3) < 0.31
    with pytest.raises(N.NetTouchError, match="tA"):
        N.check(b, cfg=FAIL)


def test_test_window_has_no_touch():
    """The N341 / N342 touch made test_uuids_stable_on_rebuild flaky (16.11); Task 13a-net joined the two pieces of
    one copper under the ring line (t13n-j-testwin), so the window of that test is clean."""
    why = kicad_ready()
    if why:
        pytest.skip(why)
    from test_build import small_doc
    doc, _ = small_doc((330.0, 280.0, 340.0, 290.0))
    TW.mkdir(parents=True, exist_ok=True)
    b = O.kicad_build(doc, TW / "window.kicad_pcb", touch_cfg=FAIL)
    assert b["net_touches"] == [] and b["net_check"]["mismatches"] == 0
