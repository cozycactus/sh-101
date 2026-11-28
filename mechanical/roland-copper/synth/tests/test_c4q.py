"""Task C4-q (25.11): the last round of control copper -- bridges under the ink (R23 / R24) for the lands crossed by a printed
line (N_* rows), the Roland logo, the labels NOISE / FREQ / RES / 42 / 48 / 92 / 82, the C64 outline, the 'J' glyph, the TR39
outline, the S3 / S7 / U17 outlines (g-10, qC4-p-01); the old VR13 h2 hole dropped (audit C quick fix 1); the 'what' of a c4k
cut follows the jumpers made (audit C quick fix 3)."""
import json
import pathlib
import sys

from shapely.geometry import LineString

SYN = pathlib.Path(__file__).resolve().parents[1]
CUR = json.loads((SYN / "data/control/curation.json").read_text())
REP = {r["id"]: r for r in CUR["repairs"]}
BUILD = SYN / "work/task-C4/build/q-3"
sys.path.insert(0, str(SYN / "work/task-C4/audit/c"))

BRIDGES = {   # id: width
    "c4q-rv15-dome-0": 0.6, "c4q-rv14-lug3-dome-0": 0.6, "c4q-rv18-k3057-dome-0": 0.6, "c4q-rv25-logo-0": 0.4,
    "c4q-u18a-dome-0": 0.4, "c4q-j2p4-under-42": 0.6, "c4q-j2p4-comb-48-0": 0.4, "c4q-j2p4-under-48-1": 0.4,
    "c4q-gnd-under-noise-0": 0.6, "c4q-gnd-under-noise-1": 0.4, "c4q-gnd-under-noise-2": 0.4, "c4q-gnd-under-freq": 0.6,
    "c4q-gnd-under-freq-1": 0.6, "c4q-gnd-under-res": 0.6, "c4q-p14v-c64-outline": 0.8, "c4q-u18a-under-j": 0.6,
    "c4q-j6p5-under-92": 0.6, "c4q-j11p5-s3-outline": 0.5, "c4q-g10-h4-s7line": 0.6, "c4q-g10-under-j-hook": 0.6,
    "c4q-g10-under-82": 0.6, "c4q-u17ad-under-outline-0": 0.3, "c4q-u17ad-under-outline-1": 0.3, "c4q-u17ad-under-outline-2": 0.3}
REVERTED_C4R = ("c4q-q39e-tr39-0", "c4q-q39e-tr39-1", "c4q-q39e-tr39-2")   # Task C4-r: the TR39 double-line gap is paper on 400


def test_c4q_records_ahead_of_the_plan():
    ids = [r["id"] for r in CUR["repairs"]]
    first_plan = min(i for i, x in enumerate(ids) if x.startswith(("c4b-", "c4k-")))
    c4q = [i for i in ids if i.startswith("c4q-")]
    assert set(c4q) == set(BRIDGES) | {"c4q-rv13-pad-k2106_1693", "c4q-rv25-pin1-own-0"}
    for rid, w in BRIDGES.items():
        r = REP[rid]
        assert r["kind"] == "bridge" and r["width_mm"] == w and r["frame"] == "roland_mm" and ids.index(rid) < first_plan
        assert "R23" in r["user_ok"] and r["why"] and r["checked"]
        assert LineString([r["a"], r["b"]]).length < 4.5                                # short bridges only
    assert "c4q-d37a-stub-0" not in REP and "c4q-p5v-vr14-band" not in REP            # held back (report)
    assert not any(r in REP for r in REVERTED_C4R) and len(BRIDGES) == 24             # C4-r: 27 bridges - 3 (Q39-E, question qC4-r-01)
    own = REP["c4q-rv25-pin1-own-0"]                                                   # R44 pin bridge (KiCad did not join RV25.1)
    assert own["kind"] == "bridge" and own["user_ok"] == "R44" and own["width_mm"] == 0.6 and ids.index(own["id"]) < first_plan
    p = REP["c4q-rv13-pad-k2106_1693"]
    assert p["kind"] == "pad_fix" and p["drop"] is True and p["pad"] == "k2106_1693" and p["user_ok"] == "R44"


def test_u17_bridge_is_thin_and_on_the_line_axis():
    seg = [REP[f"c4q-u17ad-under-outline-{k}"] for k in range(3)]
    assert seg[0]["b"] == seg[1]["a"] and seg[1]["b"] == seg[2]["a"]                 # one chain
    assert seg[1]["a"][0] == seg[1]["b"][0] == 308.13                                # under the ink core 307.89-308.37 (scan 300)
    assert "HIDDEN, NOT VISIBLE" in seg[1]["why"]


def test_c4k_cut_what_follows_the_jumpers():
    wires = {l["id"]: l for l in CUR["nets"] if str(l["id"]).startswith("c4k-")}
    cuts = [r for r in CUR["repairs"] if r["id"].startswith("c4k-") and r["kind"] == "cut"]
    assert len(cuts) == 37 and len(wires) == 17          # Task C4-w: + c4k-rv13-cut-lug-1-j4pin6 (R54 Q3-A)
    n_without = 0
    for c in cuts:
        made = [w for w in wires.values() if c["id"] in w["c4k"]["cuts"]]
        if made:
            assert "joined over it by the F.Cu jumper" in c["what"] and all(w["id"] in c["what"] for w in made)
        else:
            n_without += 1
            assert "no F.Cu jumper needed" in c["what"] and "joined over it" not in c["what"]
    assert n_without == 12          # audit C: 8 GNDPWR + 3 J2-Pin_2 at RV13; Task C4-w: + c4k-rv13-cut-lug-1-j4pin6 (J4-Pin_6)


def test_build_q3_groups():                                                           # the q-3 build as made by C4-q (before C4-r)
    import kpcb
    from c4k_check import Conn
    C = Conn(kpcb.Board(BUILD / "control-orig.kicad_pcb"))

    def groups(net):
        return sorted(sorted(C.pads_of(m)) for m in C.comp_members(net).values())

    assert groups("Net-(U17A-D)") == [["U17.2", "U17.5"]]                              # qC4-p-01
    assert len(groups("Net-(J1-Pin_7)")) == 1 and "S7.6" in groups("Net-(J1-Pin_7)")[0] and "P7.1" in groups("Net-(J1-Pin_7)")[0]
    assert groups("Net-(Q39-E)") == [["Q39.1", "R14.2"]]
    g = groups("GNDPWR")
    main = max(g, key=len)
    assert {"P69.1", "Q42.2", "U18.4", "C63.2"} <= set(main) and len(g) == 3           # RV17.1 and C64.2 stay (g-06, C64)
    assert any({"U18.8", "P81.1"} <= set(x) for x in groups("+14V"))
    assert any({"RV20.3", "U18.1", "U18.2"} <= set(x) for x in groups("Net-(U18A--)"))
    assert groups("Net-(J2-Pin_2)") == [["P58.1", "RV13.3"]]                           # h2 hole dropped, still one group
    assert any({"C61.2", "P60.1"} <= set(x) for x in groups("Net-(J2-Pin_4)"))
    assert any({"P46.1", "S3.1", "S3.10"} <= set(x) for x in groups("Net-(J11-Pin_5)"))
    rows = [x for x in json.loads((BUILD / "drc-classified.json").read_text())
            if x["type"] == "unconnected_items" and not x.get("excluded")]
    nets = {x["nets"][0] for x in rows}
    assert not nets & {"Net-(U17A-D)", "Net-(J1-Pin_7)", "Net-(Q39-E)", "Net-(J6-Pin_5)"}           # KiCad, not only the shapes
    gnd = sorted(tuple(round(v) for v in x["place"]) for x in rows if x["nets"][0] == "GNDPWR")
    assert gnd == [(351, 247), (427, 216)]                                                        # RV17.1 (g-06), C64.2 (C64)
    r = json.loads((BUILD / "result.json").read_text())["drc"]
    assert (r["errors"], r["unconnected"], r["parity"], r["excluded"]) == (34, 33, 0, 5)
