"""Task 5f (user decision 2026-11-07, panel heights; re-scoped by ruling P5 for the 12.0 mm panel face) on a candidate
copy of the control project.  Text level, stdlib only; never loads or saves the board with pcbnew.

usage: apply_5f.py <pcb> <sch> [report.json]      (edits <pcb> and <sch> IN PLACE: candidate copies only)

Parts (bom_fields.FIELDS holds the approved fields; every part keeps its footprint and place):
  SW4, SW5, S7  L203011MS02Q -> L203031MS02Q        actuator 03 (the 02 part L203021MS02Q is not stocked)
  S6            L102011MS02Q -> L102021MS02Q        actuator 02
  RV9           PTV09A-4020F-B104 -> PTV09A-4025F-B104   25 mm shaft
  C63, C64      (ruling C1) Panasonic EEA-GA1H2R2 2.2u / KEMET ESS105M050AB2AA 1u, 50 V (>= 2 x the +5V / +14V rail),
                4 x 7 mm with the leads formed from 1.5 to 2.0 mm: the CP_Radial_D5.0mm_P2.00mm footprint stays;
                the 3D model becomes KiCad's CP_Radial_D4.0mm_P2.00mm (4 x 7 can, 2.0 mm leads, same pin-1 origin)
For the five panel parts only the model entry and the descr follow the library footprint (tools/apply_models.py,
lib/footprints/sh-101.pretty from tools/make_footprints.py); the fields (MPN; for C63 / C64 also Description with the
assembly note and Datasheet) are set in schematic and PCB alike (tools/bom_fields.py).  Everything outside the seven
blocks / symbols stays byte-identical.
"""
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import apply_models  # noqa: E402
import bom_fields  # noqa: E402
from splice import blocks_by_ref  # noqa: E402

LIB = "sh-101"
REFS = ("SW4", "SW5", "S7", "S6", "RV9")
CAPS = ("C63", "C64")
CP_OLD = "${KICAD10_3DMODEL_DIR}/Capacitor_THT.3dshapes/CP_Radial_D5.0mm_P2.00mm.step"
CP_NEW = "${KICAD10_3DMODEL_DIR}/Capacitor_THT.3dshapes/CP_Radial_D4.0mm_P2.00mm.step"
_DESCR = re.compile(r'\n\t\t\(descr "((?:[^"\\]|\\.)*)"\)')


def lib_descr(lib, fpid):
    name = fpid.split(":", 1)[1]
    t = (lib / f"{LIB}.pretty" / f"{name}.kicad_mod").read_text()
    return re.search(r'\n\t\(descr "((?:[^"\\]|\\.)*)"\)', t).group(1)


def apply(pcb_text, sch_text, lib):
    """-> (pcb_text, sch_text, report)."""
    pcb_text, models = apply_models.apply(pcb_text, list(REFS), lib)
    blocks = blocks_by_ref(pcb_text, set(REFS))
    descr = []
    for ref in REFS:
        b = blocks[ref]
        fpid = re.match(r'\n\t\(footprint "([^"]+)"', b).group(1)
        m = _DESCR.search(b)
        nb = b[:m.start(1)] + lib_descr(lib, fpid) + b[m.end(1):]
        if nb != b:
            if pcb_text.count(b) != 1:
                raise ValueError(f"{ref}: block not unique")
            pcb_text = pcb_text.replace(b, nb)
            descr.append(ref)
    caps = blocks_by_ref(pcb_text, set(CAPS))
    for ref in CAPS:
        b = caps[ref]
        if b.count(f'(model "{CP_OLD}"') != 1 or pcb_text.count(b) != 1:
            raise ValueError(f"{ref}: not the stock CP_Radial_D5.0mm_P2.00mm model / block not unique")
        pcb_text = pcb_text.replace(b, b.replace(f'(model "{CP_OLD}"', f'(model "{CP_NEW}"', 1))
        models.append(ref)
    sch_text, pcb_text, log = bom_fields.apply(sch_text, pcb_text)
    log = [ln for ln in log if not ln.endswith(": ")]
    if any(ln.split()[1].rstrip(":") not in REFS + CAPS for ln in log):
        raise ValueError(f"bom_fields changed parts outside Task 5f: {log}")
    return pcb_text, sch_text, {"models": models, "descr": descr, "fields": log}


def main():
    if len(sys.argv) not in (3, 4):
        raise SystemExit(__doc__)
    pcb, sch = map(pathlib.Path, sys.argv[1:3])
    work = (ROOT.parents[1] / "sh101-control").resolve()
    for f in (pcb, sch):
        if f.resolve().parent == work:
            raise SystemExit(f"refusing to edit the working project in place: {f}")
    lib = (pcb.resolve().parent / ".." / "lib" / "footprints").resolve()
    p, s, rep = apply(pcb.read_text(), sch.read_text(), lib)
    pcb.write_text(p)
    sch.write_text(s)
    if len(sys.argv) == 4:
        pathlib.Path(sys.argv[3]).write_text(json.dumps(rep, indent=1))
    print("models:", ", ".join(rep["models"]) or "-")
    print("descr:", ", ".join(rep["descr"]) or "-")
    print("fields:", "; ".join(rep["fields"]) or "-")


if __name__ == "__main__":
    main()
