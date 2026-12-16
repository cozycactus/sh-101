"""Task C-3 / C-3b: schematic `control orig` (sh101-control-orig/) = current control schematic (sh101-control/, read only)
with wire pads P# instead of the ribbon pin headers J1/J2/J4/J5/J6/J11, S1 POWER back on the board (page 9) and the Roland
fixing holes CMH1..CMH18 instead of H1..H7. C-3b (R18 / R19): S1 is the C&K L202011MS02Q DPDT -- pole 1 of the sheet on
pole 1 (pins 1 / 2 / 3), poles 2 and 3 of the sheet (in parallel) on pole 2 (pins 4 / 5 / 6); symbol sh101-rb:SW_DPDT_slide
and footprint sh101-rb:SW_CK_L202 written to synth/lib by the generator.

Acceptance (brief task-C3.md, step 4):
- netlist control-orig vs control: equal sets of nets with pin assignments (and net names) for all parts except the removed
  J/H and the added P/CMH/S1; each P<n> on the net of its `control_pin`; 51 P, 0 duplicates, 0 dangling;
  P1/P2 and P5/P6 (NC in the current control) now on S1 as on the sheet (poles 2 + 3 merged, R18);
- ERC control-orig = ERC control minus what was removed (EXPLAINED_GONE), nothing new;
- compare.py (page 9 vs netlist, through cmp/compare_orig.py): the same differences as the current control, except S1 is
  no longer missing (and P/CMH are listed as extra parts, S1 gets a value line); the merge of poles 2 and 3 is an explicit
  decision of the wrapper (R18), not a difference;
- text-level edit: every top-level block of control outside J/H symbols is in control-orig byte for byte, in order;
- Task C4-h, decision R45 (user, 24 Nov 2026; errata of the sheet + Roland copper): RV15.1 on GNDPWR, RV18.1 on +5V -- the
  power symbols #PWR024 / #PWR030 changed places.  The Eurorack control has the same correction since 16 Dec 2026 (user), so
  control and control-orig agree here; the generator still corrects a source that has the sheet's wiring (test_r45_*).
- Task C4-w, decision R54 (user, 25 Nov 2026): Q1-A -- R196 / R197 / S6.3 as on the Roland drawing: J6-Pin_3 = {P85, R190.1,
  RV19.3, R197.2}, a new automatic net Net-(R196-Pad2) = {R196.2, R197.1, S6.3} (Rev-A: R196.2 / R197.1 on J6-Pin_3, R197.2 /
  S6.3 on Net-(R197-Pad2)); six wires get new end points, one junction is added. Q2-A -- C64 footprint
  CP_Radial_D5.0mm_P2.50mm (parity needs the board footprint = the symbol's).
"""
import collections
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
sys.path.insert(0, str(SYNTH / "tools"))
import make_control_orig_sch as mc  # noqa: E402

SRC = mc.SRC
OUT_DIR = mc.OUT
ORIG = OUT_DIR / f"{mc.NAME}.kicad_sch"
KICAD_CLI = mc.KICAD_CLI
SMC = REPO / "mechanical" / "service-manual-check"
VPY = SYNTH.parent / ".venv" / "bin" / "python"
RB_SYM_BEFORE = "6fc8b9136f96c538735088baaf70a18b1d606b9d9e5130923897ffd6b496d878"   # sh101-rb.kicad_sym before C-3b
GROUPS = {"J1": 12, "J11": 7, "J2": 5, "J4": 8, "J5": 9, "J6": 10}
S1_NETS = {
    "/POWER_1C": {("P1", "1", "passive"), ("S1", "2", "passive")},
    "/POWER_1ON": {("P2", "1", "passive"), ("S1", "3", "passive")},
    "/POWER_9V_IN": {("P5", "1", "passive"), ("S1", "5", "passive")},
    "/POWER_9V_ON": {("P6", "1", "passive"), ("S1", "6", "passive")},
    "unconnected-(S1A-A1-Pad1)": {("S1", "1", "passive+no_connect")},
    "unconnected-(S1B-A2-Pad4)": {("S1", "4", "passive+no_connect")},
}
R18_MERGE = {"C3": "C2", "P3_LOWER": "P2_LOWER"}     # sheet pole 3 -> DPDT pole 2 (poles 2 and 3 were in parallel)
NC_NOW = {"J1.1": "P1", "J1.2": "P2", "J1.5": "P5", "J1.6": "P6"}    # NC in the current control (S1 declared out)
EXPLAINED_GONE = {
    ("pin_not_connected", ("Symbol J1 Pin 1 [Pin_1, Passive, Line]",)): "J1 removed; P1 on S1 pole 1 common",
    ("pin_not_connected", ("Symbol J1 Pin 2 [Pin_2, Passive, Line]",)): "J1 removed; P2 on S1 pole 1 ON throw",
    ("pin_not_connected", ("Symbol J1 Pin 5 [Pin_5, Passive, Line]",)): "J1 removed; P5 on S1 poles 2+3 common",
    ("pin_not_connected", ("Symbol J1 Pin 6 [Pin_6, Passive, Line]",)): "J1 removed; P6 on S1 poles 2+3 ON throw",
    ("unconnected_wire_endpoint", ("Horizontal Wire, length 64.77 mm",)): "old P5 wire, now on S1 pole 2 common (pin 5)",
    ("unconnected_wire_endpoint", ("Vertical Wire, length 1.27 mm",)): "old P6 wire, now on S1 pole 2 ON throw (pin 6)",
}
EXPLAINED_NEW = {}
R45_NETS = {("RV15", "1"): "GNDPWR", ("RV18", "1"): "+5V"}                          # in control and in control orig
SHEET_REV = "2a59255"                                   # last commit with the sheet's wiring (+5V / GNDPWR) in sh101-control
R45_PWR = {"#PWR024": ("power:GNDPWR", "469.9 284.48 0"), "#PWR030": ("sh-101:+5V", "585.47 287.02 180")}
R54_MOVE = {("R196", "2"): ("Net-(J6-Pin_3)", "Net-(R197-Pad2)"), ("R197", "1"): ("Net-(J6-Pin_3)", "Net-(R197-Pad2)"),
            ("R197", "2"): ("Net-(R197-Pad2)", "Net-(J6-Pin_3)")}          # pin: (control net, its group in control orig)
R54_RENAME = {"Net-(R197-Pad2)": "Net-(R196-Pad2)"}    # the S6.3 group's automatic name in control orig (R196.2 joins it)
R54_NETS = {"Net-(J6-Pin_3)": {"P85.1", "R190.1", "RV19.3", "R197.2"}, "Net-(R196-Pad2)": {"R196.2", "R197.1", "S6.3"}}
R54_C64 = ("C64", "Capacitor_THT:CP_Radial_D5.0mm_P2.00mm", "Capacitor_THT:CP_Radial_D5.0mm_P2.50mm")


def run(cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    assert r.returncode == 0, f"{cmd}\n{r.stdout}\n{r.stderr}"
    return r


def netlist(sch, out):
    run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", out, sch])
    root = ET.parse(out).getroot()
    nets = {}
    for n in root.find("nets"):
        assert n.get("name") not in nets
        nets[n.get("name")] = frozenset((x.get("ref"), x.get("pin"), x.get("pintype") or "") for x in n)
    comps = {c.get("ref"): (c.findtext("value"), c.findtext("footprint")) for c in root.find("components")}
    return nets, comps


@pytest.fixture(scope="module")
def pads():
    return mc.load_pads()


@pytest.fixture(scope="module")
def nl(tmp_path_factory):
    d = tmp_path_factory.mktemp("nl")
    return netlist(SRC, d / "control.xml"), netlist(ORIG, d / "orig.xml")


# ---------------------------------------------------------------- inputs and project files


def test_wire_pads_are_the_51_ribbon_contacts(pads):
    plist, by_pin = pads
    assert len(plist) == 51 and len({p["roland_no"] for p in plist}) == 51
    assert set(by_pin) == {f"{j}.{k}" for j, n in GROUPS.items() for k in range(1, n + 1)}
    want = set(range(1, 13)) | set(range(42, 49)) | set(range(57, 62)) | set(range(62, 70)) | set(range(74, 83)) \
        | set(range(83, 93))
    assert {p["roland_no"] for p in plist} == want


def test_project_files():
    gen, _ = mc.files()
    for n, b in gen.items():
        have = (OUT_DIR / n).read_bytes()
        if n == f"{mc.NAME}.kicad_pro":                      # Task C4-s2: the published project carries the board's DRC
            d = json.loads(have)                             # exclusions (tools/publish_control_orig.py); the rest is the
            d["board"]["design_settings"]["drc_exclusions"] = []    # generator's byte for byte
            have = (json.dumps(d, indent=2, ensure_ascii=False) + "\n").encode()
        assert have == b, n                                  # generator reproduces every file byte for byte
    # Task 13b-rules: the control board takes the euro .kicad_dru (the synth scan rules are not its own); Task C4-e: + the
    # Roland courtyard rule with the control list of Roland parts (synth's list is not its own)
    euro = mc.class_dru((REPO / "sh101-synth-rb-euro" / "sh101-synth-rb-euro.kicad_dru").read_bytes())   # + the class widths 0.3 / 0.25 (13b-3e)
    part = (b"\n" + mc.CONTROL_RULES_PART.read_bytes()) if mc.CONTROL_RULES_PART.exists() else b""   # Task C4-c2
    assert gen[f"{mc.NAME}.kicad_dru"] == euro + b"\n" + mc.courtyard_rule().encode() + part
    assert b"RB scan gap" not in gen[f"{mc.NAME}.kicad_dru"]
    assert gen[f"{mc.NAME}.kicad_dru"].count(b'(rule "RB Roland courtyards on Roland places"') == 1
    for t in ("fp-lib-table", "sym-lib-table"):
        s = gen[t].decode()
        assert "${KIPRJMOD}/../lib/" in s and "${KIPRJMOD}/../mechanical/roland-copper/synth/lib/sh101-rb." in s
    a = json.loads((SRC.parent / f"{mc.SRC_NAME}.kicad_pro").read_text())
    b = json.loads(gen[f"{mc.NAME}.kicad_pro"])
    rb = json.loads((REPO / "sh101-synth-rb-orig" / "sh101-synth-rb-orig.kicad_pro").read_text())
    assert b["meta"]["filename"] == f"{mc.NAME}.kicad_pro"
    assert b["board"] == rb["board"] and b["net_settings"] == rb["net_settings"]
    for k in a:
        if k not in ("meta", "board", "net_settings"):
            assert a[k] == b[k], k                            # ERC / schematic settings as the current control
    assert (OUT_DIR / "adaptations.md").is_file()
    for n in mc.STALE_LOCAL:                                  # C-3 placeholder library is gone
        assert not (OUT_DIR / n).exists(), n
    for t in ("fp-lib-table", "sym-lib-table"):
        assert f"{mc.NAME}." not in gen[t].decode()


def test_library_files(tmp_path):
    """SW_CK_L202 (written whole) and SW_DPDT_slide (appended; the symbols already in sh101-rb.kicad_sym are untouched)."""
    lib = mc.lib_files()
    for path, b in lib.items():
        assert path.read_bytes() == b, path
    sym = mc.RB_SYM.read_text()
    block = mc.dpdt_symbol(mc.S1_SYM, 1)
    assert sym.count(block) == 1 and sym.count("(symbol \"") == 1 + 2 + 1 + 3    # P_wire (+2 units), SW_DPDT_slide (+3)
    before = sym.replace(block, "")
    assert hashlib.sha256(before.encode()).hexdigest() == RB_SYM_BEFORE        # prior library text byte for byte
    fp = (mc.RB_FP_DIR / f"{mc.S1_FP_NAME}.kicad_mod").read_text()
    pads = dict(re.findall(r'\(pad "(\d)" thru_hole \w+\n\t\t\(at ([-\d.]+ [-\d.]+)\)', fp))
    assert sorted(pads) == ["1", "2", "3", "4", "5", "6"]
    xy = {n: tuple(map(float, v.split())) for n, v in pads.items()}
    # data sheet L202011MS02Q: 2 columns .225 (5.72) apart, 3 rows .181 (4.60) apart, centred on the body
    assert {round(x, 4) for x, _ in xy.values()} == {2.8575, -2.8575}
    assert {round(y, 4) for _, y in xy.values()} == {-4.5974, 0.0, 4.5974}
    assert xy["2"][1] == xy["5"][1] == 0.0 and xy["2"][0] == -xy["5"][0]          # commons in the middle row
    assert xy["3"][1] == xy["6"][1] < 0 < xy["1"][1] == xy["4"][1]                # ON throws 3 / 6 at -y
    assert fp.count("(drill 1.651)") == 6 and fp.count("(size 2.4 2.4)") == 6
    assert "(start -5.4 -9.55)" in fp and "(end 5.4 9.55)" in fp                   # body .425 x .752 on F.Fab
    run([KICAD_CLI, "fp", "export", "svg", "--footprint", mc.S1_FP_NAME, "-o", tmp_path, mc.RB_FP_DIR])  # kicad-cli reads it
    run([KICAD_CLI, "sym", "export", "svg", "--symbol", mc.S1_SYM, "-o", tmp_path, mc.RB_SYM])
    assert (tmp_path / f"{mc.S1_FP_NAME}.svg").is_file()
    assert {f.name for f in tmp_path.glob(f"{mc.S1_SYM}_unit*.svg")} == {f"{mc.S1_SYM}_unit1.svg", f"{mc.S1_SYM}_unit2.svg"}


# ---------------------------------------------------------------- text-level edit


def test_text_level_edit():
    st, ot = SRC.read_text(encoding="utf-8"), ORIG.read_text(encoding="utf-8")
    sr, orr = mc.parse(st), mc.parse(ot)
    keep = []
    for k in sr.kids:
        if k.head == "symbol" and re.fullmatch(r"[JH]\d+", k.prop("Reference") or ""):
            continue
        if k.head == "symbol" and (k.prop("Reference") or "") == R54_C64[0]:
            continue                                          # R54 Q2-A: Footprint field (test_r54_c64_footprint)
        if k.head == "wire" and re.search(r'\(uuid "([^"]+)"\)\n\t\)', st[k.start:k.end])[1] in mc.R54_Q1_WIRES:
            continue                                          # R54 Q1-A: new end points (test_r54_wires)
        if k.head == "lib_symbols":
            keep += [st[s.start:s.end] for s in k.kids]
        else:
            keep.append(st[k.start:k.end])
    kept = set(keep)
    found, added = [], collections.Counter()
    for k in orr.kids:
        for s in (k.kids if k.head == "lib_symbols" else [k]):
            t = ot[s.start:s.end]
            if t in kept:
                found.append(t)
            elif k.head == "lib_symbols":
                added["lib:" + s.atoms[0]] += 1
            elif s.head == "symbol":
                ref = s.prop("Reference")
                added[re.sub(r"\d+$", "#", ref)] += 1
            else:
                added[s.head] += 1
    assert found == keep                                      # all kept, same order, nothing duplicated
    assert added == {"lib:sh101-rb:P_wire": 1, "lib:sh101-rb:SW_DPDT_slide": 1, "P#": 51, "CMH#": 18,
                     "S#": 2, "global_label": 40, "label": 6, "wire": 2 + 6, "no_connect": 2,
                     "junction": 1, "C#": 1}                  # R54: 6 wires with new ends, 1 junction, C64
    assert ot[:sr.kids[1].start] == st[:sr.kids[1].start]     # header and tail byte for byte
    assert ot[orr.kids[-2].start:] == st[sr.kids[-2].start:]
    assert not re.search(r'\(reference "[JH]\d+"\)', ot)


def test_r45_power_symbols():
    """R45: #PWR024 (on RV15.1) is now GNDPWR, #PWR030 (on RV18.1) is now +5V; each sits where it was, as the other one
    was drawn (rotation, fields), with its own uuid and reference; it replaces its old block at the same place.  Control
    (since 16 Dec 2026) and control orig carry the same two blocks."""
    st = subprocess.run(["git", "show", f"{SHEET_REV}:{SRC.relative_to(REPO)}"], cwd=REPO, check=True,
                        capture_output=True).stdout.decode("utf-8")
    ot, now = ORIG.read_text(encoding="utf-8"), SRC.read_text(encoding="utf-8")
    sb = {k.prop("Reference"): k for k in mc.parse(st).kids if k.head == "symbol" and k.prop("Reference") in R45_PWR}
    ob = {k.prop("Reference"): k for k in mc.parse(ot).kids if k.head == "symbol" and k.prop("Reference") in R45_PWR}
    assert set(sb) == set(ob) == set(R45_PWR)
    for ref, (lib_id, at) in R45_PWR.items():
        a, b = st[sb[ref].start:sb[ref].end], ot[ob[ref].start:ob[ref].end]
        assert f'(lib_id "{lib_id}")' in b and f"\t\t(at {at})" in b and f'(lib_id "{lib_id}")' not in a
        assert re.search(r"\t\t\(at ([-\d.]+ [-\d.]+) ", a)[1] == re.search(r"\t\t\(at ([-\d.]+ [-\d.]+) ", b)[1]
        for pat in (r'\n\t\t\(uuid "[^"]+"\)', r'\(pin "1"\n\t\t\t\(uuid "[^"]+"\)', r'\(reference "[^"]+"\)'):
            assert re.findall(pat, a) == re.findall(pat, b), (ref, pat)
        assert now.count(b) == 1, ref


def test_r45_generator_takes_either_source():
    """The generator gives the same schematic from the corrected control and from the one with the sheet's wiring; a
    source with only one of the two symbols corrected is refused."""
    now = SRC.read_text(encoding="utf-8")
    old = subprocess.run(["git", "show", f"{SHEET_REV}:{SRC.relative_to(REPO)}"], cwd=REPO, check=True,
                         capture_output=True).stdout.decode("utf-8")
    want = ORIG.read_text(encoding="utf-8")
    assert old != now and mc.build(now)[0] == mc.build(old)[0] == want
    root = mc.parse(now)
    assert mc.r45_edits(now, root) == [] and len(mc.r45_edits(old, mc.parse(old))) == 2
    k = next(k for k in root.kids if k.head == "symbol" and k.prop("Reference") == "#PWR024")
    o = next(k for k in mc.parse(old).kids if k.head == "symbol" and k.prop("Reference") == "#PWR024")
    half = now[:k.start] + old[o.start:o.end] + now[k.end:]
    with pytest.raises(AssertionError, match="only one"):
        mc.r45_edits(half, mc.parse(half))


def test_r45_pot_ends(nl):
    """R45: RV15.1 on GNDPWR, RV18.1 on +5V; the wipers and the other ends stay: RV15.2 J4-Pin_4, RV15.3 Net-(RV15-Pad3)
    (-> SW5.3), RV18.2 J5-Pin_3, RV18.3 J5-Pin_2; the same in control (since 16 Dec 2026)."""
    (cn, _), (on, _) = nl
    where = lambda nets: {(r, p): n for n, nodes in nets.items() for r, p, _t in nodes if r in ("RV15", "RV18")}  # noqa: E731
    c, o = where(cn), where(on)
    for pin, net in R45_NETS.items():
        assert c[pin] == o[pin] == net, (pin, c[pin], o[pin])
    for pin in (("RV15", "2"), ("RV15", "3"), ("RV18", "2"), ("RV18", "3")):
        assert c[pin] == o[pin], pin
    assert o[("RV15", "3")] == "Net-(RV15-Pad3)" and ("SW5", "3") in {(r, p) for r, p, _ in on["Net-(RV15-Pad3)"]}
    assert (o[("RV15", "2")], o[("RV18", "2")], o[("RV18", "3")]) == ("Net-(J4-Pin_4)", "Net-(J5-Pin_3)", "Net-(J5-Pin_2)")


def _wires(text):
    return {re.search(r'\(uuid "([^"]+)"\)\n\t\)', text[k.start:k.end])[1]:
            [tuple(map(float, m)) for m in re.findall(r"\(xy ([-\d.]+) ([-\d.]+)\)", text[k.start:k.end])]
            for k in mc.parse(text).kids if k.head == "wire"}


def test_r54_wires():
    """R54 Q1-A: the six wires at R196 / R197 / S6 have their new end points and their own uuids (nothing else in the block
    changes); one junction at (681.99, 275.59) (R197.2 + the west and the east bus); none at the crossing (676.91, 264.16)
    of the S6.3 link and the west bus; the R196.2 / R197.1 junction (681.99, 264.16) stays."""
    st, ot = SRC.read_text(encoding="utf-8"), ORIG.read_text(encoding="utf-8")
    sw, ow = _wires(st), _wires(ot)
    assert set(sw) <= set(ow) and len(ow) == len(sw) + 2 and len(mc.R54_Q1_WIRES) == 6     # + the two S1 wires (C-3b)
    for u, (old, new) in mc.R54_Q1_WIRES.items():
        assert sw[u] == list(old) and ow[u] == list(new), u
    assert {u for u in sw if sw[u] != ow[u]} == set(mc.R54_Q1_WIRES)
    j = lambda t: {tuple(map(float, re.search(r"\(at ([-\d.]+) ([-\d.]+)\)", t[k.start:k.end]).groups()))  # noqa: E731
                   for k in mc.parse(t).kids if k.head == "junction"}
    assert j(ot) - j(st) == {(681.99, 275.59)} and j(st) <= j(ot)
    assert (681.99, 264.16) in j(ot) and (676.91, 264.16) not in j(ot)
    ends = [p for w in ow.values() for p in w]
    assert ends.count((681.99, 275.59)) == 3 and ends.count((681.99, 264.16)) == 3 and (676.91, 264.16) not in ends


def test_r54_c64_footprint():
    """R54 Q2-A: C64 has the footprint CP_Radial_D5.0mm_P2.50mm in control orig (Rev-A: P2.00); only that field changes."""
    st, ot = SRC.read_text(encoding="utf-8"), ORIG.read_text(encoding="utf-8")
    blk = lambda t: next(t[k.start:k.end] for k in mc.parse(t).kids    # noqa: E731
                         if k.head == "symbol" and k.prop("Reference") == R54_C64[0])
    a, b = blk(st), blk(ot)
    assert f'(property "Footprint" "{R54_C64[1]}"' in a and f'(property "Footprint" "{R54_C64[2]}"' in b
    assert a.replace(R54_C64[1], R54_C64[2]) == b


def test_r54_nets(nl):
    """R54 Q1-A: control orig J6-Pin_3 = {P85, R190.1, RV19.3, R197.2}, Net-(R196-Pad2) = {R196.2, R197.1, S6.3}; Rev-A
    control keeps the sheet (R196.2 / R197.1 on J6-Pin_3 with J6.3, R197.2 / S6.3 on Net-(R197-Pad2))."""
    (cn, _), (on, _) = nl
    pins = lambda nets, n: {f"{r}.{p}" for r, p, _t in nets[n]}     # noqa: E731
    for n, want in R54_NETS.items():
        assert pins(on, n) == want, n
    assert "Net-(R197-Pad2)" not in on
    assert pins(cn, "Net-(J6-Pin_3)") == {"J6.3", "R190.1", "RV19.3", "R196.2", "R197.1"}
    assert pins(cn, "Net-(R197-Pad2)") == {"R197.2", "S6.3"} and "Net-(R196-Pad2)" not in cn


# ---------------------------------------------------------------- netlist


def to_orig(nodes, by_pin):
    return frozenset((f"P{by_pin[f'{r}.{p}']['roland_no']}", "1", t) if f"{r}.{p}" in by_pin else (r, p, t)
                     for r, p, t in nodes)


def test_netlist_equal_except_pads_and_s1(nl, pads):
    (cn, cc), (on, oc) = nl
    _, by_pin = pads
    mapped = {}
    for name, nodes in cn.items():
        m = re.fullmatch(r"unconnected-\((J1)-Pin_(\d+)-Pad\d+\)", name)
        if m and f"J1.{m[2]}" in NC_NOW:
            continue                                           # P1/P2/P5/P6: now on S1
        mapped[name] = to_orig(nodes, by_pin)
    mapped.update({k: frozenset(v) for k, v in S1_NETS.items()})
    old = {n: set(v) for n, v in mapped.items()}
    for (r, p), (src, dst) in R54_MOVE.items():               # R54 Q1-A: only R196.2, R197.1, R197.2 change group
        node = next(x for x in old[src] if x[:2] == (r, p))
        mapped[src] = mapped[src] - {node}
        mapped[dst] = mapped[dst] | {node}
    for a, b in R54_RENAME.items():                            # the S6.3 group is named after R196.2 now
        mapped[b] = mapped.pop(a)
    assert mapped == on                                        # same nets, same pins, same names; + S1; R54
    assert len(on) == len(cn) + 2
    rm = {r for r in cc if re.fullmatch(r"[JH]\d+", r)}
    add = {r for r in oc if re.fullmatch(r"P\d+|CMH\d+|S1", r)}
    assert rm == set(GROUPS) | {f"H{i}" for i in range(1, 8)}
    assert add == {f"P{p['roland_no']}" for p in pads[0]} | {f"CMH{i}" for i in range(1, 19)} | {"S1"}
    assert cc[R54_C64[0]][1] == R54_C64[1] and oc[R54_C64[0]] == (cc[R54_C64[0]][0], R54_C64[2])      # R54 Q2-A
    cc = dict(cc, **{R54_C64[0]: oc[R54_C64[0]]})
    assert {r: v for r, v in cc.items() if r not in rm} == {r: v for r, v in oc.items() if r not in add}
    assert all(oc[f"P{p['roland_no']}"] == ("P_wire", "sh101-rb:P_wire") for p in pads[0])
    assert all(oc[f"CMH{i}"] == ("MountingHole", "MountingHole:MountingHole_3.2mm_M3") for i in range(1, 19))
    assert oc["S1"] == (mc.S1_VALUE, mc.S1_FP)


def test_each_pad_on_its_control_pin_net(nl, pads):
    (cn, _), (on, _) = nl
    plist, _ = pads
    cur = {f"{r}.{p}": n for n, nodes in cn.items() for r, p, _t in nodes}
    where = collections.defaultdict(list)
    for n, nodes in on.items():
        for r, p, _t in nodes:
            where[f"{r}.{p}"].append(n)
    for p in plist:
        ref = f"P{p['roland_no']}.1"
        assert len(where[ref]) == 1, ref                       # 0 duplicates
        n = where[ref][0]
        assert len(on[n]) >= 2, ref                            # 0 dangling
        if p["control_pin"] in NC_NOW:
            assert n in S1_NETS and cur[p["control_pin"]].startswith("unconnected-"), (ref, n)
        else:
            assert n == cur[p["control_pin"]], (ref, n, cur[p["control_pin"]])


def test_s1_on_the_sheet():
    """scan/region_A.json: pole 1 common P1 / lower throw P2; poles 2, 3 commons P5 / lower throws P6; upper throws NC.
    DPDT (R18): sheet pole 3 is merged into pole 2 -- C3 -> C2 (pin 5), P3_LOWER -> P2_LOWER (pin 6)."""
    a = json.loads((SMC / "scan" / "region_A.json").read_text())
    nets = {n["name"]: set(n["pins"]) for n in a["nets"] if n["name"] in ("P1", "P2", "P5", "P6")}
    assert nets == {"P1": {"S1.C1", "P1"}, "P2": {"S1.P1_LOWER", "P2"}, "P5": {"S1.C2", "S1.C3", "P5"},
                    "P6": {"S1.P2_LOWER", "S1.P3_LOWER", "P6"}}
    role = {"C1": "2", "P1_LOWER": "3", "C2": "5", "P2_LOWER": "6"}
    for name, members in nets.items():
        label = mc.NET_LABELS[name]
        want = {("S1", role[R18_MERGE.get(m.split(".")[1], m.split(".")[1])], "passive") for m in members
                if m.startswith("S1.")} | {(name, "1", "passive")}
        assert S1_NETS["/" + label] == want
    nc = {p for n in a["nets"] if n["name"] == "NC" for p in n["pins"] if p.startswith("S1.")}
    assert nc == {"S1.P1_UPPER", "S1.P2_UPPER"}                  # OFF throws 1 and 4: no-connect, as on the sheet
    assert S1_NETS["unconnected-(S1A-A1-Pad1)"] and S1_NETS["unconnected-(S1B-A2-Pad4)"]


# ---------------------------------------------------------------- ERC


def erc(sch, out):
    run([KICAD_CLI, "sch", "erc", "--format", "json", "--severity-all", "-o", out, sch])
    c = collections.Counter()
    for s in json.loads(pathlib.Path(out).read_text())["sheets"]:
        for v in s["violations"]:
            c[(v["type"], tuple(sorted(i["description"] for i in v["items"])))] += 1
    return c


def test_erc_not_worse_than_control(tmp_path):
    a = erc(SRC, tmp_path / "erc-control.json")
    b = erc(ORIG, tmp_path / "erc-orig.json")
    assert sum(a.values()) > 0
    assert set(a - b) == set(EXPLAINED_GONE), a - b
    assert set(b - a) == set(EXPLAINED_NEW), b - a


# ---------------------------------------------------------------- compare.py (page 9)


def test_compare_same_differences_as_control(tmp_path, pads):
    _, by_pin = pads
    guard = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (SMC / "cmp" / "compare.py", SMC / "cmp" / "diff.json")}
    env = dict(os.environ, PYTHONHASHSEED="0")      # compare.py assigns ambiguous switch roles in set order
    out = {}
    for v, sch in (("current", SRC), ("orig", ORIG)):
        run([VPY, SMC / "cmp" / "compare_orig.py", "--contacts", v, "--sch", sch,
             "--netlist-out", tmp_path / f"{v}.json", "--output", tmp_path / f"diff-{v}.json"], env=env)
        out[v] = json.loads((tmp_path / f"diff-{v}.json").read_text())
    pm = {rp: f"P{p['roland_no']}.1" for rp, p in by_pin.items()}

    def tr(x):
        if isinstance(x, str):
            return re.sub(r"\bJ\d+\.\d+\b", lambda m: pm.get(m.group(), m.group()), x)
        if isinstance(x, list):
            return [tr(i) for i in x]
        if isinstance(x, dict):
            return {tr(k): tr(v) for k, v in x.items()}
        return x
    c, o = tr(out["current"]), out["orig"]
    assert set(c) == set(o)
    assert [d["id"] for d in c["decisions"]] == ["R45"] and [d["id"] for d in o["decisions"]] == ["R18", "R45", "R54-Q1"]
    assert o["decisions"][0]["merge"] == {"S1." + k: "S1." + v for k, v in R18_MERGE.items()}
    assert {(m["pin"], m["from"], m["to"]) for m in o["decisions"][1]["move"]} == {
        ("VR15.END_BOTTOM", "+5V", "GND"), ("VR18.END_BOTTOM", "GND", "+5V")}             # R45, as RV15.1 / RV18.1
    assert [(m["region"], m["pin"], m["from"], m.get("to_with"), m.get("to", "-")) for m in o["decisions"][2]["move"]] == [
        ("region_C", "R196", "ENV", "S6.ENV", "-"), ("region_B", "R196", "ENV", None, None)]   # R54-Q1: R196.2 off ENV
    for k in c:
        if k not in ("missing_parts", "extra_parts", "values", "decisions"):
            assert c[k] == o[k], k
    assert len(o["split"]) == 2 and o["merged"] == [] and o["unmatched_scan"] == []
    assert set(c["missing_parts"]) - set(o["missing_parts"]) == {"S1"}      # S1 found now
    assert set(o["missing_parts"]) <= set(c["missing_parts"])
    assert {"J7", "J8"} <= set(o["missing_parts"])                          # SW board: declared out, as now
    assert set(o["extra_parts"]) - set(c["extra_parts"]) == {f"P{p['roland_no']}" for p in pads[0]} | \
        {f"CMH{i}" for i in range(1, 19)}
    assert {tuple(v) for v in o["values"]} - {tuple(v) for v in c["values"]} == {("S1", "", mc.S1_VALUE)}
    assert o["kicad_pins_not_in_scan"] == []
    for p, h in guard.items():                                                # compare.py, cmp/diff.json untouched
        assert hashlib.sha256(p.read_bytes()).hexdigest() == h, p
