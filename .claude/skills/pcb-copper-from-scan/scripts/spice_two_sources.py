#!/usr/bin/env python3
"""ngspice on the same cut-out of the circuit, built twice from two independent sources of nodes, and compared.

  reference column : node of a pin = its net on the reference board (a trusted netlist; conductors are ideal)
  rebuilt column   : node of a pin = the copper island of its pad on the board rebuilt from the scan (board_dump.py)

A case lists parts as REF.PIN and never names a node.  That is the point: with nodes taken from the copper, a link that
is open, or two nets that are merged, shows up by itself.  A deck where the author toggles one resistor between
"closed" and "open" only repeats what the author already believes.  Plain python3 + an ngspice binary.

usage: spice_two_sources.py REF.json NEW.json CASES.json --ground-net NAME [--pinmap MAP.json] [--netlist NEW.xml]
                            [--models FILE.lib] [--ngspice PATH] [--decks DIR] [--out RESULT.json]

CASES.json: a list of cases
  {"name": "gate-out", "title": "GATE OUT pull-up",
   "parts": [["R", "R47"], ["Q", "Q9", "Q2SC1815"], ["D", "D17", "D1N4148"], ["C", "C19", 2.2e-11]],
   "extra": ["V14 {Q3.1} 0 14", "RLOAD {P99.1} 0 100k"],
   "probes": [["P99", "{P99.1}"]],
   "copper": [["Q3.1", "P21.1", 133.6, "bus -> pad, squares"]],
   "roles": {"Q9": {"C": "2", "B": "3", "E": "1"}},
   "standin": "100k load at the jack"}
  parts   R / C take pins 1 and 2 and the value printed on the board (a third item overrides it: a stand-in value);
          Q and D need a model name and pin roles -- from "roles", else from the pinfunction of --netlist (KiCad XML).
  extra   SPICE lines; {REF.PIN} becomes the node of that pin; every other node name is local (a stand-in part).
  probes  operating-point voltages to compare.  "ac": ["lin 4001 5.9meg 6.1meg", "{U6.2}"] compares the peak frequency.
  copper  rebuilt column only: series resistance in front of the second pin, in squares of 35 um copper
          (0.491 mOhm per square) -- put in the measured path where it can matter (supply, long thin track).
  standin free text: what is not on this board and was assumed, the same in both columns.

A pin missing in either source, or a value that is not a number, stops that case -- no node is invented.
Exit code 1 when any case differs.
"""
import json
import math
import pathlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

SQ = 0.491e-3
DEFAULT_MODELS = """.model Q2SC1815 NPN(Is=2.04f Xti=3 Eg=1.11 Vaf=6 Bf=400 Ikf=20m Xtb=1.5 Br=3.377 Rc=1 Cjc=1p Mjc=.3333 Vjc=.75 Fc=.5 Cje=25p Mje=.3333 Vje=.75 Tr=450n Tf=20n)
.model Q2SA1015 PNP(Is=295.1E-18 Xti=3 Eg=1.11 Vaf=100 Bf=110 Xtb=1.5 Br=10.45 Rc=15 Cjc=66.2p Mjc=.999 Vjc=.75 Fc=.5 Cje=5p Mje=.3333 Vje=.75 Tr=10n Tf=1.661n)
.model D1N4148 D(IS=2.682n N=1.836 RS=0.5666 CJO=4p M=0.3333 VJ=0.5 TT=20n BV=100 IBV=1u)
"""


class Stop(Exception):
    pass


def opt(a, name, default=None):
    if name in a:
        i = a.index(name)
        v = a[i + 1]
        del a[i:i + 2]
        return v
    return default


def value(txt):
    t = str(txt).strip().split()[0] if str(txt).strip() else ""
    m = re.fullmatch(r"([0-9]*\.?[0-9]+)([pnuµmkKMGR]?)([0-9]*)", t)
    if not m:
        raise Stop("value %r is not a number: give a stand-in value in the case" % txt)
    a, u, b = m.groups()
    num = float(a + ("." + b if b and "." not in a else b))
    return num * {"": 1, "R": 1, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}[u]


def main():
    a = sys.argv[1:]
    ground = opt(a, "--ground-net")
    pinmap = json.load(open(opt(a, "--pinmap"))) if "--pinmap" in a else {}
    netlist = opt(a, "--netlist")
    models = pathlib.Path(opt(a, "--models")).read_text() if "--models" in a else DEFAULT_MODELS
    ng = opt(a, "--ngspice", "ngspice")
    decks = pathlib.Path(opt(a, "--decks", "decks"))
    out_path = opt(a, "--out")
    if len(a) != 3 or not ground:
        sys.exit(__doc__)
    ref, new, cases = (json.load(open(p)) for p in a)
    pm = {tuple(k.split(".", 1)): tuple(v.split(".", 1)) for k, v in pinmap.items()}
    REF, NEW, RVAL, NVAL = {}, {}, {}, {}
    for p in ref["pads"]:
        if p["ref"]:
            REF.setdefault((p["ref"], str(p["num"])), set()).add(p["net"])
            RVAL[p["ref"]] = p.get("val", "")
    for p in new["pads"]:
        if p["ref"]:
            NEW.setdefault((p["ref"], str(p["num"])), set()).add(p["island"])
            NVAL[p["ref"]] = p.get("val", "")
    ROLE = {}
    if netlist:
        for n in ET.parse(netlist).getroot().find("nets"):
            for x in n.findall("node"):
                f = (x.get("pinfunction") or "").split("_")[0]
                if f:
                    ROLE.setdefault(x.get("ref"), {})[f] = x.get("pin")
    # ground of the rebuilt board = the island that holds most pins whose reference net is the ground net
    votes = {}
    for k, isls in NEW.items():
        rk = pm.get(k, k)
        if rk in REF and ground in REF[rk]:
            for i in isls:
                votes[i] = votes.get(i, 0) + 1
    if not votes:
        sys.exit("no pin of reference net %r found on both boards" % ground)
    gnd_island = max(votes, key=votes.get)

    def node_ref(r, p):
        k = pm.get((r, p), (r, p))
        if k not in REF:
            raise Stop("pin %s.%s is not on the reference board" % (r, p))
        if len(REF[k]) != 1:
            raise Stop("pin %s.%s has %d nets on the reference" % (r, p, len(REF[k])))
        n = next(iter(REF[k]))
        return "0" if n == ground else "A:" + n

    def node_new(r, p):
        if (r, p) not in NEW:
            raise Stop("pin %s.%s is not on the rebuilt board" % (r, p))
        if len(NEW[(r, p)]) != 1:
            raise Stop("pin %s.%s sits on %d islands" % (r, p, len(NEW[(r, p)])))
        i = next(iter(NEW[(r, p)]))
        return "0" if i == gnd_island else "I:%s" % i

    PIN = re.compile(r"\{([A-Za-z0-9_]+)\.([A-Za-z0-9_]+)\}")

    def build(case, mode):
        node = node_ref if mode == "ref" else node_new
        names, lines, notes, alias = {"0": "0"}, [], [], {}

        def nn(raw):
            if raw not in names:
                names[raw] = "n%d" % len(names)
            return names[raw]
        if mode == "new":
            for pa, pb, sq, note in case.get("copper", []):
                ka, kb = tuple(pa.split(".", 1)), tuple(pb.split(".", 1))
                if node(*ka) == node(*kb):
                    alias[kb] = "CU:" + pb
                    lines.append("RCU%d %s %s %.6g" % (len(alias), nn(node(*ka)), nn(alias[kb]), sq * SQ))
                    notes.append("copper %s -> %s: %.1f mOhm (%s)" % (pa, pb, sq * SQ * 1e3, note))
                else:
                    notes.append("copper %s -> %s: different islands, no resistor inserted" % (pa, pb))

        def N(r, p):
            return nn(alias.get((r, p)) or node(r, p))
        for part in case.get("parts", []):
            kind, r = part[0], part[1]
            if kind in ("R", "C"):
                n1, n2 = N(r, "1"), N(r, "2")          # a missing pin stops the case before its value is looked at
                if len(part) > 2:
                    v = float(part[2])
                else:
                    if RVAL.get(r) != NVAL.get(r):
                        notes.append("value of %s differs: reference %r, rebuilt %r" % (r, RVAL.get(r), NVAL.get(r)))
                    v = value(RVAL.get(r) if mode == "ref" else NVAL.get(r))
                lines.append("%s%s %s %s %.6g" % (kind, r, n1, n2, v))
            elif kind in ("Q", "D"):
                roles = case.get("roles", {}).get(r) or ROLE.get(r) or {}
                need = ("C", "B", "E") if kind == "Q" else ("A", "K")
                if not all(k in roles for k in need):
                    raise Stop("pin roles %s of %s are unknown: give them in the case or pass --netlist" % ("/".join(need), r))
                if len(part) < 3:
                    raise Stop("%s needs a model name in the case" % r)
                lines.append("%s%s %s %s" % (kind, r, " ".join(N(r, roles[k]) for k in need), part[2]))
            else:
                raise Stop("unknown part kind %r" % kind)

        def sub(t):
            return PIN.sub(lambda m: N(m.group(1), m.group(2)), t)
        lines += [sub(l) for l in case.get("extra", [])]
        probes = [(lab, sub(p)) for lab, p in case.get("probes", [])]
        used = sorted(set(re.findall(r"\bn\d+\b", "\n".join(lines) + " " + " ".join(p for _, p in probes))))
        lines += ["RLK%s %s 0 1000meg" % (n, n) for n in used]      # a floating island still needs a DC path
        if "ac" in case:
            lines += [".ac " + case["ac"][0], ".control", "run", "let g = vdb(%s)" % sub(case["ac"][1]),
                      "meas ac gmax MAX g", "meas ac fmax WHEN g=gmax", ".endc"]
        else:
            lines += [".control", "op"] + ["print v(%s)" % p for _, p in probes] + [".endc"]
        return "\n".join(lines), probes, notes

    def run(name, deck, probes, ac):
        decks.mkdir(parents=True, exist_ok=True)
        f = decks / (name + ".cir")
        f.write_text("* " + name + "\n" + models + deck + "\n.end\n")
        r = subprocess.run([ng, "-b", f.name], capture_output=True, text=True, cwd=decks, timeout=180)
        text = r.stdout + r.stderr
        (decks / (name + ".log")).write_text(text)
        res = {}
        if ac:
            m = re.search(r"^\s*fmax\s*=\s*([-+0-9.eE]+)", text, re.M)
            if not m:
                raise Stop("ngspice gave no fmax (see %s.log)" % name)
            res["fmax"] = float(m.group(1))
            return res
        for lab, n in probes:
            if n == "0":
                res[lab] = 0.0
                continue
            m = re.search(r"^\s*v\(%s\)\s*=\s*([-+0-9.eE]+)" % re.escape(n), text, re.M | re.I)
            if not m:
                raise Stop("ngspice gave no v(%s) (see %s.log)" % (n, name))
            res[lab] = float(m.group(1))
        return res

    def partition(case):
        pins = set()
        for part in case.get("parts", []):
            pins |= {k for k in NEW if k[0] == part[1]}
        for t in case.get("extra", []) + [p for _, p in case.get("probes", [])] + ([case["ac"][1]] if "ac" in case else []):
            pins |= set(PIN.findall(t))
        by_net, by_isl = {}, {}
        for k in sorted(pins):
            x, y = node_ref(*k), node_new(*k)
            by_net.setdefault(x, set()).add(y)
            by_isl.setdefault(y, set()).add(x)
        name = lambda n: ground if n == "0" else n[2:]
        return ({name(x): sorted(name(y) for y in ys) for x, ys in by_net.items() if len(ys) > 1},
                {name(y): sorted(name(x) for x in xs) for y, xs in by_isl.items() if len(xs) > 1})

    def same(x, y, ac):
        return abs(x - y) / x < 50e-6 if ac else abs(x - y) <= max(0.01 * abs(x), 0.005)

    result, bad = {}, []
    print("reference netlist against rebuilt copper; ground island of the rebuilt board: %s (%d ground pins)" % (gnd_island, votes[gnd_island]))
    print("\n| case | quantity | reference (ideal conductors) | rebuilt copper | verdict |\n|---|---|---|---|---|")
    for case in cases:
        ac = "ac" in case
        try:
            opens, merged = partition(case)
            dr, pr, nr = build(case, "ref")
            dn, pn, nw = build(case, "new")
            rr, rn = run("cmp_%s_ref" % case["name"], dr, pr, ac), run("cmp_%s_new" % case["name"], dn, pn, ac)
        except Stop as e:
            print("| %s | - | - | - | STOPPED: %s |" % (case.get("title", case["name"]), e))
            result[case["name"]] = {"stopped": str(e)}
            bad.append(case["name"])
            continue
        keys = ["fmax"] if ac else [l for l, _ in case.get("probes", [])]
        ok = all(same(rr[k], rn[k], ac) for k in keys) and not opens and not merged
        if not ok:
            bad.append(case["name"])
        for j, k in enumerate(keys):
            unit = "Hz" if ac else "V"
            print("| %s | %s | %.6g %s | %.6g %s | %s |" % (case.get("title", case["name"]) if j == 0 else "", k, rr[k], unit, rn[k], unit,
                                                        "same" if same(rr[k], rn[k], ac) else "DIFFERS"))
        for n, isl in opens.items():
            print("| | open | net %s | islands %s | **open in the copper** |" % (n, ", ".join(isl)))
        for isl, nets in merged.items():
            print("| | merged | nets %s | one island %s | **merged in the copper** |" % (", ".join(nets), isl))
        for n in sorted(set(nr + nw)):
            print("| | note | | %s | |" % n)
        if case.get("standin"):
            print("| | stand-in | %s | same | |" % case["standin"])
        result[case["name"]] = {"reference": rr, "rebuilt": rn, "match": ok, "opens": opens, "merged": merged, "notes": sorted(set(nr + nw))}
    print("\ndiffering cases: %s" % (", ".join(bad) if bad else "none"))
    if out_path:
        pathlib.Path(out_path).write_text(json.dumps(result, indent=1, ensure_ascii=False))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
