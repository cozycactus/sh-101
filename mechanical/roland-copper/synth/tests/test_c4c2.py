"""Task C4-c2: the frozen control chain (profile control = work/control-c4c, live curation on its element ids) and the
C4-c2 records of data/control/curation.json."""
import hashlib
import json
import pathlib
import sys

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN))
from sc import origboard as O, repair as R  # noqa: E402

CUR = json.loads((SYN / "data" / "control" / "curation.json").read_text())
MINE = lambda k: [r for r in CUR.get(k, []) if r["id"].startswith("c4c2-")]      # noqa: E731


def test_profile_control_is_the_frozen_chain():
    p = O.profile("control")
    assert all("work/control-c4c/" in str(v) for v in p["copper"].values())
    assert p["curation"] == SYN / "data" / "control" / "curation.json"
    fz = CUR["frozen_chain"]
    assert fz["chain"] == "work/control-c4c" and fz["snapshot"] == "work/control-c4c/freeze"
    cfg = O.cfg_load(p["build"])
    assert cfg["net_touches"]["bare_merges"] == "report" and cfg["net_touches"]["mode"] == "report"
    snap = SYN / fz["snapshot"]
    if snap.exists():                      # the snapshot is the chain the ids belong to
        for k, path in p["copper"].items():
            assert hashlib.sha256((snap / pathlib.Path(path).name).read_bytes()).hexdigest() == fz["sha256"][k], k


def test_c4c2_records_kinds():
    hd = MINE("holes_drop")
    holes = {h["id"] for h in json.loads((SYN / "data" / "control" / "holes_mm.json").read_text())["holes"]}
    assert len(hd) == 6 and {h["hole"] for h in hd} <= holes
    for j in MINE("joins"):                                   # step-8 joins: scan px, both ends, a reason and a frame
        assert len(j["a"]) == 2 and len(j["b"]) == 2 and j["w_px"] >= 3 and j["why"].startswith("R23") and j["checked"]
    for c in MINE("cuts"):                                    # mask cuts: paper lines
        assert len(c["a"]) == 2 and len(c["b"]) == 2 and 1 <= c["w_px"] <= 12 and c["why"]
    for r in MINE("repairs"):
        ok, why = R.check_limits(r)
        assert ok, (r["id"], why)
        if r["kind"] != "bridge":                             # id-bound repairs carry the user rule they rest on
            assert r.get("user_ok") and ("R24" in r["why"] or "R18 / R19" in r["why"]), r["id"]
    assert [p["id"] for p in CUR.get("pieces_ink", []) if p["id"].startswith("c4c2-")] == ["c4c2-pi-2321-2001"]
    assert any(n["id"] == "c4c-nj-sw-2319-2017" for n in CUR.get("no_joins", []))


def test_s1_records_moved_to_the_frozen_ids():
    for r in CUR["repairs"]:
        if r["id"] in ("c4e-s1-drop-copper", "c4e-s1-strip-rv9"):
            assert r["remap"]["to"] == "work/control-c4c" and r["remap"]["old_cover"] >= 0.94
            assert r["elements_c4"] and r["elements"] != r["elements_c4"]


def test_control_rule_areas_have_their_rules():
    """Task C4-c2: every control rule area RCgap-NN is named by exactly one rule of the control .kicad_dru (enclosedByArea
    on both items, the named net pair), and no synth RBgap rule is there."""
    import re
    cfg = O.cfg_load(O.profile("control")["build"])
    dru = (O.REPO / "sh101-control-orig" / "sh101-control-orig.kicad_dru").read_text()
    assert "RBgap" not in dru
    rules = dict(re.findall(r'\(rule "([^"]+)"(.*?)\(constraint', dru, re.S))
    for a in cfg["rule_areas"]:
        assert a["name"].startswith("RCgap-") and a["min_mm"] >= 0.1
        named = [k for k, body in rules.items() if f"enclosedByArea('{a['name']}')" in body]
        assert len(named) == 1, a["name"]
        body = rules[named[0]]
        assert body.count(f"enclosedByArea('{a['name']}')") == 2
        assert all(f"'{n}'" in body for n in a["nets"]), a["name"]


def test_board_doc_points_to_the_profile_rule_areas(monkeypatch):
    src = (SYN / "sc" / "origboard.py").read_text()
    assert 'doc["rule_areas_cfg"] = str(prof["build"])' in src and 'prof.get("name") != "synth"' in src
    bp = (SYN / "tools" / "build_pcb.py").read_text()
    assert 'elif doc.get("rule_areas_cfg"):' in bp


def test_id_bound_records_still_name_the_same_copper():
    """Task C4-c2 freeze: every id-bound repair (drop / narrow / shift / cut with elements) carries "elements_at" (place of
    each element on the frozen chain); the profile copper must carry those ids at those places -- a rebuild of
    work/control-c4c without remap.py --from work/control-c4c/freeze --live would retarget them silently."""
    sys.path.insert(0, str(SYN / "work" / "task-C4" / "c2"))
    from sc import winboard as W
    import elements_at as EA
    p = O.profile("control")
    fp = EA.fingerprints(W.load_items(paths=p["copper"], curation=p["curation"])[0])
    bound = [r for r in CUR["repairs"] if r.get("elements") and r["kind"] in ("drop", "narrow", "shift", "cut")]
    assert {r["id"] for r in bound} >= {"c4e-s1-drop-copper", "c4e-s1-strip-rv9", "c4c2-fit-drop-r13-arc",
                                         "c4c2-fit-drop-q42-dup"}
    for r in bound:
        assert set(r["elements_at"]) == set(r["elements"]), r["id"]
        for k, want in r["elements_at"].items():
            assert k in fp and all(abs(a - b) < 1e-3 for a, b in zip(fp[k], want)), (r["id"], k)
    # Task C4-g2: the chain was rebuilt (the id of the arc moved, t0595.000 -> t0593.000): the one element of the record
    r13 = list([r for r in bound if r["id"] == "c4c2-fit-drop-r13-arc"][0]["elements_at"].values())[0]
    assert abs(r13[0] - 85.129) < 0.01 and abs(r13[3] - 248.19) < 0.01       # R13.1 -> the lower band
