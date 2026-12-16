"""The one declared electrical change of the Eurorack control board against its November 2026 bases.

Decision R45 (user, 16 December 2026): the lower ends of VR15 and VR18 are swapped on the Roland sheet, so RV15.1 goes
to ground and RV18.1 to +5 V.  In the schematic the two power symbols on those pins changed places, nothing else.  The
byte-identity tests of the older tasks undo exactly this change (`undo_sch`) and stay strict for every other byte; the
netlist tests expect exactly these two pins (`with_r45`)."""
import re

NETS = {("RV15", "1"): ("+5V", "GNDPWR"), ("RV18", "1"): ("GNDPWR", "+5V")}       # pin: (before, now)
SYMBOLS = {"#PWR024": "power:GNDPWR", "#PWR030": "sh-101:+5V"}                     # symbol: lib_id now


def _block(text, ref):
    i = text.index(f'\n\t\t(property "Reference" "{ref}"')
    assert text.count(f'\n\t\t(property "Reference" "{ref}"') == 1, ref
    a, b = text.rfind("\n\t(symbol\n", 0, i) + 1, text.index("\n\t)\n", i) + 3
    return a, b


def _at(block):
    return tuple(map(float, re.search(r"^\t\t\(at ([-\d.]+) ([-\d.]+)", block, re.M).groups()))


def _num(v):
    return f"{round(v, 4):.4f}".rstrip("0").rstrip(".")


def _moved(own, other):
    """`other` on the point of `own`, with the uuids and the reference of `own`."""
    (ox, oy), (tx, ty) = _at(own), _at(other)
    s = re.sub(r"\(at ([-\d.]+) ([-\d.]+)( [-\d.]+)?\)",
               lambda m: f"(at {_num(float(m[1]) + ox - tx)} {_num(float(m[2]) + oy - ty)}{m[3] or ''})", other)
    for pat in (r'^\t\t\(uuid "[^"]+"\)$', r'^\t\t\(pin "1"\n\t\t\t\(uuid "[^"]+"\)$',
                r'^\t\t\(property "Reference" "[^"]+"$', r'^\t\t\t\t\t\(reference "[^"]+"\)$'):
        (a,), (b,) = re.findall(pat, own, re.M), re.findall(pat, s, re.M)
        s = s.replace(b, a)
    return s


def undo_sch(text):
    """The schematic text with the two power symbols back on the pins of the Roland sheet."""
    (r1, lib1), (r2, lib2) = SYMBOLS.items()
    (a1, b1), (a2, b2) = _block(text, r1), _block(text, r2)
    own1, own2 = text[a1:b1], text[a2:b2]
    assert f'(lib_id "{lib1}")' in own1 and f'(lib_id "{lib2}")' in own2, "R45 is not in this schematic"
    for a, b, new in sorted([(a1, b1, _moved(own1, own2)), (a2, b2, _moved(own2, own1))], reverse=True):
        text = text[:a] + new + text[b:]
    return text


def with_r45(pins):
    """{(ref, pin): net} of a base with the two pins of R45 changed; the base must still have the old nets."""
    assert {k: pins[k] for k in NETS} == {k: v[0] for k, v in NETS.items()}
    return {**pins, **{k: v[1] for k, v in NETS.items()}}
