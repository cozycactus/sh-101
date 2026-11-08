"""Compare the service-manual transcript (scan/region_*.json) with the control
schematic netlist (cmp/control.json). Prints differences only.

Scan names are translated to KiCad references; pins whose number the scan
cannot fix (two-pin parts, pot ends, switch contacts) are matched by trying
every assignment and keeping the one that agrees best with the fixed pins.
"""
import itertools
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCAN = HERE.parent / "scan"
NETLIST = HERE / "control.json"
if "--netlist" in sys.argv:          # optional: compare against another netlist
    i = sys.argv.index("--netlist")
    if i + 1 >= len(sys.argv):
        raise SystemExit("--netlist needs a path")
    NETLIST = Path(sys.argv[i + 1])
    del sys.argv[i:i + 2]
ctl = json.load(open(NETLIST))
K_PARTS, K_NETS = ctl["parts"], ctl["nets"]
PIN2NET = {p: n for n, ps in K_NETS.items() for p in ps}

# connector contact number -> KiCad connector pin (filled from what the scan shows)
CONTACTS = {}
for k in range(1, 13): CONTACTS[k] = f"J1.{k}"
for k in range(42, 49): CONTACTS[k] = f"J11.{k-41}"
for k in range(57, 62): CONTACTS[k] = f"J2.{k-56}"
for k in range(62, 70): CONTACTS[k] = f"J4.{k-61}"
for k in range(74, 83): CONTACTS[k] = f"J5.{k-73}"
for k in range(83, 93): CONTACTS[k] = f"J6.{k-82}"
extra = json.loads(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].startswith('{') else {}
CONTACTS.update({int(k): v for k, v in extra.items()})
# Declared out, like S1 (Task 5h, user decision 2026-11-07): the SW-board connectors J7 (contacts 49-56) and J8
# (26-33) left the control board; the 1U tile cable plugs straight into synth J7 / J8.  J7 / J8 are reported as missing
# parts; their contacts are read at the tile end of the cable, J1_tile (verify_summary union: the tile's J1, pin k =
# tools/swboard_split.RIBBON[k-1]: 1-8 -> J7.49-56, 9-16 -> J8.1-8; Task 14 re-cuts the tile into two 1x8 cables and
# must update this map), so the switch and LED wiring of the tile stays anchored to the contacts.
DECLARED_OUT = {**{k: "J7" for k in range(49, 57)}, **{k: "J8" for k in range(26, 34)}}
TILE_CABLE = {**{k: f"J1_tile.{k - 48}" for k in range(49, 57)}, **{k: f"J1_tile.{k - 17}" for k in range(26, 34)}}
if set(DECLARED_OUT) & set(CONTACTS):
    raise SystemExit(f"contacts {sorted(set(DECLARED_OUT) & set(CONTACTS))} are declared out (Task 5h)")

RAILS = {"+5V", "+14V", "+15V", "GND", "+9V", "-15V"}
DECLARED = set()            # declared-out connectors whose contacts the scan names (Task 5h: J7, J8)


ALIAS = {"R_TR42E": "R195"}
IC17_SWAP = {str(a): str(b) for a, b in [(1,13),(2,12),(3,11),(4,10),(5,9),(6,8),(13,1),(12,2),(11,3),(10,4),(9,5),(8,6),(7,7),(14,14)]}

def kref(scan_ref):
    scan_ref = ALIAS.get(scan_ref, scan_ref)
    m = re.match(r"([A-Z]+)(\d+)$", scan_ref)
    if not m:
        return scan_ref
    p, n = m.groups()
    if p == "VR": return f"RV{n}"
    if p == "TR": return f"Q{n}"
    if p == "IC": return f"U{n}"
    if p == "S" and f"SW{n}" in K_PARTS: return f"SW{n}"
    return scan_ref


def kpins(ref):
    pins = sorted({p.split(".", 1)[1] for ps in K_NETS.values() for p in ps if p.split(".", 1)[0] == ref})
    pins = [p for p in pins if p != "MP" and not p.startswith("MH")]
    if ref.startswith("RV"):
        pins = [p for p in pins if p != "2"]  # the wiper is a fixed role
    return pins


def translate(member):
    """Return ('fixed', 'REF.PIN') | ('amb', REF, role) | ('rail', name) | ('contact', n) | ('unknown', m)."""
    if member in RAILS:
        return ("rail", member)
    m = re.match(r"P(\d+)$", member)
    if m:
        n = int(m.group(1))
        if n in DECLARED_OUT:
            DECLARED.add(DECLARED_OUT[n])
            return ("fixed", TILE_CABLE[n])
        return ("fixed", CONTACTS[n]) if n in CONTACTS else ("contact", n)
    ref, _, role = member.partition(".")
    r = kref(ref)
    if r not in K_PARTS:
        return ("missing", r, role)
    if r.startswith("D"):
        if role in ("A", "K"): return ("fixed", f"{r}.{'2' if role == 'A' else '1'}")
    if r.startswith("Q"):
        if role in ("E", "C", "B"): return ("fixed", f"{r}.{ {'E': '1', 'C': '2', 'B': '3'}[role]}")
    if r.startswith("U") and role.isdigit():
        if r == "U17" and "--swap17" in sys.argv: role = IC17_SWAP[role]
        return ("fixed", f"{r}.{role}")
    if r.startswith("RV") and role == "W":
        return ("fixed", f"{r}.2")
    return ("amb", r, role or "_")


scan_nets, scan_parts = [], {}
for f in sorted(SCAN.glob("region_*.json")):
    d = json.load(open(f))
    for p in d.get("parts", []):
        scan_parts.setdefault(p["ref"], p)
    for n in d.get("nets", []):
        if n.get("variant") == "FIG-A":  # the board follows FIG-B (R13, R14, R167 220k)
            continue
        rail = (n.get("name") or "").rstrip("?")
        if rail in RAILS:  # the transcripts carry rails as the net name, not as a member
            n = {**n, "pins": list(n["pins"]) + [rail]}
        scan_nets.append({**n, "src": f.stem})

# merge scan nets that share a member (regions overlap); rails merge by name
parent = list(range(len(scan_nets)))
def find(i):
    while parent[i] != i:
        parent[i] = parent[parent[i]]; i = parent[i]
    return i
owner = {}
for i, n in enumerate(scan_nets):
    if n.get("name") == "NC":
        continue
    keys = set(n["pins"])
    for k in keys:
        # a two-pin part name sits in two nets, so it can't be a merge key
        t = translate(k)
        if t[0] == "amb" and not (t[1].startswith("S") or t[1].startswith("SW")):
            continue
        if t[0] == "amb":
            continue
        if k in owner: parent[find(i)] = find(owner[k])
        else: owner[k] = i
groups = defaultdict(lambda: {"pins": set(), "names": set(), "uncertain": False, "notes": []})
for i, n in enumerate(scan_nets):
    if n.get("name") == "NC":
        continue
    g = groups[find(i)]
    g["pins"] |= set(n["pins"]); g["uncertain"] |= bool(n.get("uncertain"))
    if n.get("name"): g["names"].add(n["name"])
scan_groups = list(groups.values())

# map each scan group to KiCad nets via its fixed members
fixed_net = []
for g in scan_groups:
    ks = set()
    for m in g["pins"]:
        t = translate(m)
        if t[0] == "fixed" and t[1] in PIN2NET: ks.add(PIN2NET[t[1]])
        if t[0] == "rail":
            rail = {"GND": ["GND", "GNDPWR"]}.get(t[1], [t[1]])
            ks |= {r for r in rail if r in K_NETS}
    fixed_net.append(ks)

# resolve ambiguous members per part
amb = defaultdict(list)  # kicad ref -> [(group index, role)]
for gi, g in enumerate(scan_groups):
    for m in g["pins"]:
        t = translate(m)
        if t[0] == "amb": amb[t[1]].append((gi, t[2]))
assign = {}
for _ in range(12):
    for ref, uses in amb.items():
        pins = kpins(ref)
        roles = uses
        # maximum bipartite matching: role -> pin whose net agrees with the role's net
        match = {}  # pin -> role index
        def try_role(i, seen):
            gi = roles[i][0]
            for p in pins:
                if p in seen or PIN2NET.get(f"{ref}.{p}") not in fixed_net[gi]:
                    continue
                seen.add(p)
                if p not in match or try_role(match[p], seen):
                    match[p] = i
                    return True
            return False
        for i in range(len(roles)):
            try_role(i, set())
        by_role = {i: p for p, i in match.items()}
        free = [p for p in pins if p not in match]
        for i, (gi, role) in enumerate(roles):
            p = by_role.get(i) or (free.pop(0) if free else None)
            if p is None:
                continue
            assign[(ref, gi, role)] = p
            net = PIN2NET.get(f"{ref}.{p}")
            unmatched = [j for j in range(len(roles)) if j not in by_role]
            forced = len(unmatched) == 1 and len(pins) == len(roles)
            if net and not fixed_net[gi] and (i in by_role or forced): fixed_net[gi].add(net)

# final per-group KiCad view
report = {"split": [], "merged": [], "unmatched_scan": [], "missing_parts": set(), "extra_parts": []}
kicad_to_groups = defaultdict(set)
for gi, g in enumerate(scan_groups):
    knets = defaultdict(list)
    for m in g["pins"]:
        t = translate(m)
        if t[0] == "fixed": knets[PIN2NET.get(t[1], "<no pin>")].append(m)
        elif t[0] == "amb":
            p = assign.get((t[1], gi, t[2]))
            knets[PIN2NET.get(f"{t[1]}.{p}", "<unassigned>")].append(m)
        elif t[0] == "rail":
            rail = [r for r in ({"GND": ["GND", "GNDPWR"]}.get(t[1], [t[1]])) if r in K_NETS]
            knets[rail[0] if rail else f"<no rail {t[1]}>"].append(m)
        elif t[0] == "missing": report["missing_parts"].add(t[1])
        elif t[0] == "contact": knets[f"<contact {t[1]} unmapped>"].append(m)
    for kn in knets: kicad_to_groups[kn].add(gi)
    real = {k: v for k, v in knets.items() if not k.startswith("<")}
    if len(real) > 1:
        report["split"].append({"scan": sorted(g["pins"]), "names": sorted(g["names"]), "uncertain": g["uncertain"],
                                "kicad": {k: sorted(v) for k, v in knets.items()}})
    if not real:
        report["unmatched_scan"].append({"scan": sorted(g["pins"]), "kicad": {k: sorted(v) for k, v in knets.items()}})
for kn, gis in kicad_to_groups.items():
    if kn.startswith("<") or kn in ("GND", "GNDPWR", "+5V", "+14V", "+15V"):
        continue
    if len(gis) > 1:
        report["merged"].append({"kicad": kn, "kicad_pins": K_NETS[kn], "scan_groups": [sorted(scan_groups[i]["pins"]) for i in gis]})

# KiCad pins that the scan never mentions (only for parts the scan has)
seen = set()
for gi, g in enumerate(scan_groups):
    for m in g["pins"]:
        t = translate(m)
        if t[0] == "fixed": seen.add(t[1])
        if t[0] == "amb" and (t[1], gi, t[2]) in assign: seen.add(f"{t[1]}.{assign[(t[1], gi, t[2])]}")
scan_k = {kref(r) for r in scan_parts}
report["extra_parts"] = sorted(r for r in K_PARTS if r not in scan_k and not r.startswith(("H", "J")))
report["kicad_pins_not_in_scan"] = sorted(p for n, ps in K_NETS.items() for p in ps
                                          if p.split(".")[0] in scan_k and p not in seen and not p.endswith(".MP")
                                          and not n.startswith("unconnected"))
report["values"] = []
for r, p in sorted(scan_parts.items()):
    k = kref(r)
    if k in K_PARTS:
        report["values"].append((r, p.get("value"), K_PARTS[k]["value"]))
report["missing_parts"] = sorted(report["missing_parts"] | {kref(r) for r in scan_parts if kref(r) not in K_PARTS}
                                | DECLARED)
json.dump(report, open(HERE / "diff.json", "w"), indent=1, default=list)
print(f"scan groups {len(scan_groups)}  split {len(report['split'])}  merged {len(report['merged'])}  "
      f"unmatched {len(report['unmatched_scan'])}  missing parts {report['missing_parts']}  extra parts {report['extra_parts']}")
