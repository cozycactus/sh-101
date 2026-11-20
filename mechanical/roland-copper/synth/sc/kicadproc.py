"""Is KiCad busy with this project?  The rule «KiCad закрыт перед прогонами» (CLAUDE.md) for the synth tools.

- The KiCad GUI (kicad, eeschema, pcbnew) always blocks: it may hold our files open.
- kicad-cli and KiCad's own Python block when they work on this repository:
  - an absolute path into this repository in the command line blocks;
  - otherwise the process's working folder (lsof) decides: inside this repository blocks, outside does not;
  - folder unknown (lsof failed, the process already ended): block unless the command line has absolute paths
    and all of them are outside this repository.
  Other projects' sessions run kicad-cli and KiCad Python all the time (16.11: the rebirth session's ERC checks and
  another project's `python3 gen/build_pcb.py panel maze`, with relative paths only, stopped the synth runs).
- Anything else whose command line merely mentions "kicad" (a shell wrapper, a lint script, a waiting loop, the
  continuation lines of a multi-line command) does not count.
"""
import os
import pathlib
import re
import subprocess

REPO = pathlib.Path(__file__).resolve().parents[4]          # .../sh-101
GUI = {"kicad", "eeschema", "pcbnew"}
PGREP = "pgrep -fl -i 'kicad|eeschema|pcbnew'"
LSOF = "/usr/sbin/lsof" if os.path.exists("/usr/sbin/lsof") else "lsof"
_LINE = re.compile(r"\s*(\d+)\s+(\S+)(.*)$")


def _inside(path, repo):
    return path == repo or path.startswith(repo.rstrip("/") + "/")


def process_cwd(pid):
    """Working folder of process `pid`, None when lsof cannot tell."""
    try:
        r = subprocess.run([LSOF, "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    for ln in r.stdout.splitlines():
        if ln.startswith("n/"):
            return os.path.realpath(ln[1:])
    return None


def blocking(lines, repo=REPO, cwd_of=lambda pid: None):
    """Lines of `pgrep -fl` output that mean KiCad is busy with this repository (see the module note).
    `cwd_of(pid)` gives a process's working folder or None; the default knows none (tests pass their own)."""
    repo = str(repo)
    out = []
    for ln in lines:
        m = _LINE.match(ln)
        if not m:
            continue                                         # continuation line of a multi-line command
        pid, exe, rest = m.groups()
        if exe.rsplit("/", 1)[-1].lower() in GUI:
            out.append(ln)
            continue
        if "kicad.app/" not in exe.lower():
            continue                                         # not a KiCad binary
        paths = [a for a in rest.split() if a.startswith("/")]
        if any(_inside(a, repo) for a in paths):
            out.append(ln)
            continue
        cwd = cwd_of(pid)
        if cwd is not None:
            if _inside(cwd, repo):
                out.append(ln)
            continue
        if not paths:
            out.append(ln)                                   # relative paths only, folder unknown
    return out


def busy():
    """Blocking KiCad processes now (empty list: free to run)."""
    r = subprocess.run(PGREP, shell=True, capture_output=True, text=True)
    return blocking(r.stdout.splitlines(), cwd_of=process_cwd)
