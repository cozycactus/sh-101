#!/usr/bin/env python3
"""Fit the 3D models of chosen parts to the Roland holes by a per-instance model transform (no model file is created or changed).

Roland's holes sit where the scan puts them (resistor spans 9.4 ... 12.95 mm, a disc capacitor 2.81 mm instead of 2.50 ...), the
library models have the nominal lead pitch.  For a two-lead part the transform of the board's own model entry
    (offset)(scale)(rotate)
is chosen so that both model leads land on both drilled holes:  scale along the lead axis, rotation about z, offset.
The library (`lib/`, the stock KiCad libraries) is untouched; the other boards keep the plain models.  Only the footprints
listed in data/model_fit.json are edited, and only the three values of their first `(model ...)` entry.

Conventions (checked against a STEP export + section of the result, 25.11.2026, work/task-13b/ctrl/fit_check2.py):
  * pad `(at x y)` inside a board footprint is footprint-local, y down; the model frame has y up  ->  model point = (x, -y);
  * model point p goes to  offset + Rot(alpha) * (scale_x * p.x, p.y)  in the y-up frame, the file stores  rotate z = -alpha (deg);
  * offset (x, y) is in the same y-up frame, mm.

usage (from synth/):
  ../.venv/bin/python tools/fit_models.py BOARD.kicad_pcb --profile synth|control [--cfg data/model_fit.json]
        [--out OTHER.kicad_pcb] [--manifest model_fit.manifest.json] [--check]
Config entries (data/model_fit.json, per profile):
  "two_lead":   [ref, ...]          the library model of the footprint, both leads fitted (resistors, capacitors)
  "inline":     [{ref, model, pads, model_fp?, model_pads?}]   another (stock) model, fitted on two reference pads of a row of leads
                                     (pads = pad numbers on the board, model_fp = stock footprint that goes with `model`, model_pads = its pad numbers)
  "model_swap": [{ref, model}]       only the model path is replaced (same package, identity transform)
Run it AFTER the board is built (it edits the text of the board; run it again after every build: the result is the same each time).
"""
import argparse
import json
import math
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
SYN = HERE.parent
REPO = SYN.parents[2]
KICAD_FP = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints")
LIBDIRS = {"sh-101": REPO / "lib" / "footprints" / "sh-101.pretty", "sh101-rb": SYN / "lib" / "sh101-rb.pretty"}
SCALE_RANGE = (0.70, 1.40)      # refuse a part that would be stretched more than this (needs another model)

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_PAD = re.compile(r'\(pad\s+"([^"]*)"\s+(thru_hole|np_thru_hole)\s+\w+\s*\(at\s+(' + _NUM + r")\s+(" + _NUM + r")")


def block_end(s, start):
    """index just after the s-expression that opens at s[start] == '(' (quoted strings are skipped)"""
    depth = 0
    i = start
    n = len(s)
    while i < n:
        c = s[i]
        if c == '"':
            i += 1
            while i < n and s[i] != '"':
                i += 2 if s[i] == "\\" else 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unbalanced s-expression")


def find_footprint(s, ref):
    pat = re.compile(r'\(property "Reference" "' + re.escape(ref) + r'"')
    hits = [m.start() for m in pat.finditer(s)]
    if len(hits) != 1:
        raise KeyError(f"{ref}: {len(hits)} footprints with this reference")
    start = s.rfind("(footprint ", 0, hits[0])
    end = block_end(s, start)
    if not start < hits[0] < end:
        raise KeyError(f"{ref}: footprint block not found")
    return start, end


def thru_pads(text):
    """[(number, x, y)] of the drilled pads of a footprint text (footprint-local, y down), in file order"""
    return [(m.group(1), float(m.group(3)), float(m.group(4))) for m in _PAD.finditer(text)]


def lib_path(fpid):
    nick, name = fpid.split(":", 1)
    d = LIBDIRS.get(nick) or (KICAD_FP / f"{nick}.pretty")
    p = pathlib.Path(d) / f"{name}.kicad_mod"
    if not p.exists():
        raise FileNotFoundError(p)
    return p


def two_lead_transform(n1, n2, q1, q2):
    """model leads at the library pads n1, n2 (footprint-local, y down)  ->  holes q1, q2.
    returns dict(offset=(x, y, 0), scale=(s, 1, 1), rotate=(0, 0, phi_deg), pitch_nominal, pitch_actual)."""
    m1, m2 = (n1[0], -n1[1]), (n2[0], -n2[1])           # model frame, y up
    t1, t2 = (q1[0], -q1[1]), (q2[0], -q2[1])
    dm = (m2[0] - m1[0], m2[1] - m1[1])
    dt = (t2[0] - t1[0], t2[1] - t1[1])
    lm, lt = math.hypot(*dm), math.hypot(*dt)
    ang_m = math.degrees(math.atan2(dm[1], dm[0]))
    if min(abs(ang_m), abs(abs(ang_m) - 180.0)) > 0.5:
        raise ValueError(f"lead axis of the model is not the model x axis (angle {ang_m:.2f} deg)")
    s = lt / lm
    alpha = math.atan2(dt[1], dt[0]) - math.atan2(dm[1], dm[0])
    ca, sa = math.cos(alpha), math.sin(alpha)
    sm1 = (s * m1[0], m1[1])
    o = (t1[0] - (ca * sm1[0] - sa * sm1[1]), t1[1] - (sa * sm1[0] + ca * sm1[1]))
    return {"offset": (o[0], o[1], 0.0), "scale": (s, 1.0, 1.0), "rotate": (0.0, 0.0, -math.degrees(alpha)),
            "pitch_nominal": lm, "pitch_actual": lt}


def _fmt(v):
    return "0" if abs(v) < 5e-7 else f"{v:.6f}".rstrip("0").rstrip(".")


def set_model_entry(fp_text, offset, scale, rotate):
    m = fp_text.index("(model ")
    head, mod = fp_text[:m], fp_text[m:]
    for key, vals in (("offset", offset), ("scale", scale), ("rotate", rotate)):
        new, n = re.subn(r"(\(" + key + r"\s*\(xyz )[^)]*(\))", lambda mm: mm.group(1) + " ".join(_fmt(v) for v in vals) + mm.group(2), mod, count=1)
        if n != 1:
            raise ValueError(f"model entry has no ({key} (xyz ...))")
        mod = new
    return head + mod


def entry_values(fp_text):
    mod = fp_text[fp_text.index("(model "):]
    out = {}
    for key in ("offset", "scale", "rotate"):
        m = re.search(r"\(" + key + r"\s*\(xyz\s+(" + _NUM + r")\s+(" + _NUM + r")\s+(" + _NUM + r")", mod)
        out[key] = tuple(float(x) for x in m.groups()) if m else None
    return out


def set_model_path(fp_text, path):
    m = re.search(r'\(model\s+"([^"]*)"', fp_text)
    if not m:
        raise ValueError("footprint has no (model ...)")
    return fp_text[:m.start(1)] + path + fp_text[m.end(1):]


def _first_pads(pads, numbers):
    by = {}
    for n, x, y in pads:
        by.setdefault(n, (x, y))
    missing = [n for n in numbers if n not in by]
    if missing:
        raise ValueError(f"pad numbers {missing} not found among {sorted(by)}")
    return [by[n] for n in numbers]


def fit_board(text, spec):
    """spec: list of refs (= two_lead) or the profile dict {two_lead, inline, model_swap}.  returns (new_text, manifest list)"""
    if isinstance(spec, (list, tuple)):
        spec = {"two_lead": list(spec)}
    jobs = [{"ref": r, "kind": "two_lead"} for r in spec.get("two_lead", [])]
    jobs += [dict(j, kind="inline") for j in spec.get("inline", [])]
    jobs += [dict(j, kind="model_swap") for j in spec.get("model_swap", [])]
    seen = [j["ref"] for j in jobs]
    if len(seen) != len(set(seen)):
        raise ValueError("a reference is listed twice in the profile: " + ", ".join(sorted({r for r in seen if seen.count(r) > 1})))
    manifest = []
    for job in jobs:
        ref = job["ref"]
        a, b = find_footprint(text, ref)
        fp = text[a:b]
        fpid = re.match(r'\(footprint\s+"([^"]+)"', fp).group(1)
        if re.search(r'\(layer "B\.Cu"\)', fp[:400]):
            raise ValueError(f"{ref}: footprint on the back side - not supported")
        before = entry_values(fp)
        rec = {"ref": ref, "kind": job["kind"], "footprint": fpid}
        if job["kind"] == "model_swap":
            new_fp = set_model_path(fp, job["model"])
            rec["model"] = job["model"]
        else:
            brd = thru_pads(fp)
            if job["kind"] == "two_lead":
                lib = thru_pads(lib_path(fpid).read_text())
                if len(lib) != 2 or len(brd) != 2:
                    raise ValueError(f"{ref} ({fpid}): two_lead needs exactly 2 drilled pads, library {len(lib)}, board {len(brd)}")
                nb = {n: (x, y) for n, x, y in lib}
                qb = {n: (x, y) for n, x, y in brd}
                if set(nb) != set(qb) or len(nb) != 2:
                    raise ValueError(f"{ref}: pad numbers differ between library {sorted(nb)} and board {sorted(qb)}")
                n1, n2 = (nb[k] for k in sorted(nb))
                q1, q2 = (qb[k] for k in sorted(qb))
            else:
                pads = job["pads"]
                if len(pads) != 2:
                    raise ValueError(f"{ref}: inline needs two reference pad numbers")
                src_fp = job.get("model_fp") or fpid
                n1, n2 = _first_pads(thru_pads(lib_path(src_fp).read_text()), job.get("model_pads") or pads)
                q1, q2 = _first_pads(brd, pads)
            tr = two_lead_transform(n1, n2, q1, q2)
            s = tr["scale"][0]
            if not SCALE_RANGE[0] <= s <= SCALE_RANGE[1]:
                raise ValueError(f"{ref}: the model would have to be scaled by {s:.3f} (limit {SCALE_RANGE}) - choose another model")
            new_fp = set_model_entry(fp, tr["offset"], tr["scale"], tr["rotate"])
            if job["kind"] == "inline" and job.get("model"):
                new_fp = set_model_path(new_fp, job["model"])
                rec["model"] = job["model"]
            rec.update({"pitch_nominal": round(tr["pitch_nominal"], 4), "pitch_actual": round(tr["pitch_actual"], 4),
                        "lead_shift_before_mm": [round(math.hypot(q[0] - n[0], q[1] - n[1]), 3) for n, q in ((n1, q1), (n2, q2))],
                        "scale": round(s, 5), "rotate_z_deg": round(tr["rotate"][2], 4), "offset": [round(v, 4) for v in tr["offset"]]})
        rec["entry_before"] = {k: ([round(x, 4) for x in v] if v else None) for k, v in before.items()}
        text = text[:a] + new_fp + text[b:]
        manifest.append(rec)
    return text, manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("board")
    ap.add_argument("--profile", required=True)
    ap.add_argument("--cfg", default=str(SYN / "data" / "model_fit.json"))
    ap.add_argument("--out")
    ap.add_argument("--manifest")
    ap.add_argument("--check", action="store_true", help="print the planned transforms, write nothing")
    a = ap.parse_args(argv)
    cfg = json.load(open(a.cfg))["profiles"][a.profile]
    text = pathlib.Path(a.board).read_text()
    new, man = fit_board(text, cfg)
    for m in man:
        if m["kind"] == "model_swap":
            print(f"{m['ref']:6s} model -> {m['model'].split('/')[-1]}")
            continue
        print(f"{m['ref']:6s} {m['kind']:8s} pitch {m['pitch_nominal']:.3f} -> {m['pitch_actual']:.3f}  scale {m['scale']:.4f}  rotate z {m['rotate_z_deg']:+.3f}  offset {m['offset'][:2]}  lead shift before {m['lead_shift_before_mm']}"
              + (f"  model {m['model'].split('/')[-1]}" if m.get('model') else ""))
    if a.check:
        return 0
    pathlib.Path(a.out or a.board).write_text(new)
    if a.manifest:
        json.dump({"profile": a.profile, "board": pathlib.Path(a.board).name, "parts": man}, open(a.manifest, "w"), indent=1)
    print(f"{len(man)} models fitted ->", a.out or a.board)
    return 0


if __name__ == "__main__":
    sys.exit(main())
