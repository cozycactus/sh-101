"""Task 13b-2b: rule areas for the local "RB scan gap" clearance rules (R35 1A).

data/build.json "rule_areas" -> tools/build_pcb.py writes named rule areas (no net, every keep-out off); the project's
.kicad_dru has one rule per area: both items wholly inside (enclosedByArea), B.Cu, the named pair of nets, no pads,
min = our gap rounded down (>= 0.12 mm).  The KiCad test needs KiCad closed."""
import json
import pathlib
import re
import subprocess

import pytest

from sc import board as B

SYN = pathlib.Path(__file__).resolve().parents[1]
PROJECT_DRU = SYN.parents[2] / "sh101-synth-rb-orig" / "sh101-synth-rb-orig.kicad_dru"
# Task 13b-rules: the rules live in the project's own .kicad_dru (= euro .kicad_dru + "\n" + data/rb-13b2b-rules.kicad_dru.part)
PART_DRU = SYN / "data" / "rb-13b2b-rules.kicad_dru.part"
DRU = PROJECT_DRU
CFG = json.loads((SYN / "data" / "build.json").read_text())


def _rules():
    """rule name -> its text (each rule starts a line with '(rule "'; comments dropped)."""
    txt = "\n".join(ln for ln in DRU.read_text().splitlines() if not ln.lstrip().startswith("#"))
    out = {}
    for blk in re.split(r"\n(?=\(rule \")", txt):
        m = re.match(r'\(rule "([^"]+)"', blk)
        if m:
            out[m.group(1)] = blk
    return out


def test_every_rule_area_has_its_rule():
    rules = _rules()
    areas = CFG.get("rule_areas", [])
    assert areas, "R35 1A: at least the checked place (93.4, 346.0)"
    assert [a["name"] for a in areas] == ["RBgap-%02d" % (i + 1) for i in range(len(areas))]    # RBgap-01, -02, ...
    names = [a["name"] for a in areas]
    assert len(set(names)) == len(names)
    for a in areas:
        hit = [r for r in rules.values() if f"enclosedByArea('{a['name']}')" in r]
        assert len(hit) == 1, a["name"]
        r = hit[0]
        assert f"A.enclosedByArea('{a['name']}') && B.enclosedByArea('{a['name']}')" in r
        assert "insideArea" not in r and "intersectsArea" not in r          # would relax the items outside the area
        assert "(layer B.Cu)" in r and a.get("layer", "B.Cu") == "B.Cu"
        assert "A.Type != 'Pad' && B.Type != 'Pad'" in r
        n1, n2 = a["nets"]
        assert f"(A.NetName == '{n1}' && B.NetName == '{n2}')" in r
        assert f"(A.NetName == '{n2}' && B.NetName == '{n1}')" in r
        m = re.search(r"\(constraint clearance \(min ([\d.]+)mm\)\)", r)
        assert m and float(m.group(1)) == a["min_mm"] and 0.12 <= a["min_mm"] < 0.2
        x0, y0, x1, y1 = a["rect"]
        assert 0 < x1 - x0 <= 5 and 0 < y1 - y0 <= 5                       # a small place, not a whole net
    # no rule refers to an area that is not built
    for r in rules.values():
        for nm in re.findall(r"enclosedByArea\('([^']+)'\)", r):
            assert nm in names


def test_both_rules_once_in_project_dru():
    txt = PROJECT_DRU.read_text()
    assert txt.count('(rule "RB scan gap 01 +15V / -5V at (93.4, 346.0)"') == 1
    assert txt.count('(rule "RB scan gap 02 +9V / J15-Pin_7 at (96.7, 310.1)"') == 1      # Task 13b-gap, place P24
    assert txt.count('(rule "RB Roland courtyards on Roland places"') == 1
    for a in CFG["rule_areas"]:                                         # every area: exactly one rule names it
        assert txt.count(f"A.enclosedByArea('{a['name']}') && B.enclosedByArea('{a['name']}')") == 1, a["name"]
    assert PART_DRU.read_text() in txt                                  # the prepared block, byte for byte
    ctl = SYN.parents[2] / "sh101-control-orig" / "sh101-control-orig.kicad_dru"
    if ctl.exists():                       # the control board: no scan-gap rule; its own Roland courtyard list (C4-e)
        assert "RB scan gap" not in ctl.read_text() and ctl.read_text().count('(rule "RB Roland courtyards') == 1
        assert ctl.read_text() not in txt and "'P111'" not in ctl.read_text()   # not the synth list


def test_roland_courtyard_rule_lists_no_new_part():
    r = [v for k, v in _rules().items() if "courtyard" in k.lower()]
    assert len(r) == 1 and "(severity ignore)" in r[0]
    refs = set(re.findall(r"A\.Reference == '([^']+)'", r[0]))
    assert refs == set(re.findall(r"B\.Reference == '([^']+)'", r[0]))
    pp = json.loads((SYN / "data" / "power-place.json").read_text())
    new = set(re.findall(r'"((?:C2|D2|F2|L2|R2|U2)\d\d)"', json.dumps(pp))) | {"JP1"}
    assert not refs & new
    assert "R162" in refs                       # Task 13b-D: R162 is a Roland part (its place is on the 052H398-2 drawing)
    assert "JP1" not in refs                    # JP1 has no place on the drawing: it stays under the courtyard check
    assert not any(x.startswith(("TP", "FB", "SW", "J", "H")) for x in refs)


def kicad_ready():
    if not pathlib.Path(B.KICAD_PY).exists():
        return "KiCad Python not installed"
    from sc import kicadproc
    busy = kicadproc.busy()
    return ("KiCad is busy: " + "\n".join(busy)) if busy else None


def test_build_pcb_writes_rule_areas(tmp_path):
    why = kicad_ready()
    if why:
        pytest.skip(why)
    cfg = tmp_path / "build.json"
    cfg.write_text(json.dumps({"rule_areas": [{"name": "RBgap-T", "layer": "B.Cu", "rect": [1, 2, 4, 3],
                                               "nets": ["A", "B"], "min_mm": 0.15}]}))
    out = tmp_path / "t.kicad_pcb"
    code = ("import sys, pcbnew; sys.path.insert(0, %r); import build_pcb as T; b = pcbnew.NewBoard(%r); "
            "print(T.rule_areas(b, %r)); b.Save(%r)" % (str(SYN / "tools"), str(out), str(cfg), str(out)))
    p = subprocess.run([B.KICAD_PY, "-c", code], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    assert p.stdout.strip().splitlines()[-1] == "1"
    txt = out.read_text()
    blk = txt[txt.index('(name "RBgap-T")') - 200:]
    blk = blk[:blk.index("(polygon") + 400]
    assert '(layer "B.Cu")' in blk and "(keepout" in blk
    for k in ("tracks", "vias", "pads", "copperpour", "footprints"):
        assert f"({k} allowed)" in blk
    pts = re.findall(r"\(xy ([-\d.]+) ([-\d.]+)\)", blk)
    assert {(float(x), float(y)) for x, y in pts[:4]} == {(1, 2), (4, 2), (4, 3), (1, 3)}


# Task 13b-gap: every rule area on its real place, synthetic 0.4 mm tracks of its named pair (one board, kicad-cli DRC with the
# project's .kicad_pro / .kicad_dru): inside at min + 0.005 -> no error; inside at min - 0.02 -> error of its own rule;
# the same pair outside the area (min + 0.005) -> error of 'RB min clearance'; on F.Cu over the area -> 'RB min clearance'.
NEG_BOARD = r'''
import json, sys
import pcbnew
sys.path.insert(0, sys.argv[3])
import build_pcb as T
cfg, out = sys.argv[1], sys.argv[2]
areas = json.loads(open(cfg).read())["rule_areas"]
b = pcbnew.NewBoard(out)
mm = pcbnew.FromMM
nets, cases = {}, []
def net(n):
    if n not in nets:
        ni = pcbnew.NETINFO_ITEM(b, n); b.Add(ni); nets[n] = ni
    return nets[n]
def pair(tag, a, x, y, gap, layer):
    n1, n2 = a["nets"]
    y2 = y + 0.4 + gap
    for yy, n in ((y, n1), (y2, n2)):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pcbnew.VECTOR2I(mm(x), mm(yy))); t.SetEnd(pcbnew.VECTOR2I(mm(x + 0.5), mm(yy)))
        t.SetWidth(mm(0.4)); t.SetLayer(layer); t.SetNet(net(n)); b.Add(t)
    cases.append({"area": a["name"], "tag": tag, "pos": [[round(x, 3), round(y, 3)], [round(x, 3), round(y2, 3)]]})
for a in areas:
    x0, y0, x1, y1 = a["rect"]; m = a["min_mm"]
    pair("in_ok", a, x0 + 0.3, y0 + 0.35, m + 0.005, pcbnew.B_Cu)
    pair("in_low", a, x0 + 1.3, y0 + 0.35, m - 0.02, pcbnew.B_Cu)
    pair("out", a, x1 + 1.0, y0 + 0.35, m + 0.005, pcbnew.B_Cu)
    pair("front", a, x0 + 0.3, y0 + 1.5, m + 0.005, pcbnew.F_Cu)
print(T.rule_areas(b, cfg))
xs = [v for a in areas for v in (a["rect"][0], a["rect"][2])]; ys = [v for a in areas for v in (a["rect"][1], a["rect"][3])]
e = [(min(xs) - 5, min(ys) - 5), (max(xs) + 5, min(ys) - 5), (max(xs) + 5, max(ys) + 5), (min(xs) - 5, max(ys) + 5)]
for (ax, ay), (bx, by) in zip(e, e[1:] + e[:1]):
    s = pcbnew.PCB_SHAPE(b); s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(pcbnew.VECTOR2I(mm(ax), mm(ay))); s.SetEnd(pcbnew.VECTOR2I(mm(bx), mm(by)))
    s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(mm(0.1)); b.Add(s)
b.Save(out)                                       # a synthetic test board, not a working board
print(json.dumps(cases))
'''


def test_rule_areas_relax_only_inside(tmp_path):
    why = kicad_ready()
    if why:
        pytest.skip(why)
    import shutil
    (tmp_path / "neg.py").write_text(NEG_BOARD)
    brd = tmp_path / "t.kicad_pcb"
    p = subprocess.run([B.KICAD_PY, str(tmp_path / "neg.py"), str(SYN / "data" / "build.json"), str(brd), str(SYN / "tools")],
                       capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-2000:]
    out = p.stdout.strip().splitlines()
    assert int(out[-2]) == len(CFG["rule_areas"])
    cases = json.loads(out[-1])
    shutil.copy(PROJECT_DRU.with_suffix(".kicad_pro"), tmp_path / "t.kicad_pro")
    shutil.copy(PROJECT_DRU, tmp_path / "t.kicad_dru")
    rep = tmp_path / "drc.json"
    p = subprocess.run([B.KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "-o", str(rep), str(brd)],
                       capture_output=True, text=True, timeout=300)
    assert rep.exists(), p.stderr[-2000:]
    viol = [v for v in json.loads(rep.read_text())["violations"] if v["type"] == "clearance"]

    def hits(c):
        want = {tuple(q) for q in c["pos"]}
        return [v["description"] for v in viol if {(round(i["pos"]["x"], 3), round(i["pos"]["y"], 3)) for i in v["items"]} == want]
    rules = {a["name"]: [k for k, r in _rules().items() if f"enclosedByArea('{a['name']}')" in r][0] for a in CFG["rule_areas"]}
    for c in cases:
        h = hits(c)
        if c["tag"] == "in_ok":
            assert h == [], (c, h)                                       # the local rule relaxes the pair inside
        elif c["tag"] == "in_low":
            assert len(h) == 1 and f"rule '{rules[c['area']]}'" in h[0], (c, h)     # its own threshold still holds
        else:                                                            # outside the area / on F.Cu: the board rule 0.2 mm
            assert len(h) == 1 and "rule 'RB min clearance'" in h[0], (c, h)
