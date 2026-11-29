"""Task 13a: the whole-board builder (sc.origboard + tools/build_pcb.py --board).

Plan "check first" items: 3 (G1 <= 0.1 deg after writing to KiCad and reading back, integer nm on the joins) and
9 (orig: 0 J connectors, 0 H1-H7, 0 breadboard; composition = orig.parts + P# + MH = 482 schematic objects); stable
UUIDs on a rebuild; teardrop zones survive kicad-cli --refill-zones.  The KiCad tests need KiCad closed.
"""
import json
import math
import pathlib
import re
import subprocess

import numpy as np
import pytest

from sc import board as B, fit, origboard as O, winboard as W

SYN = pathlib.Path(__file__).resolve().parents[1]
TW = SYN / "work" / "test-build"
VCO = (318.0, 270.0, 352.0, 300.0)          # a piece of the board with many arcs (VCO)


def kicad_ready():
    if not pathlib.Path(B.KICAD_PY).exists():
        return "KiCad Python not installed"
    from sc import kicadproc
    busy = kicadproc.busy()
    return ("KiCad is busy: " + "\n".join(busy)) if busy else None


def build(doc, name):
    TW.mkdir(parents=True, exist_ok=True)
    board = TW / f"{name}.kicad_pcb"
    O.kicad_build(doc, board, touch_cfg=REPORT_TOUCHES)
    return board


# nets here are scan pieces (N<comp>), not Rev-A: two pieces of one Rev-A net may touch, so touches are only reported
# (the VCO window has 4 such touches of one net on the whole board, 17.11; sc.netcheck)
REPORT_TOUCHES = {"mode": "report", "exceptions": []}


def read_tracks(txt):
    """Tracks of a saved board in integer nm (KiCad writes mm with <= 6 decimals: exact nm)."""
    out = []
    for m in re.finditer(r"\n\t\((segment|arc)\n\t\t\(start ([-\d.]+) ([-\d.]+)\)(?:\n\t\t\(mid ([-\d.]+) ([-\d.]+)\))?"
                         r"\n\t\t\(end ([-\d.]+) ([-\d.]+)\)", txt):
        v = [None if g is None else int(round(float(g) * 1e6)) for g in m.groups()[1:]]
        s, mid, e = v[0:2], v[2:4], v[4:6]
        if mid[0] is None:
            mid = [(s[0] + e[0]) // 2, (s[1] + e[1]) // 2]
        out.append({"type": "arc" if m.group(1) == "arc" else "seg", "start": s, "mid": mid, "end": e})
    return out


def kink(a, b):
    pa, pb = fit.nm_piece(a), fit.nm_piece(b)
    return fit._ang(fit.piece_tangent(pa, "end"), fit.piece_tangent(pb, "start"))


def small_doc(box):
    """Real 9c elements inside box (Roland mm), written as the whole-board builder writes them."""
    td = json.loads((SYN / "work" / "tracks.json").read_text())
    els = [e for e in td["elements"] if all(box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]
                                            for p in (e["start"], e["mid"], e["end"]))]
    tracks = [{"id": e["id"], "type": e["type"], "start": e["start"], "mid": e["mid"], "end": e["end"],
               "width_mm": e["width_mm"], "net": "N%d" % e["comp"], "layer": "B.Cu"} for e in els]
    edge = [[box[0] - 1, box[1] - 1], [box[2] + 1, box[1] - 1], [box[2] + 1, box[3] + 1], [box[0] - 1, box[3] + 1]]
    return {"frame": "roland_mm", "variant": "orig", "uuid_ns": O.cfg_load()["uuid_namespace"], "libs": O.LIBDIRS,
            "edge_poly": edge, "nets": sorted({t["net"] for t in tracks}), "footprints": [], "tracks": tracks,
            "vias": [], "zones": []}, els


# ---------------------------------------------------------------- item 3: G1 after KiCad
def test_g1_after_kicad_readback():
    why = kicad_ready()
    if why:
        pytest.skip(why)
    doc, els = small_doc(VCO)
    assert len(els) > 200
    board = build(doc, "g1")
    rb = read_tracks(board.read_text())
    by_ends = {(tuple(t["start"]), tuple(t["end"])): t for t in rb}
    nm = lambda xy: tuple(int(round(v * 1e6)) for v in xy)                       # noqa: E731
    got = {}
    for e in els:
        t = by_ends.get((nm(e["start"]), nm(e["end"])))
        assert t is not None, e["id"]                                          # integer nm ends kept by KiCad
        got[e["id"]] = t
    joins, checked, flat = 0, 0, 0
    chains = {}
    for e in els:
        c, k = e["id"][1:].split(".")
        chains.setdefault(int(c), []).append((int(k), e))
    for lst in chains.values():
        lst.sort(key=lambda t: t[0])
        for (k0, a), (k1, b) in zip(lst[:-1], lst[1:]):
            if k1 != k0 + 1 or a["end"] != b["start"]:
                continue
            joins += 1
            ta, tb = got[a["id"]], got[b["id"]]
            assert ta["end"] == tb["start"]                                    # the same integer nm on the join
            src = fit._ang(fit.piece_tangent(a, "end"), fit.piece_tangent(b, "start"))
            if src > 0.1:
                continue                                                       # a corner already in 9c
            if (a["type"] == "arc") != (ta["type"] == "arc") or (b["type"] == "arc") != (tb["type"] == "arc"):
                flat += 1                                                      # an arc r >= 1000 mm written straight
                continue
            checked += 1
            assert kink(ta, tb) <= 0.1, (a["id"], b["id"], kink(ta, tb))
    assert checked > 100 and checked >= 0.9 * joins - flat


# ---------------------------------------------------------------- item 9: composition of orig
def test_orig_composition_482():
    why = kicad_ready()
    if why:
        pytest.skip(why)
    cfg = O.cfg_load()
    items, _ = W.load_items()
    p2n, nl, _ = O.schematic_netlist(TW)
    O.prepare_items(items, dict(cfg, _p2n=p2n))
    conn = W.connect(items)
    syms = W.read_symbols()
    var = json.loads((SYN / "data" / "variants.json").read_text())["variants"]["orig"]
    fpids = {syms[r]["footprint"] for r in var["parts"]} | {syms[m["id"]]["footprint"] for m in var["mounting"]} | \
        {var["wire_pads"]["footprint"]} | {o["lib"] for o in cfg["footprint_override"].values()}
    facts = O.lib_facts(fpids, TW)
    doc, ctx = O.board_doc(items, conn, syms, cfg, facts, p2n)
    sch = [f for f in doc["footprints"] if f.get("path")]
    refs = {f["ref"] for f in sch}
    assert len(sch) == len(refs) == 482 == var["counts"]["objects_schematic"]
    assert refs == set(var["parts"]) | {w["ref"] for w in var["wire_pads"]["pads"]} | {m["id"] for m in var["mounting"]}
    assert refs == set(syms)                                                   # every schematic symbol, nothing more
    allrefs = [f["ref"] for f in doc["footprints"]]
    assert not [r for r in allrefs if re.fullmatch(r"J\d+", r)]               # no interboard / other connectors
    assert not [r for r in allrefs if re.fullmatch(r"H[1-7]", r)]             # no Rev-A Eurorack holes
    assert not [f for f in doc["footprints"] if not f.get("path") and f["kind"] != "hole"]   # no breadboard, no ports
    assert all(f["kind"] == "hole" and f["board_only"] for f in doc["footprints"] if not f.get("path"))
    # every pad of a schematic footprint has the schematic net (or is a drawing pad whose copper took it)
    for f in sch:
        for q in f["pads"]:
            if q.get("drop"):
                continue
            want = p2n.get(f"{f['ref']}.{q['num']}")
            if want and not q.get("no_drawing_pad"):
                assert q["net"] == want or any(want in c["nets"] for c in conn["conflicts"]), (f["ref"], q)
    # Task 13b-D (D5, D6): J wires with build.json j_wire_detours are written as a polyline a -> bend points -> b (ids
    # J:<id>, J:<id>~1 ...); J wire vias take build.json j_wire_via, else W.VIA_D / W.VIA_DRILL
    js = {j["id"]: j for j in items["jumpers"]}
    for jid, det in cfg.get("j_wire_detours", {}).items():
        segs = [t for t in doc["tracks"] if t["id"] == "J:" + jid or t["id"].startswith(f"J:{jid}~")]
        assert len(segs) == len(det["via_mm"]) + 1
        chain = [segs[0]["start"]] + [s["end"] for s in segs]
        want = [js[jid]["a"]] + det["via_mm"] + [js[jid]["b"]]
        assert np.allclose(chain, want) and all(s["layer"] == "F.Cu" and s["width_mm"] == W.J_WIDTH_MM for s in segs)
    jv = cfg.get("j_wire_via", {})
    jvias = [v for v in doc["vias"] if ":" not in v["of"]]
    for v in jvias:                                                            # per-wire override, else the common size
        o = jv.get("override", {}).get(v["of"], {})
        want = (o.get("d_mm", jv.get("d_mm", W.VIA_D)), o.get("drill_mm", jv.get("drill_mm", W.VIA_DRILL)))
        assert (v["d"], v["drill"]) == want, v
        assert (v["d"] - v["drill"]) / 2 >= 0.2 - 1e-9                          # ring (JLCPCB: >= 0.18 absolute)
    # Task 13b-r69-b (R69): 59 -> 60 = -2 (wire t13b-J-15v-r26 dropped) +2 (drawn J1, r67l-e9-J1) +1 (J-4228, r67u16-J-4228)
    assert len(jvias) == 60 and set(jv.get("override", {})) <= {v["of"] for v in jvias}
    # Task 13b-D (RV2, controller 24.11): pads on 1#2 / 2#1 / 3#2 only
    rv2 = next(f for f in doc["footprints"] if f["ref"] == "RV2")
    assert sorted((q["num"], q.get("id")) for q in rv2["pads"] if not q.get("drop")) == [
        ("1", "RV2.1#2"), ("2", "RV2.2#1"), ("3", "RV2.3#2")]
    # Task 13b-D (R162, controller 24.11): R162 on its Roland place -- pin 1 on hole c4180_2349 (no bare hole there any
    # more), rot 270, pin 2 the library pad 10.16 mm below, on the schematic net
    r162 = next(f for f in doc["footprints"] if f["ref"] == "R162")
    p1, p2 = sorted((q for q in r162["pads"] if not q.get("drop")), key=lambda q: q["num"])
    assert p1["id"] == "c4180_2349" and p1["net"] == p2n["R162.1"] and r162["rot"] == 270
    assert p2.get("no_drawing_pad") and p2["net"] == p2n["R162.2"] and np.allclose(p2["xy"], [p1["xy"][0], p1["xy"][1] + 10.16])
    assert not any(f["ref"] == "Hc4180x2349" for f in doc["footprints"])
    assert cfg["draft_parts"]["R162"].get("roland_place") is True


# ---------------------------------------------------------------- stable UUIDs
def test_uuids_stable_on_rebuild():
    why = kicad_ready()
    if why:
        pytest.skip(why)
    doc, _ = small_doc((330.0, 280.0, 340.0, 290.0))
    doc["footprints"] = [{"ref": "R1", "value": "1k", "lib": "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal",
                          "fpid": "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal", "xy": [331, 281],
                          "rot": 0, "side": "F", "kind": "part", "pads": []},
                         {"ref": "Hx", "value": "hole", "xy": [338, 288], "kind": "hole", "board_only": True,
                          "pads": [{"num": "1", "xy": [338, 288], "d": 1.6, "drill": 0.8, "net": None}]}]
    t1 = build(doc, "uuid-a").read_text()
    t2 = build(doc, "uuid-b").read_text()
    u1 = re.findall(r'\(uuid "([^"]+)"\)', t1)
    assert len(u1) > 20 and len(set(u1)) == len(u1)                             # every uuid unique
    assert u1 == re.findall(r'\(uuid "([^"]+)"\)', t2)                           # the same on a rebuild
    assert t1 == t2
    import uuid
    ns = uuid.UUID(doc["uuid_ns"])
    tid = doc["tracks"][0]["id"]
    assert str(uuid.uuid5(ns, f"orig:track:{tid}/1")) in u1                     # uuid5(id, variant)
    assert str(uuid.uuid5(ns, "orig:fp:R1/1")) in u1


# ---------------------------------------------------------------- teardrops survive --refill-zones
def test_teardrop_zones_survive_refill():
    why = kicad_ready()
    if why:
        pytest.skip(why)
    x, y = 100.0, 100.0
    flare = [[x + 0.3, y - 0.75], [x + 2.0, y - 0.35], [x + 2.0, y + 0.35], [x + 0.3, y + 0.75]]
    doc = {"frame": "roland_mm", "variant": "orig", "uuid_ns": O.cfg_load()["uuid_namespace"], "libs": O.LIBDIRS,
           "edge_poly": [[95, 95], [110, 95], [110, 105], [95, 105]], "nets": ["A"],
           "footprints": [{"ref": "Hx", "value": "hole", "xy": [x, y], "kind": "hole", "board_only": True,
                           "pads": [{"num": "1", "xy": [x, y], "d": 1.6, "drill": 0.8, "net": "A"}]}],
           "tracks": [{"id": "t9999.000", "type": "seg", "start": [x, y], "mid": [x + 2.5, y], "end": [x + 5, y],
                       "width_mm": 0.4, "net": "A", "layer": "B.Cu"}],
           "vias": [], "zones": [{"id": "td1", "kind": "teardrop", "net": "A", "outline": flare, "holes": [],
                                  "priority": 30000, "clearance_mm": 0, "min_th": W.TD_MIN_TH}]}
    board = build(doc, "td")
    B.copy_rules(board)
    O.drc(board, TW / "td-drc.json", parity=False)
    txt = board.read_text()
    z = re.search(r'\n\t\(zone\n.*?\(name "td1"\).*?\n\t\)(?=\n)', txt, re.S)
    assert z, "teardrop zone gone after --refill-zones"
    assert "(filled_polygon" in z.group(0)                                       # and KiCad filled it
    assert "(attr" not in z.group(0)                                             # an ordinary zone, no teardrop attr


# ---------------------------------------------------------------- pure helpers
def test_fit_pose_recovers_rotation_and_offset():
    lib = [[0, 0], [10.109, -2.619], [0, -4.8]]
    pose = {"xy": [372.7764, 287.1075], "rot": 89.13}
    pts = [O.lib_xy(pose, {"xy": p}).tolist() for p in lib]
    got = O.fit_pose(lib, pts)
    assert abs(got["rot"] - 89.13) < 1e-6 and np.allclose(got["xy"], pose["xy"], atol=1e-6)


def test_rot_matches_kicad_orientation():
    # placement.json: Q22 (TO-92 inline, rot 0) and the KiCad convention (90 deg: library +x -> board -y)
    assert np.allclose(O.rot(90, (1, 0)), (0, -1), atol=1e-12)
    assert np.allclose(O.rot(90, (0, -1)), (-1, 0), atol=1e-12)
    pl = {p["ref"]: p for p in json.loads((SYN / "data" / "placement.json").read_text())["parts"]}
    q = pl["Q22"]
    assert np.allclose(O.lib_xy({"xy": [q["x"], q["y"]], "rot": q["kicad_rot"]}, {"xy": [2.54, 0]}),
                       [q["pins"][1]["x"], q["pins"][1]["y"]], atol=1e-6)


def test_ribbon_and_rv8_pad_sizes():
    cfg = O.cfg_load()
    rib = {"d": 2.2, "drill": 1.5}
    assert O.pad_drill_d(rib, cfg, "P1", "1") == (2.1, 1.5)                    # R25 3A
    assert O.pad_drill_d(rib, cfg, "P2", "1") == (2.1, 1.5)
    assert O.pad_drill_d(rib, cfg, "P3", "1") == (2.2, 1.5)                    # R15
    assert O.pad_drill_d({"d": 1.1, "drill": 0.8}, cfg, "RV8", "1") == (1.6, 1.3)   # PT10 holes 1.3, ring 0.15
    assert O.pad_drill_d({"d": 1.55, "drill": 0.8}, cfg, "R5", "1") == (1.55, 0.8)


def test_prepare_items_rv8_pin3_not_electrical():
    cfg = O.cfg_load()
    items = {"pads": [{"id": "c3028_2361", "keys": ["RV8.3"], "pin_nets": ["unconnected-(RV8-Pad3)"]},
                      {"id": "c3068_2362", "keys": ["RV8.1"], "pin_nets": ["Net-(J4-Pin_4)"]}]}
    assert O.prepare_items(items, cfg) == 1
    assert items["pads"][0]["keys"] == [] and items["pads"][0]["pin_nets"] == []
    assert items["pads"][0]["not_electrical"] == "RV8.3"
    assert items["pads"][1]["keys"] == ["RV8.1"]


def test_prepare_items_anchor_puts_rv8_wiper_on_roland_hole():
    cfg = O.cfg_load()
    items = {"pads": [{"id": "c3047_2278", "keys": [], "pin_nets": [], "status": "hole/paper"},
                      {"id": "RV8.2#1", "keys": ["RV8.2"], "pin_nets": ["Net-(J2-Pin_6)"], "status": "predicted/unmatched"},
                      {"id": "RV8.2#2", "keys": ["RV8.2"], "pin_nets": ["Net-(J2-Pin_6)"], "status": "predicted/unmatched"}]}
    O.prepare_items(items, dict(cfg, _p2n={"RV8.2": "Net-(J2-Pin_6)"}))
    assert [p["id"] for p in items["pads"]] == ["c3047_2278"]                    # the predicted pads are left out
    assert items["pads"][0]["keys"] == ["RV8.2"] and items["pads"][0]["pin_nets"] == ["Net-(J2-Pin_6)"]
    again = {"pads": [dict(items["pads"][0])]}
    O.prepare_items(again, dict(cfg, _p2n={"RV8.2": "Net-(J2-Pin_6)"}))      # pad_fix already there: nothing to do
    assert again["pads"][0]["keys"] == ["RV8.2"]


def test_prepare_items_anchor_on_predicted_pad_drops_other_alternatives():
    """Task 13b-D: an anchor naming a predicted pad that already carries the pin key (universal footprint, RV2 "RV2.1#2")
    still takes the other pads of that pin off (predicted ones left out)."""
    cfg = {"footprint_override": {"RV2": {"anchors": [{"pin": "1", "lib_xy": [0, 0], "hole": "RV2.1#2"}]}}}
    items = {"pads": [{"id": "RV2.1#1", "keys": ["RV2.1"], "pin_nets": ["N"], "status": "predicted/unmatched"},
                      {"id": "RV2.1#2", "keys": ["RV2.1"], "pin_nets": ["N"], "status": "predicted/unmatched"},
                      {"id": "c1_1", "keys": ["R1.1"], "pin_nets": ["M"], "status": "hole/paper"}]}
    assert O.prepare_items(items, cfg) == 0                                       # nothing added
    assert [p["id"] for p in items["pads"]] == ["RV2.1#2", "c1_1"]
    assert [p["id"] for p in items["left_out_pads"]] == ["RV2.1#1"]
    assert items["pads"][0]["keys"] == ["RV2.1"] and items["pads"][1]["keys"] == ["R1.1"]


def test_j_wire_detours_clear_foreign_pads():
    """Task 13b-D (D5): data/build.json j_wire_detours -- bend points stay within 1 mm of the drawn wire and the bent wire
    (width W.J_WIDTH_MM, F.Cu) keeps >= 0.2 mm from every drawing pad except its two end pads."""
    from shapely.geometry import LineString, Point
    cfg = O.cfg_load()
    det = cfg.get("j_wire_detours", {})
    # Task 13b-r64 (brief item 4): the bend of J-1225-2305 went round the ring c1232_2326; that hole is dropped (R63,
    # t13br63-pf-drop-c1232), so the wire is straight again (no foreign F.Cu within 0.6 mm of its axis, v-5 doc).
    assert "J-1225-2305" not in det
    assert not any("J:J-1225-2305" in (e["a"], e["b"]) for e in cfg["net_touches"]["exceptions"])
    items, _ = W.load_items()
    js = {j["id"]: j for j in items["jumpers"]}
    for jid, d in det.items():
        j = js[jid]
        straight = LineString([j["a"], j["b"]])
        lim = 12.0 if jid.startswith("t13b3") else 1.0        # Task 13b-3 (R43): the new J wires go around foreign copper (route_j.py)
        assert d.get("why") and all(straight.distance(Point(*p)) <= lim for p in d["via_mm"])
        body = LineString([j["a"], *d["via_mm"], j["b"]]).buffer(W.J_WIDTH_MM / 2)
        for p in items["pads"]:
            if min(math.dist(p["xy"], j["a"]), math.dist(p["xy"], j["b"])) < 0.3:
                continue                                                          # its own end pads
            assert body.distance(Point(*p["xy"]).buffer(p["d"] / 2)) >= 0.2, (jid, p["id"])
