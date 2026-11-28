"""Task C4-s2: publish the control orig board (052H398-1) into the KiCad project sh101-control-orig/.

    cd mechanical/roland-copper/synth
    work/task-13b/tools/klock.sh ../.venv/bin/python tools/publish_control_orig.py
        [--out work/task-C4/build/pub-N]   build folder (default: the next free pub-N)
        [--ref work/task-C4/build/acc9]    reference build: the DRC / parity / counts numbers must be its own
        [--from <built folder>]            publish an existing build instead of building (still verified)
        [--dry-run]                        build and verify, say what would change, write nothing into the project

The tool does not take the KiCad lock itself (klock.sh is not re-entrant): run it under klock.sh.

1. build:   sc.origboard.build(prof="control") into pub-N (the board, its .kicad_pro with the DRC exclusions, DRC).
2. fit:     a temporary copy of the built board -> tools/apply_model_fit.sh <copy> control (13b, R53: fit_models.py +
            make_models.py; idempotent; only the (model ...) entries of C162 / S1 / C61 change; STEP in models-fit/);
            exit code != 0 -> nothing is published.
3. verify:  the schematic of the project = data/netlists.lock control_orig (sha256), the build netlist = lock, every pad of
            a schematic footprint on its netlist net, every keyed DRC exclusion applied, the fitted board without its
            (model ...) blocks = the built board without them, and the DRC / parity / counts numbers of result.json = the
            reference build (acc9).  Any difference -> nothing is published.
4. install: only
            control-orig.kicad_pcb -> sh101-control-orig/sh101-control-orig.kicad_pcb = fit(built board) (text of the
                                      built file with the 3D model entries fitted; never pcbnew Board.Save());
            .kicad_pro             -> the project .kicad_pro with board.design_settings.drc_exclusions of the build (the
                                      rest of the project file stays: it is the rules source of the build, and the build's
                                      own .kicad_pro names its files control-orig.*);
            .kicad_dru             -> copied when it differs (the build copies it from the project: equal);
            fp-lib-table / sym-lib-table / .kicad_prl / the schematic are never written.
            Old files that are replaced go to pub-N/before/; pub-N/publish.json and work/task-C4/publish.json (the last
            publication) record source, SHAs and numbers.  A second run changes nothing (idempotent).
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
PROJECT = REPO / "sh101-control-orig"
NAME = "sh101-control-orig"
STEM = "control-orig"
BUILDS = SYNTH / "work" / "task-C4" / "build"
REF = BUILDS / "acc9"
MANIFEST = SYNTH / "work" / "task-C4" / "publish.json"
LOCK = SYNTH / "data" / "netlists.lock"
LOCK_KEY = "control_orig"
FIT_SH = SYNTH / "tools" / "apply_model_fit.sh"     # 13b (R53): 3D models -> Roland holes; not ours, do not edit
# result.json numbers that must equal the reference build
DRC_KEYS = ("errors", "warnings", "unconnected", "parity", "excluded", "classes", "by_type")


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def _j(p):
    return json.loads(pathlib.Path(p).read_text())


def next_out(builds=BUILDS):
    n = 1
    while (builds / f"pub-{n}").exists():
        n += 1
    return builds / f"pub-{n}"


# ---------------------------------------------------------------- the published .kicad_pro
def exclusions(pro):
    return ((pro.get("board") or {}).get("design_settings") or {}).get("drc_exclusions") or []


def published_pro(project_pro: bytes, build_pro: bytes) -> bytes:
    """The project .kicad_pro with board.design_settings.drc_exclusions taken from the build's .kicad_pro; serialised
    as tools/make_control_orig_sch.project_bytes (indent 2, UTF-8), so only the exclusion block differs."""
    d = json.loads(project_pro)
    d.setdefault("board", {}).setdefault("design_settings", {})["drc_exclusions"] = \
        [list(e) for e in exclusions(json.loads(build_pro))]
    return (json.dumps(d, indent=2, ensure_ascii=False) + "\n").encode()


# ---------------------------------------------------------------- 3D model fit (13b, R53)
_MODEL = re.compile(r'\n\t\t\(model "[^"]*"\n.*?\n\t\t\)(?=\n)', re.S)
_FIT = {}


def without_models(board_txt):
    """The board text without its footprint (model ...) blocks (what the 3D fit may change)."""
    return _MODEL.sub("", board_txt)


def fit_board(built):
    """fit(built board): a temporary copy -> tools/apply_model_fit.sh <copy> control -> its bytes (cached per process by
    the sha of the built bytes).  RuntimeError when the fit fails."""
    data = pathlib.Path(built).read_bytes()
    key = hashlib.sha256(data).hexdigest()
    if key not in _FIT:
        with tempfile.TemporaryDirectory(prefix="c4s2-fit-") as td:
            tmp = pathlib.Path(td) / f"{STEM}.kicad_pcb"
            tmp.write_bytes(data)
            p = subprocess.run(["bash", str(FIT_SH), str(tmp), "control"], capture_output=True, text=True)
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
def verify(build_dir, ref_dir=REF, project=PROJECT):
    """-> (problems, facts) of a finished control build folder."""
    from sc import nets as N
    build_dir = pathlib.Path(build_dir)
    res, ref = _j(build_dir / "result.json"), _j(pathlib.Path(ref_dir) / "result.json")
    lock = _j(LOCK)[LOCK_KEY]
    probs = []
    sch_sha = sha(project / f"{NAME}.kicad_sch")
    if sch_sha != lock["schematic_sha256"]:
        probs.append(f"project schematic {sch_sha[:12]} != lock {lock['schematic_sha256'][:12]}")
    if sha(build_dir / f"{STEM}.kicad_sch") != sch_sha:
        probs.append("the build's schematic copy is not the project schematic")
    if res.get("netlist_sha256") != lock["netlist_sha256"]:
        probs.append(f"build netlist {str(res.get('netlist_sha256'))[:12]} != lock {lock['netlist_sha256'][:12]}")
    if res.get("profile", {}).get("name") != "control":
        probs.append("not a control build")
    if "drc" not in res:
        probs.append("the build has no DRC")
    else:
        for k in DRC_KEYS:
            if res["drc"].get(k) != ref["drc"].get(k):
                probs.append(f"drc.{k}: {json.dumps(res['drc'].get(k))[:200]} != ref {json.dumps(ref['drc'].get(k))[:200]}")
        for r in res["drc"].get("pair_exclusions", []) + res["drc"].get("unconnected_exclusions", []):
            if not r.get("applied"):
                probs.append(f"DRC exclusion {r.get('id')} not applied")
    if res.get("counts") != ref.get("counts"):
        probs.append(f"counts {res.get('counts')} != ref {ref.get('counts')}")
    board = build_dir / f"{STEM}.kicad_pcb"
    try:
        fitted = fit_board(board)
    except RuntimeError as e:
        probs.append(str(e))
        fitted = board.read_bytes()
    if without_models(fitted.decode()) != without_models(board.read_text()):
        probs.append("the 3D fit changed more than (model ...) entries")
    p2n = N.pin_to_net(N.read_netlist(build_dir / f"{STEM}-netlist.xml")["nets"])
    bad = pad_net_mismatches(fitted.decode(), p2n)
    if bad:
        probs.append(f"{len(bad)} pads off their netlist net, e.g. {bad[:3]}")
    pro = _j(build_dir / f"{STEM}.kicad_pro")
    d = res.get("drc", {})
    facts = {"build": str(build_dir.relative_to(SYNTH)), "ref": str(pathlib.Path(ref_dir).resolve().relative_to(SYNTH)),
             "board_sha256": hashlib.sha256(fitted).hexdigest(), "board_bytes": len(fitted),   # published = fit(built)
             "built_board_sha256": sha(board), "model_fit": "tools/apply_model_fit.sh <board> control",
             "ref_board_sha256": sha(pathlib.Path(ref_dir) / f"{STEM}.kicad_pcb"),
             "schematic_sha256": sch_sha, "netlist_sha256": res.get("netlist_sha256"),
             "drc": {k: d.get(k) for k in ("errors", "unconnected", "parity", "excluded", "warnings")},
             "classes": {g: {"error": v.get("error", 0) if isinstance(v, dict) else None,
                             "unconnected": v.get("unconnected", 0) if isinstance(v, dict) else None}
                         for g, v in ((g, d.get(g)) for g in ("panel", "S1"))},
             "counts": {k: res.get("counts", {}).get(k) for k in ("footprints", "schematic_objects", "parts",
                                                                   "wire_pads_P", "mounting_MH", "bare_holes", "nets")},
             "pro_exclusions": len(exclusions(pro)), "pad_net_mismatches": len(bad)}
    return probs, facts


# ---------------------------------------------------------------- install
def plan(build_dir, project=PROJECT):
    """[(target, new bytes, why)] of the project files the build would change; [] when the project is the build's.
    The board is fit(built board) (fit_board: 3D model entries fitted by 13b's apply_model_fit.sh)."""
    build_dir = pathlib.Path(build_dir)
    want = {
        project / f"{NAME}.kicad_pcb": (fit_board(build_dir / f"{STEM}.kicad_pcb"),
                                        "board: the build + 3D model fit (apply_model_fit.sh)"),
        project / f"{NAME}.kicad_pro": (published_pro((project / f"{NAME}.kicad_pro").read_bytes(),
                                                      (build_dir / f"{STEM}.kicad_pro").read_bytes()),
                                        "project file + drc_exclusions of the build"),
        project / f"{NAME}.kicad_dru": ((build_dir / f"{STEM}.kicad_dru").read_bytes(), "rules of the build"),
    }
    return [(t, b, why) for t, (b, why) in want.items() if not t.exists() or t.read_bytes() != b]


def install(build_dir, project=PROJECT, before_dir=None, dry=False):
    """Write the changed project files (old ones to before_dir first). -> [(file name, why, old sha, new sha)]."""
    todo = plan(build_dir, project)
    done = []
    for t, b, why in todo:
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


def untouched(build_dir, project=PROJECT):
    """The project files the tool never writes, and whether the build's own copy differs (for the report)."""
    build_dir = pathlib.Path(build_dir)
    out = {}
    for n, src in (("fp-lib-table", "fp-lib-table"), (f"{NAME}.kicad_prl", f"{STEM}.kicad_prl"),
                   (f"{NAME}.kicad_sch", f"{STEM}.kicad_sch"), ("sym-lib-table", None)):
        p = project / n
        out[n] = {"sha256": sha(p) if p.exists() else None,
                  "build_copy_differs": None if src is None or not (build_dir / src).exists() or not p.exists()
                  else (build_dir / src).read_bytes() != p.read_bytes()}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=None)
    ap.add_argument("--ref", default=str(REF))
    ap.add_argument("--from", dest="src", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    from sc import board as B, origboard as O
    B.kicad_closed()
    if a.src:
        out = pathlib.Path(a.src).resolve()
    else:
        out = pathlib.Path(a.out).resolve() if a.out else next_out()
        print(f"build -> {out.relative_to(SYNTH)}")
        O.build(out, prof="control")
    probs, facts = verify(out, a.ref)
    print(json.dumps(facts, ensure_ascii=False))
    if probs:
        print("NOT published:\n  " + "\n  ".join(probs))
        return 1
    B.kicad_closed()
    done = install(out, before_dir=out / "before", dry=a.dry_run)
    for n, why, old, new in done:
        print(f"{'would write' if a.dry_run else 'wrote'} {n}: {why} ({(old or '-')[:12]} -> {new[:12]})")
    if not done:
        print("project already = the build: nothing to write")
    if a.dry_run:
        return 0
    rec = {"task": "C4-s2", "time": time.strftime("%Y-%m-%d %H:%M:%S"), **facts,
           "written": [{"file": n, "why": w, "old_sha256": o, "new_sha256": s} for n, w, o, s in done],
           "project": {n: sha(PROJECT / n) for n in (f"{NAME}.kicad_pcb", f"{NAME}.kicad_pro", f"{NAME}.kicad_dru")},
           "untouched": untouched(out)}
    if rec["project"][f"{NAME}.kicad_pcb"] != facts["board_sha256"]:
        print("ERROR: the project board is not fit(build board) after install")
        return 1
    (out / "publish.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
    MANIFEST.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
    print(f"published: board {facts['board_sha256'][:12]} ({facts['board_bytes']} bytes); record {MANIFEST.relative_to(SYNTH)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
