"""tools/drc_triage.py: the pure helpers behind the strip-wise (uncapped) DRC counts (Task 12a)."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import drc_triage as dt  # noqa: E402
from test_adapt import BASE, S1, S2, S3, V1, Z1, Z2  # noqa: E402


def test_windows_cover_the_board_once():
    w = dt.windows()
    assert w[0][0] == 39.4 and w[-1][1] == 562.4
    assert all(abs(b - a - 50.0) < 1e-9 for a, b in w[:-1]) and 0 < w[-1][1] - w[-1][0] <= 50.0
    assert all(w[k][1] == w[k + 1][0] for k in range(len(w) - 1))
    s = dt.windows(offset=25.0)
    assert s[0] == (39.4, 64.4) and s[-1] == (514.4, 562.4) and len(s) == len(w)


def test_window_index_half_open_last_closed():
    w = dt.windows()
    assert dt.window_index(39.4, w) == 0 and dt.window_index(89.4, w) == 1
    assert dt.window_index(562.4, w) == len(w) - 1 and dt.window_index(600, w) is None
    assert dt.window_name(*w[3]) == "x189.4-239.4"


def test_strip_text_drops_only_unkept_copper():
    out = dt.strip_text(BASE, {"s-1", "z-1"})
    assert out == BASE.replace(S2, "").replace(S3, "").replace(V1, "").replace(Z2, "")
    assert S1 in out and Z1 in out and '(uuid "fp-1")' in out


def test_keep_set_margin_and_conflicting_clusters():
    def seg(u, x0, x1):
        return {"uuid": u, "type": "segment", "start": [x0, 0], "end": [x1, 0], "width": 0.6, "layers": ["B.Cu"]}
    geom = {"tracks": [seg("a", 100, 101), seg("b", 108, 109), seg("c", 300, 301), seg("d", 120, 121)],
            "zones": [{"uuid": "z", "outline": [[[[150, 0], [160, 0], [160, 5]]]]}],
            "clusters": [{"items": ["a", "c", "pad-x"], "conflicting": True},
                         {"items": ["d", "z"], "conflicting": False}]}
    keep = dt.keep_set(geom, 90, 103, margin=5.0)
    assert keep == {"a", "b", "c"}                          # b within the margin, c completes a's conflicting cluster
    assert dt.keep_set(geom, 90, 103, margin=5.0, complete=False) == {"a", "b"}
    assert dt.keep_set(geom, 140, 149.5, margin=1.0) == {"z"}


def test_violation_key_ignores_item_order():
    a = {"uuid": "1", "description": "Track [A]"}
    b = {"uuid": "2", "description": "PTH pad 1 [B] of R1"}
    v1 = {"type": "clearance", "description": "Clearance violation", "items": [a, b]}
    v2 = {"type": "clearance", "description": "Clearance violation", "items": [b, a]}
    assert dt.vkey(v1) == dt.vkey(v2)
    assert dt.cap_of("clearance") == 499 and dt.cap_of("shorting_items") == 199


def test_item_net_from_description():
    assert dt.item_net("Track [<no net>] on B.Cu, length 1 mm") == ""
    assert dt.item_net("PTH pad 2 [Net-(J2-Pin_3)] of RV12") == "Net-(J2-Pin_3)"
    assert dt.item_net("Footprint J11") is None


def test_cause_lists_are_consistent():
    assert set(dt.PRECEDENCE) == set(dt.LABEL) == set(dt.RULES)
    assert dt.pad_category("RV12") == "replaced" and dt.pad_category("D37") == "replaced"
    assert dt.pad_category("J11") == "connector" and dt.pad_category("H3") == "mount"
    assert dt.pad_category("R184") == "kept"
    assert dt.in_unanchored(260.0) and not dt.in_unanchored(220.0)
    assert dt.in_pilot((250.0, 185.0)) and not dt.in_pilot((310.0, 185.0))
