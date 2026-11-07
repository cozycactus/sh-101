"""Value / BOM fields of the parts replaced in Task 5 (Task 5a, review fix d).

usage: bom_fields.py <control.kicad_sch> <control.kicad_pcb>

Text level, stdlib only; edits both files IN PLACE (run it on candidate/, never on sh101-control/).
For every ref in FIELDS, in the schematic symbol and in the PCB footprint alike:
  - Value = the function value (pots as on the service-manual sheet: 100kA / 100kB / 1MA; RV22/23/25 were
    1MB while the 20 mm 1M LINEAR PTL20 was fitted, back to 1MA with the 30 mm PTL30 audio part (Task 5d);
    switches by contact function);
  - Description = a generic description (no "mounting pin");
  - Datasheet = the approved part's datasheet (candidates.json);
  - MPN = the approved part number (task-5-decisions.md), added after Description;
  - the vendor fields that named the replaced part (STALE) are removed.
The PCB footprint carries the same fields, so schematic parity stays clean.
"""
import pathlib
import re
import sys
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from splice import blocks_by_ref  # noqa: E402

DS_PTA = "https://www.bourns.com/docs/Product-Datasheets/pta.pdf"
DS_PTL = "https://www.bourns.com/docs/Product-Datasheets/PTL.pdf"
DS_PTV = "https://www.bourns.com/docs/product-datasheets/PTV09.pdf"
DS_GH56 = "https://grayhill.com/wp-content/uploads/media/56-datasheet.pdf"
DS_CK_L = "https://datasheet.lcsc.com/datasheet/pdf/adaca51e1938492bb666534a0c6bd29d.pdf?productCode=C2817536"
SLIDE_POT = "Slide potentiometer, 30 mm travel"      # Task 5d (spec Amendment 2): 30 mm travel, 15 mm lever

# Task 5f (user decision 2026-11-07, panel heights; ruling P5): RV9 25 mm shaft, SW4/SW5/S7 actuator 03 (02 not
# stocked), S6 actuator 02
FIELDS = {"RV9": dict(Value="100kB", Description="Potentiometer, rotary", MPN="PTV09A-4025F-B104", Datasheet=DS_PTV)}
for _r in (10, 11, 20):
    FIELDS[f"RV{_r}"] = dict(Value="100kA", Description=SLIDE_POT, MPN="PTA3043-2015DPA104", Datasheet=DS_PTA)
for _r in (12, 13, 14, 15, 16, 17, 18, 19, 21, 24):
    FIELDS[f"RV{_r}"] = dict(Value="100kB", Description=SLIDE_POT, MPN="PTA3043-2015DPB104", Datasheet=DS_PTA)
for _r in (22, 23, 25):
    FIELDS[f"RV{_r}"] = dict(Value="1MA", Description=SLIDE_POT + " (built-in LED not used)",
                             MPN="PTL30-15O0-105A2", Datasheet=DS_PTL)
# Task 5g (user decision 2026-11-07, panel face 12 mm): Grayhill 56DP30-01-2-AJN instead of the 14.2 mm deep KC34
for _r in ("S2", "S3"):
    FIELDS[_r] = dict(Value="2P4T", Description="Rotary switch, 2 poles x 4 positions (Grayhill 56 DP6T, 30 deg; "
                      "adjustable stop pins set to positions 1-4, position 1 fully CCW)",
                      MPN="56DP30-01-2-AJN", Datasheet=DS_GH56)
for _r in ("SW4", "SW5"):
    FIELDS[_r] = dict(Value="SP3T", Description="Slide switch, single pole three positions (both poles of a DP3T "
                      "part wired as one SP3T)", MPN="L203031MS02Q", Datasheet=DS_CK_L)
FIELDS["S6"] = dict(Value="SPDT", Description="Slide switch, single pole double throw", MPN="L102021MS02Q",
                    Datasheet=DS_CK_L)
FIELDS["S7"] = dict(Value="DP3T", Description="Slide switch, double pole three positions, middle position open",
                    MPN="L203031MS02Q", Datasheet=DS_CK_L)
# Task 5f, ruling C1 (panel underside 10 mm): 4 x 7 mm 50 V parts (>= 2 x the +5V / +14V rail), leads formed to the
# 2.0 mm pitch of the unchanged CP_Radial_D5.0mm_P2.00mm footprint (no stocked 5 x 7 / 2.0 mm part)
_FORMED = "4 x 7 mm part, leads formed from 1.5 to 2.0 mm pitch for the 5 mm / 2.0 mm footprint (Task 5f)"
FIELDS["C63"] = dict(Value="2.2u 50V", Description=f"Polarized capacitor; EEA-GA1H2R2 {_FORMED}", MPN="EEA-GA1H2R2",
                     Datasheet="https://industrial.panasonic.com/cdbs/www-data/pdf/RDF0000/ABA0000C1041.pdf")
FIELDS["C64"] = dict(Value="1u 50V", Description=f"Polarized capacitor; ESS105M050AB2AA {_FORMED}",
                     MPN="ESS105M050AB2AA", Datasheet="https://yageogroup.com/content/datasheet/asset/file/KEM_A4057_ESS")
# Task 5f, ruling C2: no stocked bi-polar 10 uF <= 9.5 mm tall; the 6.3 x 11.2 part lies on its side on the same holes
FIELDS["C61"] = dict(Value="10u 16V BP", Description="Unpolarized capacitor; ECE-A1HN100U bi-polar 10 uF 50 V, 6.3 x 11.2 "
                     "mm, mounted lying on its side (leads bent 90 deg, can towards +y) under the 10 mm panel (Task 5f)",
                     MPN="ECE-A1HN100U",
                     Datasheet="https://industrial.panasonic.com/cdbs/www-data/pdf/RDF0000/ABA0000C1053.pdf")

# vendor fields that named the replaced parts (Alpha SR1712F on S2/S3, SnapEDA E-Switch EG2301B on S7,
# C&K OS102011 on S6)
STALE = ("Height", "Mouser Part Number", "Mouser Price/Stock", "Manufacturer_Name", "Manufacturer_Part_Number",
         "DigiKey_Part_Number", "SnapEDA_Link", "MAXIMUM_PACKAGE_HEIGHT", "Package", "Check_prices", "STANDARD",
         "PARTREV", "MF", "MP", "Description_1", "SNAPEDA_PN", "MANUFACTURER")
NS = uuid.UUID("5a0d6c2e-1b0f-4e0a-9a4b-5ab1e1015a0b")


def prop_re(name, ind):
    """A property block at indent ind (multi-line, closing at the same indent)."""
    return re.compile(r"\n" + ind + r'\(property "' + re.escape(name) + r'" "((?:[^"\\]|\\.)*)"\n'
                      r"(?:" + ind + r"\t[^\n]*\n)*?" + ind + r"\)")


def set_fields(block, fields, ind, key):
    """Set / add / drop the fields of one symbol or footprint block; returns (block, changes)."""
    changes = []
    for name in STALE:
        m = prop_re(name, ind).search(block)
        if m:
            block = block[:m.start()] + block[m.end():]
            changes.append(f"-{name}")
    for name in ("Value", "Description", "Datasheet"):
        m = prop_re(name, ind).search(block)
        if not m:
            raise ValueError(f"{key}: no {name} property")
        if m.group(1) != fields[name]:
            changes.append(f"{name} {m.group(1)!r} -> {fields[name]!r}")
            s = m.start(1)
            block = block[:s] + fields[name] + block[m.end(1):]
    m = prop_re("MPN", ind).search(block)
    if m:
        if m.group(1) != fields["MPN"]:
            s = m.start(1)
            block = block[:s] + fields["MPN"] + block[m.end(1):]
            changes.append(f"MPN -> {fields['MPN']}")
    else:
        d = prop_re("Description", ind).search(block)
        mpn = d.group(0).replace('(property "Description" "' + fields["Description"] + '"',
                                 '(property "MPN" "' + fields["MPN"] + '"', 1)
        mpn = re.sub(r'\(uuid "[^"]*"\)', f'(uuid "{uuid.uuid5(NS, key + "/MPN")}")', mpn)
        block = block[:d.end()] + mpn + block[d.end():]
        changes.append(f"+MPN {fields['MPN']}")
    return block, changes


def sym_block_spans(text):
    out = {}
    for m in re.finditer(r"\n\t\(symbol\n", text):
        i = m.start()
        j = text.find("\n\t)", i + 1) + 3
        r = re.search(r'\n\t\t\(property "Reference" "([^"]*)"', text[i:j])
        out[r.group(1)] = (i, j)
    return out


def apply(sch_text, pcb_text):
    log = []
    spans = sym_block_spans(sch_text)
    for ref in sorted(FIELDS, key=lambda r: -spans[r][0]):
        i, j = spans[ref]
        blk, ch = set_fields(sch_text[i:j], FIELDS[ref], "\t\t", "sch/" + ref)
        sch_text = sch_text[:i] + blk + sch_text[j:]
        log.append(f"sch {ref}: {'; '.join(ch)}")
    fps = blocks_by_ref(pcb_text, set(FIELDS))
    for ref in sorted(FIELDS):
        old = fps[ref]
        new, ch = set_fields(old, FIELDS[ref], "\t\t", "pcb/" + ref)
        if pcb_text.count(old) != 1:
            raise ValueError(f"{ref}: footprint block not unique")
        pcb_text = pcb_text.replace(old, new)
        log.append(f"pcb {ref}: {'; '.join(ch)}")
    return sch_text, pcb_text, log


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    sch, pcb = map(pathlib.Path, sys.argv[1:3])
    work = (pathlib.Path(__file__).resolve().parents[3] / "sh101-control").resolve()
    for f in (sch, pcb):
        if f.resolve().parent == work:
            raise SystemExit(f"refusing to edit the working project in place: {f}")
    s, p, log = apply(sch.read_text(), pcb.read_text())
    sch.write_text(s)
    pcb.write_text(p)
    print("\n".join(log))


if __name__ == "__main__":
    main()
