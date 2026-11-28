"""Task C4-c: sc.graph --curation (pad_fix / holes_drop of the control curation; default unchanged) and the control
curation records of C4-c (step-8 manual joins, coordinate-only)."""
import json
import pathlib
import sys

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN))
from sc import graph as G  # noqa: E402


def test_graph_main_passes_curation(monkeypatch):
    seen = {}

    def fake_run(*a, **k):
        seen["args"], seen["kw"] = a, k
        return None, {"stats": {}}
    monkeypatch.setattr(G, "run", fake_run)
    G.main(["--name", "control-x", "--curation", "data/control/curation.json", "--no-images"])
    assert seen["kw"]["curation"] == "data/control/curation.json"
    G.main(["--name", "control-x", "--no-images"])
    assert seen["kw"]["curation"] is None                  # default: the old rule (synth data/curation.json, else none)


def test_run_signature_keeps_old_positional_order():
    import inspect
    ps = list(inspect.signature(G.run).parameters)
    assert ps[:13] == ["name", "joins_npz", "joins_json", "holes_mm", "placement", "wire_pads", "ribbon", "outline",
                       "out_dir", "cache_dir", "images", "log", "curation"]
    assert inspect.signature(G.run).parameters["curation"].default is None


def test_c4c_joins_are_coordinate_records():
    cur = json.loads((SYN / "data" / "control" / "curation.json").read_text())
    js = [j for j in cur.get("joins", []) if j["id"].startswith("c4c-")]
    assert js
    ids = [j["id"] for j in js]
    assert len(ids) == len(set(ids))
    for j in js:
        assert len(j["a"]) == 2 and len(j["b"]) == 2 and j["w_px"] >= 3, j["id"]
        assert j["why"].startswith("R23") and j["checked"], j["id"]
    # C4-c repairs are coordinate records only: no 9c element ids / 9a comps (both coppers apply them)
    for r in cur.get("repairs", []):
        if r["id"].startswith("c4c-"):
            assert not r.get("elements") and not r.get("comps"), r["id"]
