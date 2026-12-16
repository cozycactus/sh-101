"""Task 6b (part 1): schematic `orig` (sh101-synth-rb-orig/) = schematic `euro` with wire pads P1..P111 instead of the
Eurorack connectors J1..J15 and Roland fixing holes MH1..MH7 instead of H1..H7. The power corner is not touched here (6b-2).

Acceptance (brief task-6b-orig.md, step 3):
- netlist orig vs euro: equal sets of nets with pin assignments (and Rev-A net names) for all parts except the removed J/H and
  the added P/MH; each P<n> on the net of its `reva_pin`; 111 P, 0 duplicates, 0 dangling P (P109: explicit no-connect, as the
  unconnected Rev-A pin J6.109);
- ERC orig = ERC euro minus what was removed plus only the explained new items (EXPLAINED_NEW);
- compare.py (page 9 vs netlist) gives the same differences for orig as for euro, and only them;
- text-level edit: every top-level block of euro outside J1..J15 / H1..H7 is in orig byte for byte and in the same order.

Since Task 6b-2 the file also holds the power corner (tools/make_orig_power.py, tests/test_orig_power.py): the file is
`mp.add_power(mo.build(euro, renamed))`. These 6b checks run on stage 1: the text with the power block taken out
(`mp.strip_power`, exact inverse of the insertion) and the netlist without the 45 new parts (`mp.REFS`); the new block,
the nets it touches (+9V, GNDPWR, /+18V MAXIMUM, /-18V MAXIMUM) and its own nets are checked in test_orig_power.py.
"""
import collections
import json
import pathlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
sys.path.insert(0, str(SYNTH / "tools"))
import make_orig_sch as mo  # noqa: E402
import make_orig_power as mp  # noqa: E402

EURO = REPO / "sh101-synth-rb-euro" / "sh101-synth-rb-euro.kicad_sch"
ORIG_DIR = REPO / "sh101-synth-rb-orig"
ORIG = ORIG_DIR / "sh101-synth-rb-orig.kicad_sch"
KICAD_CLI = mo.KICAD_CLI
WORK = SYNTH / "work" / "task-6b-orig"
SMC = REPO / "mechanical" / "service-manual-check" / "synth"
VPY = SYNTH.parent / ".venv" / "bin" / "python"

# ERC items that exist only in euro because the part is gone in orig, and why
REMOVED_ERC = {("pin_not_connected", ("Symbol J6 Pin 109 [Pin_1, Passive, Line]",)):
               "J6 removed; its unconnected pin 109 is P109 with an explicit no-connect flag (NC on the synth sheet)"}
EXPLAINED_NEW = {}          # new ERC items in orig: none


def run(cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    assert r.returncode == 0, f"{cmd}\n{r.stdout}\n{r.stderr}"
    return r


def netlist(sch, out, drop=()):
    """Nets and parts; parts in `drop` (the 6b-2 power block) are taken out with their pins and the nets left empty."""
    run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", out, sch])
    root = ET.parse(out).getroot()
    nets = {}
    for n in root.find("nets"):
        assert n.get("name") not in nets
        nodes = frozenset((x.get("ref"), x.get("pin"), x.get("pintype") or "") for x in n if x.get("ref") not in drop)
        if nodes:
            nets[n.get("name")] = nodes
    comps = {c.get("ref"): (c.findtext("value"), c.findtext("footprint")) for c in root.find("components")
             if c.get("ref") not in drop}
    return nets, comps


@pytest.fixture(scope="module")
def pads():
    p, by_pin = mo.load_pads()
    return p, by_pin


@pytest.fixture(scope="module")
def nl(tmp_path_factory):
    d = tmp_path_factory.mktemp("nl")
    return netlist(EURO, d / "euro.xml"), netlist(ORIG, d / "orig.xml", drop=set(mp.REFS + mp.OFF))


# ---------------------------------------------------------------- project files


def test_project_files():
    for ext in ("kicad_pro", "kicad_sch", "kicad_dru"):
        assert (ORIG_DIR / f"sh101-synth-rb-orig.{ext}").is_file()
    euro_dir = EURO.parent
    # Task 13b-rules: orig .kicad_dru = euro .kicad_dru + blank line + the two scan rules (RB scan gap, Roland courtyards);
    # Task 13b-3e (user 24.11): + the class widths 0.3 / 0.25 mm of the thin-track bridges (mo.orig_dru)
    assert (ORIG_DIR / "sh101-synth-rb-orig.kicad_dru").read_bytes() == mo.orig_dru((euro_dir / "sh101-synth-rb-euro.kicad_dru").read_bytes())
    assert (ORIG_DIR / "sh101-synth-rb-orig.kicad_pro").read_bytes() == mo.project_bytes()
    for t in ("fp-lib-table", "sym-lib-table"):
        s = (ORIG_DIR / t).read_text()
        assert "${KIPRJMOD}/../lib/" in s and "${KIPRJMOD}/../mechanical/roland-copper/synth/lib/sh101-rb." in s
    a = json.loads((euro_dir / "sh101-synth-rb-euro.kicad_pro").read_text())
    b = json.loads((ORIG_DIR / "sh101-synth-rb-orig.kicad_pro").read_text())
    assert b["meta"]["filename"] == "sh101-synth-rb-orig.kicad_pro"
    a["meta"]["filename"] = b["meta"]["filename"]
    a["board"]["design_settings"]["rules"]["min_track_width"] = min(mo.CLASS_WIDTHS)           # 13b-3e: the class widths 0.3 / 0.25
    a["board"]["design_settings"]["track_widths"] = b["board"]["design_settings"]["track_widths"]
    assert a == b


# ---------------------------------------------------------------- text-level edit


def test_text_level_edit():
    """Every euro top-level block except J/H symbols is in orig verbatim and in order; orig adds only allowed blocks."""
    et, ot = EURO.read_text(encoding="utf-8"), mp.strip_power(ORIG.read_text(encoding="utf-8"))   # stage 1
    er, orr = mo.parse(et), mo.parse(ot)
    keep = []
    for k in er.kids:
        if k.head == "symbol" and re.fullmatch(r"[JH]\d+", k.prop("Reference") or ""):
            continue
        if k.head == "lib_symbols":
            keep += [et[s.start:s.end] for s in k.kids]
        elif k.head == "symbol" and k.prop("Reference") in mo.FOOTPRINT_OVERRIDES:   # the allowed differences (13b-rv8 RV8, 13b-D RV2)
            keep.append(mo.override_footprint(et[k.start:k.end], k.prop("Reference")))
        else:
            keep.append(et[k.start:k.end])
    kept = set(keep)
    found, added = [], collections.Counter()
    for k in orr.kids:
        items = k.kids if k.head == "lib_symbols" else [k]
        for s in items:
            t = ot[s.start:s.end]
            if t in kept:
                found.append(t)
            elif k.head == "lib_symbols":
                added["lib:" + s.atoms[0]] += 1
            elif s.head == "symbol":
                ref = s.prop("Reference")
                added["P" if re.fullmatch(r"P\d+", ref) else "MH" if re.fullmatch(r"MH\d+", ref) else "other:" + ref] += 1
            else:
                added[s.head] += 1
    assert found == keep                       # all kept, same order, nothing duplicated
    assert added == {"lib:sh101-rb:P_wire": 1, "P": 111, "MH": 7, "global_label": len(mo_renamed()), "no_connect": 1}
    # outside the edited blocks the text is byte for byte euro: header and tail
    assert ot[:er.kids[1].start] == et[:er.kids[1].start]
    assert ot[orr.kids[-2].start:] == et[er.kids[-2].start:]


def mo_renamed():
    """{Rev-A name: reva_pin} read back from the global labels of orig."""
    ot = ORIG.read_text(encoding="utf-8")
    _, pin_xy = mo.build(EURO.read_text(encoding="utf-8"))
    at = {xy: rp for rp, xy in pin_xy.items()}
    out = {}
    for k in mo.parse(ot).kids:
        if k.head == "global_label":
            a = k.find("at").atoms
            out[k.atoms[0]] = at[(round(float(a[0]), 3), round(float(a[1]), 3))]
    return out


def test_generator_reproduces_file():
    """make_orig_sch.build gives stage 1; make_orig_power.add_power on top of it gives the file byte for byte."""
    text, _ = mo.build(EURO.read_text(encoding="utf-8"), mo_renamed())
    final = ORIG.read_text(encoding="utf-8")
    assert mp.strip_power(final) == text
    assert mp.add_power(text) == final


# ---------------------------------------------------------------- netlist


def to_orig(nodes, by_pin):
    out = set()
    for ref, pin, typ in nodes:
        rp = f"{ref}.{pin}"
        out.add((f"P{by_pin[rp]['roland_no']}", "1", typ) if rp in by_pin else (ref, pin, typ))
    return frozenset(out)


def test_netlist_equal_except_pads(nl, pads):
    (en, ec), (on, oc) = nl
    _, by_pin = pads
    assert len(en) > 200 and len(on) == len(en)
    mapped = {}
    for name, nodes in en.items():
        if name == "unconnected-(J6-Pin_1-Pad109)":
            assert to_orig(nodes, by_pin) == {("P109", "1", "passive")}
            # single-pin NC net: KiCad names it after the pin; P109 carries an explicit no-connect flag
            mapped["unconnected-(P109-P-Pad1)"] = frozenset({("P109", "1", "passive+no_connect")})
            continue
        mapped[name] = to_orig(nodes, by_pin)
    assert mapped == on                              # same nets, same pins, same Rev-A names
    rm = {r for r in ec if re.fullmatch(r"[JH]\d+", r)}
    add = {r for r in oc if re.fullmatch(r"P\d+|MH\d+", r)}
    assert rm == {f"J{i}" for i in range(1, 16)} | {f"H{i}" for i in range(1, 8)}
    assert add == {f"P{i}" for i in range(1, 112)} | {f"MH{i}" for i in range(1, 8)}
    exp = {r: v for r, v in ec.items() if r not in rm}
    for r, fp in mo.FOOTPRINT_OVERRIDES.items():            # allowed part differences: Footprint fields of RV8 (13b-rv8), RV2 (13b-D)
        exp[r] = (exp[r][0], fp)
    assert exp == {r: v for r, v in oc.items() if r not in add}
    assert "JP1" in oc and "R162" in oc               # D6 / D2: JP1 and Rev-A parts stay
    assert all(oc[f"P{i}"] == ("P_wire", "sh101-rb:P_wire") for i in range(1, 112))
    assert all(oc[f"MH{i}"] == ("MountingHole", "MountingHole:MountingHole_3.2mm_M3") for i in range(1, 8))


def test_each_pad_on_its_reva_pin_net(nl, pads):
    (en, _), (on, _) = nl
    plist, _ = pads
    assert len(plist) == 111 and sorted(p["roland_no"] for p in plist) == list(range(1, 112))
    euro_net = {f"{r}.{p}": n for n, nodes in en.items() for r, p, _t in nodes}
    orig_net = collections.defaultdict(list)
    for n, nodes in on.items():
        for r, p, _t in nodes:
            orig_net[f"{r}.{p}"].append(n)
    dangling = []
    for p in plist:
        ref = f"P{p['roland_no']}.1"
        assert len(orig_net[ref]) == 1, ref           # 0 duplicates: one net per pad pin
        n = orig_net[ref][0]
        want = euro_net[p["reva_pin"]]
        assert n == want or (want.startswith("unconnected-") and n.startswith("unconnected-")), (ref, n, want)
        if p["reva_net"]:
            assert n == p["reva_net"] or p["reva_net"].startswith("unconnected-"), (ref, n, p["reva_net"])
        if len(on[n]) < 2:
            dangling.append(p["roland_no"])
    assert dangling == [109]                          # only P109, and it carries a no-connect flag:
    ot = ORIG.read_text(encoding="utf-8")
    _, pin_xy = mo.build(EURO.read_text(encoding="utf-8"))
    x, y = pin_xy["J6.109"]
    assert f"(no_connect\n\t\t(at {mo.num(x)} {mo.num(y)})" in ot


def test_mounting_holes():
    want = {m["id"] for m in json.loads(mo.VARIANTS.read_text())["variants"]["orig"]["mounting"]}
    assert want == {f"MH{i}" for i in range(1, 8)}
    ot = ORIG.read_text(encoding="utf-8")
    for r in want:
        assert ot.count(f'(reference "{r}")') == 1
    assert not re.search(r'"H\d+"', ot) and not re.search(r'"J\d+"', ot)


# ---------------------------------------------------------------- ERC


def erc(sch, out):
    run([KICAD_CLI, "sch", "erc", "--format", "json", "--severity-all", "-o", out, sch])
    c = collections.Counter()
    for s in json.loads(pathlib.Path(out).read_text())["sheets"]:
        for v in s["violations"]:
            c[(v["type"], tuple(sorted(i["description"] for i in v["items"])))] += 1
    return c


def test_erc_same_as_euro_minus_removed(tmp_path):
    a = erc(EURO, tmp_path / "erc-euro.json")
    b = erc(ORIG, tmp_path / "erc-orig.json")
    assert sum(a.values()) > 0
    only_euro, only_orig = a - b, b - a
    assert set(only_euro) == set(REMOVED_ERC), only_euro
    assert set(only_orig) == set(EXPLAINED_NEW), only_orig


# ---------------------------------------------------------------- compare.py (page 9)


def norm(x):
    if isinstance(x, list):
        x = [norm(i) for i in x]
        return sorted(x, key=lambda i: json.dumps(i, sort_keys=True)) if all(isinstance(i, str) for i in x) else x
    if isinstance(x, dict):
        return {k: norm(v) for k, v in x.items()}
    return x


SAME_SECTIONS = ["groups", "split", "merged", "unmatched_scan", "missing_parts", "values", "unresolved_assignments",
                 "endpoint_collisions", "kicad_pins_not_in_scan", "kicad_nets_not_in_scan", "unclear",
                 "marked_resistor_tolerances"]


def test_compare_same_differences_as_euro(tmp_path, pads):
    _, by_pin = pads
    WORK.mkdir(parents=True, exist_ok=True)
    out = {}
    for v, sch in (("euro", EURO), ("orig", ORIG)):
        x = WORK / f"test-{v}.xml"
        j = WORK / f"test-{v}.json"
        run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", x, sch])
        run([VPY, SYNTH.parent / "tools" / "verify_summary.py", "netlist", x, j])
        if v == "orig":                         # stage 1: without the 6b-2 power block (its own check: test_orig_power.py)
            nl = json.loads(j.read_text())
            nl["parts"] = {r: p for r, p in nl["parts"].items() if r not in mp.REFS + mp.OFF}
            nl["nets"] = {n: [p for p in ps if p.split(".")[0] not in mp.REFS + mp.OFF] for n, ps in nl["nets"].items()}
            nl["nets"] = {n: ps for n, ps in nl["nets"].items() if ps}
            j.write_text(json.dumps(nl, indent=1))
        script = SMC / ("compare.py" if v == "euro" else "compare_orig.py")
        run([VPY, script, "--netlist", j, "--output", WORK / f"test-diff-{v}.json"])
        out[v] = json.loads((WORK / f"test-diff-{v}.json").read_text())
    pm = {rp: f"P{p['roland_no']}.1" for rp, p in by_pin.items()}

    def tr(x):
        if isinstance(x, str):
            x = re.sub(r"\bJ\d+\.\d+\b", lambda m: pm.get(m.group(), m.group()), x)
            return x.replace("unconnected-(J6-Pin_1-Pad109)", "unconnected-(P109-P-Pad1)")
        if isinstance(x, list):
            return [tr(i) for i in x]
        if isinstance(x, dict):
            return {tr(k): tr(v) for k, v in x.items()}
        return x

    e, o = norm(tr(out["euro"])), norm(out["orig"])
    for k in SAME_SECTIONS:
        assert e[k] == o[k], k
    se, so = dict(e["summary"]), dict(o["summary"])
    assert so["kicad_parts"] - se["kicad_parts"] == 111 + 7 - 15 - 7
    assert so["extra_parts"] - se["extra_parts"] == 111 + 7 - 15 - 7
    for s in (se, so):
        s.pop("kicad_parts"), s.pop("extra_parts")
    assert se == so
    assert set(o["extra_parts"]) - set(e["extra_parts"]) == {f"P{i}" for i in range(1, 112)} | {f"MH{i}" for i in range(1, 8)}
    assert set(e["extra_parts"]) - set(o["extra_parts"]) == {f"J{i}" for i in range(1, 16)} | {f"H{i}" for i in range(1, 8)}
    # compare.py itself and the euro result stay as they were
    assert (SMC / "compare.py").read_bytes() and json.loads((SMC / "cmp" / "diff.json").read_text())["summary"] == out["euro"]["summary"]


def test_rv8_footprint_field():
    """13b-rv8: RV8 carries the Piher PT-10 V10 footprint of the board; 13b-D: RV2 the footprint on the pins of the Roland
    VR2 symbol; no other part's Footprint is overridden."""
    want = {"RV8": "sh101-rb:RV8_Piher_PT-10-V10_Roland", "RV2": "sh101-rb:RV2_Trim_P5.08x5.08mm_Roland"}
    assert mo.FOOTPRINT_OVERRIDES == want
    ot = ORIG.read_text(encoding="utf-8")
    for ref, fp in want.items():
        sy = [k for k in mo.parse(ot).kids if k.head == "symbol" and k.prop("Reference") == ref]
        assert len(sy) == 1 and sy[0].prop("Footprint") == fp
        assert (SYNTH / "lib" / "sh101-rb.pretty" / (fp.split(":")[1] + ".kicad_mod")).exists()
