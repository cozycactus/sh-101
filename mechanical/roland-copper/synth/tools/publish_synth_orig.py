"""Task 14a (publish): the accepted synth orig build (052H398-2) -> the KiCad project sh101-synth-rb-orig/.

    cd mechanical/roland-copper/synth
    tools/klock.sh ../.venv/bin/python tools/publish_synth_orig.py --from work/task-13b/v-10
        [--ref work/task-13b/v-9]   IDENTITY check: another build whose board as built and DRC numbers must be the
                                    same (a rebuild of the same copper).  Not for a build with changed copper.
        [--prev work/task-13b/v-9]  the last accepted build this one was accepted against (accept.sh --prev).  Only
                                    recorded: tools/verify_rb.sh judges new DRC errors against it.  Default: --ref.
        [--dry-run]                 verify, say what would change, write nothing into the project

The synth counterpart of tools/publish_control_orig.py (C4-s2, the control session's file; nothing is imported from it).
It never builds: it publishes a finished build folder that went through the acceptance table first (priemka, chain A).
Run it under klock.sh (the lock is not re-entrant; KiCad must be closed while the project board is replaced).

1. fit:     a temporary copy of the build's filled board -> tools/apply_model_fit.sh <copy> synth (R53: fit_models.py +
            make_models.py; idempotent; only (model ...) entries change).  Exit code != 0 -> nothing is published.
2. verify:  - the build is current: every input recorded in result.json still has its sha256;
            - the project schematic = data/netlists.lock "orig", the build's schematic copy = the project schematic,
              the build netlist = the lock, with the pins of the parts that are not on the board (D207);
            - every pad of a schematic footprint is on its netlist net;
            - every position-keyed DRC exclusion of the build was applied;
            - the fitted board without its (model ...) blocks = the built board without them;
            - with --ref: orig.built.kicad_pcb is byte-equal and the DRC numbers / counts are the reference's.
            Any difference -> nothing is published.
3. install: ONLY sh101-synth-rb-orig/sh101-synth-rb-orig.kicad_pcb = fit(the build's filled board): text of the built
            file with the 3D model entries fitted, never pcbnew Board.Save().  A replaced board goes to
            work/task-14/publish/pub-N/before/ first.
            NOT written (unlike control): the project .kicad_pro and .kicad_dru.  They are inputs of every synth
            build, tests/test_orig_schematic.py pins both byte for byte to the generator, and the control generator
            (tools/make_control_orig_sch.py) copies the "board" section of this .kicad_pro into the control project.
            So the build's 2 DRC exclusions and the generated 6b2 power-block rules stay in the build folder
            (orig.kicad_pro, orig.kicad_dru); the record lists them under "not_published".
            fp-lib-table / sym-lib-table / .kicad_prl / the schematic are never written.
   record:  work/task-14/publish/pub-N/publish.json and work/task-13b/publish-synth.json (the last publication).
            Also written when only the schematic changed and the board is the same.  A second run changes nothing
            (idempotent).
"""
import argparse
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

SYNTH = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYNTH))
REPO = SYNTH.parents[2]
PROJECT = REPO / "sh101-synth-rb-orig"
NAME = "sh101-synth-rb-orig"
STEM = "orig"
PUBS = SYNTH / "work" / "task-14" / "publish"
MANIFEST = SYNTH / "work" / "task-13b" / "publish-synth.json"      # not work/task-C4/publish.json: that is control's
LOCK = SYNTH / "data" / "netlists.lock"
LOCK_KEY = "orig"
FIT_SH = SYNTH / "tools" / "apply_model_fit.sh"
DRC_KEYS = ("errors", "warnings", "unconnected", "parity", "excluded", "classes", "by_type")
# Netlist pins that have no pad on the board by a decision of the user.  Accepted only while the pin is a no-connect
# pin of the netlist ("unconnected-(...)") and the pad is absent; anything else about the same pin is still a problem.
KNOWN_PAD_GAPS = {
    "RV8.3": "R25 1A (16.11.2026): leg 3 of the trimmer is not soldered; its ring is board copper of GNDPWR without "
             "the part's pin (the build excludes the parity item 'No pad found for pin 3')",
}


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def _j(p):
    return json.loads(pathlib.Path(p).read_text())


def next_out(pubs=PUBS):
    n = 1
    while (pubs / f"pub-{n}").exists():
        n += 1
    return pubs / f"pub-{n}"


def exclusions(pro):
    return ((pro.get("board") or {}).get("design_settings") or {}).get("drc_exclusions") or []


# ---------------------------------------------------------------- 3D model fit (R53)
_MODEL = re.compile(r'\n\t\t\(model "[^"]*"\n.*?\n\t\t\)(?=\n)', re.S)
_FIT = {}


def without_models(board_txt):
    """The board text without its footprint (model ...) blocks (what the 3D fit may change)."""
    return _MODEL.sub("", board_txt)


def fit_board(built):
    """fit(built board): a temporary copy -> tools/apply_model_fit.sh <copy> synth -> its bytes (cached per process by
    the sha of the built bytes).  RuntimeError when the fit fails."""
    data = pathlib.Path(built).read_bytes()
    key = hashlib.sha256(data).hexdigest()
    if key not in _FIT:
        with tempfile.TemporaryDirectory(prefix="pub-synth-fit-") as td:
            tmp = pathlib.Path(td) / f"{STEM}.kicad_pcb"
            tmp.write_bytes(data)
            p = subprocess.run(["bash", str(FIT_SH), str(tmp), "synth"], capture_output=True, text=True)
            if p.returncode != 0:
                raise RuntimeError(f"apply_model_fit.sh exit {p.returncode}: " + (p.stderr or p.stdout)[-2000:])
            _FIT[key] = tmp.read_bytes()
    return _FIT[key]


# ---------------------------------------------------------------- board pads vs the netlist
_FP = re.compile(r'\n\t\(footprint "[^"]*"\n(.*?)\n\t\)(?=\n)', re.S)
_PAD = re.compile(r'\n\t\t\(pad "([^"]*)" (.*?)\n\t\t\)(?=\n|$)', re.S)


def board_pad_nets(board_txt):
    """{ref: [(pad number, net or None)]} of the footprints that carry a schematic path."""
    out = {}
    for m in _FP.finditer(board_txt):
        blk = m.group(1)
        if not re.search(r"\n\t\t\(path ", blk):
            continue
        ref = re.search(r'\(property "Reference" "([^"]+)"', blk).group(1)
        pads = []
        for p in _PAD.finditer(blk):
            n = re.search(r'\n\t\t\t\(net "([^"]*)"\)', p.group(2))
            pads.append((p.group(1), n.group(1) if n else None))
        out[ref] = pads
    return out


def pad_net_mismatches(board_txt, p2n):
    """Pads of schematic footprints whose net is not the netlist net of REF.PIN (KiCad names, origboard.kicad_net).
    Numbered pads absent from the netlist (no-connect pins) must have no net; unnumbered pads (lugs) are skipped; a
    netlist pin of a footprint on the board without any pad is reported too (board None)."""
    from sc.origboard import kicad_net
    bad = []
    fps = board_pad_nets(board_txt)
    for ref, pads in fps.items():
        for num, net in pads:
            if not num:
                continue
            want = kicad_net(p2n[f"{ref}.{num}"]) if f"{ref}.{num}" in p2n else None
            if want is None and (net is None or net.startswith("unconnected-(")):
                continue
            if net != want:
                bad.append({"pad": f"{ref}.{num}", "board": net, "netlist": want})
    have = {f"{ref}.{num}" for ref, pads in fps.items() for num, _ in pads}
    for k in sorted(p2n):
        if k.rpartition(".")[0] in fps and k not in have:
            bad.append({"pad": k, "board": None, "netlist": p2n[k]})
    return bad


# ---------------------------------------------------------------- verify
def netlist_problems(xml, lock):
    """The raw netlist export of the build against the lock: the board netlist and the parts that are not on the board."""
    from sc import nets as N
    out = []
    have = N.canonical_sha(N.read_netlist(xml))
    if have != lock["netlist_sha256"]:
        out.append(f"{pathlib.Path(xml).name}: board netlist {have[:12]} != lock {lock['netlist_sha256'][:12]}")
    off = N.off_board_pins(xml)
    if off != lock.get("off_board", {}):
        out.append(f"{pathlib.Path(xml).name}: parts off the board {off} != lock {lock.get('off_board', {})}")
    return out


def is_recorded(facts, recorded):
    """The last publication already says the same: build, --prev baseline, schematic, board, DRC."""
    return all(k in recorded and recorded[k] == v for k, v in json.loads(json.dumps(facts)).items())


def stale_inputs(res):
    """Inputs of result.json whose file no longer has the recorded sha256 (the build is not of the current data)."""
    out = []
    for k, v in (res.get("inputs") or {}).items():
        p = REPO / v["path"]
        if not p.exists() or sha(p) != v["sha256"]:
            out.append(k)
    return out


def verify(build_dir, ref_dir=None, project=PROJECT, known_pad_gaps=KNOWN_PAD_GAPS, check_stale=True):
    """-> (problems, facts) of a finished synth build folder.  check_stale=False (the tests of a publication already
    made): the inputs of the build may have moved on since -- the next copper edit must not turn the tests red."""
    from sc import nets as N
    build_dir = pathlib.Path(build_dir)
    res = _j(build_dir / "result.json")
    lock = _j(LOCK)[LOCK_KEY]
    probs = []
    if "profile" in res or pathlib.Path(res.get("board", "")).name != f"{STEM}.kicad_pcb":
        probs.append("not a synth orig build")
    stale = stale_inputs(res) if check_stale else []
    if stale:
        probs.append(f"the build is stale, inputs changed since: {', '.join(stale)}")
    sch_sha = sha(project / f"{NAME}.kicad_sch")
    if sch_sha != lock["schematic_sha256"]:
        probs.append(f"project schematic {sch_sha[:12]} != lock {lock['schematic_sha256'][:12]}")
    if sha(build_dir / f"{STEM}.kicad_sch") != sch_sha:
        probs.append("the build's schematic copy is not the project schematic")
    if res.get("netlist_sha256") != lock["netlist_sha256"]:
        probs.append(f"build netlist {str(res.get('netlist_sha256'))[:12]} != lock {lock['netlist_sha256'][:12]}")
    probs += netlist_problems(build_dir / f"{STEM}-netlist.xml", lock)
    d = res.get("drc")
    if not d:
        probs.append("the build has no DRC")
        d = {}
    for r in d.get("pair_exclusions", []) + d.get("unconnected_exclusions", []):
        if not r.get("applied"):
            probs.append(f"DRC exclusion {r.get('id')} not applied")
    if ref_dir is not None:
        ref_dir = pathlib.Path(ref_dir)
        ref = _j(ref_dir / "result.json")
        if sha(ref_dir / f"{STEM}.built.kicad_pcb") != sha(build_dir / f"{STEM}.built.kicad_pcb"):
            probs.append("the board as built differs from the reference build")
        for k in DRC_KEYS:
            if d.get(k) != ref.get("drc", {}).get(k):
                probs.append(f"drc.{k}: {json.dumps(d.get(k))[:200]} != ref {json.dumps(ref.get('drc', {}).get(k))[:200]}")
        if res.get("counts") != ref.get("counts"):
            probs.append("counts differ from the reference build")
    board = build_dir / f"{STEM}.kicad_pcb"
    try:
        fitted = fit_board(board)
    except RuntimeError as e:
        probs.append(str(e))
        fitted = board.read_bytes()
    if without_models(fitted.decode()) != without_models(board.read_text()):
        probs.append("the 3D fit changed more than (model ...) entries")
    p2n = N.pin_to_net(N.read_netlist(build_dir / f"{STEM}-netlist.xml")["nets"])
    rows = pad_net_mismatches(fitted.decode(), p2n)
    known = [b["pad"] for b in rows if b["pad"] in known_pad_gaps and b["board"] is None
             and str(b["netlist"]).startswith("unconnected-(")]
    bad = [b for b in rows if b["pad"] not in known]
    if bad:
        probs.append(f"{len(bad)} pads off their netlist net, e.g. {bad[:3]}")
    build_pro, build_dru = build_dir / f"{STEM}.kicad_pro", build_dir / f"{STEM}.kicad_dru"
    facts = {"build": str(build_dir.resolve().relative_to(SYNTH)),
             "ref": str(pathlib.Path(ref_dir).resolve().relative_to(SYNTH)) if ref_dir is not None else None,
             "board_sha256": hashlib.sha256(fitted).hexdigest(), "board_bytes": len(fitted),   # published = fit(built)
             "built_board_sha256": sha(board), "model_fit": "tools/apply_model_fit.sh <board> synth",
             "schematic_sha256": sch_sha, "netlist_sha256": res.get("netlist_sha256"),
             "drc": {k: d.get(k) for k in ("errors", "unconnected", "parity", "excluded", "warnings")},
             "counts": {k: res.get("counts", {}).get(k) for k in ("footprints", "schematic_objects", "parts",
                                                                   "wire_pads_P", "mounting_MH", "bare_holes", "nets")},
             "pad_net_mismatches": len(bad), "known_pad_gaps": {k: known_pad_gaps[k] for k in known},
             "not_published": {
                 "drc_exclusions": [e[0] for e in exclusions(_j(build_pro))],
                 "build_kicad_pro_sha256": sha(build_pro), "build_kicad_dru_sha256": sha(build_dru),
                 "project_kicad_dru_equals_build": (project / f"{NAME}.kicad_dru").read_bytes() == build_dru.read_bytes()}}
    return probs, facts


# ---------------------------------------------------------------- install
def plan(build_dir, project=PROJECT):
    """[(target, new bytes, why)] of the project files the build would change; [] when the project is the build's."""
    t = pathlib.Path(project) / f"{NAME}.kicad_pcb"
    b = fit_board(pathlib.Path(build_dir) / f"{STEM}.kicad_pcb")
    return [] if t.exists() and t.read_bytes() == b else [(t, b, "board: the build + 3D model fit (apply_model_fit.sh)")]


def install(build_dir, project=PROJECT, before_dir=None, dry=False):
    """Write the changed project files (old ones to before_dir first). -> [(file name, why, old sha, new sha)]."""
    done = []
    for t, b, why in plan(build_dir, project):
        old = sha(t) if t.exists() else None
        if not dry:
            if before_dir is not None and t.exists():
                pathlib.Path(before_dir).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(t, pathlib.Path(before_dir) / t.name)
            tmp = t.with_name(t.name + ".publish-tmp")
            tmp.write_bytes(b)
            tmp.replace(t)
        done.append((t.name, why, old, hashlib.sha256(b).hexdigest()))
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="src", required=True, help="the accepted build folder")
    ap.add_argument("--ref", default=None, help="identity check: a build with the same board as built")
    ap.add_argument("--prev", default=None, help="the accepted build of the acceptance (recorded for verify_rb.sh)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    from sc import board as B
    B.kicad_closed()
    src = pathlib.Path(a.src).resolve()
    probs, facts = verify(src, a.ref)
    prev = a.prev or a.ref
    if prev is not None:
        if not (pathlib.Path(prev) / "result.json").exists():
            probs.append(f"--prev {prev}: no result.json (not a build folder)")
        else:
            facts["prev"] = str(pathlib.Path(prev).resolve().relative_to(SYNTH))
    print(json.dumps(facts, ensure_ascii=False))
    if probs:
        print("NOT published:\n  " + "\n  ".join(probs))
        return 1
    recorded = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}        # before anything is replaced
    out = next_out()
    B.kicad_closed()
    done = install(src, before_dir=out / "before", dry=a.dry_run)
    for n, why, old, new in done:
        print(f"{'would write' if a.dry_run else 'wrote'} {n}: {why} ({(old or '-')[:12]} -> {new[:12]})")
    if not done:
        print("project already = the build: nothing to write")
    # a schematic-only change (D207, 16 Dec 2026) gives the same board from a new build: the record must follow the build
    if a.dry_run or (not done and is_recorded(facts, recorded)):
        return 0
    rec = {"task": "14a-publish", "time": time.strftime("%Y-%m-%d %H:%M:%S"), **facts,
           "written": [{"file": n, "why": w, "old_sha256": o, "new_sha256": s} for n, w, o, s in done],
           "project": {n: sha(PROJECT / n) for n in (f"{NAME}.kicad_pcb", f"{NAME}.kicad_pro", f"{NAME}.kicad_dru",
                                                     f"{NAME}.kicad_sch")}}
    if rec["project"][f"{NAME}.kicad_pcb"] != facts["board_sha256"]:
        print("ERROR: the project board is not fit(build board) after install")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "publish.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
    MANIFEST.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
    print(f"published: board {facts['board_sha256'][:12]} ({facts['board_bytes']} bytes); record {MANIFEST.relative_to(SYNTH)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
