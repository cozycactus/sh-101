"""Copper of different nets must not touch: the build stops and names every touch.

Why: KiCad's Save() / LoadBoard() / kicad-cli drc build the connectivity and give a touching cluster one net (only pads
of two nets in one cluster count as a conflict), so such a touch is never a DRC short and the saved board carries a
wrong net.  16.11: 67 tracks of the 13a board (GNDPWR -> +15V 41), the flaky test_uuids_stable_on_rebuild.

- tools/build_pcb.py copper_touches() lists the touches before Save() into <board>.build.json "net_touches":
  {"layer", "a": [kind, name, net], "b": [kind, name, net], "at": [x, y] mm}; kind track / via / pad, name the
  track id / "via@x,y" / "REF.pad".
- data/build.json "net_touches": {"mode": "fail" | "report", "exceptions": [{"a": name, "b": name, "why": text}]}.
  A touch whose two names are listed (either order) is excused.  mode "report" only logs (while the copper is being
  sorted out); "fail" raises NetTouchError.
- Second guard (file_mismatches): the nets of the saved file against the document, tracks by their nm ends, vias by
  position.  A mismatch whose nets are not all nets of the touches found means copper_touches() missed a touch: it
  raises in both modes.
- Task C4-c2 (control orig only, opt-in): "bare_merges": "report" in the net_touches settings lets the second guard
  pass mismatches whose two nets are both bare (names "N_*": copper without a pin, no schematic net), e.g. a library
  pad without a net lying on two bare pieces; they are counted in the result ("bare_merges", rows "bare_merge_rows")
  and logged.  Absent (synth, default): unchanged.
"""
import json
import pathlib
import re

DATA = pathlib.Path(__file__).resolve().parents[1] / "data"


class NetTouchError(RuntimeError):
    pass


def settings():
    return json.loads((DATA / "build.json").read_text()).get("net_touches", {"mode": "fail", "exceptions": []})


def _nm(v):
    return int(round(float(v) * 1e6))


def describe(t):
    a, b = t["a"], t["b"]
    return "%s (%.4f, %.4f): %s %s [%s] x %s %s [%s]" % (t["layer"], t["at"][0], t["at"][1], a[0], a[1], a[2],
                                                       b[0], b[1], b[2])


def excused(t, exceptions):
    pair = {t["a"][1], t["b"][1]}
    return any({e["a"], e["b"]} == pair for e in exceptions)


_TRACK = re.compile(r'\n\t\((?:segment|arc)\n\t\t\(start ([-\d.]+) ([-\d.]+)\)(?:\n\t\t\(mid [-\d. ]+\))?'
                    r'\n\t\t\(end ([-\d.]+) ([-\d.]+)\)(.*?)\n\t\)', re.S)
_VIA = re.compile(r'\n\t\(via\b(.*?)\n\t\)', re.S)
_AT = re.compile(r'\(at ([-\d.]+) ([-\d.]+)\)')
_NET = re.compile(r'\(net "((?:[^"\\]|\\.)*)"\)')


def file_mismatches(doc, txt):
    """Tracks and vias whose net in the saved board text differs from the document: rows
    {"kind", "name", "at": [x, y] mm, "doc": net, "board": net}."""
    want = {}
    for t in doc.get("tracks", []):
        if t.get("net"):
            want[("track", _nm(t["start"][0]), _nm(t["start"][1]), _nm(t["end"][0]), _nm(t["end"][1]))] = (t["id"], t["net"])
    for v in doc.get("vias", []):
        if v.get("net"):
            want[("via", _nm(v["xy"][0]), _nm(v["xy"][1]))] = ("via@%.4f,%.4f" % tuple(v["xy"]), v["net"])
    out = []
    for m in _TRACK.finditer(txt):
        k = ("track", _nm(m.group(1)), _nm(m.group(2)), _nm(m.group(3)), _nm(m.group(4)))
        n = _NET.search(m.group(5))
        if k in want and (n.group(1) if n else "") != want[k][1]:
            out.append({"kind": "track", "name": want[k][0], "at": [float(m.group(1)), float(m.group(2))],
                        "doc": want[k][1], "board": n.group(1) if n else ""})
    for m in _VIA.finditer(txt):
        a = _AT.search(m.group(1))
        n = _NET.search(m.group(1))
        k = ("via", _nm(a.group(1)), _nm(a.group(2))) if a else None
        if k in want and (n.group(1) if n else "") != want[k][1]:
            out.append({"kind": "via", "name": want[k][0], "at": [float(a.group(1)), float(a.group(2))],
                        "doc": want[k][1], "board": n.group(1) if n else ""})
    return out


def check(build, doc=None, board_txt=None, cfg=None, log=print):
    """build: the <board>.build.json document.  Raises NetTouchError on a touch that is not excused (mode "fail") and on
    a file net that no touch explains (always).  Returns {"touches", "excused", "mismatches"} for the result files."""
    cfg = settings() if cfg is None else cfg
    exc = cfg.get("exceptions", [])
    touches = build.get("net_touches", [])
    bad = [t for t in touches if not excused(t, exc)]
    res = {"touches": len(touches), "excused": len(touches) - len(bad), "open": [describe(t) for t in bad]}
    if bad:
        msg = "%d touch(es) of copper of different nets (KiCad would merge their nets):\n  " % len(bad) + \
              "\n  ".join(describe(t) for t in bad)
        if cfg.get("mode", "fail") == "fail":
            raise NetTouchError(msg)
        log("net_touches (mode report): " + msg)
    if doc is not None and board_txt is not None:
        mis = file_mismatches(doc, board_txt)
        nets = {t[s][2] for t in touches for s in ("a", "b")}
        unexplained = [m for m in mis if not {m["doc"], m["board"]} <= nets]
        res["mismatches"] = len(mis)
        if cfg.get("bare_merges") == "report":       # Task C4-c2: bare <-> bare merges are reported, not raised
            bare = [m for m in unexplained if m["doc"].startswith("N_") and m["board"].startswith("N_")]
            unexplained = [m for m in unexplained if m not in bare]
            res["bare_merges"] = len(bare)
            res["bare_merge_rows"] = bare
            if bare:
                log("net_touches (bare_merges report): %d track / via net(s) of bare copper merged by KiCad: %s" % (
                    len(bare), ", ".join(sorted({"%s->%s" % (m["doc"], m["board"]) for m in bare}))))
        if unexplained:
            raise NetTouchError("%d track / via net(s) in the saved board differ from the document and no found touch "
                                "explains them:\n  " % len(unexplained) + "\n  ".join(
                                    "%s %s (%.4f, %.4f): document [%s], board [%s]" % (
                                        m["kind"], m["name"], m["at"][0], m["at"][1], m["doc"], m["board"])
                                    for m in unexplained))
    return res
