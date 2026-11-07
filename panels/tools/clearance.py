"""Clearance of every top-side (F.Cu) part of the control board under the panel (Ruling P5, fix round 1).

Every F-side footprint gets the seated height of its BOM part above the board top:
  * MPN: a planned replacement in panels/bom_plan.json ("mpn" for controls, "component" for passives) first, else the
    board's MPN property, else the main part of the reference in mechanical/roland-copper/bom.csv;
  * height: panels/parts.json for that MPN - controls by kind (housing body_top / LED top_max; levers, actuators,
    shafts, bushings and light pipes pass through their panel openings), passives and ICs by "h" (datasheet or
    product page, cited in the entry; entries with "prefix": true cover a part family such as MFR-25FBF52-*;
    an "MPN@footprint" entry wins for that footprint, because the mounting sets the height - e.g. C61 lying on its side);
  * only when no datasheet height exists: the highest point of the footprint's 3D model (status "model_only", marked);
  * mounting holes H1-H7: an M3 pan-head screw head (ISO 7045 k = 2.4) - assumed (they fasten the synth board below).
The 3D model height is recorded next to the BOM height for every part with a model ("model_top"), and a BOM part taller
than its model is listed under "model_lower_than_bom" - generic models do not know the BOM part's real height.
A part is a collision when underside - height < MIN_CLEARANCE (planned replacements are checked at their planned
height, and the current BOM part is reported with them).

usage (OCCT needed only for the model heights, e.g. the models3d venv):
  <cq python> panels/tools/clearance.py        -> panels/clearance.json
"""
from __future__ import annotations

import csv
import json
import math
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import controls as ctl_mod  # noqa: E402

ROOT = HERE.parents[1]
PANELS = HERE.parent
PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
BOM_CSV = ROOT / "mechanical" / "roland-copper" / "bom.csv"
KICAD_3D = Path(os.environ.get("KICAD_3DMODEL_DIR", "/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels"))
MIN_CLEARANCE = 0.5
SCREW_HEAD = 2.4            # ISO 7045 M3 pan head height k
MODEL_SLACK = 0.5           # BOM part taller than its model by more than this -> listed

_MODEL = re.compile(r'\(model "([^"]+)"(.*?)\n\t\t\)', re.S)
_XYZ = {k: re.compile(r"\(" + k + r"\s*\(xyz ([-\d.e]+) ([-\d.e]+) ([-\d.e]+)\)") for k in ("offset", "scale", "rotate")}


def resolve(path):
    for var in ("KICAD10_3DMODEL_DIR", "KICAD9_3DMODEL_DIR", "KICAD8_3DMODEL_DIR", "KICAD7_3DMODEL_DIR"):
        path = path.replace("${" + var + "}", str(KICAD_3D))
    path = path.replace("${KIPRJMOD}", str(PCB.parent))
    return Path(os.path.normpath(path))


def models(fp):
    out = []
    for m in _MODEL.finditer(fp.block):
        body = re.sub(r"\s+", " ", m.group(2))
        if "(hide yes)" in body:
            continue
        vals = {k: tuple(float(v) for v in (r.search(body).groups() if r.search(body) else
                                            ((0, 0, 0) if k != "scale" else (1, 1, 1)))) for k, r in _XYZ.items()}
        out.append((m.group(1), vals))
    return out


_CACHE = {}


def model_top(path, offset, scale, rotate):
    """Highest z (mm above the board top) of a STEP model placed with KiCad's (offset, scale, rotate)."""
    from OCP.BRepBndLib import BRepBndLib
    from OCP.Bnd import Bnd_Box
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    import numpy as np
    key = str(path)
    if key not in _CACHE:
        rd = STEPControl_Reader()
        if rd.ReadFile(key) != IFSelect_RetDone:
            raise RuntimeError(f"cannot read {path}")
        rd.TransferRoots()
        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(rd.OneShape(), box, False, False)
        x0, y0, z0, x1, y1, z1 = box.Get()
        _CACHE[key] = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)])
    pts = _CACHE[key] * np.array(scale)
    rx, ry, rz = (math.radians(-a) for a in rotate)   # KiCad applies the model rotation with negated angles, X, Y, Z
    Rx = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
    Ry = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    Rz = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
    pts = pts @ (Rz @ Ry @ Rx).T
    return float(pts[:, 2].max() + offset[2])


def footprint_model_top(fp):
    ms = models(fp)
    if not ms:
        return None, None
    return max(model_top(resolve(p), v["offset"], v["scale"], v["rotate"]) for p, v in ms), \
        ", ".join(Path(p).name for p, _ in ms)


def bom_mpns(path=BOM_CSV):
    """{ref: main MPN} from the control-board BOM CSV."""
    out = {}
    if not Path(path).exists():
        return out
    for r in csv.DictReader(open(path)):
        if r.get("rank") == "main":
            for ref in r["refs"].split():
                out.setdefault(ref, r["mpn"])
    return out


def height_entry(mpn, parts, fp_name=None):
    """parts.json entry with a seated height for this MPN: "MPN@footprint" for that footprint (mounting-specific), else
    the exact key, else the longest "prefix" family key."""
    if not mpn:
        return None, None
    key = f"{mpn}@{fp_name}" if fp_name else None
    if key and key in parts and parts[key].get("h") is not None:
        return key, parts[key]
    if mpn in parts and parts[mpn].get("h") is not None:
        return mpn, parts[mpn]
    fam = [k for k, e in parts.items() if e.get("prefix") and mpn.startswith(k) and e.get("h") is not None]
    if fam:
        k = max(fam, key=len)
        return k, parts[k]
    return None, None


def part_row(fp, *, ctl, plan_comp, board_mpn, bom_mpn, parts, model_fn, underside):
    """One clearance row for a F-side footprint. model_fn(fp) -> (model top | None, model file names | None)."""
    row = {"ref": fp.ref, "fpid": fp.fpid.split(":")[-1]}
    mtop, mname = model_fn(fp)
    if mtop is not None:
        row["model_top"] = round(mtop, 3)
        row["model"] = mname
    if fp.ref in ctl:
        c = ctl[fp.ref]
        e = c.parts
        row.update(mpn=c.mpn, mpn_source="bom_plan" if c.board_mpn != c.mpn else "board")
        if c.kind == "rotary" and e.get("mount_face"):
            row.update(status="passes_panel", top=e["mount_face"], source=f"parts.json {c.mpn} mount_face (datasheet)",
                       why=f"panel-mounted: mounting face {underside - e['mount_face']:.2f} below the underside "
                           f"(lockwasher), bushing and shaft pass the {e['panel_hole_d']} panel hole")
        elif c.kind == "led":
            row.update(status="checked", top=e.get("top_max", e["top"]), source=f"parts.json {c.mpn} top_max (datasheet)",
                       why=f"lens under the {c.pipe_mpn} light pipe" if c.pipe_mpn else "")
        else:
            row.update(status="checked", top=e["body_top"], source=f"parts.json {c.mpn} body_top (datasheet)",
                       why={"slider": "housing; the lever passes the panel slot",
                            "slide_switch": "housing; the actuator passes the panel slot",
                            "pot_rotary": "housing and collar; the shaft passes the panel hole"}.get(c.kind, ""))
        return row
    if fp.ref.startswith("H") and "MountingHole" in fp.fpid:
        row.update(status="checked", top=SCREW_HEAD, source="assumed M3 pan-head screw head, ISO 7045 k = 2.4",
                   why="H1-H7 fasten the synth board below; nothing else stands on the top side")
        return row
    planned = plan_comp.get(fp.ref)
    mpn, src = (planned, "bom_plan") if planned else ((board_mpn, "board") if board_mpn else (bom_mpn, "bom.csv"))
    row.update(mpn=mpn, mpn_source=src if mpn else None)
    key, e = height_entry(mpn, parts, row["fpid"])
    if e is not None:
        row.update(status="planned_replacement" if planned and e.get("planned") else "checked", top=e["h"],
                   source=f"parts.json {key}: {e['source']}", why=e.get("notes", ""))
        if "@" in key:                                     # mounting-specific height: keep the plain-part height as history
            pk, pe = height_entry(mpn, parts)
            if pe is not None and pe["h"] != e["h"]:
                row["history"] = {"mounting": "standard (as the plain MPN entry)", "top": pe["h"],
                                  "clearance": round(underside - pe["h"], 3), "source": f"parts.json {pk}",
                                  "note": pe.get("notes", "")}
        if planned:
            cur = board_mpn or bom_mpn
            ck, ce = height_entry(cur, parts)
            if cur and cur != mpn:
                row["replaces"] = {"mpn": cur, "top": ce["h"] if ce else None,
                                   "clearance": round(underside - ce["h"], 3) if ce else None,
                                   "source": f"parts.json {ck}" if ce else "no height"}
    elif mtop is not None:
        row.update(status="model_only", top=round(mtop, 3), source=f"3D model only (no datasheet height): {mname}",
                   why="MARKED: generic model height, the BOM part's datasheet height is not in parts.json")
    else:
        row.update(status="unknown", top=None, source="no datasheet height and no 3D model", why="")
    return row


def assess_rows(fps, *, ctl, plan_comp, board_mpns, bom, parts, model_fn, underside):
    rows = []
    for fp in fps:
        if fp.layer != "F.Cu":
            continue
        r = part_row(fp, ctl=ctl, plan_comp=plan_comp, board_mpn=board_mpns.get(fp.ref), bom_mpn=bom.get(fp.ref),
                     parts=parts, model_fn=model_fn, underside=underside)
        if r.get("top") is not None:
            r["top"] = round(r["top"], 3)
            r["clearance"] = round(underside - r["top"], 3)
        rows.append(r)
    collisions = [f"{r['ref']} ({r.get('mpn') or r['fpid']}): top {r['top']} -> clearance {r['clearance']} "
                  f"< {MIN_CLEARANCE}" for r in rows if r["status"] in ("checked", "model_only", "planned_replacement")
                  and r["clearance"] < MIN_CLEARANCE - 1e-9]
    collisions += [f"{r['ref']} ({r['fpid']}): height unknown" for r in rows if r["status"] == "unknown"]
    planned = [f"{r['ref']}: {r['replaces']['mpn']} (top {r['replaces']['top']}, clearance {r['replaces']['clearance']}) "
               f"-> {r['mpn']} (top {r['top']}, clearance {r['clearance']})" for r in rows if r.get("replaces")]
    lower = [f"{r['ref']} ({r.get('mpn')}): BOM {r['top']} vs model {r['model_top']}" for r in rows
             if r.get("model_top") is not None and r.get("top") is not None and r["status"] != "model_only"
             and r["top"] > r["model_top"] + MODEL_SLACK]
    return rows, collisions, planned, lower


def assess(pcb_path=PCB, underside=None, model_fn=footprint_model_top):
    parts = ctl_mod.load_parts()
    plan = ctl_mod.load_plan()
    underside = json.loads((PANELS / "stack.json").read_text())["underside"] if underside is None else underside
    fps = ctl_mod.footprints(Path(pcb_path).read_text())
    ctl = {c.ref: c for c in ctl_mod.read_controls(pcb_path, parts, plan)}
    board = {fp.ref: fp.props.get("MPN") for fp in fps if fp.props.get("MPN")}
    rows, collisions, planned, lower = assess_rows(fps, ctl=ctl, plan_comp=plan.get("component", {}),
                                                   board_mpns=board, bom=bom_mpns(), parts=parts, model_fn=model_fn,
                                                   underside=underside)
    return {"generated_by": "panels/tools/clearance.py", "pcb": str(Path(pcb_path).relative_to(ROOT)),
            "bom_plan": "panels/bom_plan.json", "bom_csv": str(BOM_CSV.relative_to(ROOT)), "underside": underside,
            "min_clearance": MIN_CLEARANCE, "collisions": collisions, "planned_replacements": planned,
            "model_lower_than_bom": lower,
            "parts": sorted(rows, key=lambda r: (r.get("clearance") is None, r.get("clearance") or 0, r["ref"]))}


def main():
    out = assess()
    (PANELS / "clearance.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"underside {out['underside']}, {len(out['parts'])} F-side parts")
    print("  collisions:", out["collisions"] or "none")
    print("  planned replacements:", out["planned_replacements"])
    print("  BOM part taller than its model:", out["model_lower_than_bom"])
    for r in out["parts"][:16]:
        print(f"  {r['ref']:5s} {str(r.get('mpn'))[:24]:24s} top {r.get('top')}  clear {r.get('clearance')}  "
              f"model {r.get('model_top')}  {r['status']}")


if __name__ == "__main__":
    main()
