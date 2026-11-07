"""tools/adapt.py: Task 12 local adaptations applied at text level to the frozen Task 11 result.

Brief 12a step 1: apply and roll back an edit; text outside the edits byte-identical; refuse an unknown uuid.
Also: a re-run gives the same file, only copper blocks may be removed / added, new nets must exist.
"""
import hashlib
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import adapt  # noqa: E402

BASE_PCB = ROOT / "work" / "t12" / "base.kicad_pcb"       # frozen Task 11 + 5d-fix-1 candidate (Task 12a)


def seg(u, x0, y0, x1, y1, net="", layer="B.Cu", w=0.6):
    return (f'\n\t(segment\n\t\t(start {x0} {y0})\n\t\t(end {x1} {y1})\n\t\t(width {w})\n'
            f'\t\t(layer "{layer}")\n\t\t(net "{net}")\n\t\t(uuid "{u}")\n\t)')


def via(u, x, y, net=""):
    return (f'\n\t(via\n\t\t(at {x} {y})\n\t\t(size 0.6)\n\t\t(drill 0.3)\n\t\t(layers "F.Cu" "B.Cu")\n'
            f'\t\t(net "{net}")\n\t\t(uuid "{u}")\n\t)')


def zone(u, pts, net=None):
    n = f'\n\t\t(net "{net}")' if net is not None else ""
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    return (f'\n\t(zone{n}\n\t\t(layer "B.Cu")\n\t\t(uuid "{u}")\n\t\t(hatch edge 0.5)\n'
            f'\t\t(connect_pads yes\n\t\t\t(clearance 0.4)\n\t\t)\n\t\t(min_thickness 0.25)\n'
            f'\t\t(polygon\n\t\t\t(pts\n\t\t\t\t{xy}\n\t\t\t)\n\t\t)\n\t)')


FP = ('\n\t(footprint "sh-101:R"\n\t\t(layer "F.Cu")\n\t\t(uuid "fp-1")\n\t\t(at 10 10 0)\n'
      '\t\t(property "Reference" "R1"\n\t\t\t(at 0 0 0)\n\t\t)\n'
      '\t\t(pad "1" thru_hole circle\n\t\t\t(at 0 0)\n\t\t\t(size 1.6 1.6)\n\t\t\t(drill 0.8)\n'
      '\t\t\t(layers "*.Cu" "*.Mask")\n\t\t\t(net "GND")\n\t\t\t(uuid "pad-1")\n\t\t)\n'
      '\t\t(pad "2" thru_hole circle\n\t\t\t(at 5 0)\n\t\t\t(size 1.6 1.6)\n\t\t\t(drill 0.8)\n'
      '\t\t\t(layers "*.Cu" "*.Mask")\n\t\t\t(net "+5V")\n\t\t\t(uuid "pad-2")\n\t\t)\n\t)')
S1, S2, S3 = seg("s-1", 0, 0, 1, 0, "GND"), seg("s-2", 1, 0, 2, 0), seg("s-3", 2, 0, 3, 0, "+5V")
V1 = via("v-1", 3, 0)
Z1 = zone("z-1", [(0, 0), (4, 0), (4, 4)], "GND")
Z2 = zone("z-2", [(5, 5), (8, 5), (8, 8)])
BASE = ('(kicad_pcb\n\t(version 20260206)\n\t(generator "pcbnew")\n\t(setup\n\t\t(pad_to_mask_clearance 0)\n\t)'
        + FP + S1 + S2 + S3 + V1 + Z1 + Z2 + '\n\t(embedded_fonts no)\n)\n')

NEW_SEG = seg("n-1", 1, 0, 1.5, 0.5, "GND")
NEW_VIA = via("n-2", 1.5, 0.5, "GND")
NEW_ZONE = zone("n-3", [(0, 5), (2, 5), (2, 7)], "+5V")
E1 = {"id": "A001", "where": [1.5, 0.0], "reason": "netless", "remove": ["s-2"], "add": [NEW_SEG, NEW_VIA]}
E2 = {"id": "A002", "where": [6.0, 6.0], "reason": "netless", "remove": ["z-2"], "add": [NEW_ZONE]}
E3 = {"id": "A003", "where": [2.5, 0.0], "reason": "drc", "remove": ["s-3", "v-1"], "add": []}


def strip(text, blocks):
    for b in blocks:
        assert text.count(b) == 1, b
        text = text.replace(b, "")
    return text


# --- brief step 1 -------------------------------------------------------------------------------------------

def test_apply_then_revert_roundtrip():
    out = adapt.apply(BASE, [E1])
    assert '(uuid "s-2")' not in out
    assert NEW_SEG in out and NEW_VIA in out
    assert adapt.revert(out, E1, BASE) == BASE


def test_revert_one_of_several_equals_list_without_it():
    both = adapt.apply(BASE, [E1, E2, E3])
    assert adapt.revert(both, E2, BASE) == adapt.apply(BASE, [E1, E3])
    assert adapt.revert(both, E3, BASE) == adapt.apply(BASE, [E1, E2])
    assert adapt.revert(adapt.revert(adapt.revert(both, E3, BASE), E2, BASE), E1, BASE) == BASE


def test_text_outside_edits_byte_identical():
    out = adapt.apply(BASE, [E1, E2, E3])
    removed = [S2, Z2, S3, V1]
    added = [NEW_SEG, NEW_VIA, NEW_ZONE]
    assert strip(out, added) == strip(BASE, removed)


def test_unknown_uuid_refused():
    bad = dict(E1, remove=["no-such-uuid"])
    with pytest.raises(KeyError):
        adapt.apply(BASE, [bad])


def test_uuid_removed_twice_refused():
    with pytest.raises(KeyError):
        adapt.apply(BASE, [E1, dict(E3, id="A009", remove=["s-2"])])


# --- format guards ------------------------------------------------------------------------------------------

def test_rerun_gives_same_text():
    a = adapt.apply(BASE, [E1, E2, E3])
    b = adapt.apply(BASE, [E1, E2, E3])
    assert a == b


def test_adds_land_after_their_section():
    out = adapt.apply(BASE, [E1, E2])
    assert out.index(NEW_SEG) > out.index(V1) and out.index(NEW_VIA) == out.index(NEW_SEG) + len(NEW_SEG)
    assert out.index(NEW_SEG) < out.index(Z1)
    assert out.index(NEW_ZONE) == out.index(Z1) + len(Z1)        # z-2 removed, the new zone follows z-1


def test_replace_keeps_uuid():
    """Re-netting a piece = remove it and add the same geometry with its own uuid and the new net."""
    renet = {"id": "A010", "where": [1.5, 0.0], "reason": "netless", "remove": ["s-2"],
             "add": [seg("s-2", 1, 0, 2, 0, "GND")]}
    out = adapt.apply(BASE, [renet])
    assert out == BASE.replace(S2, "").replace(V1, V1 + seg("s-2", 1, 0, 2, 0, "GND"))
    assert adapt.revert(out, renet, BASE) == BASE


def test_only_copper_blocks_may_be_removed():
    with pytest.raises(ValueError):
        adapt.apply(BASE, [dict(E1, remove=["fp-1"])])


@pytest.mark.parametrize("block", [
    FP.replace('"fp-1"', '"fp-9"'),                       # a footprint is not a copper block
    "\n\t(segment\n\t\t(start 0 0)\n\t)",                 # no uuid
    seg("s-1", 0, 0, 9, 9, "GND"),                        # uuid already on the board
    seg("n-9", 0, 0, 9, 9, "NO_SUCH_NET"),                # net not on the board
    seg("n-9", 0, 0, 9, 9, "GND")[1:],                    # does not start with "\n\t("
])
def test_bad_add_block_refused(block):
    with pytest.raises(ValueError):
        adapt.apply(BASE, [dict(E1, add=[block])])


def test_duplicate_ids_and_missing_fields_refused():
    with pytest.raises(ValueError):
        adapt.apply(BASE, [E1, dict(E2, id="A001")])
    with pytest.raises(ValueError):
        adapt.apply(BASE, [{k: v for k, v in E1.items() if k != "where"}])
    with pytest.raises(ValueError):
        adapt.apply(BASE, [dict(E1, reason="")])


def frozen_base(tmp_path, text=BASE):
    base = tmp_path / "base.kicad_pcb"
    base.write_text(text)
    (tmp_path / "base.kicad_pcb.sha256").write_text(hashlib.sha256(text.encode()).hexdigest() + "  base.kicad_pcb\n")
    return base


def run_cli(*args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "adapt.py"), *map(str, args)],
                          capture_output=True, text=True)


def test_cli_rerun_same_file_and_refuses_working_files(tmp_path):
    base = frozen_base(tmp_path)
    lst = tmp_path / "adaptations.json"
    lst.write_text(json.dumps([E1, E2]))
    out = tmp_path / "out" / "cand.kicad_pcb"
    out.parent.mkdir()
    shas = []
    for _ in range(2):
        r = run_cli(base, lst, out)
        assert r.returncode == 0, r.stderr
        shas.append(hashlib.sha256(out.read_bytes()).hexdigest())
    assert shas[0] == shas[1]
    assert out.read_text() == adapt.apply(BASE, [E1, E2])
    assert base.read_text() == BASE                                           # the base is never touched
    work = ROOT.parents[1] / "sh101-control" / "sh-101_control_board.kicad_pcb"
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "adapt.py"), str(base), str(lst), str(work)],
                       capture_output=True, text=True)
    assert r.returncode != 0 and "refus" in (r.stderr + r.stdout).lower()


def test_cli_checks_base_sha(tmp_path):
    base = frozen_base(tmp_path)
    (tmp_path / "base.kicad_pcb.sha256").write_text("0" * 64 + "  base.kicad_pcb\n")
    lst = tmp_path / "a.json"
    lst.write_text("[]")
    r = run_cli(base, lst, tmp_path / "o.kicad_pcb")
    assert r.returncode != 0 and "sha256" in (r.stderr + r.stdout)


def test_cli_refuses_base_without_sha(tmp_path):
    """Fix round 1: the base must be frozen (base.kicad_pcb.sha256 next to it); no silent un-pinned base."""
    base = tmp_path / "base.kicad_pcb"
    base.write_text(BASE)
    lst = tmp_path / "a.json"
    lst.write_text("[]")
    r = run_cli(base, lst, tmp_path / "o.kicad_pcb")
    assert r.returncode != 0 and "sha256" in (r.stderr + r.stdout)
    assert not (tmp_path / "o.kicad_pcb").exists()


def test_cli_refuses_before_folder(tmp_path):
    base = frozen_base(tmp_path)
    lst = tmp_path / "a.json"
    lst.write_text("[]")
    r = run_cli(base, lst, ROOT / "before" / "t12a-test-never-written.kicad_pcb")
    assert r.returncode != 0 and "refus" in (r.stderr + r.stdout).lower()
    assert not (ROOT / "before" / "t12a-test-never-written.kicad_pcb").exists()


# --- real data (frozen base of Task 12a) -------------------------------------------------------------------

@pytest.mark.skipif(not BASE_PCB.exists(), reason="work/t12/base.kicad_pcb not frozen")
def test_real_base_roundtrip_and_identity():
    text = BASE_PCB.read_text()
    blocks = adapt.top_blocks(text)
    segs = [b for b in blocks if b.kind == "segment"]
    zones = [b for b in blocks if b.kind == "zone"]
    victim, zvictim = segs[len(segs) // 2], zones[0]
    new = seg("t12a-test-0001", 100, 180, 101, 181, "+5V")
    e = {"id": "T", "where": [100, 180], "reason": "test", "remove": [victim.uuid, zvictim.uuid], "add": [new]}
    out = adapt.apply(text, [e])
    assert strip(out, [new]) == strip(text, [text[victim.start:victim.end], text[zvictim.start:zvictim.end]])
    assert adapt.revert(out, e, text) == text
    assert adapt.apply(text, []) == text
