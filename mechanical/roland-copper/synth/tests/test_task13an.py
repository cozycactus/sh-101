"""Task 13a-net: copper of different nets does not touch (the KiCad net merge, 16.11) -- checks on the built work/*.json."""
import itertools
import json
import pathlib

from sc import repair, winboard as W

SYN = pathlib.Path(__file__).resolve().parents[1]
# zone-against-pad conflicts that give no track touch and wait elsewhere: +5V pour pz* over C57.1 (13b) and RV2 (D2-B07,
# the user's answer)
KNOWN = [{"+5V", "GNDPWR"}, {"-5V", "Net-(R62-Pad1)"},
         # Task 13b-r62 (R62, edge 74): the raw model keeps the frozen 9a key C19.2 (GNDPWR) on hole c1313_2628, now joined to
         # Y1.1 (XTAL1) by the bridge t13b6-b-e74-y1; the build moves C19.1 / C19.2 by build.json footprint_override C19
         # anchors (C19.1 -> c1313, C19.2 -> c1333) and its net_check (touches 0, mismatches 0) guards the pair there.
         {"GNDPWR", "Net-(U6-XTAL1)"}]


def test_whole_board_conflicts_only_known():
    items0, _ = W.load_items()
    items, _ = repair.apply(items0, repair.for_window(W._j(W.CURATION)))
    conn = W.connect(items)
    nets = [set(c["nets"]) for c in conn["conflicts"]]
    assert all(n in KNOWN for n in nets), nets
    for c in conn["conflicts"]:                         # and none of them is a touch of two track elements
        if set(c["nets"]) == {"-5V", "Net-(R62-Pad1)"}:
            # Task 13b-3 (edge 13, R40-class answer): the raw model has no RV2 anchors (build.json footprint_override.RV2:
            # pins on 1#2 / 2#1 / 3#2), so the -5V path from RV2.3#2 meets the predicted R62-Pad1 copper on tracks t1748.
            # The real build takes the anchors; the build's own net_check (touches 0, mismatches 0) guards this pair there.
            continue
        assert not any(m["a"].startswith("e:") and m["b"].startswith("e:") for m in c["meets"]), c["meets"]


def test_uuid_window_has_no_cross_comp_overlap():
    """tests/test_build.py::test_uuids_stable_on_rebuild names the nets of its window by scan comp: two comps whose
    copper overlaps there are merged by KiCad and the test flakes (t13n-j-testwin made them one piece)."""
    box = (330.0, 280.0, 340.0, 290.0)
    td = json.loads((SYN / "work" / "tracks.json").read_text())
    els = [e for e in td["elements"] if all(box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]
                                            for p in (e["start"], e["mid"], e["end"]))]
    polys = [(e, repair.element_poly(e)) for e in els]
    bad = [(a["id"], b["id"]) for (a, pa), (b, pb) in itertools.combinations(polys, 2)
           if a["comp"] != b["comp"] and pa.intersects(pb)]
    assert not bad, bad
