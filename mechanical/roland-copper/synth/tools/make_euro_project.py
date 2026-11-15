"""Task 2a: create sh101-synth-rb-euro/ from the Rev-A tag.

    python tools/make_euro_project.py [--force]

- .kicad_sch: `git show Rev-A:sh-101.kicad_sch`, byte for byte (single sheet).
- .kicad_pro: Rev-A project with the new name, Rev-B board rules (plan, "Общие ограничения") and net classes.
- fp-lib-table / sym-lib-table: the shared library `lib/` via ${KIPRJMOD}/../lib, as in sh101-control/.
- .kicad_dru: the four rules + the track-width set.
No board file: the board is generated later (Task 13a). Refuses to overwrite an existing project without --force,
because later tasks (6.5) edit the schematic in place.
"""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
NAME = "sh101-synth-rb-euro"
OUT = REPO / NAME
TAG = "Rev-A"

WIDTHS = [0.4, 0.5, 0.6, 0.8, 1.0, 1.27, 1.5, 2.0]
MIN_CLEARANCE, MIN_WIDTH, MIN_ANNULAR, MIN_EDGE = 0.2, 0.3, 0.15, 0.3
POWER_NETS = ["+5V", "+9V", "+14V", "+15V", "-5V", "/+18V MAXIMUM", "/-18V MAXIMUM", "/CPU_Vcc", "GNDPWR"]

FP_LIB = """(fp_lib_table
  (version 7)
  (lib (name "sh-101")(type "KiCad")(uri "${KIPRJMOD}/../lib/footprints/sh-101.pretty")(options "")(descr ""))
)
"""
SYM_LIB = """(sym_lib_table
  (version 7)
  (lib (name "sh-101")(type "KiCad")(uri "${KIPRJMOD}/../lib/symbols/sh-101.kicad_sym")(options "")(descr ""))
)
"""


def _mm(v):
    return f"{v:g}mm"


DRU = f"""(version 1)

# Rev-B board rules (plan 2026-11-15, "Общие ограничения"). Mirrored in .kicad_pro (board setup minimums, net classes).
# Rule names start with "RB " so DRC reports show where a violation comes from.

(rule "RB min clearance"
  (constraint clearance (min {_mm(MIN_CLEARANCE)})))

(rule "RB min track width"
  (constraint track_width (min {_mm(MIN_WIDTH)})))

(rule "RB min annular ring"
  (constraint annular_width (min {_mm(MIN_ANNULAR)})))

(rule "RB copper to edge"
  (constraint edge_clearance (min {_mm(MIN_EDGE)})))

# Track and arc widths only from the set {' / '.join(f'{w:g}' for w in WIDTHS)} mm (zones and teardrops are not tracks).
(rule "RB track width set"
  (condition "A.Type == 'Track' || A.Type == 'Arc'")
  (constraint assertion "{' || '.join(f'A.Width == {_mm(w)}' for w in WIDTHS)}"))
"""


def git_show(path):
    return subprocess.run(["git", "-C", str(REPO), "show", f"{TAG}:{path}"], capture_output=True, check=True).stdout


def project(pro_bytes):
    pro = json.loads(pro_bytes)
    pro["meta"]["filename"] = f"{NAME}.kicad_pro"
    ds = pro["board"]["design_settings"]
    r = ds["rules"]
    r["min_clearance"] = MIN_CLEARANCE
    r["min_track_width"] = MIN_WIDTH
    r["min_via_annular_width"] = MIN_ANNULAR
    r["min_copper_edge_clearance"] = MIN_EDGE
    ds["track_widths"] = [0.0] + WIDTHS
    ns = pro["net_settings"]
    default = next(c for c in ns["classes"] if c["name"] == "Default")
    default["clearance"] = MIN_CLEARANCE
    default["track_width"] = 0.5
    power = dict(default, name="Power", track_width=1.0, priority=0)
    ns["classes"] = [default, power]
    ns["netclass_patterns"] = [{"netclass": "Power", "pattern": n} for n in POWER_NETS]
    return (json.dumps(pro, indent=2, ensure_ascii=False) + "\n").encode()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if OUT.exists() and not a.force:
        sys.exit(f"{OUT} exists; use --force to rebuild it from the tag")
    OUT.mkdir(exist_ok=True)
    sch = git_show("sh-101.kicad_sch")
    pro_src = git_show("sh-101.kicad_pro")
    files = {
        f"{NAME}.kicad_sch": sch,
        f"{NAME}.kicad_pro": project(pro_src),
        f"{NAME}.kicad_dru": DRU.encode(),
        "fp-lib-table": FP_LIB.encode(),
        "sym-lib-table": SYM_LIB.encode(),
    }
    for n, b in files.items():
        (OUT / n).write_bytes(b)
    sha = lambda b: hashlib.sha256(b).hexdigest()
    print(f"{TAG}:sh-101.kicad_sch {sha(sch)}")
    print(f"{TAG}:sh-101.kicad_pro {sha(pro_src)}")
    for n, b in files.items():
        print(f"{NAME}/{n} {sha(b)}")


if __name__ == "__main__":
    main()
