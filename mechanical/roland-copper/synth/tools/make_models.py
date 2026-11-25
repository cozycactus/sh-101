#!/usr/bin/env python3
"""Own coloured 3D models (STEP) for the `orig` board parts that have no model, or whose leads do not match the Roland holes
(Task 13b-models, 25.11.2026; user: "fix the obvious cases").

`tools/fit_models.py` stretches a library model of a two-lead part onto the Roland holes.  The parts here (trimmers, a DPDT slide
switch, a lying electrolytic) cannot be fitted that way: they get a model of their own whose leads stand exactly in the drilled holes
of THIS board.  The library (`lib/`, stock KiCad) is not touched: the models live in `models-fit/` and are linked only from the `orig`
boards, `<profile>_<REF>_<kind>.step`, with `models-fit/manifest.json` (ref, kind, file, sha256, lead positions, source of the sizes).

What the tool does, for every entry of the `generic` list of a profile in data/model_fit.json:
  1. reads the lead positions from the text of the board (footprint-local pad `(at x y)`, y down; model point = (x, -y), z up from the
     top surface of the board, leads down to z = -3, i.e. 1.4 mm out of the 1.6 mm board; a lead whose pad is missing may be given as
     `hole_of`: another footprint of the board, e.g. the Roland GNDPWR ring that leg 3 of RV8 goes into);
  2. builds the solids in FreeCAD (`freecadcmd tools/make_models_fc.py`: geometry, colours injected into the STEP text, a re-import check
     of the result: solid names, bounding boxes, the section of every lead at z = -1);
  3. writes the model path (`${KIPRJMOD}/../mechanical/roland-copper/synth/models-fit/<file>`, offset 0 / scale 1 / rotate 0) into the `(model ...)`
     entry of the footprint in the board (the entry is added when the footprint has none).
Idempotent: the same board text and config give the same board text and the same STEP files (a STEP is rebuilt only when its inputs changed).

usage (from synth/):
  ../.venv/bin/python tools/make_models.py BOARD.kicad_pcb --profile synth|control [--cfg data/model_fit.json] [--out OTHER.kicad_pcb]
        [--outdir models-fit] [--check]
Run it after tools/fit_models.py (they edit different footprints).
"""
import argparse
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
SYN = HERE.parent
sys.path.insert(0, str(HERE))
import fit_models as fm  # noqa: E402

REPO = SYN.parents[2]
GEN_VERSION = 6
FREECAD = "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd"
MODEL_PREFIX = "${KIPRJMOD}/../mechanical/roland-copper/synth/models-fit/"
Z_BOTTOM = -3.0                       # lead tips (1.6 mm board: 1.4 mm stick out of the bottom)
BASE_SW = REPO / "lib" / "3dmodels" / "sh101_made" / "L102011MS02Q.step"
STEP_DATE = "2026-11-25T00:00:00"     # fixed time stamp: the files do not change from run to run

DS_PT10 = "mechanical/datasheets/piher-pt10/PIHER_PT-10_PTC-10.pdf p.5 (mounting methods V05 / V10)"
DS_CK = "mechanical/datasheets/ck-l-series/ck-l-series.pdf p.2 (L202 MS PC thru-hole) and the footprint description sh101-rb:SW_CK_L202"
DS_C61 = "description of sh-101:C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying (Panasonic ECE-A1HN100U, ABA0000C1053)"

KINDS = {
    "piher_pt10": {
        "variants": {"V05": {"row_to_wiper": 5.0}, "V10": {"row_to_wiper": 10.0}},
        "params": {"disc_d": 10.3, "disc_h": 4.8, "disc_z0": 0.2, "rotor_d": 6.0, "rotor_top": 5.3, "block_w": 6.6, "block_h": 2.0,
                   "block_back": 1.2, "lead_d": 0.6, "lead_top": 2.0},
        "source": DS_PT10 + ": disc 10.3, 4.8 thick, row 1-3 and wiper 5 / 10 mm apart. Estimates: terminal block, rotor slot, round 0.6 mm leads "
                  "(the flat blades of the real part are 0.4-0.6 mm).",
        "colours": {"body": [0.08, 0.08, 0.09], "rotor": [0.93, 0.93, 0.90], "pin": [0.85, 0.85, 0.80]},
    },
    "slide_switch_dpdt": {
        "params": {"lead_w": 1.27, "lead_t": 0.51, "lead_top": 1.778, "lead_bottom": -3.835, "throw": 3.81},
        "source": DS_CK + ": housing, slider plate and actuator are taken from our SPDT model lib/3dmodels/sh101_made/L102011MS02Q.step "
                  "(same body), the second terminal column is built here; terminal tip 1.27 x 0.51 as in the data sheet (the SPDT model has "
                  "2.03 mm wide blades, which do not enter the 1.651 mm holes). Leads reach z = -3.835 as in the SPDT model.",
        "colours": {},
    },
    "radial_lying": {
        "params": {"can_d": 6.3, "can_l": 11.2, "can_start": 2.0, "axis_z": 3.15, "lead_d": 0.5, "lead_top": 3.15, "seal_l": 0.8,
                   "cap_l": 0.3},
        "source": DS_C61 + ": can D 6.3 x L 11.2 lying towards +y, 2.0..13.2 mm from the lead holes, axis 3.15 mm above the board, leads D 0.5 "
                  "bent 90 degrees 2 mm from the can.",
        "colours": {"sleeve": [0.10, 0.13, 0.30], "seal": [0.06, 0.06, 0.06], "cap": [0.72, 0.72, 0.74], "lead": [0.85, 0.85, 0.80]},
    },
}

# ------------------------------------------------------------------------------------------------------------------ board text


def _fnum(v):
    return float(f"{v:.6f}")


def footprint_origin(fp_text):
    m = re.search(r"\n\s*\(at\s+(" + fm._NUM + r")\s+(" + fm._NUM + r")(?:\s+(" + fm._NUM + r"))?\)", fp_text)
    if not m:
        raise ValueError("footprint has no (at x y [rot])")
    return float(m.group(1)), float(m.group(2)), float(m.group(3) or 0.0)


def local_to_board(org, p):
    """footprint-local (y down) -> board (y down); KiCad: positive angle turns counter-clockwise on the screen"""
    x0, y0, th = org
    c, s = math.cos(math.radians(th)), math.sin(math.radians(th))
    return (x0 + p[0] * c + p[1] * s, y0 - p[0] * s + p[1] * c)


def board_to_local(org, q):
    x0, y0, th = org
    c, s = math.cos(math.radians(th)), math.sin(math.radians(th))
    dx, dy = q[0] - x0, q[1] - y0
    return (dx * c - dy * s, dx * s + dy * c)


def part_pins(text, job):
    """-> (fp_text span (a, b), fpid, [(name, x_model, y_model)]) from the footprint of job['ref']"""
    a, b = fm.find_footprint(text, job["ref"])
    fp = text[a:b]
    fpid = re.match(r'\(footprint\s+"([^"]+)"', fp).group(1)
    if re.search(r'\(layer "B\.Cu"\)', fp[:400]):
        raise ValueError(f"{job['ref']}: footprint on the back side - not supported")
    pads = fm.thru_pads(fp)
    idx = job.get("pads")
    chosen = [pads[i] for i in idx] if idx is not None else list(pads)
    pins = [(n, x, -y) for n, x, y in chosen]
    for extra in job.get("extra_holes", []):
        ha, hb = fm.find_footprint(text, extra["hole_of"])
        hfp = text[ha:hb]
        hp = fm.thru_pads(hfp)
        if len(hp) != 1:
            raise ValueError(f"{extra['hole_of']}: expected one drilled pad, found {len(hp)}")
        q = local_to_board(footprint_origin(hfp), (hp[0][1], hp[0][2]))
        lx, ly = board_to_local(footprint_origin(fp), q)
        pins.append((extra["name"], lx, -ly))
    return (a, b), fpid, pins


def format_entry(path):
    return ('\t\t(model "' + path + '"\n\t\t\t(offset\n\t\t\t\t(xyz 0 0 0)\n\t\t\t)\n\t\t\t(scale\n\t\t\t\t(xyz 1 1 1)\n\t\t\t)\n'
            '\t\t\t(rotate\n\t\t\t\t(xyz 0 0 0)\n\t\t\t)\n\t\t)\n')


def set_model(fp_text, path):
    """path of the first (model ...), identity transform; the entry is added at the end of the footprint when there is none"""
    if len(re.findall(r'\(model\s+"', fp_text)) > 1:
        raise ValueError("footprint with several model entries")
    if re.search(r'\(model\s+"', fp_text):
        fp_text = fm.set_model_path(fp_text, path)
        return fm.set_model_entry(fp_text, (0, 0, 0), (1, 1, 1), (0, 0, 0))
    end = fp_text.rindex(")")
    ls = fp_text.rfind("\n", 0, end) + 1
    return fp_text[:ls] + format_entry(path) + fp_text[ls:]


def model_file(profile, job):
    return f"{profile}_{job['ref']}_{job['kind']}.step"


def plan(text, profile, jobs):
    """list of part dicts (spec for the FreeCAD script); the board text is not changed"""
    refs = [j["ref"] for j in jobs]
    if len(refs) != len(set(refs)):
        raise ValueError("a reference is listed twice in `generic`: " + ", ".join(sorted({r for r in refs if refs.count(r) > 1})))
    parts = []
    for job in jobs:
        kind = job["kind"]
        if kind not in KINDS:
            raise ValueError(f"{job['ref']}: unknown kind {kind}")
        span, fpid, pins = part_pins(text, job)
        k = KINDS[kind]
        params = dict(k["params"])
        if kind == "piher_pt10":
            if len(pins) != 3:
                raise ValueError(f"{job['ref']}: piher_pt10 needs 3 leads (1, wiper 2, 3), found {len(pins)}")
            params.update(k["variants"][job["variant"]], variant=job["variant"])
        elif kind == "radial_lying":
            if len(pins) != 2:
                raise ValueError(f"{job['ref']}: radial_lying needs 2 leads")
            params["toward"] = job.get("toward", [0.0, -1.0])        # model frame: the can lies to footprint +y = model -y
        elif kind == "slide_switch_dpdt":
            if len(pins) != 6:
                raise ValueError(f"{job['ref']}: slide_switch_dpdt needs 6 leads")
            params["base_step"] = str(BASE_SW)
        if job.get("pins_note"):
            params["pins_note"] = job["pins_note"]
        part = {"profile": profile, "ref": job["ref"], "kind": kind, "file": model_file(profile, job), "footprint": fpid,
                "pins": [{"name": n, "x": _fnum(x), "y": _fnum(y)} for n, x, y in pins], "params": params,
                "colours": k["colours"], "source": k["source"], "generic": True, "version": GEN_VERSION}
        if job.get("note"):
            part["note"] = job["note"]
        if kind == "slide_switch_dpdt":
            part["base_sha256"] = hashlib.sha256(BASE_SW.read_bytes()).hexdigest()
        part["spec_hash"] = hashlib.sha256(json.dumps({k_: v for k_, v in part.items() if k_ != "spec_hash"}, sort_keys=True).encode()).hexdigest()[:16]
        parts.append(part)
    return parts


def edit_board(text, parts):
    """write the model paths into the board text (the same result when it is run again)"""
    for part in parts:
        a, b = fm.find_footprint(text, part["ref"])
        text = text[:a] + set_model(text[a:b], MODEL_PREFIX + part["file"]) + text[b:]
    return text


# ------------------------------------------------------------------------------------------------------------------ STEP text


def split_statements(txt):
    """{id: (TYPE, args)} for the DATA section of a STEP file (statements may be wrapped over lines)"""
    data = txt[txt.index("DATA;") + 5:txt.rindex("ENDSEC;")]
    out = {}
    for st in data.split(";"):
        st = st.strip()
        m = re.match(r"#(\d+)\s*=\s*(.*)$", st, re.S)
        if not m:
            continue
        body = re.sub(r"\s+", " ", m.group(2).strip())
        mt = re.match(r"([A-Z_0-9]+)\s*\((.*)\)$", body)
        out[int(m.group(1))] = (mt.group(1), mt.group(2)) if mt else (body, "")
    return out


def _refs(s):
    return [int(x) for x in re.findall(r"#(\d+)", s)]


def brep_names(txt):
    """{solid name: MANIFOLD_SOLID_BREP id}: PRODUCT name -> formation -> definition -> definition shape -> representation -> brep"""
    st = split_statements(txt)
    prod_of_form = {i: _refs(a)[0] for i, (t, a) in st.items() if t == "PRODUCT_DEFINITION_FORMATION"}
    form_of_def = {i: _refs(a)[0] for i, (t, a) in st.items() if t == "PRODUCT_DEFINITION"}
    def_of_pds = {i: _refs(a)[0] for i, (t, a) in st.items() if t == "PRODUCT_DEFINITION_SHAPE" and _refs(a) and st[_refs(a)[0]][0] == "PRODUCT_DEFINITION"}
    out = {}
    for i, (t, a) in st.items():
        if t != "SHAPE_DEFINITION_REPRESENTATION":
            continue
        pds, rep = _refs(a)[:2]
        if pds not in def_of_pds or st[rep][0] != "ADVANCED_BREP_SHAPE_REPRESENTATION":
            continue
        breps = [r for r in _refs(st[rep][1]) if st[r][0] == "MANIFOLD_SOLID_BREP"]
        name = re.match(r"'([^']*)'", st[prod_of_form[form_of_def[def_of_pds[pds]]]][1]).group(1)
        for br in breps:
            out[name] = br
    return out


def inject_colours(txt, colour_by_name):
    """append one COLOUR_RGB ... STYLED_ITEM chain per MANIFOLD_SOLID_BREP (matched by the PRODUCT name, not by order)"""
    names = brep_names(txt)
    missing = sorted(set(names) - set(colour_by_name))
    if missing:
        raise KeyError("no colour for solids: " + ", ".join(missing))
    nxt = max(int(n) for n in re.findall(r"#(\d+)\s*=", txt)) + 1
    add = []
    for name, bid in sorted(names.items(), key=lambda kv: kv[1]):
        r, g, b = colour_by_name[name]
        c = nxt
        add += [f"#{c}=COLOUR_RGB('',{r:.4f},{g:.4f},{b:.4f});",
                f"#{c + 1}=FILL_AREA_STYLE_COLOUR('',#{c});",
                f"#{c + 2}=FILL_AREA_STYLE('',(#{c + 1}));",
                f"#{c + 3}=SURFACE_STYLE_FILL_AREA(#{c + 2});",
                f"#{c + 4}=SURFACE_SIDE_STYLE('',(#{c + 3}));",
                f"#{c + 5}=SURFACE_STYLE_USAGE(.BOTH.,#{c + 4});",
                f"#{c + 6}=PRESENTATION_STYLE_ASSIGNMENT((#{c + 5}));",
                f"#{c + 7}=STYLED_ITEM('{name}',(#{c + 6}),#{bid});"]
        nxt = c + 8
    end = txt.rindex("ENDSEC;")
    return txt[:end] + "\n".join(add) + "\n" + txt[end:]


def fix_header(txt):
    return re.sub(r"(FILE_NAME\('[^']*',')[^']*(')", lambda m: m.group(1) + STEP_DATE + m.group(2), txt, count=1)


CHAIN = ("PRESENTATION_STYLE_ASSIGNMENT", "SURFACE_STYLE_USAGE", "SURFACE_SIDE_STYLE", "SURFACE_STYLE_FILL_AREA", "FILL_AREA_STYLE",
         "FILL_AREA_STYLE_COLOUR", "COLOUR_RGB")


def step_report(txt):
    """{solids: {name: brep id}, styled: {brep id: (r, g, b)}, styled_items: n}; the colour of every STYLED_ITEM is read through the whole
    chain PRESENTATION_STYLE_ASSIGNMENT -> ... -> COLOUR_RGB (a broken chain raises ValueError)"""
    st = split_statements(txt)
    styled = {}
    n = 0
    for i, (t, a) in st.items():
        if t != "STYLED_ITEM":
            continue
        n += 1
        refs = _refs(a)
        cur = refs[0]
        for want in CHAIN:
            t2, a2 = st[cur]
            if t2 != want:
                raise ValueError(f"STYLED_ITEM #{i}: expected {want} in the chain, found {t2}")
            if want == "COLOUR_RGB":
                nums = [float(x) for x in re.findall(r"[-+]?\d+\.?\d*(?:[eE][-+]?\d+)?", a2.split(",", 1)[1])]
                styled[refs[-1]] = tuple(nums[:3])
            else:
                cur = _refs(a2)[-1]
    return {"solids": brep_names(txt), "styled": styled, "styled_items": n}


# ------------------------------------------------------------------------------------------------------------------ run


def load_manifest(path):
    if path.exists():
        return json.load(open(path))
    return {"version": 1, "note": "generated by tools/make_models.py; generic models (not a manufacturer file): sizes from the data sheet / footprint description",
            "parts": []}


def up_to_date(outdir, part, old):
    f = outdir / part["file"]
    return bool(old and old.get("spec_hash") == part["spec_hash"] and f.exists() and hashlib.sha256(f.read_bytes()).hexdigest() == old.get("sha256"))


def build(parts, outdir, work):
    work.mkdir(parents=True, exist_ok=True)
    spec = work / "spec.json"
    res = work / "result.json"
    json.dump({"outdir": str(outdir), "parts": parts, "step_date": STEP_DATE}, open(spec, "w"), indent=1)
    if res.exists():
        res.unlink()
    env = dict(os.environ, MM_SPEC=str(spec), MM_RESULT=str(res), MM_TOOLS=str(HERE))
    p = subprocess.run([FREECAD, str(HERE / "make_models_fc.py")], env=env, capture_output=True, text=True)
    if not res.exists():
        sys.stderr.write(p.stdout[-3000:] + p.stderr[-3000:])
        raise RuntimeError("FreeCAD did not write the result")
    out = json.load(open(res))
    if out.get("error"):
        raise RuntimeError(out["error"])
    return out["parts"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("board")
    ap.add_argument("--profile", required=True)
    ap.add_argument("--cfg", default=str(SYN / "data" / "model_fit.json"))
    ap.add_argument("--out")
    ap.add_argument("--outdir", default=str(SYN / "models-fit"))
    ap.add_argument("--check", action="store_true", help="print the plan, write nothing")
    a = ap.parse_args(argv)
    jobs = json.load(open(a.cfg))["profiles"][a.profile].get("generic", [])
    text = pathlib.Path(a.board).read_text()
    parts = plan(text, a.profile, jobs)
    outdir = pathlib.Path(a.outdir)
    for p in parts:
        print(f"{p['ref']:5s} {p['kind']:18s} {p['file']}  leads " + " ".join(f"{q['name']}:({q['x']:.3f},{q['y']:.3f})" for q in p["pins"]))
    if a.check:
        return 0
    outdir.mkdir(parents=True, exist_ok=True)
    mpath = outdir / "manifest.json"
    man = load_manifest(mpath)
    old = {(m["profile"], m["ref"]): m for m in man["parts"]}
    todo = [p for p in parts if not up_to_date(outdir, p, old.get((p["profile"], p["ref"])))]
    built = {}
    if todo:
        for r in build(todo, outdir, SYN / "work" / "task-13b" / "models" / "scratch"):
            built[(r["profile"], r["ref"])] = r
    entries = {k: v for k, v in old.items()}
    for p in parts:
        key = (p["profile"], p["ref"])
        if key in built:
            r = built[key]
            entry = {k: v for k, v in p.items() if k not in ("colours",)}
            entry.update({"sha256": r["sha256"], "solids": r["solids"], "lead_sections": r["lead_sections"], "bytes": r["bytes"]})
            entries[key] = entry
        elif key not in entries:
            raise RuntimeError(f"{p['ref']}: not built")
    man["parts"] = [entries[k] for k in sorted(entries)]
    mpath.write_text(json.dumps(man, indent=1, sort_keys=True) + "\n")
    new = edit_board(text, parts)
    pathlib.Path(a.out or a.board).write_text(new)
    print(f"{len(parts)} models ({len(todo)} rebuilt) -> {outdir}, board {a.out or a.board}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
