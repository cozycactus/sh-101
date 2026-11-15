"""Task 2a: project `euro` (sh101-synth-rb-euro/), design rules, Rev-A data export.

Step 1: ERC of the new project == ERC of Rev-A (same set of violations); netlists equal as sets of nets with pin assignments.
Step 2: .kicad_dru + net classes are read by `kicad-cli pcb drc` and catch each of the four rules (+ the track-width set).
Step 3: tools/export_reva.py reads Rev-A from the tag and writes reva.json with the expected counts.

Rev-A is always taken from the git tag (git archive), never from the working tree.
"""
import collections
import json
import pathlib
import subprocess
import xml.etree.ElementTree as ET

import pytest

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
EURO = REPO / "sh101-synth-rb-euro"
EURO_NAME = "sh101-synth-rb-euro"
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
KPY = "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"


def run(cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    assert r.returncode == 0, f"{cmd}\n{r.stdout}\n{r.stderr}"
    return r


@pytest.fixture(scope="module")
def reva(tmp_path_factory):
    """Rev-A project extracted from the tag into a temp dir."""
    d = tmp_path_factory.mktemp("reva")
    arc = subprocess.run(["git", "-C", str(REPO), "archive", "Rev-A"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(d)], input=arc, check=True)
    return d


# ---------------------------------------------------------------- step 1: ERC and netlist

def erc_set(sch, out):
    run([KICAD_CLI, "sch", "erc", "--format", "json", "--severity-all", "-o", out, sch])
    d = json.loads(pathlib.Path(out).read_text())
    viol = collections.Counter()
    for sheet in d["sheets"]:
        for v in sheet["violations"]:
            items = tuple(sorted((i["description"], round(i["pos"]["x"], 4), round(i["pos"]["y"], 4), i.get("uuid", ""))
                                 for i in v["items"]))
            viol[(sheet["path"], v["type"], v["severity"], v["description"], items)] += 1
    return viol


def netlist(sch, out):
    run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", out, sch])
    root = ET.parse(out).getroot()
    nets = {}
    for n in root.find("nets"):
        nodes = frozenset((x.get("ref"), x.get("pin"), x.get("pinfunction") or "", x.get("pintype") or "") for x in n)
        assert n.get("name") not in nets
        nets[n.get("name")] = nodes
    comps = {c.get("ref"): (c.findtext("value"), c.findtext("footprint")) for c in root.find("components")}
    return nets, comps


def test_project_files_present():
    for ext in ("kicad_pro", "kicad_sch", "kicad_dru"):
        assert (EURO / f"{EURO_NAME}.{ext}").is_file()
    assert "${KIPRJMOD}/../lib/footprints/sh-101.pretty" in (EURO / "fp-lib-table").read_text()
    assert "${KIPRJMOD}/../lib/symbols/sh-101.kicad_sym" in (EURO / "sym-lib-table").read_text()
    pro = json.loads((EURO / f"{EURO_NAME}.kicad_pro").read_text())
    assert pro["meta"]["filename"] == f"{EURO_NAME}.kicad_pro"


def test_schematic_is_the_tag_byte_for_byte():
    tag = subprocess.run(["git", "-C", str(REPO), "show", "Rev-A:sh-101.kicad_sch"], capture_output=True, check=True).stdout
    assert (EURO / f"{EURO_NAME}.kicad_sch").read_bytes() == tag


def test_erc_same_set_as_reva(reva, tmp_path):
    a = erc_set(reva / "sh-101.kicad_sch", tmp_path / "erc-reva.json")
    b = erc_set(EURO / f"{EURO_NAME}.kicad_sch", tmp_path / "erc-euro.json")
    assert sum(a.values()) > 0          # Rev-A has known ERC violations; an empty report would mean ERC did not run
    assert a == b, f"only Rev-A: {a - b}\nonly euro: {b - a}"


def test_netlist_equal_to_reva(reva, tmp_path):
    na, ca = netlist(reva / "sh-101.kicad_sch", tmp_path / "reva.xml")
    nb, cb = netlist(EURO / f"{EURO_NAME}.kicad_sch", tmp_path / "euro.xml")
    assert len(na) > 100 and len(ca) > 300
    assert set(na) == set(nb)
    assert set(na.values()) == set(nb.values())
    assert na == nb
    assert ca == cb


# ---------------------------------------------------------------- step 2: design rules

RULE_TYPES = {"clearance", "track_width", "annular_width", "copper_edge_clearance"}


@pytest.fixture(scope="module")
def drc_reports():
    """Bad board (one violation of each rule) and good board (just inside each limit), project rules copied next to each."""
    out = {}
    for kind in ("bad", "good"):
        d = SYNTH / "work" / "rules-test" / kind
        run([KPY, SYNTH / "tools" / "make_rules_board.py", "--kind", kind, "--out-dir", d, "--project", EURO])
        rep = d / "drc.json"
        run([KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "-o", rep, d / f"rules-{kind}.kicad_pcb"])
        out[kind] = json.loads(rep.read_text())
    return out


def by_type(rep):
    c = collections.defaultdict(list)
    for v in rep["violations"]:
        c[v["type"]].append(v)
    return c


@pytest.mark.parametrize("vtype", sorted(RULE_TYPES))
def test_drc_catches_each_rule(drc_reports, vtype):
    bad = by_type(drc_reports["bad"])
    assert vtype in bad, f"{vtype} not reported; got {sorted(bad)}"
    # the violation must come from our rule (rule name in the description), not from a KiCad default
    assert any("RB " in v["description"] or "netclass" in v["description"].lower() or "board setup" in v["description"].lower()
               for v in bad[vtype]), [v["description"] for v in bad[vtype]]


def test_drc_width_set(drc_reports):
    bad = by_type(drc_reports["bad"])
    hits = [v for v in bad.get("assertion_failure", []) if "RB track width set" in v["description"]]
    # track 0.28 mm (also under the minimum), track 0.45 mm and arc 0.7 mm (above the minimum, not in the set)
    assert len(hits) == 3, [v["description"] for vs in bad.values() for v in vs]


def test_drc_good_board_is_clean(drc_reports):
    """Limits are the plan's (0.2 / 0.3 / 0.15 / 0.3), not Rev-A's (0.3 clearance, 0.5 edge): just-inside copper passes."""
    good = by_type(drc_reports["good"])
    for vtype in RULE_TYPES | {"assertion_failure"}:
        assert vtype not in good, (vtype, [v["description"] for v in good[vtype]])


def test_netclasses_follow_rules():
    pro = json.loads((EURO / f"{EURO_NAME}.kicad_pro").read_text())
    widths = {0.4, 0.5, 0.6, 0.8, 1.0, 1.27, 1.5, 2.0}
    for nc in pro["net_settings"]["classes"]:
        assert nc["clearance"] >= 0.2
        assert nc["track_width"] in widths
    r = pro["board"]["design_settings"]["rules"]
    assert r["min_clearance"] == 0.2 and r["min_track_width"] == 0.3
    assert r["min_via_annular_width"] == 0.15 and r["min_copper_edge_clearance"] == 0.3
    assert set(pro["board"]["design_settings"]["track_widths"][1:]) == widths


# ---------------------------------------------------------------- step 3: Rev-A export

@pytest.fixture(scope="module")
def reva_json(tmp_path_factory):
    out = tmp_path_factory.mktemp("export") / "reva.json"
    run([KPY, SYNTH / "tools" / "export_reva.py", "--out", out])
    return json.loads(out.read_text())


def test_reva_counts(reva_json):
    d = reva_json
    assert d["frame"] == "euro_mm"
    assert len(d["parts"]) == 334
    assert len({p["ref"] for p in d["parts"]}) == 334
    pref = collections.Counter(p["ref"].rstrip("0123456789") for p in d["parts"])
    assert pref == {"R": 162, "C": 58, "Q": 35, "D": 30, "U": 16, "J": 15, "RV": 8, "H": 7, "Y": 1, "TH": 1, "JP": 1}
    assert len(d["holes"]) == 7 and {h["ref"] for h in d["holes"]} == {f"H{i}" for i in range(1, 8)}
    assert len(d["connectors"]) == 15
    assert len(d["unnamed_pads"]) == 252
    groups = collections.Counter(u["group"] for u in d["unnamed_pads"])
    assert groups == {"protoboard": 156, "other": 96}


def test_reva_outline(reva_json):
    # plan values are rounded to 0.1 mm from KiCad's stroke bbox (edge line 0.05 mm): tolerance 0.05 + 0.025
    x0, y0, x1, y1 = reva_json["outline"]["bbox"]
    assert x0 == pytest.approx(14.0, abs=0.075) and x1 == pytest.approx(523.8, abs=0.075)
    assert y0 == pytest.approx(171.1, abs=0.075) and y1 == pytest.approx(268.2, abs=0.075)
    assert x1 - x0 == pytest.approx(509.8, abs=1e-6) and y1 - y0 == pytest.approx(97.0, abs=1e-6)


def test_reva_interboard_connectors(reva_json):
    """Six inter-board connectors on side B, 51 contacts in all (tools/check_fit.py of the control board)."""
    inter = [c for c in reva_json["connectors"] if c["interboard"]]
    assert sorted(c["ref"] for c in inter) == sorted(["J15", "J11", "J5", "J3", "J2", "J1"])
    assert all(c["side"] == "B" for c in inter)
    assert sum(c["pins"] for c in inter) == 51


def test_reva_part_fields(reva_json):
    keys = {"ref", "value", "fpid", "x", "y", "rot", "side", "pads"}
    pad_keys = {"num", "x", "y", "net", "drill", "size"}
    for p in reva_json["parts"]:
        assert keys <= set(p)
        assert p["side"] in ("F", "B")
        assert -180 < p["rot"] <= 180
        for q in p["pads"]:
            assert pad_keys <= set(q)
    h = {h["ref"]: h for h in reva_json["holes"]}
    assert all(v["d"] > 2.0 for v in h.values())
    # the protoboard is the grid on the left of the board
    proto = [u for u in reva_json["unnamed_pads"] if u["group"] == "protoboard"]
    assert max(u["x"] for u in proto) < 60 and all(u["net"] == "" for u in proto)
