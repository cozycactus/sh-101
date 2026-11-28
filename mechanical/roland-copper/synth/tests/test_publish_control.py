"""Task C4-s2: the control orig board published into the KiCad project sh101-control-orig/ (tools/publish_control_orig.py).

- the project board is fit(builder's output): the built board with 13b's 3D model fit (tools/apply_model_fit.sh, R53) --
  the fit changes only (model ...) entries; the built board carries no time stamp (two builds are equal);
- the project .kicad_pro = the generated project file + the build's DRC exclusions (5), nothing else changed;
- the board's netlist is the lock: schematic sha = lock, build netlist sha = lock, every pad of a schematic footprint on its
  netlist net (KiCad names);
- publishing is idempotent: the real project needs nothing more, and install() twice into a scratch project writes once.
Skipped until a publication exists (work/task-C4/publish.json)."""
import hashlib
import json
import pathlib
import shutil
import sys

import pytest

SYNTH = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYNTH / "tools"))
import publish_control_orig as P  # noqa: E402

MAN = json.loads(P.MANIFEST.read_text()) if P.MANIFEST.exists() else None
BUILT = SYNTH / MAN["build"] if MAN else None
BOARD = P.PROJECT / f"{P.NAME}.kicad_pcb"
PRO = P.PROJECT / f"{P.NAME}.kicad_pro"
published = pytest.mark.skipif(MAN is None or not BOARD.exists() or not (BUILT / f"{P.STEM}.kicad_pcb").exists(),
                               reason="control orig not published yet (tools/publish_control_orig.py)")


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def test_published_pro_only_exclusions():
    """Pure: the merged .kicad_pro differs from the project file only in board.design_settings.drc_exclusions, and
    merging an empty list gives the project file back byte for byte (the generator's serialisation)."""
    gen = json.loads(PRO.read_text())
    gen["board"]["design_settings"]["drc_exclusions"] = []
    base = (json.dumps(gen, indent=2, ensure_ascii=False) + "\n").encode()
    build = json.dumps({"board": {"design_settings": {"drc_exclusions": [["k|1|2|a|b", "why"]]}}}).encode()
    new = json.loads(P.published_pro(base, build))
    assert new["board"]["design_settings"].pop("drc_exclusions") == [["k|1|2|a|b", "why"]]
    old = json.loads(base)
    old["board"]["design_settings"].pop("drc_exclusions")
    assert new == old
    assert P.published_pro(base, json.dumps({}).encode()) == base


def test_pad_net_check_is_live():
    txt = ('(kicad_pcb\n\t(footprint "x:y"\n\t\t(property "Reference" "R1"\n\t\t)\n\t\t(path "/u")\n'
           '\t\t(pad "1" thru_hole circle\n\t\t\t(net "A")\n\t\t)\n\t\t(pad "2" thru_hole circle\n\t\t\t(net "B")\n\t\t)\n'
           '\t\t(pad "" thru_hole circle\n\t\t)\n\t)\n)\n')
    assert P.board_pad_nets(txt) == {"R1": [("1", "A"), ("2", "B"), ("", None)]}
    assert P.pad_net_mismatches(txt, {"R1.1": "A", "R1.2": "B"}) == []
    assert [b["pad"] for b in P.pad_net_mismatches(txt, {"R1.1": "A", "R1.2": "C"})] == ["R1.2"]
    assert P.pad_net_mismatches(txt, {"R1.1": "A", "R1.2": "B", "R1.3": "C"}) == [{"pad": "R1.3", "board": None,
                                                                                  "netlist": "C"}]


@published
def test_board_is_build_output():
    b = BOARD.read_bytes()
    built = BUILT / f"{P.STEM}.kicad_pcb"
    assert _sha(b) == MAN["board_sha256"] == _sha(P.fit_board(built))   # fit on a temporary copy
    assert MAN["built_board_sha256"] == _sha(built.read_bytes()) == MAN["ref_board_sha256"]   # = the reference build
    assert len(b) < 5 * 1024 * 1024                                  # may go to git (not committed by C4-s2)
    assert b"(generator \"pcbnew\")" in b[:200]


@published
def test_model_fit_changes_only_models():
    built = (BUILT / f"{P.STEM}.kicad_pcb").read_text()
    pub = BOARD.read_text()
    assert pub != built                                              # the fit did something (C162 / S1 / C61)
    assert P.without_models(pub) == P.without_models(built)          # ... and nothing but (model ...) blocks
    assert "models-fit/control_S1_" in pub and "models-fit/control_C61_" in pub
    assert len(P._MODEL.findall(built)) > 0                          # the block pattern does match model entries
    bad = built.replace("(layer \"B.Cu\")", "(layer \"F.Cu\")", 1)  # a change outside models is seen
    assert P.without_models(bad) != P.without_models(built)


@published
def test_pro_has_build_exclusions():
    pro = json.loads(PRO.read_text())
    ex = P.exclusions(pro)
    built = P.exclusions(json.loads((BUILT / f"{P.STEM}.kicad_pro").read_text()))
    assert ex == built and len(ex) == MAN["pro_exclusions"] == MAN["drc"]["excluded"] == 10
    kinds = [e[0].split("|")[0] for e in ex]            # 5 courtyards (R12 / R51 / R52) + 3 X-C4T hole_clearance (Task C4-t)
    # Task C4-w (R54 Q2-A): + the courtyard C64 x RV20 (X-R54-C64-RV20) -- 6 courtyards
    # Task C4-x: + X-C4X-5V-EDGE7 (unconnected +5V group P61 <-> group P77, joined through synth v-2, edges 5 / 7) -- published as pub-8
    assert kinds.count("courtyards_overlap") == 6 and kinds.count("hole_clearance") == 3
    assert kinds.count("unconnected_items") == 1 and len(kinds) == 10
    assert pro["meta"]["filename"] == f"{P.NAME}.kicad_pro"         # not the build stem control-orig
    sys.path.insert(0, str(SYNTH / "tools"))
    import make_control_orig_sch as mc
    gen = json.loads(mc.project_bytes())
    gen["board"]["design_settings"]["drc_exclusions"] = ex
    assert pro == gen                                                # the rest is the generated project file


@published
def test_netlist_is_lock():
    from sc import nets as N
    lock = json.loads(P.LOCK.read_text())[P.LOCK_KEY]
    assert _sha((P.PROJECT / f"{P.NAME}.kicad_sch").read_bytes()) == lock["schematic_sha256"] == MAN["schematic_sha256"]
    assert MAN["netlist_sha256"] == lock["netlist_sha256"]
    nl = N.read_netlist(BUILT / f"{P.STEM}-netlist.xml")
    assert N.canonical_sha(nl) == lock["netlist_sha256"]
    txt = BOARD.read_text()
    fps = P.board_pad_nets(txt)
    assert len(fps) == lock["parts"] == MAN["counts"]["schematic_objects"] == 143
    assert MAN["counts"]["footprints"] == 143 + MAN["counts"]["bare_holes"]
    assert P.pad_net_mismatches(txt, N.pin_to_net(nl["nets"])) == []
    assert MAN["drc"]["parity"] == 0 and MAN["pad_net_mismatches"] == 0


@published
def test_publish_idempotent(tmp_path):
    assert P.plan(BUILT) == []                                       # the real project needs nothing more
    proj = tmp_path / "proj"
    proj.mkdir()
    pro = json.loads(PRO.read_text())
    pro["board"]["design_settings"]["drc_exclusions"] = []
    (proj / f"{P.NAME}.kicad_pro").write_text(json.dumps(pro, indent=2, ensure_ascii=False) + "\n")
    shutil.copyfile(P.PROJECT / f"{P.NAME}.kicad_dru", proj / f"{P.NAME}.kicad_dru")
    first = P.install(BUILT, proj, before_dir=tmp_path / "before")
    assert sorted(n for n, *_ in first) == [f"{P.NAME}.kicad_pcb", f"{P.NAME}.kicad_pro"]
    assert (tmp_path / "before" / f"{P.NAME}.kicad_pro").exists()
    assert P.install(BUILT, proj) == []
    for n in (f"{P.NAME}.kicad_pcb", f"{P.NAME}.kicad_pro", f"{P.NAME}.kicad_dru"):
        assert (proj / n).read_bytes() == (P.PROJECT / n).read_bytes(), n
