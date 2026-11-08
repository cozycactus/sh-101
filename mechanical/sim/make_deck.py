#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Generate ngspice decks for the SH-101 CONTROL board from the KiCad XML netlist.

The KiCad schematic is the source of truth.  This script does not edit any
KiCad file.  It reads mechanical/sim/netlist/control.xml (exported with
`kicad-cli sch export netlist --format kicadxml`) and writes SPICE decks to
mechanical/sim/build/.

Usage:
    python3 make_deck.py                 # all decks
    python3 make_deck.py --only dc       # DC pot sweeps + switch tables
    python3 make_deck.py --only tran     # transient deck
    python3 make_deck.py --only check    # parts check only

The scripts are deterministic; running twice produces the same files.
"""

import argparse
import csv
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
XML = os.path.join(HERE, "netlist", "control.xml")
BUILD = os.path.join(HERE, "build")
RESULTS = os.path.join(HERE, "results")

# --------------------------------------------------------------------------
# net / value helpers
# --------------------------------------------------------------------------

def sanitize_net(name):
    """Turn a KiCad net name into a deterministic SPICE node name."""
    if name == "GNDPWR":
        return "0"
    table = {
        "+5V": "n5v",
        "+14V": "n14v",
        "+15V": "n15v",
        "GNDPWR": "0",
    }
    if name in table:
        return table[name]
    s = name
    s = re.sub(r"^Net-\(", "", s)
    s = re.sub(r"\)$", "", s)
    s = s.replace("+", "p").replace("-", "_")
    s = re.sub(r"[^A-Za-z0-9_]", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    if not s:
        s = "n"
    if s[0].isdigit():
        s = "n" + s
    return "n" + s if not s.startswith("n") else s


def parse_r(value):
    """Parse a resistor value such as 47k, 3k3, 2M2, 220, 1M."""
    s = value.strip().replace(" ", "")
    m = re.match(r"^([0-9]+(?:\.[0-9]+)?)([kKmMrR]?)([0-9]*)$", s)
    if not m:
        raise ValueError("cannot parse resistor value %r" % value)
    num, suffix, tail = m.groups()
    if suffix in ("k", "K"):
        mult = 1e3
    elif suffix in ("M",):
        mult = 1e6
    elif suffix in ("R", "r"):
        mult = 1.0
    else:
        mult = 1.0
    if tail:
        # 3k3 = 3.3 k, 2M2 = 2.2 M
        val = float(num + "." + tail) * mult
    else:
        val = float(num) * mult
    return val


def parse_c(value):
    """Parse a capacitor value such as 10n, 2.2u 50V, 10u 16V BP."""
    s = value.strip()
    m = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*([pnuµm]?)", s)
    if not m:
        raise ValueError("cannot parse capacitor value %r" % value)
    num, suffix = m.groups()
    mult = {
        "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "": 1.0
    }[suffix]
    return float(num) * mult


def parse_pot(value):
    """Return (ohms, taper) for 100kA / 100kB / 1MA."""
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)([kKmM])([AB])\s*$", value.strip())
    if not m:
        raise ValueError("cannot parse pot value %r" % value)
    num, suffix, taper = m.groups()
    mult = {"k": 1e3, "K": 1e3, "M": 1e6, "m": 1e6}[suffix]
    return float(num) * mult, taper


def fmt(x):
    """Compact SPICE number formatting."""
    if x == 0:
        return "0"
    if abs(x) >= 1e6:
        return "%.6gMeg" % (x / 1e6)
    if abs(x) >= 1e3:
        return "%.6gk" % (x / 1e3)
    return "%.6g" % x


# --------------------------------------------------------------------------
# board model
# --------------------------------------------------------------------------

class Board(object):
    def __init__(self, xml_path):
        root = ET.parse(xml_path).getroot()
        self.components = {}
        self.order = []
        for c in root.find("components"):
            ref = c.get("ref")
            self.components[ref] = {
                "ref": ref,
                "value": (c.findtext("value") or "").strip(),
                "footprint": (c.findtext("footprint") or "").strip(),
                "pins": {},
            }
            self.order.append(ref)
        self.nets = {}
        self.pin_net = {}
        for net in root.find("nets"):
            name = net.get("name")
            self.nets[name] = []
            for n in net.findall("node"):
                ref, pin = n.get("ref"), n.get("pin")
                self.nets[name].append((ref, pin))
                self.pin_net[(ref, pin)] = name
                if ref in self.components:
                    self.components[ref]["pins"][pin] = name
        self.node = {}
        self.node_label = {}
        for name in self.nets:
            n = sanitize_net(name)
            # collision safety
            base = n
            k = 2
            while n in self.node.values() and self.node.get(name) != n:
                n = base + "_%d" % k
                k += 1
            self.node[name] = n
            self.node_label[name] = name
        # ensure rails / ground exist even if no net element
        for nm, nd in (("+5V", "n5v"), ("+14V", "n14v"),
                       ("+15V", "n15v"), ("GNDPWR", "0")):
            self.node.setdefault(nm, nd)
            self.node_label.setdefault(nm, nm)

    def net(self, ref, pin):
        return self.node[self.pin_net[(ref, str(pin))]]

    def netname(self, ref, pin):
        return self.pin_net[(ref, str(pin))]

    def value(self, ref):
        return self.components[ref]["value"]

    def refs(self, prefix):
        out = []
        for ref in self.order:
            if re.match(r"^%s\d" % re.escape(prefix), ref):
                out.append(ref)
        return out

    def jpins(self):
        """Return list of (ref, pin, netname) for connector J1/J2/J4/J5/J6/J11."""
        out = []
        for ref in ("J1", "J2", "J4", "J5", "J6", "J11"):
            if ref not in self.components:
                continue
            for pin in sorted(self.components[ref]["pins"],
                              key=lambda p: int(p) if p.isdigit() else 999):
                net = self.pin_net.get((ref, pin))
                if net is not None:
                    out.append((ref, pin, net))
        return out

    def jnet(self, ref, pin):
        net = self.pin_net.get((ref, str(pin)))
        return self.node[net] if net else None


# --------------------------------------------------------------------------
# switch tables (from the service-manual sheet and the netlist pin names)
# --------------------------------------------------------------------------

SWITCHES = {
    "S2": {
        "label": "WAVEFORM (S2)",
        "positions": {
            "NOISE":    [(1, 2), (10, 6)],
            "RANDOM":   [(1, 3), (10, 7)],
            "SQUARE":   [(1, 4), (10, 8)],
            "TRIANGLE": [(1, 5), (10, 9)],
        },
    },
    "S3": {
        "label": "RANGE (S3)",
        "positions": {
            "2'":  [],
            "4'":  [(10, 7)],
            "8'":  [(1, 4)],
            "16'": [(1, 5), (10, 9)],
        },
    },
    "S6": {
        "label": "VCA MODE (S6)",
        "positions": {
            "GATE": [(2, 1)],
            "ENV":  [(2, 3)],
        },
    },
    "S7": {
        "label": "ENV MODE (S7)",
        "positions": {
            "GATE+TRIG": [(3, 2), (7, 6)],
            "OFF":       [],
            "LFO":       [(3, 4), (7, 8)],
        },
    },
    "SW4": {
        "label": "PULSE WIDTH source (SW4)",
        "positions": {
            "LFO": [(3, 1)],
            "MAN": [(3, 2)],
            "ENV": [(3, 4)],
        },
    },
    "SW5": {
        "label": "SUB octave (SW5)",
        "positions": {
            "1OCT": [(3, 1)],
            "2OCT": [(3, 2)],
            "BOTH": [(3, 4)],
        },
    },
}

DEFAULT_SW = {
    "S2": "TRIANGLE",
    "S3": "16'",
    "S6": "ENV",
    "S7": "GATE+TRIG",
    "SW4": "MAN",
    "SW5": "1OCT",
}

# Synth-side source resistance, where the original synth schematic gives one.
# (Values from mechanical/electrical-audit/connector-signals/connector-map-67.csv.)
SERIES = {
    ("J1", "3"): 0.0,
    ("J1", "4"): 68e3,
    ("J1", "7"): 0.0,
    ("J1", "9"): 15e3,      # transient only
    ("J1", "10"): 10e3,
    ("J1", "11"): 47e3,
    ("J2", "1"): 0.0,
    ("J2", "2"): 0.0,
    ("J2", "4"): 0.0,
    ("J4", "2"): 0.0,
    ("J4", "3"): 0.0,
    ("J5", "2"): 0.0,
    ("J5", "6"): 47e3,
    ("J5", "9"): 0.0,
    ("J6", "1"): 0.0,
    ("J6", "3"): 100e3,
    ("J6", "6"): 0.0,
    ("J6", "7"): 0.0,
    ("J11", "7"): 100e3,
    ("J11", "5"): 150.0,    # synth R66 to the MCU port
}

# Pot -> J contacts it drives (used for the DC sweep CSV).
# The mapping is derived from the netlist plus the U18B summing node:
# RV17/RV19/RV20/RV21 reach J5.5 only through U18B.
POT_PROBES = {
    "RV9":  [("J4", 1)],
    "RV10": [("J1", 8), ("J1", 9)],
    "RV11": [("J1", 12)],
    "RV12": [("J2", 3)],
    "RV13": [("J4", 6)],
    "RV14": [("J4", 5)],
    "RV15": [("J4", 4)],
    "RV16": [("J4", 7)],
    "RV17": [("J5", 5)],
    "RV18": [("J5", 2), ("J5", 3)],
    "RV19": [("J5", 5)],
    "RV20": [("J5", 5)],
    "RV21": [("J5", 5)],
    "RV22": [("J6", 4), ("J6", 6)],
    "RV23": [("J6", 6), ("J6", 10)],
    "RV24": [("J6", 8), ("J6", 9)],
    "RV25": [("J6", 5), ("J6", 6)],
}

# Additional internal probes for the transient plot.
TRAN_PROBES = [
    ("J2_1_saw", "J2", 1),
    ("Q41_B", "Q41", 3),
    ("Q41_C", "Q41", 2),
    ("U17B_Q", "U17", 13),
    ("U17A_Q", "U17", 1),
    ("U17A_QB", "U17", 2),
    ("SUB_bottom", "SW5", 3),
    ("J4_4_SUB", "J4", 4),
    ("J1_9_LFO", "J1", 9),
    ("Q40_B", "Q40", 3),
    ("Q40_C", "Q40", 2),
    ("J11_6_LED", "J11", 6),
    ("J1_4_PWR", "J1", 4),
    ("Q38_B", "Q38", 3),
    ("Q38_C", "Q38", 2),
    ("Q39_C", "Q39", 2),
    ("Q39_E", "Q39", 1),
    ("Q39_B", "Q39", 3),
    ("J1_3_BIAS", "J1", 3),
    ("J1_10_LFO", "J1", 10),
    ("J1_11_SQR", "J1", 11),
    ("U18A_OUT", "U18", 1),
    ("J1_12_RANGE", "J1", 12),
    ("J2_3_PWM", "J2", 3),
    ("J6_3_ENV", "J6", 3),
    ("J6_6_ENVCAP", "J6", 6),
    ("J5_6_KYBD", "J5", 6),
    ("Q42_E", "Q42", 1),
    ("U18B_IN", "U18", 6),
    ("J5_5_VCFCV", "J5", 5),
    ("J5_7_VCA", "J5", 7),
]

# --------------------------------------------------------------------------
# deck writer
# --------------------------------------------------------------------------

class Deck(object):
    def __init__(self, board, title):
        self.b = board
        self.lines = []
        self.title = title
        self.add(".title %s" % title)

    def add(self, line=""):
        self.lines.append(line)

    def text(self):
        return "\n".join(self.lines) + "\n"

    # ---- models ---------------------------------------------------------
    def models(self):
        self.add("* ------------------------------------------------------------")
        self.add("* Models: 2SC1815 / 2SA1015 are COMMUNITY Gummel-Poon models")
        self.add("* (rounded values recollected from common DIY/LTspice libraries,")
        self.add("* not vendor datasheet models).  1N4148 and the LED are generic.")
        self.add("* ------------------------------------------------------------")
        self.add(".model Q2SC1815 NPN(IS=1E-14 BF=200 VAF=100 IKF=0.3 ISE=1E-13")
        self.add("+ NE=1.5 BR=4 NR=1 VAR=100 IKR=0.1 ISC=1E-13 NC=1.5 RB=10")
        self.add("+ IRB=1E-4 RBM=1 RE=0.1 RC=1 CJE=2.5E-11 VJE=0.75 MJE=0.33")
        self.add("+ CJC=3.5E-12 VJC=0.75 MJC=0.33 FC=0.5 TF=4E-10 XTF=2 VTF=2")
        self.add("+ ITF=0.3 PTF=0 TR=1E-7 XTB=1.5 EG=1.11 XTI=3)")
        self.add(".model Q2SA1015 PNP(IS=1E-14 BF=180 VAF=100 IKF=0.3 ISE=1E-13")
        self.add("+ NE=1.5 BR=4 NR=1 VAR=100 IKR=0.1 ISC=1E-13 NC=1.5 RB=10")
        self.add("+ IRB=1E-4 RBM=1 RE=0.1 RC=1 CJE=3.0E-11 VJE=0.75 MJE=0.33")
        self.add("+ CJC=4.0E-12 VJC=0.75 MJC=0.33 FC=0.5 TF=5E-10 XTF=2 VTF=2")
        self.add("+ ITF=0.3 PTF=0 TR=1E-7 XTB=1.5 EG=1.11 XTI=3)")
        self.add(".model D1N4148 D(IS=2.52E-9 N=1.752 RS=0.568 CJO=4P M=0.4 TT=20N)")
        self.add(".model DLED D(IS=1E-20 N=1.8 RS=10 CJO=10P)")
        self.add("* TL022: GENERIC behavioural op-amp, GBW~0.5MHz, slew~0.5V/us,")
        self.add("* single supply +14V/GND, output rail-limited to 0.5..13.5V.")
        self.add(".subckt TL022 inp inn out vcc vee")
        self.add("B1 0 x I = 398u*tanh((V(inp)-V(inn))/0.159)")
        self.add("R1 x 0 10Meg")
        self.add("C1 x 0 796p")
        self.add("B2 out 0 V = max(V(vee)+0.5, min(V(vcc)-0.5, V(x)))")
        self.add("Rout out 0 1Meg")
        self.add(".ends TL022")
        self.add(".options gmin=1e-12 abstol=1e-10 vntol=1e-6 reltol=1e-4")
        self.add("+ itl1=500 itl2=500 rshunt=1e12")
        self.add("")

    # ---- passive parts --------------------------------------------------
    def passives(self):
        self.add("* ---- resistors, capacitors, diodes, transistors ------------")
        for ref in self.b.order:
            if re.match(r"^R\d", ref):
                v = parse_r(self.b.value(ref))
                self.add("%s %s %s %s" % (
                    ref, self.b.net(ref, 1), self.b.net(ref, 2), fmt(v)))
            elif re.match(r"^C\d", ref):
                v = parse_c(self.b.value(ref))
                self.add("%s %s %s %s" % (
                    ref, self.b.net(ref, 1), self.b.net(ref, 2), fmt(v)))
        for ref in self.b.order:
            if re.match(r"^D\d", ref):
                val = self.b.value(ref).upper()
                model = "DLED" if val == "LED" else "D1N4148"
                self.add("%s %s %s %s" % (
                    ref, self.b.net(ref, 2), self.b.net(ref, 1), model))
        for ref in self.b.order:
            if re.match(r"^Q\d", ref):
                val = self.b.value(ref)
                model = "Q2SC1815" if val == "2SC1815" else "Q2SA1015"
                self.add("%s %s %s %s %s" % (
                    ref, self.b.net(ref, 2), self.b.net(ref, 3),
                    self.b.net(ref, 1), model))
        self.add("")

    # ---- pots -----------------------------------------------------------
    def pot_fixed(self, ref):
        r, taper = parse_pot(self.b.value(ref))
        f = 0.1 if taper == "A" else 0.5
        n1, n2, n3 = (self.b.net(ref, p) for p in (1, 2, 3))
        if n1 != n2:
            self.add("Rpot_%s_1W %s %s %s" % (ref, n1, n2, fmt(r * (1.0 - f))))
        if n2 != n3:
            self.add("Rpot_%s_W3 %s %s %s" % (ref, n2, n3, fmt(r * f)))

    def pot_swept(self, ref):
        r, taper = parse_pot(self.b.value(ref))
        n1, n2, n3 = (self.b.net(ref, p) for p in (1, 2, 3))
        k = "k_%s" % ref
        self.add("VK_%s %s 0 0" % (ref, k))
        if taper == "A":
            f = "pow(min(max(V(%s),0),1),3.321928094887362)" % k
        else:
            f = "min(max(V(%s),0),1)" % k
        if n1 != n2:
            self.add("Bpot_%s_1W %s %s I = (V(%s)-V(%s))/(%s*(1-(%s))+1e-3)" % (
                ref, n1, n2, n1, n2, fmt(r), f))
        if n2 != n3:
            self.add("Bpot_%s_W3 %s %s I = (V(%s)-V(%s))/(%s*(%s)+1e-3)" % (
                ref, n2, n3, n2, n3, fmt(r), f))

    def pots(self, target=None):
        self.add("* ---- potentiometers / sliders ------------------------------")
        for ref in self.b.refs("RV"):
            if ref == target:
                self.pot_swept(ref)
            else:
                self.pot_fixed(ref)
        self.add("")

    # ---- switches -------------------------------------------------------
    def switches(self, positions):
        self.add("* ---- switches ---------------------------------------------")
        for sw, pos in positions.items():
            pairs = SWITCHES[sw]["positions"][pos]
            for i, (a, b) in enumerate(pairs):
                na = self.b.components[sw]["pins"].get(str(a))
                nb = self.b.components[sw]["pins"].get(str(b))
                if na is None or nb is None:
                    continue
                if na.startswith("unconnected-") or nb.startswith("unconnected-"):
                    continue
                self.add("Rsw_%s_%d %s %s 1e-3" % (
                    sw, i, self.b.node[na], self.b.node[nb]))
        self.add("")

    # ---- U18 op-amps ----------------------------------------------------
    def opamps(self):
        self.add("* ---- U18 TL022 (generic macro) ------------------------------")
        self.add("XU18A %s %s %s %s 0 TL022" % (
            self.b.net("U18", 3), self.b.net("U18", 2),
            self.b.net("U18", 1), self.b.net("U18", 8)))
        self.add("XU18B %s %s %s %s 0 TL022" % (
            self.b.net("U18", 5), self.b.net("U18", 6),
            self.b.net("U18", 7), self.b.net("U18", 8)))
        self.add("")

    # ---- U17 CD4013 -----------------------------------------------------
    def ff_xspice(self):
        self.add("* ---- U17 CD4013: XSPICE d_dff, VDD=+14V --------------------")
        self.add("VU17_0 d0 0 0")
        self.add("Aadc_clkb [%s] [u17b_clk_d] adc_bridge" % self.b.net("U17", 11))
        self.add("Aadc_clka [%s] [u17a_clk_d] adc_bridge" % self.b.net("U17", 3))
        self.add("Aadc_sb [d0] [u17b_s_d] adc_bridge")
        self.add("Aadc_rb [d0] [u17b_r_d] adc_bridge")
        self.add("Aadc_sa [d0] [u17a_s_d] adc_bridge")
        self.add("Aadc_ra [d0] [u17a_r_d] adc_bridge")
        self.add("Adff_u17b u17b_qb_d u17b_clk_d u17b_s_d u17b_r_d u17b_q_d u17b_qb_d d_dff")
        self.add("Adff_u17a u17a_qb_d u17a_clk_d u17a_s_d u17a_r_d u17a_q_d u17a_qb_d d_dff")
        self.add("Adac_u17bq [u17b_q_d] [%s] dac_bridge" % self.b.net("U17", 13))
        self.add("Adac_u17aq [u17a_q_d] [%s] dac_bridge" % self.b.net("U17", 1))
        self.add("Adac_u17aqb [u17a_qb_d] [%s] dac_bridge" % self.b.net("U17", 2))
        self.add("Adac_u17bqb [u17b_qb_d] [%s] dac_bridge" % self.b.net("U17", 12))
        self.add("Ru17a_qb %s 0 1Meg" % self.b.net("U17", 2))
        self.add("Ru17b_qb %s 0 1Meg" % self.b.net("U17", 12))
        self.add(".model adc_bridge adc_bridge(in_low=4.2 in_high=9.8")
        self.add("+ rise_delay=10n fall_delay=10n)")
        self.add(".model dac_bridge dac_bridge(out_low=0 out_high=14)")
        self.add(".model d_dff d_dff(clk_delay=10n set_delay=10n reset_delay=10n)")
        self.add("")

    def ff_static(self, qb=0, qa=0):
        """Static FF state for DC sweeps: qb = U17B Q, qa = U17A Q (0/14 V)."""
        self.add("* ---- U17 CD4013 held static for the DC sweep ---------------")
        self.add("* q(U17B)=%g V, q(U17A)=%g V; the transient deck simulates the FF." % (qb, qa))
        self.add("VU17BQ %s 0 %g" % (self.b.net("U17", 13), qb))
        self.add("VU17AQ %s 0 %g" % (self.b.net("U17", 1), qa))
        self.add("VU17BQB u17b_qb_a 0 %g" % (14 - qb))
        self.add("VU17AQB u17a_qb_a 0 %g" % (14 - qa))
        self.add("Ru17b_qb u17b_qb_a 0 1Meg")
        self.add("Ru17a_qb u17a_qb_a 0 1Meg")
        self.add("")

    # ---- external network ----------------------------------------------
    def external_dc(self, load):
        self.add("* ---- external network: rails, synth-side sources, loads -----")
        self.add("V5 n5v 0 5")
        self.add("V14 n14v 0 14")
        self.add("V15 n15v 0 15")
        dc_sources = [
            ("J1", "3", 14.0),
            ("J1", "4", 14.0),
            ("J1", "7", 0.0),
            ("J1", "10", 2.5),
            ("J1", "11", 2.5),
            ("J2", "1", 2.5),
            ("J2", "2", 2.5),
            ("J2", "4", 2.5),
            ("J4", "2", 2.5),
            ("J4", "3", 2.5),
            ("J5", "2", 5.0),
            ("J5", "6", 2.5),
            ("J5", "9", 2.5),
            ("J6", "1", 0.0),
            ("J6", "3", 5.0),
            ("J6", "6", 5.0),
            ("J6", "7", 5.0),
            ("J11", "7", 2.5),
            ("J11", "5", 5.0),
        ]
        src_nets = {}
        for (jr, jp, v) in dc_sources:
            net = self.b.pin_net.get((jr, jp))
            if net is None:
                continue
            src_nets[net] = v
        for i, (jr, jp, v) in enumerate(dc_sources):
            net = self.b.pin_net.get((jr, jp))
            if net is None:
                continue
            rs = SERIES.get((jr, jp), 0.0)
            if rs:
                self.add("Vext_%02d src_%02d 0 %s" % (i, i, fmt(v)))
                self.add("Rext_%02d src_%02d %s %s" % (
                    i, i, self.b.node[net], fmt(rs)))
            else:
                self.add("Vext_%02d %s 0 %s" % (
                    i, self.b.node[net], fmt(v)))
        loads = {
            ("J1", "8"), ("J1", "9"), ("J1", "12"),
            ("J2", "3"),
            ("J4", "1"), ("J4", "4"), ("J4", "5"), ("J4", "6"), ("J4", "7"),
            ("J5", "3"), ("J5", "5"), ("J5", "7"),
            ("J6", "2"), ("J6", "4"), ("J6", "5"), ("J6", "8"), ("J6", "9"),
            ("J6", "10"),
            ("J11", "1"), ("J11", "2"), ("J11", "3"), ("J11", "4"),
            ("J11", "5"), ("J11", "6"),
        }
        used = set()
        idx = 0
        for (jr, jp) in sorted(loads):
            net = self.b.pin_net.get((jr, jp))
            if net is None or net in src_nets or net in used:
                continue
            used.add(net)
            self.add("Rload_%02d %s 0 %s" % (
                idx, self.b.node[net], "1G" if load == "open" else "100k"))
            idx += 1
        self.add("")

    def src(self, name, jr, jp, expr):
        net = self.b.pin_net[(jr, str(jp))]
        rs = SERIES.get((jr, str(jp)), 0.0)
        if rs:
            self.add("%s src_%s 0 %s" % (name, name, expr))
            self.add("Rser_%s src_%s %s %s" % (
                name, name, self.b.node[net], fmt(rs)))
        else:
            self.add("%s %s 0 %s" % (name, self.b.node[net], expr))

    def external_tran(self):
        self.add("* ---- external network: rails, pulse sources, 100k loads ----")
        self.add("V5 n5v 0 5")
        self.add("V14 n14v 0 14")
        self.add("V15 n15v 0 15")
        # synth-side sources (assumptions documented in README)
        self.src("VJ13", "J1", 3, "14")
        self.src("VJ14", "J1", 4, "PWL(0 0 80m 0 80.1m 14 160m 14 160.1m 0 200m 0)")
        self.src("VJ17", "J1", 7, "PULSE(0 5 20m 1u 1u 30m 100m)")
        self.src("VJ19", "J1", 9, "SIN(2.5 2.5 5)")
        self.src("VJ110", "J1", 10, "SIN(2.5 2.5 5)")
        self.src("VJ111", "J1", 11, "PULSE(0 5 0 10u 10u 100m 200m)")
        self.src("VJ21", "J2", 1, "SIN(2.5 2.5 220)")
        self.src("VJ22", "J2", 2, "PULSE(0 5 0 1u 1u 2.27m 4.545m)")
        self.src("VJ24", "J2", 4, "SIN(2.5 2.5 1000)")
        self.src("VJ42", "J4", 2, "SIN(2.5 1.5 1)")
        self.src("VJ43", "J4", 3, "SIN(2.5 2.5 5)")
        self.src("VJ52", "J5", 2, "5")
        self.src("VJ56", "J5", 6,
                 "PWL(0 0 40m 0 40.1m 1.5 80m 1.5 80.1m 3 120m 3 120.1m 4.5 160m 4.5 160.1m 2 200m 2)")
        self.src("VJ59", "J5", 9, "PULSE(0 5 0 10u 10u 50m 100m)")
        self.src("VJ61", "J6", 1, "PULSE(0 5 10m 1u 1u 40m 100m)")
        self.src("VJ63", "J6", 3,
                 "PWL(0 0 5m 5 50m 5 60m 0 100m 0 105m 5 150m 5 160m 0 200m 0)")
        self.src("VJ66", "J6", 6,
                 "PWL(0 0 5m 5 60m 5 70m 0 100m 0 105m 5 160m 5 170m 0 200m 0)")
        self.src("VJ67", "J6", 7, "5")
        self.src("VJ115", "J11", 5, "5")
        self.src("VJ117", "J11", 7,
                 "PWL(0 0 20m 0 20.1m 5 40m 5 40.1m 1 60m 1 60.1m 4 80m 4 80.1m 0 100m 0 100.1m 3 120m 3 120.1m 5 140m 5 140.1m 1 160m 1 160.1m 4 180m 4 180.1m 0 200m 0)")
        # loads
        loads = {
            ("J1", "8"), ("J1", "9"), ("J1", "12"),
            ("J2", "3"),
            ("J4", "1"), ("J4", "4"), ("J4", "5"), ("J4", "6"), ("J4", "7"),
            ("J5", "3"), ("J5", "5"), ("J5", "7"),
            ("J6", "2"), ("J6", "4"), ("J6", "5"), ("J6", "8"), ("J6", "9"),
            ("J6", "10"),
            ("J11", "1"), ("J11", "2"), ("J11", "3"), ("J11", "4"),
        }
        used = set()
        idx = 0
        for (jr, jp) in sorted(loads):
            net = self.b.pin_net.get((jr, jp))
            if net is None or net in used:
                continue
            used.add(net)
            self.add("Rload_%02d %s 0 100k" % (idx, self.b.node[net]))
            idx += 1
        # LED chain load: 1k to GND (approximate D40..D46 chain + drivers)
        self.add("Rledchain %s 0 1k" % self.b.net("J11", 6))
        self.add("")

    # ---- probes ---------------------------------------------------------
    def probes(self, probe_list):
        parts = []
        for label, ref, pin in probe_list:
            parts.append((label, self.b.pin_net[(ref, str(pin))]))
        return parts


# --------------------------------------------------------------------------
# deck builders
# --------------------------------------------------------------------------

def build_dc_pot(board, pot, load, outdir):
    d = Deck(board, "SH-101 CONTROL DC sweep %s, load=%s" % (pot, load))
    d.models()
    d.passives()
    d.pots(target=pot)
    d.switches(DEFAULT_SW)
    d.opamps()
    d.ff_static(qb=0, qa=0)
    d.external_dc(load)
    probes = []
    for jr, jp in POT_PROBES[pot]:
        probes.append((jr + "." + str(jp), board.pin_net[(jr, str(jp))]))
    # de-duplicate nets
    seen = set()
    plist = []
    for label, net in probes:
        if net in seen:
            continue
        seen.add(net)
        plist.append((label, net))
    d.add(".control")
    d.add("dc VK_%s 0 1 0.01" % pot)
    d.add("wrdata %s %s" % (
        os.path.relpath(os.path.join(outdir, "dc_%s.csv" % pot), HERE),
        " ".join("v(%s)" % board.node[net] for _, net in plist)))
    d.add(".endc")
    d.add(".end")
    return d.text()


def build_dc_switch(board, sw, pos, load, outdir):
    positions = dict(DEFAULT_SW)
    positions[sw] = pos
    d = Deck(board, "SH-101 CONTROL switch %s=%s, load=%s" % (sw, pos, load))
    d.models()
    d.passives()
    d.pots()
    d.switches(positions)
    d.opamps()
    d.ff_static(qb=0, qa=0)
    d.external_dc(load)
    # dump every J contact + a few switch/active nodes
    probes = []
    for jr, jp, net in board.jpins():
        if net.startswith("unconnected-"):
            continue
        probes.append(("%s.%s" % (jr, jp), net))
    extra = []
    for label, ref, pin in [
        ("SW4_common", "SW4", 3), ("SW4_LFO", "SW4", 1),
        ("SW4_MAN", "SW4", 2), ("SW4_ENV", "SW4", 4),
        ("SW5_common", "SW5", 3), ("SW5_1", "SW5", 1),
        ("SW5_2", "SW5", 2), ("SW5_4", "SW5", 4),
        ("U18A_OUT", "U18", 1), ("U18B_IN", "U18", 6),
        ("Q42_E", "Q42", 1),
    ]:
        extra.append((label, board.pin_net.get((ref, str(pin)))))
    seen = set()
    plist = []
    for label, net in probes + extra:
        if net is None or net in seen:
            continue
        if board.node[net] == "0":
            continue
        seen.add(net)
        plist.append((label, net))
    d.add("Vdummy dummy 0 0")
    d.add(".control")
    d.add("dc Vdummy 0 1 1")
    d.add("wrdata %s %s" % (
        os.path.relpath(os.path.join(outdir, "sw_%s_%s.csv" % (sw, re.sub(r"[^A-Za-z0-9]+", "_", pos))), HERE),
        " ".join("v(%s)" % board.node[net] for _, net in plist)))
    d.add(".endc")
    d.add(".end")
    return d.text(), plist


def build_tran(board, outdir, tag="control_tran", sw_overrides=None,
               fast_only=False):
    positions = dict(DEFAULT_SW)
    if sw_overrides:
        positions.update(sw_overrides)
    d = Deck(board, "SH-101 CONTROL transient: active nodes (%s)" % tag)
    d.models()
    d.passives()
    d.pots()
    d.switches(positions)
    d.opamps()
    d.ff_xspice()
    d.external_tran()
    probes = d.probes(TRAN_PROBES)
    seen = set()
    plist = []
    for label, net in probes:
        if net in seen:
            continue
        seen.add(net)
        plist.append((label, net))
    vectors = " ".join("v(%s)" % board.node[net] for _, net in plist)
    d.add(".control")
    d.add("tran 20u 20m 0 1u")
    d.add("linearize %s" % vectors)
    d.add("wrdata %s %s" % (
        os.path.relpath(os.path.join(outdir, "tran_%s_fast.csv" % tag), HERE), vectors))
    if not fast_only:
        d.add("tran 0.2m 200m 0 2u")
        d.add("linearize %s" % vectors)
        d.add("wrdata %s %s" % (
            os.path.relpath(os.path.join(outdir, "tran_%s_slow.csv" % tag), HERE), vectors))
    d.add(".endc")
    d.add(".end")
    return d.text(), plist


# --------------------------------------------------------------------------
# parts check
# --------------------------------------------------------------------------

def parts_check(board):
    rows = []
    for ref in board.order:
        c = board.components[ref]
        val = c["value"]
        kind = ""
        deck = ""
        status = ""
        if re.match(r"^R\d", ref):
            kind = "R"
            ohms = parse_r(val)
            deck = "%s %s %s %s" % (ref, board.net(ref, 1), board.net(ref, 2), fmt(ohms))
            status = "OK"
        elif re.match(r"^C\d", ref):
            kind = "C"
            farad = parse_c(val)
            deck = "%s %s %s %s" % (ref, board.net(ref, 1), board.net(ref, 2), fmt(farad))
            status = "OK"
        elif re.match(r"^D\d", ref):
            kind = "D"
            model = "DLED" if val.upper() == "LED" else "D1N4148"
            deck = "%s %s %s %s" % (ref, board.net(ref, 2), board.net(ref, 1), model)
            status = "OK"
        elif re.match(r"^Q\d", ref):
            kind = "Q"
            model = "Q2SC1815" if val == "2SC1815" else "Q2SA1015"
            deck = "%s C=%s B=%s E=%s %s" % (
                ref, board.net(ref, 2), board.net(ref, 3), board.net(ref, 1), model)
            status = "OK"
        elif re.match(r"^RV\d", ref):
            kind = "RV"
            ohms, taper = parse_pot(val)
            deck = "%s = %s, taper %s" % (ref, fmt(ohms), taper)
            status = "OK"
        elif ref in SWITCHES:
            kind = "SW"
            deck = "%s = %s" % (ref, SWITCHES[ref]["label"])
            status = "OK"
        elif ref == "U17":
            kind = "U"
            deck = "XSPICE d_dff, VDD=+14V"
            status = "OK"
        elif ref == "U18":
            kind = "U"
            deck = "2x TL022 generic macro"
            status = "OK"
        elif re.match(r"^J\d", ref):
            kind = "J"
            deck = "connector (boundary; external sources/loads)"
            status = "boundary"
        elif re.match(r"^H\d", ref):
            kind = "H"
            deck = "mounting hole (mechanical, not simulated)"
            status = "mechanical"
        else:
            kind = "?"
            deck = "NOT SIMULATED"
            status = "ERROR"
        rows.append({
            "ref": ref, "kind": kind, "value": val,
            "deck": deck, "status": status,
        })
    return rows


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml", default=XML)
    ap.add_argument("--build", default=BUILD)
    ap.add_argument("--results", default=RESULTS)
    ap.add_argument("--only", choices=["all", "dc", "tran", "check"], default="all")
    args = ap.parse_args()

    board = Board(args.xml)
    os.makedirs(args.build, exist_ok=True)
    os.makedirs(args.results, exist_ok=True)

    # node map
    with open(os.path.join(args.results, "node_map.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["net", "spice_node"])
        for net in sorted(board.nets):
            w.writerow([net, board.node[net]])

    # parts check
    rows = parts_check(board)
    with open(os.path.join(args.results, "parts_check.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ref", "kind", "value", "deck", "status"])
        w.writeheader()
        w.writerows(rows)
    bad = [r for r in rows if r["status"] == "ERROR"]
    if bad:
        print("ERROR: not simulated: %s" % ", ".join(r["ref"] for r in bad))
    print("parts check: %d components, %d OK, %d boundary/mechanical, %d errors" % (
        len(rows),
        sum(1 for r in rows if r["status"] == "OK"),
        sum(1 for r in rows if r["status"] in ("boundary", "mechanical")),
        len(bad)))

    if args.only in ("all", "dc"):
        for load in ("open", "100k"):
            outdir = os.path.join(args.build, "dc_%s" % load)
            os.makedirs(outdir, exist_ok=True)
            for pot in board.refs("RV"):
                txt = build_dc_pot(board, pot, load, outdir)
                with open(os.path.join(outdir, "pot_%s.cir" % pot), "w") as f:
                    f.write(txt)
            for sw in SWITCHES:
                for pos in SWITCHES[sw]["positions"]:
                    txt, plist = build_dc_switch(board, sw, pos, load, outdir)
                    safe = re.sub(r"[^A-Za-z0-9]+", "_", pos)
                    with open(os.path.join(outdir, "sw_%s_%s.cir" % (sw, safe)), "w") as f:
                        f.write(txt)
                    with open(os.path.join(args.results, "sw_%s_%s_probes.csv" % (sw, safe)), "w", newline="") as f:
                        w = csv.writer(f)
                        w.writerow(["label", "net"])
                        for label, net in plist:
                            w.writerow([label, net])
        print("DC decks written to %s" % args.build)

    if args.only in ("all", "tran"):
        outdir = os.path.join(args.build, "tran")
        os.makedirs(outdir, exist_ok=True)
        # main transient: SW4=LFO so the PWM path is exercised
        txt, plist = build_tran(board, outdir, tag="control_tran",
                                sw_overrides={"SW4": "LFO"})
        with open(os.path.join(outdir, "control_tran.cir"), "w") as f:
            f.write(txt)
        with open(os.path.join(args.results, "tran_probes.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["label", "net"])
            for label, net in plist:
                w.writerow([label, net])
        # SUB switch variants: 2 OCT and BOTH (diode OR)
        for tag, sw5 in (("sub_2oct", "2OCT"), ("sub_both", "BOTH")):
            txt, _ = build_tran(board, outdir, tag=tag,
                                sw_overrides={"SW4": "LFO", "SW5": sw5},
                                fast_only=True)
            with open(os.path.join(outdir, "%s.cir" % tag), "w") as f:
                f.write(txt)
        print("transient decks written to %s" % outdir)


if __name__ == "__main__":
    main()
