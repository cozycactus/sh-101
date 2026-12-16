"""Task 6b-2: power corner of schematic `orig` -- DC-DC from the native 9 V input instead of the Roland T1 block.

    python tools/make_orig_power.py [--write] [--report]

Decision D1 (mechanical/service-manual-check/synth/decisions.md, user 15.11: "DC-DC на 9 В"): the raw rails of the sheet,
/+18V MAXIMUM (C1.1, Q3.2, U1.8) and /-18V MAXIMUM (C8.2, U2.4), come from a DC-DC fed by the native +9V (6 cells or a 9 V
adapter, ~6-10 V, after S1 POWER) instead of the blocking oscillator T1, TR1, TR2, D1-D3, D5, R1, R8, R9, C5, C6.
Choice (data/power-orig.json, candidate A): LT3471 (one 1.2 MHz clock) -- ch1 boost to +23.1 V, ch2 Cuk inverter to -12.0 V --
then RC filter and low-noise LDOs TPS7A4901 (+20.28 V) and TPS7A3001 (-10.0 V). Input: series Schottky (reverse polarity),
PTC, TVS, LC filter so the 1.2 MHz input ripple stays off +9V.

Text-level edit (CLAUDE.md): `add_power(stage1)` only inserts blocks into the schematic made by make_orig_sch.py (stage 1 =
`mo.build(euro, renamed)`); every other byte stays. `strip_power(final)` removes exactly these insertions (the tests check
`add_power(strip_power(f)) == f` and `strip_power(f) == stage 1`). Inserted: 7 lib_symbols, 45 parts (U201-U203, L201-L204,
D201-D206, F201, C201-C218, R201-R213), power symbols #PWR0201.., #FLG0201, wires, junctions, local labels DC_*, no-connect
flags on NC/DNC, short texts. Last in the block: the parts of power-orig.json "off_board" (D207 on the legs of C39,
user 16 Dec 2026), drawn with (on_board no): in the schematic and the BOM, not on the board and not in the locked netlist
(canonical_netlist). Drawing area: left of the scanned POWER SUPPLY block, x 14-98, y 284-508 mm of the sheet.
UUIDs: uuid5(NS, "orig-power:<key>"), deterministic. Without --write the script only prints what it would do.
"""
import argparse
import hashlib
import json
import math
import pathlib
import sys
import uuid

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
sys.path.insert(0, str(SYNTH))
sys.path.insert(0, str(SYNTH / "tools"))
import make_orig_sch as mo  # noqa: E402

ORIG_DIR = REPO / "sh101-synth-rb-orig"
ORIG = ORIG_DIR / "sh101-synth-rb-orig.kicad_sch"
EURO = REPO / "sh101-synth-rb-euro" / "sh101-synth-rb-euro.kicad_sch"
DATA = SYNTH / "data" / "power-orig.json"
POWER_LIB = SYNTH / "lib" / "sh101-rb-power.kicad_sym"
KICAD_SYMBOLS = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols")
NS = mo.NS
PROJECT = mo.PROJECT
ROOT_UUID = mo.ROOT_UUID
num = mo.num

SYM_LIB = mo.SYM_LIB.replace(
    '(descr "Rev-B: wire pads P#"))\n)',
    '(descr "Rev-B: wire pads P#"))\n'
    '  (lib (name "sh101-rb-power")(type "KiCad")(uri "${KIPRJMOD}/../mechanical/roland-copper/synth/lib/sh101-rb-power.kicad_sym")'
    '(options "")(descr "Rev-B orig: LDO symbols of the 6b-2 power corner"))\n)')

NEW_LIBS = ["Device:D_Schottky", "Device:D_TVS", "Device:L", "Device:Polyfuse", "Power_Management:TPS26600PWP",
            "Regulator_Switching:LT3471", "sh101-rb-power:TPS7A3001", "sh101-rb-power:TPS7A4901"]

OLD_LIBS = ["Device:C", "Device:C_Polarized", "Device:R"]   # already in lib_symbols of the Rev-A schematic

GND, P9, PLUS, MINUS = "GNDPWR", "+9V", "/+18V MAXIMUM", "/-18V MAXIMUM"


def uid(key):
    return str(uuid.uuid5(NS, f"orig-power:{key}"))


def design():
    return json.loads(DATA.read_text())


# ----------------------------------------------------------------------------------------------- calculations


def off_board():
    """Parts of power-orig.json "off_board": in the schematic and the BOM, not on the board."""
    return {k: v for k, v in design()["off_board"].items() if not k.startswith("_")}


def _range(vref_lo, vref_hi, r_top, r_bot, tol, ifb, sign=1):
    """Worst-case |Vout| of a divider regulator: |V| = Vref (1 + Rt/Rb) +- Ifb Rt, resistors +-tol (independent)."""
    lo = vref_lo * (1 + r_top * (1 - tol) / (r_bot * (1 + tol))) - ifb * r_top * (1 + tol)
    hi = vref_hi * (1 + r_top * (1 + tol) / (r_bot * (1 - tol))) + ifb * r_top * (1 + tol)
    return [lo, hi] if sign > 0 else [-hi, -lo]


def calc(d=None):
    """Operating points of the chosen design (all numbers of the report come from here)."""
    d = d or design()
    g, req = d["design"], d["requirements"]
    cv = g["converter"]
    f, vd, vce = cv["fsw_hz"], cv["vd_v"], cv["vcesat_v"]
    L = g["inductor"]["l_h"]
    le = L * L / (L + L)                                           # Cuk: L202 || L203 for the switch current
    b, inv = g["boost"], g["inverter"]
    vr = b["vref_v"]
    vb = vr * (1 + b["r_top"] / b["r_bot"])
    # inverter: tap at 0 V between VREF (R206) and Vout (R205): |Vout| = VREF R205/R206 (FB current through R205)
    vn = -vr * inv["r_top"] / inv["r_bot"]
    vb_rng = _range(b["vref_tol_v"][0], b["vref_tol_v"][1], b["r_top"], b["r_bot"], b["r_tol"], b["ifb_max_a"])
    t = inv["r_tol"]
    vn_rng = [-(b["vref_tol_v"][1] * inv["r_top"] * (1 + t) / (inv["r_bot"] * (1 - t)) + inv["ifb_max_a"] * inv["r_top"] * (1 + t)),
              -(b["vref_tol_v"][0] * inv["r_top"] * (1 - t) / (inv["r_bot"] * (1 + t)) - inv["ifb_max_a"] * inv["r_top"] * (1 + t))]
    lp, ln = g["ldo_plus"], g["ldo_minus"]
    vp = lp["vfb_v"] * (1 + lp["r1"] / lp["r2"])
    vm = ln["vfb_v"] * (1 + ln["r1"] / ln["r2"])
    # TPS7A49/TPS7A30 "overall accuracy" +-2.5 % (FB tied to OUT, -40..125 C, line and load) on VFB, plus the divider
    vp_rng = _range(lp["vfb_v"] * (1 - lp["acc"]), lp["vfb_v"] * (1 + lp["acc"]), lp["r1"], lp["r2"], lp["r_tol"], lp["ifb_max_a"])
    vm_rng = _range(abs(ln["vfb_v"]) * (1 - ln["acc"]), abs(ln["vfb_v"]) * (1 + ln["acc"]), ln["r1"], ln["r2"], ln["r_tol"],
                    ln["ifb_max_a"], sign=-1)
    rc = g["rc_filter"]
    ip_max = req["raw_plus"]["load_ma_design"] / 1000 + vp_rng[1] / (lp["r1"] + lp["r2"]) + 1e-4
    im_max = req["raw_minus"]["load_ma_design"] / 1000 + abs(vm_rng[0]) / (ln["r1"] + ln["r2"]) + 1e-4
    i_pre = abs(vn) / inv["r_preload"]
    ib = ip_max + vb / (b["r_top"] + b["r_bot"])
    iinv = im_max + i_pre + abs(vn) / inv["r_top"]
    inp = g["input"]
    out = {"v_boost": vb, "v_boost_range": vb_rng, "v_neg": vn, "v_neg_range": vn_rng,
           "v_raw_plus": vp, "v_raw_plus_range": vp_rng, "v_raw_minus": vm, "v_raw_minus_range": vm_rng,
           "i_boost_max_a": ib, "i_inv_max_a": iinv, "i_preload_a": i_pre, "p_preload_w": abs(vn) * i_pre, "points": {}}
    out["ldo_plus_headroom_v"] = vb_rng[0] - rc["r_ohm"] * ip_max - vp_rng[1]
    out["ldo_minus_headroom_v"] = abs(vn_rng[1]) - rc["r_ohm"] * im_max - abs(vm_rng[0])
    out["ldo_plus_loss_w"] = (vb_rng[1] - vp_rng[0]) * ip_max
    out["ldo_minus_loss_w"] = (abs(vn_rng[0]) - abs(vm_rng[1])) * im_max
    for vbat in (4.5, 6.0, 7.2, 9.0, 10.0, 13.0):
        vin = vbat - (inp["ptc_r_ohm"] + inp["efuse_ron_ohm"] + inp["l_dcr_ohm"]) * 0.4
        db = (vb + vd - vin) / (vb + vd - vce)                         # LT3471 datasheet duty-cycle equation (CCM)
        dn = (abs(vn) + vd) / (abs(vn) + vd + vin - vce)               # inverting (Cuk) form of the same equation
        pin = (vb * ib) / cv["eff_boost"] + (abs(vn) * iinv) / cv["eff_inv"]
        # boost: CCM average + half ripple, and the DCM peak Vin D / (L f); the larger one, regime by the CCM condition
        il_b = ib / (1 - db)
        rip_b = vin * db / (L * f)
        m_b = (vb + vd) / vin
        d_dcm_b_full = math.sqrt(2 * L * f / (vb / ib) * m_b * (m_b - 1))
        pk_b = max(il_b + rip_b / 2, vin * min(d_dcm_b_full, db) / (L * f))
        # Cuk: switch current = i(L202) + i(L203); CCM peak = both averages + both half ripples; DCM peak from the energy
        # per cycle (1/2 Le Ipk^2 f = Pout / eff); the larger one
        i2 = iinv * abs(vn) / (vin * cv["eff_inv"])
        rip2 = vin * dn / (L * f)
        rip3 = abs(vn) * (1 - dn) / (L * f)
        pk_n_ccm = i2 + iinv + rip2 / 2 + rip3 / 2
        pk_n_dcm = math.sqrt(2 * abs(vn) * iinv / (cv["eff_inv"] * le * f))
        ccm_b = il_b > rip_b / 2
        ccm_n = (i2 + iinv) > (rip2 + rip3) / 2
        # light load (raw + 20 mA, raw - 10 mA + preload): discontinuous-mode duty must stay above the 15 % minimum
        r_b = vb / (0.020 + vb / (b["r_top"] + b["r_bot"]))
        k_b = 2 * L * f / r_b
        d_dcm_b = math.sqrt(k_b * m_b * (m_b - 1)) if m_b > 1 else 0.0
        r_n = abs(vn) / (req["raw_minus"]["load_ma_min"] / 1000 + i_pre)
        d_dcm_n = ((abs(vn) + vd) / vin) * math.sqrt(2 * le * f / r_n)
        out["points"][f"{vbat:g}"] = {
            "vin_converter_v": vin, "duty_boost": db, "duty_inv": dn, "ccm_boost": ccm_b, "ccm_inv": ccm_n,
            "i_peak_boost_a": pk_b, "i_peak_inv_a": max(pk_n_ccm, pk_n_dcm), "i_peak_inv_ccm_formula_a": pk_n_ccm,
            "i_peak_inv_dcm_formula_a": pk_n_dcm, "ripple_l_boost_a": rip_b, "ripple_l2_a": rip2, "ripple_l3_a": rip3,
            "p_in_w": pin, "i_in_a": pin / vin,
            "duty_boost_light_dcm": min(d_dcm_b, db), "duty_inv_light_dcm": min(d_dcm_n, dn)}
    # ripple estimates (1.2 MHz, 6 V in): converter output, after RC, before the LDO PSRR
    ceff = rc["c_eff_f"]
    p6 = out["points"]["6"]
    out["ripple_boost_vpp"] = ib * p6["duty_boost"] / (f * ceff) + 0.005 * p6["i_peak_boost_a"]
    out["ripple_inv_vpp"] = p6["ripple_l3_a"] / (8 * f * ceff) + 0.005 * p6["ripple_l3_a"]
    zc = 1 / (2 * math.pi * f * ceff)
    out["rc_atten_db"] = 20 * math.log10(math.hypot(rc["r_ohm"], zc) / zc)
    out["rc_corner_hz"] = 1 / (2 * math.pi * rc["r_ohm"] * ceff)
    out["ripple_boost_after_rc_vpp"] = out["ripple_boost_vpp"] / 10 ** (out["rc_atten_db"] / 20)
    out["ripple_inv_after_rc_vpp"] = out["ripple_inv_vpp"] / 10 ** (out["rc_atten_db"] / 20)
    cin = inp["c_bulk_f"] + inp["c_cer_f"]
    out["input_lc_hz"] = 1 / (2 * math.pi * math.sqrt(inp["l_in_h"] * cin))
    out["input_lc_q"] = math.sqrt(inp["l_in_h"] / cin) / inp["c_bulk_esr_ohm"]
    out["input_lc_atten_db"] = 40 * math.log10(f / out["input_lc_hz"])
    # input protection: eFuse thresholds with comparator and 1 % resistor tolerances (worst case), TVS, inrush
    ef = g["protection"]["efuse"]
    r1, r2, r3, tol = ef["r1"], ef["r2"], ef["r3"], ef["r_tol"]

    def thr(vth, top, bot, worst_hi):
        """V(IN) at which the node reaches vth; worst_hi -> largest V(IN)."""
        if worst_hi:
            return vth * (top * (1 + tol) + bot * (1 - tol)) / (bot * (1 - tol)) + ef["i_ovp_leak_a"] * top * (1 + tol)
        return vth * (top * (1 - tol) + bot * (1 + tol)) / (bot * (1 + tol)) - ef["i_ovp_leak_a"] * top * (1 + tol)
    ov = ef["v_ovpr_v"]
    out["ovp_rise_v"] = [thr(ov[0], r1 + r2, r3, False), ov[1] * (r1 + r2 + r3) / r3, thr(ov[2], r1 + r2, r3, True)]
    of = ef["v_ovpf_v"]
    out["ovp_fall_v"] = [thr(of[0], r1 + r2, r3, False), of[1] * (r1 + r2 + r3) / r3, thr(of[2], r1 + r2, r3, True)]
    uv = ef["v_uvlor_v"]
    out["uvlo_rise_v"] = [thr(uv[0], r1, r2 + r3, False), uv[1] * (r1 + r2 + r3) / (r2 + r3), thr(uv[2], r1, r2 + r3, True)]
    out["uvlo_fall_v"] = [x * 0.925 for x in out["uvlo_rise_v"]]   # datasheet: power-fail 7.5 % below V(UV)
    # a step to the TVS clamp (38.9 V) lasting the OVP turn-off delay (6 us) into L204 / (C201 + C202): LC response
    w = 1 / math.sqrt(inp["l_in_h"] * cin)
    step = g["protection"]["tvs"]["vc_max_v"] - g["protection"]["input_max_operating_v"]
    out["vin_after_ovp_delay_v"] = g["protection"]["input_max_operating_v"] + step * (1 - math.cos(w * ef["t_ovp_off_s"]))
    out["vin_peak_at_trip_v"] = out["ovp_rise_v"][2] + (g["protection"]["tvs"]["vc_max_v"] - out["ovp_rise_v"][2]) * (
        1 - math.cos(w * ef["t_ovp_off_s"]))
    out["inrush_a"] = cin * 9.0 / (8e3 * 9.0 * ef["c_dvdt_f"])     # C dV/dt with t = 8e3 V(IN) C(dVdT) (Eq. 2)
    return out


# ----------------------------------------------------------------------------------------------- library symbols


def lib_symbol_text(lib_id):
    """Library symbol `lib_id` as an entry of the schematic's lib_symbols (name "Lib:Sym", one more tab per line)."""
    lib, name = lib_id.split(":")
    path = POWER_LIB if lib == "sh101-rb-power" else KICAD_SYMBOLS / f"{lib}.kicad_sym"
    t = path.read_text(encoding="utf-8")
    key = f'(symbol "{name}"'
    i = t.index("\n\t" + key) + 2
    depth = 0
    for j in range(i, len(t)):
        if t[j] == "(":
            depth += 1
        elif t[j] == ")":
            depth -= 1
            if depth == 0:
                break
    s = t[i:j + 1]
    assert "(extends" not in s, lib_id
    s = s.replace(key, f'(symbol "{lib_id}"', 1)
    return "".join("\t" + line + "\n" for line in ("\t" + s).split("\n"))


def pins_of(lib_text):
    root = mo.parse(lib_text.strip())
    return mo.lib_pins(root)


# ----------------------------------------------------------------------------------------------- drawing primitives


def xform(x, y, rot, px, py):
    c, s = round(math.cos(math.radians(rot))), round(math.sin(math.radians(rot)))
    m = [[c, -s], [-s, -c]]                       # make_orig_sch.transform: lib (y up) -> sheet (y down), rotation
    return round(x + m[0][0] * px + m[0][1] * py, 3), round(y + m[1][0] * px + m[1][1] * py, 3)


def font(indent, justify=None, hide=False, size=1.27):
    t = "\t" * indent
    s = f"{t}(effects\n{t}\t(font\n{t}\t\t(size {num(size)} {num(size)})\n{t}\t)\n"
    if justify:
        s += f"{t}\t(justify {justify})\n"
    if hide:
        s += f"{t}\t(hide yes)\n"
    return s + f"{t})\n"


def field(name, value, x, y, angle=0, justify=None, hide=False):
    return (f'\t\t(property "{name}" "{value}"\n\t\t\t(at {num(x)} {num(y)} {num(angle)})\n'
            + font(3, justify, hide) + "\t\t)\n")


class Drawing:
    def __init__(self, libs):
        self.libs = libs                                  # lib_id -> lib text (embedded form)
        self.symbols, self.wires, self.junctions, self.labels, self.ncs, self.texts = [], [], [], [], [], []
        self.pins = {}                                    # ref -> {pin number: (x, y)}
        self.expect = {}                                  # (ref, pin) -> net group
        self.npwr = 200
        self.label_names = set()
        self.parts = {**design()["parts"], **off_board()}

    # -- parts
    def part(self, ref, x, y, rot, nets, fld=None):
        """Place part `ref` (data/power-orig.json) at (x, y) rotated `rot`; `nets` = {pin number: net group}."""
        p = self.parts[ref]
        pins = pins_of(self.libs[p["lib"]])
        assert set(nets) == set(pins), (ref, sorted(pins), sorted(nets))
        self.pins[ref] = {n: xform(x, y, rot, px, py) for n, (px, py, _a) in pins.items()}
        for n, net in nets.items():
            self.expect[(ref, n)] = net
        fa = 90 if rot % 180 == 90 else 0
        if fld is None:                                 # default: text right of a vertical part, above/below a horizontal one
            xs = {round(v[0], 3) for v in self.pins[ref].values()}
            if len(xs) == 1 and fa == 0:
                fld = ((x + 2.54, y - 1.27, "left"), (x + 2.54, y + 1.27, "left"))
            elif len(xs) == 1:
                fld = ((x + 5.08, y - 1.27, None), (x + 5.08, y + 1.27, None))
            else:
                fld = ((x, y - 2.54, None), (x, y + 2.54, None))
        (rx, ry, rj), (vx, vy, vj) = fld
        s = (f"\t(symbol\n\t\t(lib_id \"{p['lib']}\")\n\t\t(at {num(x)} {num(y)} {rot})\n\t\t(unit 1)\n"
             f"\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board {'no' if ref in off_board() else 'yes'})\n\t\t(dnp no)\n"
             f"\t\t(uuid \"{uid(ref)}\")\n")
        s += field("Reference", ref, rx, ry, fa, rj)
        s += field("Value", p["value"], vx, vy, fa, vj)
        s += field("Footprint", p["fp"], x, y, 0, hide=True)
        s += field("Datasheet", "", x, y, 0, hide=True)
        s += field("Description", f"Task 6b-2 power corner: {p['role']}", x, y, 0, hide=True)
        s += field("Spec", p.get("spec", ""), x, y, 0, hide=True)
        s += field("MPN", p["mpn"], x, y, 0, hide=True)
        s += field("Supplier", p["supplier"], x, y, 0, hide=True)
        for n in sorted(pins, key=lambda k: (len(k), k)):
            s += f"\t\t(pin \"{n}\"\n\t\t\t(uuid \"{uid(ref + '.' + n)}\")\n\t\t)\n"
        s += (f"\t\t(instances\n\t\t\t(project \"{PROJECT}\"\n\t\t\t\t(path \"/{ROOT_UUID}\"\n"
              f"\t\t\t\t\t(reference \"{ref}\")\n\t\t\t\t\t(unit 1)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)\n")
        self.symbols.append(s)
        return self.pins[ref]

    def power(self, kind, x, y, rot=0):
        """GNDPWR / +9V / -5V / PWR_FLAG symbol with its pin at (x, y)."""
        self.npwr += 1
        if kind == "flag":
            ref, lib, val, desc = f"#FLG0{self.npwr}", "power:PWR_FLAG", "PWR_FLAG", \
                "Special symbol for telling ERC where power comes from"
            rf, vf, ds = (x, y - 1.905, True), (x, y - 3.81, False), "~"
        elif kind == "gnd":
            ref, lib, val, desc = f"#PWR0{self.npwr}", "power:GNDPWR", "GNDPWR", \
                'Power symbol creates a global label with name \\"GNDPWR\\" , global ground'
            rf, vf, ds = (x, y + 5.08, True), (x, y + 3.81, True), ""
        elif kind == "n5":                                # the symbol of the Rev-A sheet, already in lib_symbols
            ref, lib, val, desc = f"#PWR0{self.npwr}", "power:-5V", "-5V", \
                'Power symbol creates a global label with name \\"-5V\\"'
            rf, vf, ds = (x, y + 3.81, True), (x, y - 3.81, False), ""
        else:
            ref, lib, val, desc = f"#PWR0{self.npwr}", "power:+9V", "+9V", \
                'Power symbol creates a global label with name \\"+9V\\"'
            rf, vf, ds = (x, y + 3.81, True), (x, y - 3.81, False), ""
        s = (f"\t(symbol\n\t\t(lib_id \"{lib}\")\n\t\t(at {num(x)} {num(y)} {rot})\n\t\t(unit 1)\n"
             "\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board yes)\n\t\t(dnp no)\n"
             f"\t\t(uuid \"{uid(ref)}\")\n")
        s += field("Reference", ref, rf[0], rf[1], 0, hide=rf[2])
        s += field("Value", val, vf[0], vf[1], 0, hide=vf[2])
        s += field("Footprint", "", x, y, 0, hide=True)
        s += field("Datasheet", ds, x, y, 0, hide=True)
        s += field("Description", desc, x, y, 0, hide=True)
        s += (f"\t\t(pin \"1\"\n\t\t\t(uuid \"{uid(ref + '.1')}\")\n\t\t)\n"
              f"\t\t(instances\n\t\t\t(project \"{PROJECT}\"\n\t\t\t\t(path \"/{ROOT_UUID}\"\n"
              f"\t\t\t\t\t(reference \"{ref}\")\n\t\t\t\t\t(unit 1)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)\n")
        self.symbols.append(s)

    # -- connections
    def wire(self, *pts):
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            assert x1 == x2 or y1 == y2, (x1, y1, x2, y2)
            k = len(self.wires)
            self.wires.append(f"\t(wire\n\t\t(pts\n\t\t\t(xy {num(x1)} {num(y1)}) (xy {num(x2)} {num(y2)})\n\t\t)\n"
                              f"\t\t(stroke\n\t\t\t(width 0)\n\t\t\t(type default)\n\t\t)\n"
                              f"\t\t(uuid \"{uid(f'wire:{k}')}\")\n\t)\n")

    def junction(self, x, y):
        self.junctions.append(f"\t(junction\n\t\t(at {num(x)} {num(y)})\n\t\t(diameter 0)\n\t\t(color 0 0 0 0)\n"
                              f"\t\t(uuid \"{uid(f'junction:{num(x)},{num(y)}')}\")\n\t)\n")

    def label(self, name, x, y, d):
        ang, just = {"R": (0, "left bottom"), "L": (180, "right bottom"), "U": (90, "left bottom"),
                     "D": (270, "right bottom")}[d]
        k = len(self.labels)
        self.label_names.add(name)
        self.labels.append(f"\t(label \"{name}\"\n\t\t(at {num(x)} {num(y)} {ang})\n" + font(2, just)
                           + f"\t\t(uuid \"{uid(f'label:{k}:{name}')}\")\n\t)\n")

    def nc(self, x, y):
        self.ncs.append(f"\t(no_connect\n\t\t(at {num(x)} {num(y)})\n\t\t(uuid \"{uid(f'nc:{num(x)},{num(y)}')}\")\n\t)\n")

    def text(self, s, x, y, size=1.27, bold=False):
        k = len(self.texts)
        f = f"\t\t(effects\n\t\t\t(font\n\t\t\t\t(size {num(size)} {num(size)})\n"
        if bold:
            f += f"\t\t\t\t(thickness {num(size / 5)})\n\t\t\t\t(bold yes)\n"
        f += "\t\t\t)\n\t\t\t(justify left bottom)\n\t\t)\n"
        self.texts.append(f"\t(text \"{s}\"\n\t\t(exclude_from_sim no)\n\t\t(at {num(x)} {num(y)} 0)\n" + f
                          + f"\t\t(uuid \"{uid(f'text:{k}')}\")\n\t)\n")

    def stub(self, xy, d, name, length=2.54):
        """Short wire from a pin end in direction d (R/L/U/D) with a local label at its end."""
        dx, dy = {"R": (1, 0), "L": (-1, 0), "U": (0, -1), "D": (0, 1)}[d]
        e = (round(xy[0] + dx * length, 3), round(xy[1] + dy * length, 3))
        self.wire(xy, e)
        self.label(name, e[0], e[1], d)


# ----------------------------------------------------------------------------------------------- the drawing


def draw(libs):
    """All coordinates in sheet mm on the 1.27 grid. Nets: local labels DC_*; G = GNDPWR. Shunt parts 7.62 mm apart."""
    D = Drawing(libs)
    G = GND
    left = lambda x, y: ((x - 2.54, y - 1.27, "right"), (x - 2.54, y + 1.27, "right"))   # fields left of a vertical part
    D.text("POWER (Task 6b-2, decision D1): DC-DC from the native +9V (6-13 V) instead of T1/TR1/TR2 (sheet block at right)",
           15.24, 285.75, 1.27, bold=True)
    D.text("LT3471 1.2 MHz: boost +23.1 V and Cuk -12.0 V, RC 4R7/10u, LDO TPS7A4901 +20.28 V and TPS7A3001 -10.0 V",
           15.24, 288.29)

    # 1 input: +9V -> F201 PTC -> DC_9VF (TVS D206, C220) -> U204 TPS26600 eFuse (OVP 14.2 V, UVLO 5.0 V, 1 A, reverse
    #   polarity) -> DC_9VO (C221) -> L204 -> DC_VIN (C201, C202, PWR_FLAG). RTN of U204 is its own net DC_RTN (datasheet
    #   9.3.5.5: RTN must not be tied to GND, else the reverse-polarity block is bypassed).
    y = 299.72
    D.text("1 input: PTC, TVS, eFuse with overvoltage cut-off (LT3471 VIN abs. max 16 V), LC", 15.24, 293.37)
    D.power("p9", 15.24, y)
    q = D.part("F201", 21.59, y, 90, {"1": P9, "2": "DC_9VF"})
    D.wire((15.24, y), q["1"])
    t = D.part("D206", 29.21, y + 3.81, 90, {"1": G, "2": "DC_9VF"})              # bidirectional TVS: A2 top, A1 bottom
    D.power("gnd", *t["1"])
    c20 = D.part("C220", 38.1, y + 3.81, 0, {"1": "DC_9VF", "2": G})
    D.power("gnd", *c20["2"])
    ux, uy = 66.04, y + 12.7
    e = D.part("U204", ux, uy, 0, {"1": "DC_9VF", "2": "DC_9VF", "3": "DC_UVLO", "4": "NC", "5": "DC_OVP", "6": "NC",
                                   "7": "NC", "8": "DC_RTN", "17": "DC_RTN", "9": G, "10": "NC", "11": "DC_ILIM",
                                   "12": "DC_DVDT", "13": "NC", "14": "NC", "15": "DC_9VO", "16": "DC_9VO"},
               fld=((ux - 10.16, uy - 16.51, "left"), (ux + 1.27, uy - 16.51, "left")))
    r14 = D.part("R214", 46.99, y + 3.81, 0, {"1": "DC_9VF", "2": "DC_UVLO"})
    r15 = D.part("R215", 46.99, y + 11.43, 0, {"1": "DC_UVLO", "2": "DC_OVP"})
    r16 = D.part("R216", 46.99, y + 19.05, 0, {"1": "DC_OVP", "2": "DC_RTN"})
    D.wire(q["2"], (29.21, y), (38.1, y), (46.99, y), (49.53, y), e["1"])
    for x in (29.21, 38.1, 46.99):
        D.junction(x, y)
    D.power("flag", 49.53, y)
    D.junction(49.53, y)
    D.wire(r14["2"], (46.99, e["3"][1]), r15["1"])
    D.wire((46.99, e["3"][1]), e["3"])
    D.junction(46.99, e["3"][1])
    D.wire(r15["2"], (46.99, e["5"][1]), r16["1"])
    D.wire((46.99, e["5"][1]), e["5"])
    D.junction(46.99, e["5"][1])
    for n in ("6", "7", "10", "14"):                                              # MODE open = circuit breaker, auto-retry
        D.nc(*e[n])
    D.power("gnd", *e["9"])
    yr = round(e["8"][1] + 5.08, 2)                                              # RTN bus under the GND symbol
    c19 = D.part("C219", 86.36, e["12"][1] + 3.81, 0, {"1": "DC_DVDT", "2": "DC_RTN"})
    r17 = D.part("R217", 96.52, e["11"][1] + 3.81, 0, {"1": "DC_ILIM", "2": "DC_RTN"})
    D.wire(e["12"], c19["1"])
    D.wire(e["11"], r17["1"])
    D.wire(r16["2"], (46.99, yr), (e["8"][0], yr), (86.36, yr), (96.52, yr), r17["2"])
    D.wire(e["8"], (e["8"][0], yr))
    D.wire(c19["2"], (86.36, yr))
    D.junction(e["8"][0], yr)
    D.junction(86.36, yr)
    D.label("DC_RTN", 46.99, yr, "L")
    c21 = D.part("C221", 81.28, y + 3.81, 0, {"1": "DC_9VO", "2": G})
    D.power("gnd", *c21["2"])
    l4 = D.part("L204", 91.44, y, 90, {"1": "DC_9VO", "2": "DC_VIN"})
    D.wire(e["15"], (81.28, y), l4["1"])
    D.junction(81.28, y)
    c1 = D.part("C201", 99.06, y + 3.81, 0, {"1": "DC_VIN", "2": G})
    c2 = D.part("C202", 106.68, y + 3.81, 0, {"1": "DC_VIN", "2": G})
    D.power("gnd", *c1["2"])
    D.power("gnd", *c2["2"])
    D.wire(l4["2"], (99.06, y), (106.68, y), (111.76, y), (114.3, y))
    for x in (99.06, 106.68, 111.76):
        D.junction(x, y)
    D.power("flag", 111.76, y)
    D.label("DC_VIN", 114.3, y, "R")

    # 2 LT3471 with soft-start (R201/C203, R202/C204) and VREF bypass C207
    D.text("2 LT3471", 15.24, 344.17)
    ux, uy = 55.88, 368.3
    u = D.part("U201", ux, uy, 0, {"10": "DC_SW1", "8": "DC_VIN", "6": "DC_SW2", "11": G, "1": "DC_FB1", "2": "DC_VREF",
                                   "9": "DC_SS1", "3": "DC_VREF", "4": "DC_FB2", "5": G, "7": "DC_SS2"},
               fld=((ux + 2.54, uy + 13.97, "left"), (ux + 2.54, uy + 15.24, "left")))
    D.stub(u["10"], "U", "DC_SW1")
    D.stub(u["8"], "U", "DC_VIN")
    D.stub(u["6"], "U", "DC_SW2")
    D.power("gnd", *u["11"])
    D.stub(u["2"], "L", "DC_VREF")
    D.stub(u["1"], "L", "DC_FB1")
    D.stub(u["4"], "R", "DC_FB2")
    D.wire(u["5"], (73.66, uy))
    D.power("gnd", 73.66, uy, 90)
    c7 = D.part("C207", 35.56, u["3"][1] + 5.08, 0, {"1": "DC_VREF", "2": G})      # VREF pin -> C207 directly
    D.wire(u["3"], (35.56, u["3"][1]), c7["1"])
    D.label("DC_VREF", 35.56, u["3"][1], "L")
    D.power("gnd", *c7["2"])
    yss = u["9"][1]
    for (rr, cc, x, pin, net) in (("R201", "C203", 20.32, "9", "DC_SS1"), ("R202", "C204", 86.36, "7", "DC_SS2")):
        r = D.part(rr, x, yss - 6.35, 0, {"1": "DC_VIN", "2": net})
        c = D.part(cc, x, yss + 6.35, 0, {"1": net, "2": G})
        D.stub(r["1"], "U", "DC_VIN")
        D.wire(r["2"], (x, yss), c["1"])
        D.wire((x, yss), u[pin])
        D.junction(x, yss)
        D.power("gnd", *c["2"])

    # 3 boost: DC_VIN -> L201 -> SW1 -> D202 -> DC_BST (C205, divider R203/R204 with C206) -> label
    y = 396.24
    D.text("3 boost +23.1 V", 15.24, 388.62)
    D.wire((22.86, y), (25.4, y))
    D.label("DC_VIN", 22.86, y, "L")
    l1 = D.part("L201", 29.21, y, 90, {"1": "DC_VIN", "2": "DC_SW1"})
    D.wire(l1["2"], (36.83, y))
    D.stub((36.83, y), "U", "DC_SW1")
    D.junction(36.83, y)
    d2 = D.part("D202", 44.45, y, 180, {"2": "DC_SW1", "1": "DC_BST"})          # A left, K right
    D.wire((36.83, y), d2["2"])
    c5 = D.part("C205", 52.07, y + 3.81, 0, {"1": "DC_BST", "2": G})
    D.power("gnd", *c5["2"])
    r3 = D.part("R203", 60.96, y + 3.81, 0, {"1": "DC_BST", "2": "DC_FB1"})
    r4 = D.part("R204", 60.96, y + 15.24, 0, {"1": "DC_FB1", "2": G})
    c6 = D.part("C206", 69.85, y + 3.81, 0, {"1": "DC_BST", "2": "DC_FB1"})
    yf = round(y + 8.89, 2)
    D.wire(r3["2"], (60.96, yf), r4["1"])
    D.wire(c6["2"], (69.85, yf), (60.96, yf))
    D.wire((69.85, yf), (77.47, yf))
    D.label("DC_FB1", 77.47, yf, "R")
    D.junction(60.96, yf)
    D.junction(69.85, yf)
    D.power("gnd", *r4["2"])
    D.wire(d2["1"], (52.07, y), (60.96, y), (69.85, y), (77.47, y))
    for x in (52.07, 60.96, 69.85):
        D.junction(x, y)
    D.label("DC_BST", 77.47, y, "R")

    # 4 Cuk inverter: DC_VIN -> L202 -> SW2 -> C208 -> node (D203 to G) -> L203 -> DC_NEG (C209, R207, R205/C210 to FB2)
    y = 436.88
    D.text("4 Cuk -12.0 V", 15.24, 426.72)
    D.wire((22.86, y), (25.4, y))
    D.label("DC_VIN", 22.86, y, "L")
    l2 = D.part("L202", 29.21, y, 90, {"1": "DC_VIN", "2": "DC_SW2"})
    D.wire(l2["2"], (36.83, y))
    D.stub((36.83, y), "U", "DC_SW2")
    D.junction(36.83, y)
    c8 = D.part("C208", 40.64, y, 90, {"1": "DC_SW2", "2": "DC_CUK"})
    d3 = D.part("D203", 48.26, y + 3.81, 90, {"2": "DC_CUK", "1": G})              # A top, K bottom
    D.power("gnd", *d3["1"])
    l3 = D.part("L203", 60.96, y, 90, {"1": "DC_CUK", "2": "DC_NEG"})
    D.wire(c8["2"], (48.26, y), l3["1"])
    D.junction(48.26, y)
    c9 = D.part("C209", 68.58, y + 3.81, 0, {"1": "DC_NEG", "2": G})
    D.power("gnd", *c9["2"])
    r7 = D.part("R207", 77.47, y + 3.81, 0, {"1": "DC_NEG", "2": G})
    D.power("gnd", *r7["2"])
    r5 = D.part("R205", 86.36, y + 3.81, 0, {"1": "DC_NEG", "2": "DC_FB2"})
    r6 = D.part("R206", 86.36, y + 15.24, 0, {"1": "DC_FB2", "2": "DC_VREF"})
    c10 = D.part("C210", 95.25, y + 3.81, 0, {"1": "DC_NEG", "2": "DC_FB2"})
    yf = round(y + 8.89, 2)
    D.wire(r5["2"], (86.36, yf), r6["1"])
    D.wire(c10["2"], (95.25, yf), (86.36, yf))
    D.wire((95.25, yf), (100.33, yf))
    D.label("DC_FB2", 100.33, yf, "R")
    D.junction(86.36, yf)
    D.junction(95.25, yf)
    D.stub(r6["2"], "D", "DC_VREF")
    D.wire(l3["2"], (68.58, y), (77.47, y), (86.36, y), (95.25, y), (100.33, y))
    for x in (68.58, 77.47, 86.36, 95.25):
        D.junction(x, y)
    D.label("DC_NEG", 100.33, y, "R")

    # 5/6 LDOs: DC_BST/DC_NEG -> RC (R208/C211, R209/C215) -> LDO -> raw rail (C out, divider + CFF, clamp Schottky)
    for (title, y, src, r_rc, c_in, uref, c_nr, r1, r2, c_ff, c_out, dcl, rail, label, dk) in (
            ("5 LDO raw + 20.28 V", 472.44, "DC_BST", "R208", "C211", "U202", "C212", "R210", "R211", "C214", "C213",
             "D204", PLUS, "+18V MAXIMUM", 270),
            ("6 LDO raw - -10.0 V", 510.54, "DC_NEG", "R209", "C215", "U203", "C216", "R212", "R213", "C218", "C217",
             "D205", MINUS, "-18V MAXIMUM", 90)):
        tag = "P" if rail == PLUS else "N"
        D.text(title, 15.24, y - 7.62)
        D.wire((19.05, y), (21.59, y))
        D.label(src, 19.05, y, "L")
        rr = D.part(r_rc, 25.4, y, 90, {"1": src, "2": f"DC_LDO{tag}"})
        ci = D.part(c_in, 31.75, y + 3.81, 0, {"1": f"DC_LDO{tag}", "2": G},
                    fld=((29.21, y + 6.35, "right"), (29.21, y + 8.89, "right")))
        D.power("gnd", *ci["2"])
        ux = 49.53
        u = D.part(uref, ux, y + 7.62, 0, {"8": f"DC_LDO{tag}", "5": f"DC_LDO{tag}", "6": f"DC_NR{tag}", "3": "NC",
                                            "1": rail, "2": f"DC_FB{tag}", "7": "NC", "4": G, "9": G},
                   fld=((ux - 10.16, y - 3.81, "left"), (ux + 1.27, y - 3.81, "left")))
        D.wire(rr["2"], (31.75, y), (34.29, y), u["8"])
        D.junction(31.75, y)
        D.wire(u["5"], (34.29, u["5"][1]), (34.29, y))
        D.junction(34.29, y)
        cn = D.part(c_nr, 26.67, u["6"][1] + 3.81, 0, {"1": f"DC_NR{tag}", "2": G}, fld=left(26.67, u["6"][1] + 3.81))
        D.wire(u["6"], cn["1"])
        D.power("gnd", *cn["2"])
        D.nc(*u["3"])
        D.nc(*u["7"])
        D.power("gnd", *u["4"])
        D.power("gnd", *u["9"])
        a = D.part(r1, 66.04, y + 3.81, 0, {"1": rail, "2": f"DC_FB{tag}"})
        bb = D.part(r2, 66.04, y + 13.97, 0, {"1": f"DC_FB{tag}", "2": G})
        ff = D.part(c_ff, 74.93, y + 3.81, 0, {"1": rail, "2": f"DC_FB{tag}"})
        co = D.part(c_out, 83.82, y + 3.81, 0, {"1": rail, "2": G})
        kk = {"1": rail, "2": G} if dk == 270 else {"1": G, "2": rail}          # Schottky: cathode to the higher rail
        dc = D.part(dcl, 92.71, y + 3.81, dk, kk)
        yf = round(y + 8.89, 2)
        D.wire(a["2"], (66.04, yf), bb["1"])
        D.wire(ff["2"], (74.93, yf), (66.04, yf), (63.5, yf), (63.5, u["2"][1]), u["2"])
        D.junction(66.04, yf)
        D.power("gnd", *bb["2"])
        D.power("gnd", *co["2"])
        D.power("gnd", *(dc["2"] if dk == 270 else dc["1"]))
        D.wire(u["1"], (66.04, y), (74.93, y), (83.82, y), (92.71, y), (100.33, y))
        for x in (66.04, 74.93, 83.82, 92.71):
            D.junction(x, y)
        D.label(label, 100.33, y, "R")

    # 7 off board (always last: the uuids and #PWR numbers above are running counters)
    d7 = D.part("D207", 111.76, 523.24, 90, {"1": G, "2": "-5V"})                # A top (-5V), K bottom (GND), as D205
    D.power("n5", *d7["2"])
    D.power("gnd", *d7["1"])
    D.text("7 D207 protects U13 (CEM3340): on the legs of C39,", 104.14, 533.4)
    D.text("   solder side, by hand; not a part of the PCB", 104.14, 535.94)
    return D


# ----------------------------------------------------------------------------------------------- insert / strip


def chunks(text):
    """{anchor: inserted text}; anchors are the ends of the last block of each section of the stage-1 schematic."""
    libs = {k: lib_symbol_text(k) for k in NEW_LIBS + OLD_LIBS}
    D = draw(libs)
    return {"lib": "".join(libs[k] for k in NEW_LIBS), "text": "".join(D.texts), "junction": "".join(D.junctions),
            "wire": "".join(D.wires), "label": "".join(D.labels), "no_connect": "".join(D.ncs),
            "symbol": "".join(D.symbols)}, D


def add_power(stage1):
    root = mo.parse(stage1)
    kids = root.kids
    ch, _ = chunks(stage1)
    edits = []
    lib = next(k for k in kids if k.head == "lib_symbols")
    close = stage1.rfind("\t)", lib.start, lib.end)
    edits.append((close, ch["lib"]))
    for head in ("text", "junction", "wire", "label", "no_connect", "symbol"):
        last = [k for k in kids if k.head == head][-1]
        _a, b = mo.line_span(stage1, last)
        edits.append((b, ch[head]))
    out, pos = [], 0
    for at, rep in sorted(edits):
        out.append(stage1[pos:at])
        out.append(rep)
        pos = at
    out.append(stage1[pos:])
    return "".join(out)


def strip_power(final):
    ch, _ = chunks(final)
    for k, v in ch.items():
        assert final.count(v) == 1, k
        final = final.replace(v, "", 1)
    return final


def renamed_from(text):
    """{Rev-A net name: reva_pin} read back from the global labels that make_orig_sch.py put on the wire pads."""
    _, pin_xy = mo.build(EURO.read_text(encoding="utf-8"))
    at = {xy: rp for rp, xy in pin_xy.items()}
    out = {}
    for k in mo.parse(text).kids:
        if k.head == "global_label":
            a = k.find("at").atoms
            out[k.atoms[0]] = at[(round(float(a[0]), 3), round(float(a[1]), 3))]
    return out


def stage1(text=None):
    """Stage 1 = the 6b schematic: make_orig_sch.build(euro, renamed), regenerated from euro (not read from the file)."""
    text = ORIG.read_text(encoding="utf-8") if text is None else text
    return mo.build(EURO.read_text(encoding="utf-8"), renamed_from(text))[0]


def expected():
    """({(ref, pin): net group}, labelled groups) of the new block (GNDPWR, +9V and the raw rails are existing nets)."""
    _, D = chunks("")
    return D.expect, D.label_names


REFS = sorted(design()["parts"], key=lambda r: (r[0], int(r[1:])))         # on the board
OFF = sorted(off_board())                                                   # by hand on the legs of another part


def net_name(group, labelled):
    """KiCad netlist name of a net group: None for NC pins, "" for an unlabelled internal net (automatic name)."""
    if group == "NC":
        return None
    if group.startswith("DC_"):
        return "/" + group if group in labelled else ""
    return group


# ----------------------------------------------------------------------------------------------- netlists.lock

LOCK = SYNTH / "data" / "netlists.lock"


def canonical_netlist(xml_path):
    """Netlist of the board without the export date/tool: {"nets": {name: sorted "REF.PIN"}, "parts": {ref: [value,
    footprint]}}; symbols with (on_board no) are left out (sc.nets.read_netlist, the same rule for the copper tools)."""
    from sc import nets as N
    return N.read_netlist(xml_path)


def off_board_pins(xml_path):
    """{ref: {pin: net}} of the symbols with (on_board no), recorded in the lock next to the board netlist."""
    from sc import nets as N
    return N.off_board_pins(xml_path)


def canonical_sha(canon):
    return hashlib.sha256(json.dumps(canon, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def write_lock(xml_path):
    """Update only the "orig" entry of data/netlists.lock (other entries, e.g. control_orig, are kept as they are)."""
    canon = canonical_netlist(xml_path)
    off, want = off_board_pins(xml_path), {r: {p: g for (x, p), g in expected()[0].items() if x == r} for r in OFF}
    if off != want:                                                            # an old export, or a part set off by accident
        raise ValueError(f"{xml_path}: parts off the board {off}, the design has {want}")
    lock = json.loads(LOCK.read_text()) if LOCK.exists() else {}
    lock.setdefault("task", "6b-2 (plan Task 6b step 3: Task 11 starts only with this file)")
    lock["rule"] = ("netlist_sha256 = sha256 of canonical_netlist() (tools/make_orig_power.py): JSON of nets {name: sorted"
                    " REF.PIN} and parts {ref: [value, footprint]}, sort_keys, separators (',', ':'); kicad-cli kicadxml export"
                    " (the raw .xml carries an export date, so its own hash is not stable); symbols with (on_board no) are left out")
    lock["orig"] = {"schematic": "sh101-synth-rb-orig/sh101-synth-rb-orig.kicad_sch",
                    "schematic_sha256": hashlib.sha256(ORIG.read_bytes()).hexdigest(),
                    "netlist_sha256": canonical_sha(canon), "nets": len(canon["nets"]), "parts": len(canon["parts"]),
                    "off_board": off_board_pins(xml_path)}
    lock.setdefault("euro", "frozen (Addendum 2, R11): not locked")
    lock.setdefault("control_orig", "to be added by Task C-3/C-5 (sh101-control-orig/); not part of this lock yet")
    LOCK.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n")
    return lock


# ----------------------------------------------------------------------------------------------- variants.json

VARIANTS = SYNTH / "data" / "variants.json"
RETURNED = {"R162": "D2 (обе платы — цепи Rev-A)", "JP1": "D6 (JP1 в orig остаётся; замкнут ли — по меди стр. 8, Task 11)"}


def update_variants():
    """Composition of `orig` in data/variants.json = the schematic: Rev-A parts (incl. R162, JP1) + the 6b-2 power block.

    Idempotent; only `variants.orig` (parts, n_parts, excluded.reva_only_parts, counts, power_6b2) and `power_variant_notes`
    change; the 5b placement data stay. The new parts are not placed (Task 5b follow-up / 13a)."""
    v = json.loads(VARIANTS.read_text())
    o = v["variants"]["orig"]
    base = [r for r in o["parts"] if r not in REFS and r not in RETURNED]
    parts = sorted(set(base) | set(RETURNED) | set(REFS))
    o["parts"] = parts
    o["n_parts"] = len(parts)
    o["excluded"]["reva_only_parts"] = []
    o["excluded"]["returned_to_orig"] = RETURNED
    o["counts"].update({"parts": len(parts), "parts_reva": len(base) + len(RETURNED), "parts_power_6b2": len(REFS),
                        "objects_schematic": len(parts) + o["counts"]["wire_pads"] + o["counts"]["mounting_MH"]})
    o["power_6b2"] = {
        "refs": REFS, "source": "tools/make_orig_power.py, data/power-orig.json (Task 6b-2 + audit 6c)",
        "placement": "не размещены (следствие Task 5b / Task 13a); R162 и JP1 тоже не размещены в orig",
        "area_estimate": design()["board_estimate"]}
    n = v["power_variant_notes"]
    n["status"] = ("решено: D1 (DC-DC от +9V, Task 6b-2), D2/D6 (R162, JP1 в orig); детали блока питания в orig.parts, "
                   "расстановка — Task 5b-следствие / 13a")
    for c in n["candidates"]:
        if c["where"].startswith("блок питания Roland"):
            c["orig"] = (f"нет (D1): вместо блока — DC-DC 6b-2, {len(REFS)} деталей SMD (U201-U204 ...), "
                         "variants.orig.power_6b2; отверстия T1-блока — unused_holes placement.json")
        elif c["where"].startswith("JP1") or c["where"] == "R162":
            c["orig"] = "есть (" + RETURNED["JP1" if c["where"].startswith("JP1") else "R162"].split(" ")[0] + "), не размещён"
    VARIANTS.write_text(json.dumps(v, indent=1, ensure_ascii=False) + "\n")
    return o["counts"]


# ----------------------------------------------------------------------------------------------- main


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="write the schematic, sym-lib-table")
    ap.add_argument("--lock", type=pathlib.Path, help="kicadxml netlist of the written schematic -> data/netlists.lock")
    ap.add_argument("--variants", action="store_true", help="update the orig composition in data/variants.json")
    a = ap.parse_args()
    base = stage1()                                  # 6b generator output (euro -> P pads), then the power block
    new = add_power(base)
    same = new == ORIG.read_text(encoding="utf-8")
    print(f"stage 1 from euro; power block adds {len(new) - len(base)} bytes; {len(REFS)} parts + {len(OFF)} off board; "
          f"file up to date: {same}")
    c = calc()
    print(json.dumps({k: v for k, v in c.items() if k != "points"}, indent=1))
    for k, v in c["points"].items():
        print(k, {kk: round(vv, 3) for kk, vv in v.items()})
    if a.write:
        ORIG.write_text(new, encoding="utf-8")
        (ORIG_DIR / "sym-lib-table").write_text(SYM_LIB)
        sha = lambda b: hashlib.sha256(b).hexdigest()
        for p in (ORIG, ORIG_DIR / "sym-lib-table", POWER_LIB, DATA):
            print(p.relative_to(REPO), sha(p.read_bytes()))
    if a.lock:
        print(json.dumps(write_lock(a.lock)["orig"], indent=1))
    if a.variants:
        print("variants.json orig counts:", update_variants())


if __name__ == "__main__":
    main()
