"""KiCad Python: fill the zones of a GENERATED board with pcbnew's zone filler and save it (Task 10).

Usage (KiCad's python3):  fill_board.py --board work/win-vco/vco.kicad_pcb

Why not `kicad-cli pcb drc --refill-zones`: in KiCad 10.0.7 that refill deletes every teardrop-marked zone and makes
KiCad's own teardrops from the pad settings (tests/test_pours.py::test_kicad_cli_refill_replaces_own_teardrops); the
pcbnew filler keeps the own curved teardrops.  The board is loaded from the file (with the project .kicad_pro /
.kicad_dru next to it, copied by sc.board.copy_rules), so connectivity, net codes and rules are KiCad's own.
Only for new files under synth/work/ or a temporary directory -- never a working board.
"""
import argparse
import json
import pathlib
import sys

import pcbnew

WORK = pathlib.Path(__file__).resolve().parents[1] / "work"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", required=True)
    a = ap.parse_args(argv)
    p = pathlib.Path(a.board).resolve()
    if not (p.is_relative_to(WORK.resolve()) or "/T/" in str(p) or str(p).startswith(("/tmp", "/private/"))):
        sys.exit(f"{p}: only generated boards under synth/work/ or a temporary directory")
    before = p.read_text().count("(type padvia)")
    b = pcbnew.LoadBoard(str(p))
    b.BuildConnectivity()
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    b.Save(str(p))                              # a generated file, never a working board
    after = p.read_text().count("(type padvia)")
    print(json.dumps({"zones": len(list(b.Zones())), "teardrops_before": before, "teardrops_after": after}))


if __name__ == "__main__":
    main()
