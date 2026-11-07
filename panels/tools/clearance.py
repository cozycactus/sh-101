"""Clearance of every top-side (F.Cu) part of the control board under the panel (Ruling P5).

Every F-side footprint gets a height above the board top:
  * controls: the datasheet heights in panels/parts.json of the PLANNED part (panels/bom_plan.json) - the housing
    (body_top / top_max), because levers, actuators, shafts and bushings pass through their panel openings;
    a panel-mounted rotary (mount_face) is clamped to the panel and is reported as 'passes_panel';
  * planned replacements of passive parts (bom_plan.json "component", e.g. C63/C64 5 x 7 mm): parts.json h_max;
  * mounting holes H1-H7: an M3 pan-head screw head (ISO 7045 k = 2.4) - assumed, they fasten the synth board below;
  * everything else: the highest point of its 3D model as placed by the footprint's (model ...) entry (offset, scale,
    rotate), read from the STEP file with OCCT.
A part is a collision when underside - top < MIN_CLEARANCE.

usage (needs OCP/cadquery, e.g. the models3d venv):
  <cq python> panels/tools/clearance.py        -> panels/clearance.json
"""
from __future__ import annotations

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
KICAD_3D = Path(os.environ.get("KICAD_3DMODEL_DIR", "/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels"))
MIN_CLEARANCE = 0.5
SCREW_HEAD = 2.4            # ISO 7045 M3 pan head height k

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
        vals = {k: tuple(float(v) for v in (r.search(body).groups() if r.search(body) else
                                            ((0, 0, 0) if k != "scale" else (1, 1, 1)))) for k, r in _XYZ.items()}
        if "(hide yes)" in body:
            continue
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
    rx, ry, rz = (math.radians(-a) for a in rotate)   # KiCad applies the model rotation with negated angles, X then Y then Z
    Rx = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
    Ry = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    Rz = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
    pts = pts @ (Rz @ Ry @ Rx).T
    return float(pts[:, 2].max() + offset[2])


def assess(pcb_path=PCB, underside=None):
    parts = ctl_mod.load_parts()
    plan = ctl_mod.load_plan()
    stack_json = json.loads((PANELS / "stack.json").read_text())
    underside = stack_json["underside"] if underside is None else underside
    text = Path(pcb_path).read_text()
    ctl = {c.ref: c for c in ctl_mod.read_controls(pcb_path, parts, plan)}
    comp = plan.get("component", {})
    rows = []
    for fp in ctl_mod.footprints(text):
        if fp.layer != "F.Cu":
            continue
        row = {"ref": fp.ref, "fpid": fp.fpid.split(":")[-1], "status": "checked"}
        if fp.ref in ctl:
            c = ctl[fp.ref]
            e = c.parts
            row["mpn"] = c.mpn
            if c.kind == "rotary" and e.get("mount_face"):
                row.update(status="passes_panel", top=e["mount_face"], source=f"parts.json {c.mpn} mount_face",
                           why=f"panel-mounted: mounting face {underside - e['mount_face']:.2f} below the underside "
                               f"(lockwasher), bushing and shaft pass the {e['panel_hole_d']} panel hole")
            elif c.kind == "led":
                row.update(top=e.get("top_max", e["top"]), source=f"parts.json {c.mpn} top_max",
                           why=f"lens under the {c.pipe_mpn} light pipe" if c.pipe_mpn else "")
            else:
                row.update(top=e["body_top"], source=f"parts.json {c.mpn} body_top",
                           why={"slider": "housing; the lever passes the panel slot",
                                "slide_switch": "housing; the actuator passes the panel slot",
                                "pot_rotary": "housing and collar; the shaft passes the panel hole"}.get(c.kind, ""))
        elif fp.ref in comp:
            e = parts[comp[fp.ref]]
            ms = models(fp)
            board = max((model_top(resolve(pth), v["offset"], v["scale"], v["rotate"]) for pth, v in ms), default=None)
            row.update(mpn=comp[fp.ref], top=e["h_max"], source=f"bom_plan: {comp[fp.ref]} h_max (parts.json)",
                       why="planned replacement (Ruling P5) of the bom.md 5 x 11 mm part (about 11-11.5 above the board:"
                           " it would hit the panel)" + (f"; note the footprint's generic 3D model "
                                                         f"({Path(ms[0][0]).name}) is only {board:.2f} tall, so model "
                                                         "heights alone would have missed this" if board is not None
                                                         else ""))
        elif fp.ref.startswith("H") and "MountingHole" in fp.fpid:
            row.update(top=SCREW_HEAD, source="assumed M3 pan-head screw head, ISO 7045 k = 2.4",
                       why="H1-H7 fasten the synth board below; nothing else stands on the top side")
        else:
            ms = models(fp)
            if not ms:
                row.update(status="no_model", top=None, source="no 3D model", why="")
            else:
                tops = []
                for path, v in ms:
                    tops.append(model_top(resolve(path), v["offset"], v["scale"], v["rotate"]))
                row.update(top=round(max(tops), 3), source="3D model: " + ", ".join(Path(p).name for p, _ in ms),
                           why=("KiCad model seats the body low; a TO-92 standing on its formed leads must keep its top"
                                f" <= {underside - MIN_CLEARANCE} (assembly note)") if "TO-92" in fp.fpid else "")
        if row.get("top") is not None:
            row["top"] = round(row["top"], 3)
            row["clearance"] = round(underside - row["top"], 3)
        rows.append(row)
    collisions = [f"{r['ref']} ({r['fpid']}): top {r['top']} -> clearance {r['clearance']} < {MIN_CLEARANCE}"
                  for r in rows if r["status"] == "checked" and r.get("clearance") is not None
                  and r["clearance"] < MIN_CLEARANCE - 1e-9]
    collisions += [f"{r['ref']} ({r['fpid']}): no 3D model - height unknown" for r in rows if r["status"] == "no_model"]
    return {"generated_by": "panels/tools/clearance.py", "pcb": str(Path(pcb_path).relative_to(ROOT)),
            "bom_plan": "panels/bom_plan.json", "underside": underside, "min_clearance": MIN_CLEARANCE,
            "collisions": collisions, "parts": sorted(rows, key=lambda r: (r.get("clearance") is None,
                                                                          r.get("clearance") or 0, r["ref"]))}


def main():
    out = assess()
    (PANELS / "clearance.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"underside {out['underside']}, {len(out['parts'])} F-side parts, collisions: {out['collisions'] or 'none'}")
    for r in out["parts"][:12]:
        print(f"  {r['ref']:5s} {r['fpid'][:40]:40s} top {r.get('top')}  clear {r.get('clearance')}  {r['status']}  "
              f"{r['source'][:60]}")


if __name__ == "__main__":
    main()
