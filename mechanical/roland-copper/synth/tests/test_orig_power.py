"""Task 6b-2: power corner of schematic `orig` (tools/make_orig_power.py, data/power-orig.json).

- text-level edit: file = add_power(stage 1), stage 1 = make_orig_sch.build(euro, renamed); only insertions;
- netlist: every pin of the 45 new parts on its intended net; existing nets touched: only +9V, GNDPWR, /+18V MAXIMUM,
  /-18V MAXIMUM (and only by new pins); all other Rev-A nets are checked unchanged by test_orig_schematic.py;
- ERC: nothing new (orig with the block = euro minus J6.109, as in 6b);
- compare_orig.py: full result = stage-1 result + only items made of new parts (the +9V merge C01 gains D201.2);
- off-board part D207 (1N5819 on the legs of C39, user 16 Dec 2026): in the schematic and the BOM, (on_board no), outside the
  locked board netlist and outside every list of placed parts;
- design numbers (calc) inside the limits of the brief; data/netlists.lock matches the file;
- after audit 6c: input protection by the eFuse U204 (OVP below 16 V = LT3471 VIN abs. max, above the 13 V operating input),
  divider tolerances in the raw-rail ranges, Cuk peak with both inductor ripples, no skipping 6-13 V, variants.json = schematic.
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
import make_orig_power as mp  # noqa: E402
import make_orig_sch as mo  # noqa: E402

KICAD_CLI = mo.KICAD_CLI
SMC = REPO / "mechanical" / "service-manual-check" / "synth"
VPY = SYNTH.parent / ".venv" / "bin" / "python"
TOUCHED = {"+9V", "GNDPWR", "/+18V MAXIMUM", "/-18V MAXIMUM", "-5V"}                # -5V: only the off-board D207
NEW_ON_TOUCHED = {
    "/+18V MAXIMUM": {"U202.1", "C213.1", "C214.1", "R210.1", "D204.1"},
    "/-18V MAXIMUM": {"U203.1", "C217.1", "C218.1", "R212.1", "D205.2"},
    "+9V": {"F201.1"},
    "-5V": {"D207.2"},
}
REVA_ON_RAILS = {"/+18V MAXIMUM": {"C1.1", "Q3.2", "U1.8"}, "/-18V MAXIMUM": {"C8.2", "U2.4"}}


def run(cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    assert r.returncode == 0, f"{cmd}\n{r.stdout}\n{r.stderr}"
    return r


@pytest.fixture(scope="module")
def xml(tmp_path_factory):
    out = tmp_path_factory.mktemp("pw") / "orig.xml"
    run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", out, mp.ORIG])
    return out


@pytest.fixture(scope="module")
def nets(xml):
    root = ET.parse(xml).getroot()
    n = {x.get("name"): {f"{p.get('ref')}.{p.get('pin')}" for p in x} for x in root.find("nets")}
    comps = {c.get("ref"): (c.findtext("value"), c.findtext("footprint")) for c in root.find("components")}
    return n, comps


def is_new(rp):
    return rp.split(".")[0] in mp.REFS + mp.OFF


# ---------------------------------------------------------------- files, text


def test_files_and_refs():
    d = mp.design()
    assert d["choice"] == {"recommended": "A", "fallback": "B"}
    assert len(mp.REFS) == 52 and set(mp.REFS) == set(d["parts"])
    st = (mp.ORIG_DIR / "sym-lib-table").read_text()
    assert st == mp.SYM_LIB and "sh101-rb-power.kicad_sym" in st and mp.POWER_LIB.is_file()
    # designators do not clash with Rev-A (= euro) nor with the removed Roland T1 block (R1, R8, R9, C5, C6, D1-D3, D5)
    euro = mo.parse(mp.EURO.read_text(encoding="utf-8"))
    reva = {k.prop("Reference") for k in euro.kids if k.head == "symbol"}
    assert not set(mp.REFS) & reva
    assert not set(mp.REFS) & {"R1", "R8", "R9", "C5", "C6", "D1", "D2", "D3", "D5", "T1", "TR1", "TR2"}
    assert "D201" not in mp.REFS                      # series Schottky replaced by the eFuse (reverse polarity -60 V)


def test_text_insert_only():
    final = mp.ORIG.read_text(encoding="utf-8")
    s1 = mp.stage1()
    assert mp.strip_power(final) == s1
    assert mp.add_power(s1) == final
    ch, _ = mp.chunks(s1)
    assert len(final) - len(s1) == sum(len(v) for v in ch.values())
    # every inserted object has a new uuid
    new_uuids = re.findall(r'\(uuid "([0-9a-f-]+)"\)', "".join(v for k, v in ch.items() if k != "lib"))
    assert len(new_uuids) == len(set(new_uuids)) and not any(u in s1 for u in new_uuids)
    # power symbols #PWR/#FLG are new references too
    refs = re.findall(r'\(reference "(#(?:PWR|FLG)\d+)"\)', s1)
    new_refs = re.findall(r'\(reference "(#(?:PWR|FLG)\d+)"\)', ch["symbol"])
    assert new_refs and not set(new_refs) & set(refs) and len(new_refs) == len(set(new_refs))


def test_drawing_area():
    """The block is drawn in x 14-122, y 283-536 mm on the 1.27 mm grid, and no old wire, junction, label or symbol anchor of
    the sheet lies on a new wire or within 2.54 mm of a new pin (no accidental connection, no overlap of anchors)."""
    _, D = mp.chunks("")
    pins = [p for ps in D.pins.values() for p in ps.values()]
    segs = []
    for w in D.wires:
        xy = [tuple(map(float, m)) for m in re.findall(r"\(xy ([-\d.]+) ([-\d.]+)\)", w)]
        segs.append(xy)
    for x, y in pins + [p for s in segs for p in s]:
        assert 14 <= x <= 122 and 283 <= y <= 536, (x, y)
        assert abs(x / 1.27 - round(x / 1.27)) < 1e-3 and abs(y / 1.27 - round(y / 1.27)) < 1e-3, (x, y)

    def near(x, y):
        if any(abs(x - px) < 2.54 and abs(y - py) < 2.54 for px, py in pins):
            return True
        for (x1, y1), (x2, y2) in segs:
            if min(x1, x2) - 0.01 <= x <= max(x1, x2) + 0.01 and min(y1, y2) - 0.01 <= y <= max(y1, y2) + 0.01:
                return True
        return False
    s1 = mo.parse(mp.stage1())
    for k in s1.kids:
        if k.head in ("wire", "junction", "label", "global_label", "no_connect", "symbol"):
            xy = [(float(p.atoms[0]), float(p.atoms[1])) for p in (k.find("pts").kids if k.head == "wire" else [k.find("at")])]
            assert not any(near(x, y) for x, y in xy), (k.head, k.prop("Reference") if k.head == "symbol" else "", xy)


# ---------------------------------------------------------------- netlist


def test_block_nets(nets):
    n, comps = nets
    where = {p: name for name, ps in n.items() for p in ps}
    exp, labelled = mp.expected()
    groups = collections.defaultdict(set)
    for (ref, pin), g in exp.items():
        groups[g].add(f"{ref}.{pin}")
    assert set(f"{r}.{p}" for r, p in exp) == {p for p in where if is_new(p)}     # all pins of the new parts, no others
    for g, pins in groups.items():
        names = {where[p] for p in pins}
        if g == "NC":                                   # NC/DNC of the LDOs: one unconnected net per pin
            assert all(x.startswith("unconnected-") for x in names) and len(names) == len(pins)
            continue
        assert len(names) == 1, (g, names)
        name = names.pop()
        want = mp.net_name(g, labelled)
        assert name == want if want else name.startswith("Net-("), (g, name, want)
        assert {p for p in n[name] if is_new(p)} == pins, g
        if name not in TOUCHED:
            assert n[name] == pins, (g, n[name] - pins)  # internal nets hold new pins only
    touched = {name for name, ps in n.items() if any(is_new(p) for p in ps) and any(not is_new(p) for p in ps)}
    assert touched == TOUCHED
    for rail, new in NEW_ON_TOUCHED.items():
        assert {p for p in n[rail] if is_new(p)} == new
    for rail, old in REVA_ON_RAILS.items():
        assert {p for p in n[rail] if not is_new(p)} == old       # the raw rails keep exactly their Rev-A pins
    parts = mp.design()["parts"]
    for r in mp.REFS:
        assert comps[r] == (parts[r]["value"], parts[r]["fp"]), r


def test_off_board_diode(nets, xml):
    """D207: K on GND, A on -5V, the same two nets as the legs of C39 it is soldered to; not on the board, not in the board
    netlist; every other symbol of the sheet stays on the board."""
    n, comps = nets
    assert mp.OFF == ["D207"] and not set(mp.OFF) & set(mp.REFS)
    where = {p: name for name, ps in n.items() for p in ps}
    assert (where["D207.1"], where["D207.2"]) == ("GNDPWR", "-5V") == (where["C39.1"], where["C39.2"])
    assert comps["D207"][0] == "1N5819" and not comps["D207"][1]
    sch = mp.ORIG.read_text(encoding="utf-8")
    assert sch.count("(on_board no)") == 1
    blk = next(k for k in mo.parse(sch).kids if k.head == "symbol" and k.prop("Reference") == "D207")
    assert blk.find("on_board").atoms == ["no"] and blk.find("in_bom").atoms == ["yes"]
    canon = mp.canonical_netlist(xml)
    assert "D207" not in canon["parts"] and set(canon["parts"]) == set(comps) - set(mp.OFF)
    assert not [p for ps in canon["nets"].values() for p in ps if p.startswith("D207.")]
    assert set(canon["nets"]) == set(n)
    from sc import winboard as W
    assert set(W.read_symbols()) == set(canon["parts"])
    assert json.loads(mp.LOCK.read_text())["orig"]["off_board"] == {"D207": {"1": "GNDPWR", "2": "-5V"}}


def without_part(src, dst, ref):
    """An export of the same schematic without one part (as an export made before the part was drawn)."""
    root = ET.parse(src).getroot()
    comps = root.find("components")
    comps.remove(next(c for c in comps if c.get("ref") == ref))
    for n in root.find("nets"):
        for x in [x for x in n if x.get("ref") == ref]:
            n.remove(x)
    ET.ElementTree(root).write(dst)
    return dst


def test_old_export_is_refused(xml, tmp_path, monkeypatch):
    """An export without D207 has the same board netlist: the lock writer and the publisher must still refuse it."""
    import publish_synth_orig as P
    lock = json.loads(mp.LOCK.read_text())["orig"]
    old = without_part(xml, tmp_path / "old.xml", "D207")
    assert mp.canonical_netlist(old) == mp.canonical_netlist(xml)
    live = mp.LOCK.read_bytes()
    monkeypatch.setattr(mp, "LOCK", tmp_path / "netlists.lock")                 # never the project file
    mp.LOCK.write_bytes(live)
    mp.write_lock(xml)
    assert mp.LOCK.read_bytes() == live                                         # a good export: the same lock again
    with pytest.raises(ValueError, match="parts off the board"):
        mp.write_lock(old)
    assert mp.LOCK.read_bytes() == live
    assert P.netlist_problems(xml, lock) == []
    assert len(P.netlist_problems(old, lock)) == 1


def test_accidental_off_board_flag_is_caught(xml, tmp_path):
    """C39 set to (on_board no) by accident: the board netlist and the list of off-board parts both differ from the lock."""
    import publish_synth_orig as P
    root = ET.parse(xml).getroot()
    c39 = next(c for c in root.find("components") if c.get("ref") == "C39")
    ET.SubElement(c39, "property", {"name": "exclude_from_board"})
    ET.ElementTree(root).write(tmp_path / "c39.xml")
    assert len(P.netlist_problems(tmp_path / "c39.xml", json.loads(mp.LOCK.read_text())["orig"])) == 2


def test_lt3471_and_ldo_pinout(nets):
    """Pin functions against the datasheets (LT3471 Rev C p.2, TPS7A49/TPS7A30 DGN): feedback topologies and enables."""
    n, _ = nets
    where = {p: name for name, ps in n.items() for p in ps}
    assert where["U201.8"] == where["L201.1"] == where["L202.1"] == "/DC_VIN"          # VIN and both inductors
    assert where["U201.2"] == where["U201.3"] == "/DC_VREF"                            # boost: FB1P = VREF
    assert where["U201.1"] == where["R203.2"] == where["R204.1"] == "/DC_FB1"           # divider tap on FB1N
    assert where["U201.5"] == where["U201.11"] == "GNDPWR"                              # inverter: FB2N = GND
    assert where["U201.4"] == where["R205.2"] == where["R206.1"] == "/DC_FB2"           # tap between VREF and -12 V
    assert where["R206.2"] == "/DC_VREF" and where["R205.1"] == "/DC_NEG"
    for u, rail in (("U202", "/+18V MAXIMUM"), ("U203", "/-18V MAXIMUM")):
        assert where[f"{u}.8"] == where[f"{u}.5"]                                      # EN tied to IN
        assert where[f"{u}.1"] == rail and where[f"{u}.4"] == where[f"{u}.9"] == "GNDPWR"
    assert where["D204.2"] == "GNDPWR" and where["D205.1"] == "GNDPWR"
    # eFuse U204 (TPS2660 datasheet pin table, 9.3.5.5): IN 1/2 after the PTC, OUT 15/16 to L204, GND 9 to system ground,
    # RTN 8 / PowerPAD 17 to their own net (not GND), divider IN-UVLO-OVP-RTN, ILIM and dVdT to RTN
    vf = where["F201.2"]                               # unlabelled internal net after the PTC
    assert where["F201.1"] == "+9V" and vf == where["U204.1"] == where["U204.2"] and vf.startswith("Net-(")
    assert where["D206.2"] == vf and where["D206.1"] == "GNDPWR" and where["C220.1"] == vf
    assert where["U204.15"] == where["U204.16"] == where["L204.1"] == where["C221.1"]
    assert where["U204.9"] == "GNDPWR" and where["U204.8"] == where["U204.17"] == "/DC_RTN"
    assert where["R214.1"] == vf and where["R214.2"] == where["R215.1"] == where["U204.3"]
    assert where["R215.2"] == where["R216.1"] == where["U204.5"] and where["R216.2"] == "/DC_RTN"
    assert where["R217.1"] == where["U204.11"] and where["C219.1"] == where["U204.12"]
    assert where["R217.2"] == where["C219.2"] == "/DC_RTN"
    for pin in ("6", "7", "10", "14"):                 # MODE open (circuit breaker, auto-retry), SHDN, IMON, FLT open
        assert where[f"U204.{pin}"].startswith("unconnected-")


def test_erc_nothing_new(tmp_path):
    out = tmp_path / "erc.json"
    run([KICAD_CLI, "sch", "erc", "--format", "json", "--severity-all", "-o", out, mp.ORIG])
    items = [(v["type"], [i["description"] for i in v["items"]]) for s in json.loads(out.read_text())["sheets"]
             for v in s["violations"]]
    pat = re.compile(r"\b(" + "|".join(mp.REFS + mp.OFF) + r")\b|DC_|#PWR02\d\d|#FLG02")
    assert not [i for i in items if any(pat.search(d) for d in i[1])]
    assert len(items) == 38                                         # = 6b orig (euro 39 minus J6.109)


# ---------------------------------------------------------------- compare.py


def strip_new(x):
    """compare.py output with every trace of the new parts removed (pins, parts, nets made only of new pins)."""
    if isinstance(x, list):
        out = []
        for i in x:
            if isinstance(i, str) and re.fullmatch(r"[A-Z]+\d+(\.\w+)?", i) and is_new(i):
                continue
            if isinstance(i, dict) and "pin" in i and is_new(str(i["pin"])):
                continue
            if isinstance(i, dict) and "pins" in i and i["pins"] and all(is_new(p) for p in i["pins"]):
                continue
            out.append(strip_new(i))
        return out
    if isinstance(x, dict):
        return {k: strip_new(v) for k, v in x.items()}
    return x


def test_compare_delta(xml):
    tmp_path = SYNTH / "work" / "task-6b2"           # compare.py wants its netlist inside the repository
    tmp_path.mkdir(parents=True, exist_ok=True)
    j = tmp_path / "test-orig.json"
    run([VPY, SYNTH.parent / "tools" / "verify_summary.py", "netlist", xml, j])
    nl = json.loads(j.read_text())
    s1 = {"parts": {r: p for r, p in nl["parts"].items() if r not in mp.REFS + mp.OFF},
          "nets": {k: [p for p in ps if not is_new(p)] for k, ps in nl["nets"].items()}}
    s1["nets"] = {k: v for k, v in s1["nets"].items() if v}
    (tmp_path / "test-s1.json").write_text(json.dumps(s1, indent=1))
    out = {}
    for name, src in (("full", j), ("s1", tmp_path / "test-s1.json")):
        run([VPY, SMC / "compare_orig.py", "--netlist", src, "--output", tmp_path / f"test-diff-{name}.json"],
            env={"PYTHONHASHSEED": "0", "PATH": "/usr/bin:/bin"})
        out[name] = json.loads((tmp_path / f"test-diff-{name}.json").read_text())
    f, s = out["full"], out["s1"]
    assert set(f["extra_parts"]) - set(s["extra_parts"]) == set(mp.REFS + mp.OFF)
    assert f["summary"]["kicad_parts"] - s["summary"]["kicad_parts"] == len(mp.REFS + mp.OFF)
    for k in ("groups", "split", "unmatched_scan", "missing_parts", "values", "unresolved_assignments",
              "endpoint_collisions", "unclear", "marked_resistor_tolerances"):
        assert f[k] == s[k], k
    for k in ("merged", "kicad_pins_not_in_scan", "kicad_nets_not_in_scan"):
        assert strip_new(f[k]) == strip_new(s[k]) == s[k], k
    m = [x for x in f["merged"] if x["kicad"] == "+9V"]
    assert len(m) == 1 and [p for p in m[0]["pins"] if is_new(p)] == ["F201.1"] and "C01" in m[0]["review_ids"]
    for k in ("group_status", "values", "missing_parts", "extra_connection_nets"):
        assert f["summary"][k] == s["summary"][k], k


# ---------------------------------------------------------------- design numbers and lock


def test_design_numbers():
    c = mp.calc()
    d = mp.design()
    lo, hi = c["v_raw_plus_range"]                                  # LDO +-2.5 %, 0.1 % divider, FB current: worst case
    assert 19.7 <= lo and hi <= 20.9                                # user 16.12.2026: raw + 20.3 V, as in the original
    assert lo - 15.0 > 4.5                                          # U1 (M5218) over +15 V: 3 V guaranteed at 10 kOhm
    assert c["v_boost_range"][1] < 24.5                             # a shorted U202 puts the boost on C1 (25 V)
    assert -10.5 <= c["v_raw_minus_range"][0] and c["v_raw_minus_range"][1] <= -9.5     # 1 % divider: -10.44 ... -9.57
    assert abs(c["v_boost"] - 23.08) < 0.01 and abs(c["v_neg"] + 12.0) < 0.01
    assert c["ldo_plus_headroom_v"] > 1.0 and c["ldo_minus_headroom_v"] > 0.9      # U202: datasheet accuracy needs >= 1 V
    assert c["ldo_plus_loss_w"] < 0.25 and c["ldo_minus_loss_w"] < 0.1
    for v in ("4.5", "6", "7.2", "9", "10", "13"):
        p = c["points"][v]
        assert p["duty_boost"] <= 0.86 and p["duty_inv"] <= 0.86, v    # LT3471 max duty 86 % min over temperature
        # peaks: boost CCM/DCM, Cuk with BOTH inductor ripples (CCM form) and the DCM energy form, the larger one;
        # limit 0.9 A min at max duty (datasheet), kept below 75 % of it; inductors Isat 1.5 A
        assert p["i_peak_boost_a"] < 0.75 * 0.9 and p["i_peak_inv_a"] < 0.75 * 0.9, v
        assert p["i_peak_inv_a"] >= p["i_peak_inv_ccm_formula_a"] and p["i_peak_inv_a"] >= p["i_peak_inv_dcm_formula_a"]
    assert abs(c["points"]["6"]["i_peak_inv_ccm_formula_a"] - 0.497) < 0.01  # audit 6c: ~0.47 A, not 0.32 A
    for v in ("6", "7.2", "9", "10", "13"):                        # batteries and the 9-13 V adapter: no skipping
        assert c["points"][v]["duty_boost_light_dcm"] >= 0.15 and c["points"][v]["duty_inv_light_dcm"] >= 0.15, v
    assert c["ripple_boost_after_rc_vpp"] < 2e-4 and c["ripple_inv_after_rc_vpp"] < 2e-4
    assert c["rc_atten_db"] > 40 and c["input_lc_atten_db"] > 60 and c["input_lc_q"] < 1.0
    # input protection (audit 6c, Critical): OVP of U204 above the 13 V operating input and below 16 V (LT3471 VIN abs. max)
    pr = d["design"]["protection"]
    assert c["ovp_rise_v"][0] > pr["input_max_operating_v"] + 0.5 and c["ovp_rise_v"][2] < pr["lt3471_vin_abs_max_v"] - 1.0
    assert c["vin_peak_at_trip_v"] < pr["lt3471_vin_abs_max_v"]     # TVS clamp step during the 6 us OVP delay, into LC
    assert c["uvlo_rise_v"][2] < 6.0 and c["uvlo_fall_v"][0] > 4.2   # 6 cells still on; above the eFuse POR
    assert pr["tvs"]["vwm_v"] > pr["input_max_operating_v"] and pr["tvs"]["vc_max_v"] < pr["efuse"]["abs_max_in_v"]
    assert c["inrush_a"] < 0.5 * pr["efuse"]["i_ol_a"][0]
    assert 20000 < 1.2e6 * 0.85                                     # switching frequency far above the audio band


def test_variants_match_schematic(nets):
    """data/variants.json orig = parts of the schematic (Rev-A incl. R162/JP1 + power block) + 111 P + 7 MH (audit 6c)."""
    _, comps = nets
    v = json.loads(mp.VARIANTS.read_text())["variants"]["orig"]
    comps = {r for r in comps if r not in mp.OFF}                       # D207 is not a part of the board
    parts = {r for r in comps if not re.fullmatch(r"P\d+|MH\d+", r)}
    assert set(v["parts"]) == parts and v["n_parts"] == len(parts) == 312 + len(mp.REFS)
    assert v["counts"]["objects_schematic"] == len(comps) == len(parts) + 111 + 7
    assert v["excluded"]["reva_only_parts"] == [] and set(v["excluded"]["returned_to_orig"]) == {"R162", "JP1"}
    assert v["power_6b2"]["refs"] == mp.REFS and "не размещены" in v["power_6b2"]["placement"]


def test_netlists_lock(xml):
    lock = json.loads(mp.LOCK.read_text())
    o = lock["orig"]
    import hashlib
    assert o["schematic_sha256"] == hashlib.sha256(mp.ORIG.read_bytes()).hexdigest()
    canon = mp.canonical_netlist(xml)
    assert o["netlist_sha256"] == mp.canonical_sha(canon)
    assert o["nets"] == len(canon["nets"]) and o["parts"] == len(canon["parts"])
    assert "control_orig" in lock                       # the control entry is kept (written by the controller)
