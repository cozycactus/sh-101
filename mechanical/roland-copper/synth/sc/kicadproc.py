"""Is KiCad busy with this project?  The rule «KiCad закрыт перед прогонами» (CLAUDE.md) for the synth tools.

- The KiCad GUI (kicad, eeschema, pcbnew) always blocks: it may hold our files open.
- kicad-cli and KiCad's own Python block unless every absolute path in their command line is outside this repository.
  Other projects' sessions run kicad-cli all the time (16.11: the rebirth session's ERC / netlist checks stopped the
  synth build twice). A run with relative paths only still blocks: we cannot tell which project it works on.
- Anything else whose command line merely mentions "kicad" (a shell wrapper, a lint script, a waiting loop, the
  continuation lines of a multi-line command) does not count.
"""
import pathlib
import re
import subprocess

REPO = pathlib.Path(__file__).resolve().parents[4]          # .../sh-101
GUI = {"kicad", "eeschema", "pcbnew"}
PGREP = "pgrep -fl -i 'kicad|eeschema|pcbnew'"
_LINE = re.compile(r"\s*(\d+)\s+(\S+)(.*)$")


def blocking(lines, repo=REPO):
    """Lines of `pgrep -fl` output that mean KiCad is busy with this repository (see the module note)."""
    repo = str(repo)
    out = []
    for ln in lines:
        m = _LINE.match(ln)
        if not m:
            continue                                         # continuation line of a multi-line command
        exe, rest = m.group(2), m.group(3)
        if exe.rsplit("/", 1)[-1].lower() in GUI:
            out.append(ln)
            continue
        if "kicad.app/" not in exe.lower():
            continue                                         # not a KiCad binary
        paths = [a for a in rest.split() if a.startswith("/")]
        if not paths or any(a.startswith(repo) for a in paths):
            out.append(ln)
    return out


def busy():
    """Blocking KiCad processes now (empty list: free to run)."""
    r = subprocess.run(PGREP, shell=True, capture_output=True, text=True)
    return blocking(r.stdout.splitlines())
