import pathlib
import re
import subprocess
import sys
from collections import Counter

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from rc.nets import assign, drop_artefacts  # noqa: E402
from rc.vectorize import Copper, Track, Zone  # noqa: E402

# pads laid out 10 mm apart on y = 0; "ref.num:net" -> pad at x = 10 * index
PADS = [{"ref": r, "num": "1", "x": 10.0 * i, "y": 0.0, "net": n, "w": 1.6, "h": 1.6, "shape": "circle"}
        for i, (r, n) in enumerate([("R1", "N1"), ("U1", "N1"), ("R2", "N1"), ("R3", "N2"), ("L1", "")])]
X = {"R1.1:N1": 0, "U1.1:N1": 10, "R2.1:N1": 20, "R3.1:N2": 30, "L1.1:": 40}


def cu_touching(names, comp=1, y=0.0):
    """One component: a track through the named pads (or, with none, a track far from every pad)."""
    if not names:
        return Copper([Track([[100.0, 50.0], [104.0, 50.0]], 0.5, comp)], [])
    xs = [X[n] for n in names]
    pts = []
    for x in xs:
        pts.append([float(x), y])
    if len(pts) == 1:
        pts.append([pts[0][0] + 0.2, y])
    return Copper([Track(pts, 0.5, comp)], [])


def test_single_net():
    a, c = assign(cu_touching(["R1.1:N1", "U1.1:N1"]), PADS)
    assert a[0]["net"] == "N1" and not c


def test_two_nets_is_conflict():   # never "majority wins"
    a, c = assign(cu_touching(["R1.1:N1", "R2.1:N1", "R3.1:N2"]), PADS)
    assert not a and c[0]["nets"] == ["N1", "N2"] and c[0]["kind"] == "multi_net"


def test_floating_copper_is_conflict():
    a, c = assign(cu_touching([]), PADS)
    assert not a and c[0]["nets"] == [] and c[0]["kind"] == "floating"


def test_zone_assigned_with_hole():
    ring = [[-2, -2], [12, -2], [12, 2], [-2, 2]]
    hole = [[-1, -1], [1, -1], [1, 1], [-1, 1]]      # R1 pad (radius 0.8) sits inside the hole
    a, c = assign(Copper([], [Zone(ring, [hole], 1)]), PADS)
    assert a[0]["kind"] == "zone" and a[0]["net"] == "N1"      # the U1 pad at x=10 is under the zone


def test_zone_hole_avoids_pad():
    ring = [[-2, -2], [4, -2], [4, 2], [-2, 2]]
    hole = [[-1.5, -1.5], [1.5, -1.5], [1.5, 1.5], [-1.5, 1.5]]
    a, c = assign(Copper([], [Zone(ring, [hole], 1)]), PADS)
    assert not a and c[0]["kind"] == "floating"


def test_component_is_one_piece():
    # two tracks of one component, each on a different net -> the whole component is a conflict
    cu = Copper([Track([[0.0, 0.0], [5.0, 0.0]], 0.5, 7), Track([[5.0, 0.0], [30.0, 0.0]], 0.5, 7)], [])
    a, c = assign(cu, PADS)
    assert not a and c[0]["component"] == 7 and c[0]["nets"] == ["N1", "N2"]


def test_touches_no_net_pad():
    a, c = assign(cu_touching(["R3.1:N2", "L1.1:"]), PADS)
    kinds = {e["kind"] for e in c}
    assert kinds == {"touches_no_net_pad"} and a[0]["net"] == "N2"
    assert c[0]["pads"] == ["L1.1"]


def test_overlap_between_components():
    cu = Copper([Track([[0.0, 0.0], [10.0, 0.0]], 0.5, 1), Track([[5.0, -3.0], [5.0, 3.0]], 0.5, 2)], [])
    a, c = assign(cu, PADS)
    ov = [e for e in c if e["kind"] == "overlap"]
    assert sorted((e["component"], e["with"]) for e in ov) == [(1, 2), (2, 1)]
    assert ov[0]["bbox"] and "x" in ov[0]


def test_abutting_components_do_not_overlap():
    cu = Copper([Track([[0.0, 0.0], [4.0, 0.0]], 0.5, 1), Track([[4.5, 0.0], [10.0, 0.0]], 0.5, 2)], [])
    a, c = assign(cu, PADS)
    assert not [e for e in c if e["kind"] == "overlap"]


def test_artefact_dropped():
    sliver = Track([[50.0, 20.0], [51.5, 20.0]], 0.3, 1)               # short, thin, free ends, no pad
    near = Track([[0.0, 0.5], [1.5, 0.5]], 0.3, 2)                      # same but within 1 mm of a pad
    long_ = Track([[50.0, 30.0], [56.0, 30.0]], 0.3, 3)                 # too long
    wide = Track([[50.0, 40.0], [51.5, 40.0]], 0.6, 4)                  # too wide
    cu, art, zero = drop_artefacts(Copper([sliver, near, long_, wide], []), PADS)
    assert [a["component"] for a in art] == [1] and art[0]["reason"]
    assert sorted(t.component for t in cu.tracks) == [2, 3, 4] and not zero


def test_attached_short_track_is_kept():
    # a short thin stub joined to a longer track of its component has no free end at the joint,
    # but its other end is free -> still artefact; with both ends shared it is kept
    a = Track([[50.0, 20.0], [55.0, 20.0]], 0.3, 1)
    b = Track([[55.0, 20.0], [55.0, 21.5]], 0.3, 1)
    c = Track([[55.0, 21.5], [50.0, 21.5]], 0.3, 1)
    cu, art, zero = drop_artefacts(Copper([a, b, c], []), PADS)
    assert len(cu.tracks) == 3 and not art                              # b has both ends shared


def test_zero_length_reported():
    z = Track([[1.0, 1.0]], 0.5, 9)
    cu, art, zero = drop_artefacts(Copper([z, Track([[0.0, 0.0], [5.0, 0.0]], 0.5, 1)], []), PADS)
    assert len(zero) == 1 and len(cu.tracks) == 1


# ---------------------------------------------------------------- Task 9b: unions, contacts, connection points
from rc.nets import assign_unions, summarize  # noqa: E402


def contact(name, x, y, net):
    return {"ref": "P", "num": name, "x": x, "y": y, "net": net, "w": 1.6, "h": 1.6, "shape": "circle"}


def test_virtual_contact_gives_net():
    cu = Copper([Track([[100.0, 50.0], [104.0, 50.0]], 0.5, 1)], [])
    r = assign_unions(cu, PADS, contacts=[contact("42", 104.0, 50.5, "NX")])
    assert [a["net"] for a in r["assigned"]] == ["NX"] and not r["conflicts"]
    assert r["unions"][0]["net"] == "NX" and r["unions"][0]["kind"] == "assigned"


def test_replaced_pad_gives_no_net_but_is_connection_point():
    cu = Copper([Track([[100.0, 50.0], [104.0, 50.0]], 0.5, 1)], [])
    pins = {"RV9": [[102.0, 50.0], [150.0, 50.0]]}
    old_pad = {"ref": "RV9", "num": "1", "x": 103.0, "y": 50.6, "net": "N9", "w": 1.6, "h": 1.6}
    r = assign_unions(cu, PADS, pins=pins, replaced_pads=[old_pad])
    assert not r["assigned"] and [c["kind"] for c in r["conflicts"]] == ["floating"]
    u = r["unions"][0]
    assert u["kind"] == "floating" and u["net"] is None
    assert [(p["ref"], p["x"], p["y"]) for p in u["connection_points"]] == [("RV9", 102.0, 50.0)]
    assert [(p["ref"], p["num"]) for p in u["today_pads"]] == [("RV9", "1")]


def test_jumper_unions_two_components():
    cu = Copper([Track([[0.0, 0.0], [3.0, 0.0]], 0.5, 1), Track([[100.0, 50.0], [104.0, 50.0]], 0.5, 2)], [])
    jumpers = [{"id": 0, "comp_a": 1, "comp_b": 2}]
    r = assign_unions(cu, PADS, jumpers=jumpers)
    assert sorted(a["net"] for a in r["assigned"]) == ["N1", "N1"]       # comp 2 touches no pad itself
    assert sorted(a["component"] for a in r["assigned"]) == [1, 2]
    assert len(r["unions"]) == 1 and r["unions"][0]["components"] == [1, 2]
    r2 = assign_unions(cu, PADS)
    assert len(r2["assigned"]) == 1 and len(r2["unions"]) == 2


def test_jumper_joining_two_nets_is_multi_net():
    cu = Copper([Track([[0.0, 0.0], [3.0, 0.0]], 0.5, 1), Track([[30.0, 0.0], [33.0, 0.0]], 0.5, 2)], [])
    r = assign_unions(cu, PADS, jumpers=[{"id": 0, "comp_a": 1, "comp_b": 2}])
    assert not r["assigned"] and r["conflicts"][0]["kind"] == "multi_net"
    assert r["conflicts"][0]["components"] == [1, 2]


def test_summary_covers_all_components():
    cu = Copper([Track([[0.0, 0.0], [3.0, 0.0]], 0.5, 1),            # assigned
                 Track([[100.0, 50.0], [104.0, 50.0]], 0.5, 2),       # floating
                 Track([[0.0, 10.0], [30.0, 10.0]], 0.5, 3),          # multi (10 mm above: use pads below)
                 Track([[40.0, 0.0], [43.0, 0.0]], 0.5, 4)], [])      # only a no-net pad
    r = assign_unions(cu, PADS)
    s = summarize(cu, r)
    assert s["components"] == 4 and sum(s["component_classes"].values()) == 4
    assert s["component_classes"]["assigned"] == 1 and s["component_classes"]["floating"] == 2
    assert s["component_classes"]["only_no_net_pad"] == 1
    assert s["union_classes"]["only_no_net_pad"] == 1
    assert abs(s["assigned_share"] - s["area_assigned_mm2"] / s["area_total_mm2"]) < 1e-3


# ---------------------------------------------------------------- Task 6b: S1 contacts, contact -> J-pin map
def test_unconnected_contact_is_own_kind_and_no_net_source():
    cu = Copper([Track([[100.0, 50.0], [104.0, 50.0]], 0.5, 1),       # reaches only an S1 contact
                 Track([[0.0, 0.0], [3.0, 0.0]], 0.5, 2)], [])         # R1.1 (N1) and an S1 contact
    s1 = [{**contact("1", 104.0, 50.5, "unconnected-(J1-Pin_1-Pad1)"), "unconnected": True},
          {**contact("2", 3.0, 0.5, "unconnected-(J1-Pin_2-Pad2)"), "unconnected": True}]
    r = assign_unions(cu, PADS, contacts=s1)
    kinds = {u["id"]: u["kind"] for u in r["unions"]}
    assert kinds == {1: "contact_unconnected", 2: "assigned"}
    assert [(a["component"], a["net"]) for a in r["assigned"]] == [(2, "N1")]     # not multi_net
    c, = [c for c in r["conflicts"] if c["kind"] == "contact_unconnected"]
    assert c["component"] == 1 and c["pads"] == ["P.1"] and c["nets"] == []
    s = summarize(cu, r)
    assert s["union_classes"]["contact_unconnected"] == 1 and s["component_classes"]["contact_unconnected"] == 1
    assert sum(s["component_classes"].values()) == 2


sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
from assign_nets import virtual_contacts  # noqa: E402
from splice import blocks_by_ref  # noqa: E402

# contact rows of the drawing (dispatch of Task 6b): connector -> (first, last contact); pad numbers run from 1.
# Task 5h: J8 (contacts 26-33) and J7 (49-56) left the control board; their contacts are no net sources any more
ROWS = {"J1": (1, 12), "J11": (42, 48), "J2": (57, 61), "J4": (62, 69),
        "J5": (74, 82), "J6": (83, 92)}
GONE_5H = {"J8": (26, 33), "J7": (49, 56)}
ROW_LEN = {"J1": 12, "J2": 5, "J4": 8, "J5": 9, "J6": 10, "J11": 7}
PAD_NET = re.compile(r'\n\t\t\(pad "([^"]*)" (?:[^\n]*\n)(?:\t\t\t[^\n]*\n)*?\t\t\t\(net "([^"]*)"\)')


def committed_connector_pads():
    text = subprocess.run(["git", "show", "HEAD:sh101-control/sh-101_control_board.kicad_pcb"], check=True,
                          capture_output=True, text=True, cwd=pathlib.Path(__file__).resolve().parents[1]).stdout
    return [{"ref": ref, "num": num, "net": net, "x": 0.0, "y": 0.0, "w": 1.6, "h": 1.6}
            for ref, blk in blocks_by_ref(text, set(ROWS)).items() for num, net in PAD_NET.findall(blk)]


def test_virtual_contacts_map_to_the_real_connector_pins():
    pads = committed_connector_pads()
    net_of = {f"{p['ref']}.{p['num']}": p["net"] for p in pads}
    assert Counter(p["ref"] for p in pads) == ROW_LEN                  # each connector has its row's length
    contacts = {f"P{n}": [float(n), 1.0] for a, b in {**ROWS, **GONE_5H}.values() for n in range(a, b + 1)}
    out = virtual_contacts({"contacts": contacts}, pads)               # KeyError if a mapped pin is missing
    assert not {int(c["num"]) for c in out} & {n for a, b in GONE_5H.values() for n in range(a, b + 1)}
    assert Counter(c["from"].split(".")[0] for c in out) == ROW_LEN
    assert sorted(c["from"] for c in out) == sorted(net_of)            # every pin reached exactly once
    for ref, (a, b) in ROWS.items():                                   # rows run in pad order
        nums = sorted((int(p["num"]) for p in pads if p["ref"] == ref))
        frm = {int(c["num"]): int(c["from"].split(".")[1]) for c in out if c["from"].startswith(ref + ".")}
        assert [frm[n] for n in range(a, b + 1)] == nums, ref
    assert all(c["net"] == net_of[c["from"]] for c in out)
    assert sorted(int(c["num"]) for c in out if c["unconnected"]) == [1, 2, 5, 6]    # the external S1's pins


# ---------------------------------------------------------------- Task 9c fix round 1 (R52): artefact rule pads
def test_artefact_pads_are_sources_contacts_and_original_holes():
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
    import assign_nets as an
    pads = [{"ref": "R1", "num": "1", "x": 0.0, "y": 0.0, "net": "N1", "w": 1.6, "h": 1.6, "shape": "circle"},
            {"ref": "RV12", "num": "1", "x": 20.0, "y": 0.0, "net": "+5V", "w": 1.8, "h": 1.8, "shape": "circle"},
            {"ref": "J2", "num": "1", "x": 40.0, "y": 0.0, "net": "C", "w": 1.7, "h": 1.7, "shape": "circle"}]
    cur = {"contacts": {"P57": [40.0, 10.0]}, "parts": {"RV12": [[30.0, 0.0]]}, "lugs": {"RV12": [[30.0, 5.0]]}}
    ap = an.artefact_pads(pads, cur, to_board=lambda xy: (xy[0] + 0.1, xy[1]))
    assert [(p["ref"], p["num"]) for p in ap] == [("R1", "1"), ("P", "57"), ("RV12", "orig0"), ("RV12", "lug0")]
    assert ap[2]["x"] == 30.1 and ap[2]["w"] == ap[2]["h"] == an.ORIG_LAND_MM
    # a stub beside today's (moved) RV12 pad is an artefact now; one beside the ORIGINAL hole is kept
    stub_today = Track([[20.5, 1.2], [21.5, 1.2]], 0.3, 1)
    stub_orig = Track([[30.5, 1.2], [31.5, 1.2]], 0.3, 2)
    cu, art, _ = drop_artefacts(Copper([stub_today, stub_orig], []), ap)
    assert [a["component"] for a in art] == [1] and [t.component for t in cu.tracks] == [2]
    cu, art, _ = drop_artefacts(Copper([stub_today, stub_orig], []), pads)          # the old rule: the opposite
    assert [a["component"] for a in art] == [2]
