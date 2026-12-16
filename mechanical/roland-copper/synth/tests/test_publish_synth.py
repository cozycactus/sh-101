"""Task 14a (publish): the synth orig board published into the KiCad project sh101-synth-rb-orig/
(tools/publish_synth_orig.py).

- the project board is fit(builder's filled board): the 3D model fit (tools/apply_model_fit.sh, R53) changes only
  (model ...) entries;
- the published build is the lock: schematic sha = lock, build netlist sha = lock, every pad of a schematic footprint on
  its netlist net; the one accepted gap is RV8.3 (R25), and only as a missing pad of a no-connect pin;
- the project .kicad_pro / .kicad_dru are NOT written by the tool (they stay the generator's, test_orig_schematic.py);
- publishing is idempotent: the project needs nothing more.
Skipped until a publication exists (work/task-13b/publish-synth.json).  Red by design when the project board is saved
from the KiCad GUI: publish again."""
import hashlib
import json
import pathlib
import sys

import pytest

SYNTH = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYNTH / "tools"))
import publish_synth_orig as P  # noqa: E402

MAN = json.loads(P.MANIFEST.read_text()) if P.MANIFEST.exists() else None
BUILT = SYNTH / MAN["build"] if MAN else None
BOARD = P.PROJECT / f"{P.NAME}.kicad_pcb"
published = pytest.mark.skipif(MAN is None or not BOARD.exists() or not (BUILT / f"{P.STEM}.kicad_pcb").exists(),
                               reason="synth orig not published yet (tools/publish_synth_orig.py)")


def test_known_pad_gap_only_as_missing_no_connect_pad():
    """Pure: RV8.3 is accepted only when the pad is absent and the pin is a no-connect pin of the netlist."""
    fp = ('\n\t(footprint "x"\n\t\t(property "Reference" "RV8")\n\t\t(path "/a")\n'
          '\t\t(pad "1" thru_hole circle\n\t\t\t(net "GNDPWR")\n\t\t)\n\t)\n')
    rows = P.pad_net_mismatches(fp, {"RV8.1": "GNDPWR", "RV8.3": "unconnected-(RV8-Pad3)"})
    assert rows == [{"pad": "RV8.3", "board": None, "netlist": "unconnected-(RV8-Pad3)"}]
    rows = P.pad_net_mismatches(fp, {"RV8.1": "GNDPWR", "RV8.3": "+5V"})         # a real net on the same pin: a problem
    assert rows[0]["netlist"] == "+5V" and not str(rows[0]["netlist"]).startswith("unconnected-(")


def test_record_follows_the_build_and_the_baseline():
    """Pure: the same facts are recorded once; another build, schematic or --prev baseline needs a new record."""
    facts = {"build": "v-2", "prev": "v-1", "schematic_sha256": "a", "drc": {"errors": 2}}
    rec = {"time": "t", **json.loads(json.dumps(facts))}
    assert P.is_recorded(facts, rec)
    for k, v in (("build", "v-3"), ("prev", "v-0"), ("schematic_sha256", "b"), ("drc", {"errors": 3})):
        assert not P.is_recorded({**facts, k: v}, rec), k
    assert not P.is_recorded(facts, {})


@published
def test_board_is_fit_of_the_build():
    built = (BUILT / f"{P.STEM}.kicad_pcb").read_bytes()
    have = BOARD.read_bytes()
    assert hashlib.sha256(built).hexdigest() == MAN["built_board_sha256"]
    assert hashlib.sha256(have).hexdigest() == MAN["board_sha256"]
    assert have == P.fit_board(BUILT / f"{P.STEM}.kicad_pcb")
    assert P.without_models(have.decode()) == P.without_models(built.decode())


@published
def test_published_build_verifies_and_rules_files_are_the_generators():
    probs, facts = P.verify(BUILT, check_stale=False)       # the build's inputs may have moved on since the publication
    assert probs == [], probs
    assert facts["pad_net_mismatches"] == 0 and list(facts["known_pad_gaps"]) == ["RV8.3"]
    assert facts["drc"]["unconnected"] == 0 and facts["drc"]["parity"] == 0
    for n in (f"{P.NAME}.kicad_pro", f"{P.NAME}.kicad_dru", f"{P.NAME}.kicad_sch"):     # not written by the tool
        assert hashlib.sha256((P.PROJECT / n).read_bytes()).hexdigest() == MAN["project"][n], n


@published
def test_publish_idempotent():
    assert P.plan(BUILT) == []
    _, facts = P.verify(BUILT, SYNTH / MAN["ref"] if MAN["ref"] else None, check_stale=False)
    assert P.is_recorded(facts, MAN)
