"""S7 project symbol for the C&K L203 used as two "common / position 1 / position 3" poles (ruling R16).

usage: s7_symbol.py            add the symbol to lib/symbols/sh-101.kicad_sym (once; refuses if present)

The symbol is derived from the existing sh-101:EG2301B entry by the same text edits in both places
(library file and the schematic's lib_symbols cache), so the cached copy equals the library one:
  - new name; pins 1 and 5 (the open middle position, NC on the service-manual sheet) removed with
    their stub lines; their contact circles stay as the open position;
  - pins 2,3,4 / 6,7,8 keep number, position and type, so the wires and nets stay as they are;
  - Value / Footprint / Datasheet / Description set for the L203; the SnapEDA vendor fields removed.
Stdlib only (imported by apply_footprints.py under KiCad's Python).
"""
import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parents[3]
SYMLIB = REPO / "lib" / "symbols" / "sh-101.kicad_sym"
OLD, NEW = "EG2301B", "SW_DP3T_CenterOpen_CK_L203"
LIB_NICK = "sh-101"
FOOTPRINT = "sh-101:SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap"
DATASHEET = "https://datasheet.lcsc.com/datasheet/pdf/adaca51e1938492bb666534a0c6bd29d.pdf?productCode=C2817536"
DESCRIPTION = ("Slide switch, 2 poles x (common, position 1, position 3), middle position open. C&K "
               "L203011MS02Q (DP3T, bridging contacts 1-2/2-3/3-4 per pole) with each pole's two middle "
               "terminals as the common: pins 3/7 common, 2/6 position 1, 4/8 position 3. Pin numbers kept "
               "from the EG2301B symbol it replaces.")
VALUE = "L203011MS02Q"
DROP_PROPS = ("DigiKey_Part_Number", "SnapEDA_Link", "MAXIMUM_PACKAGE_HEIGHT", "Package", "Check_prices",
              "STANDARD", "PARTREV", "MF", "MP", "Description_1", "SNAPEDA_PN", "MANUFACTURER")
DROP_PINS = ("1", "5")
DROP_STUBS = ("(xy 5.08 7.62) (xy 2.921 7.62)", "(xy 5.08 -7.62) (xy 2.921 -7.62)")


def _block_end(text, start, ind):
    """End offset (after the closing paren line) of the block whose first line starts at start."""
    j = text.find("\n" + ind + ")", start + 1)
    if j < 0:
        raise ValueError("unterminated block")
    return j + len(ind) + 2


def find_symbol(text, name, ind):
    """(start, end) of the symbol block '(symbol "name"' at indentation ind (start at its newline)."""
    i = text.find(f'\n{ind}(symbol "{name}"\n')
    if i < 0:
        raise KeyError(name)
    return i, _block_end(text, i, ind)


def derive(block, ind):
    """block: the EG2301B symbol block (leading newline) whose own line is indented with ind."""
    p = ind + "\t"                                                     # property / sub-symbol level
    b = block.replace(f'(symbol "{LIB_NICK}:{OLD}"', f'(symbol "{LIB_NICK}:{NEW}"', 1)
    b = b.replace(f'(symbol "{OLD}"', f'(symbol "{NEW}"', 1)
    b = re.sub(rf'\(symbol "{OLD}_(\d+_\d+)"', rf'(symbol "{NEW}_\1"', b)
    for name, val in (("Value", VALUE), ("Footprint", FOOTPRINT), ("Datasheet", DATASHEET),
                      ("Description", DESCRIPTION)):
        b, k = re.subn(rf'(\n{p}\(property "{name}" )"[^"]*"', lambda m: m.group(1) + '"' + val + '"', b, 1)
        if k != 1:
            raise ValueError(f"property {name} not found")
    for name in DROP_PROPS:
        i = b.find(f'\n{p}(property "{name}"')
        if i >= 0:
            b = b[:i] + b[_block_end(b, i, p):]
    pin_ind = p + "\t"
    for num in DROP_PINS:
        hits = [m.start() for m in re.finditer(rf"\n{pin_ind}\(pin ", b)
                if re.search(rf'\(number "{num}"', b[m.start():_block_end(b, m.start(), pin_ind)])]
        if len(hits) != 1:
            raise ValueError(f"pin {num}: {len(hits)} blocks")
        b = b[:hits[0]] + b[_block_end(b, hits[0], pin_ind):]
    for pts in DROP_STUBS:
        hits = [m.start() for m in re.finditer(rf"\n{pin_ind}\(polyline\n", b)
                if pts in b[m.start():_block_end(b, m.start(), pin_ind)]]
        if len(hits) != 1:
            raise ValueError(f"stub {pts}: {len(hits)} blocks")
        b = b[:hits[0]] + b[_block_end(b, hits[0], pin_ind):]
    return b


def cache_block(sch_text):
    """The new symbol as a lib_symbols cache entry, derived from the cached EG2301B."""
    i, j = find_symbol(sch_text, f"{LIB_NICK}:{OLD}", "\t\t")
    return derive(sch_text[i:j], "\t\t")


def add_to_library(path=SYMLIB):
    text = path.read_text()
    if f'\n\t(symbol "{NEW}"\n' in text:
        raise SystemExit(f"{NEW} already in {path}")
    i, j = find_symbol(text, OLD, "\t")
    new = derive(text[i:j], "\t")
    k = text.rfind("\n)")
    path.write_text(text[:k] + new + text[k:])
    print(f"added {NEW} to {path}")


if __name__ == "__main__":
    add_to_library(pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else SYMLIB)
