"""The KiCad-busy check: the GUI always blocks, other projects' kicad-cli does not (sc.kicadproc)."""
from sc import kicadproc as K

R = "/Users/u/sh-101"
APP = "/Applications/KiCad/KiCad.app/Contents"


def test_gui_always_blocks():
    lines = [f"101 {APP}/MacOS/kicad",
             f"102 {APP}/Applications/eeschema.app/Contents/MacOS/eeschema /Users/u/other/x.kicad_sch",
             f"103 {APP}/Applications/pcbnew.app/Contents/MacOS/pcbnew"]
    assert K.blocking(lines, R) == lines


def test_cli_of_other_project_does_not_block():
    ln = (f"201 {APP}/MacOS/kicad-cli sch erc --format json -o /Users/u/rebirth/.check/erc.json "
          "/Users/u/rebirth/hardware/rebirth_panel.kicad_sch")
    assert K.blocking([ln], R) == []


def test_cli_on_this_repo_or_relative_paths_blocks():
    mine = f"301 {APP}/MacOS/kicad-cli pcb drc -o {R}/work/drc.json {R}/work/orig.kicad_pcb"
    rel = f"302 {APP}/MacOS/kicad-cli pcb drc -o drc.json orig.kicad_pcb"
    py = f"303 {APP}/Frameworks/Python.framework/Versions/3.9/bin/python3 {R}/tools/arcs_kicad.py"
    assert K.blocking([mine, rel, py], R) == [mine, rel, py]


def test_wrappers_and_continuation_lines_do_not_block():
    lines = ["401 /bin/zsh -c source snap.sh && eval 'python3 lint_kicad_sch.py --kicad-cli /x/kicad-cli a.kicad_sch'",
             "402 /opt/homebrew/bin/python3 /Users/u/.claude/skills/lint_kicad_sch.py /Users/u/rebirth/a.kicad_sch",
             "  ../.venv/bin/python -m sc.origboard build",
             ""]
    assert K.blocking(lines, R) == []
