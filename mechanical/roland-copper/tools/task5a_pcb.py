"""KiCad Python: control PCB side of Task 5a, before the cut (tools/eurorack_cut.py).

usage: task5a_pcb.py <control.kicad_pcb> <control.kicad_sch> [report.json]

Edits <pcb> IN PLACE at text level (run it on candidate/, never on sh101-control/; pcbnew only builds
the new footprint on a scratch board and measures):
  1. the ribbon nets: the pads J7.49-56 and J8.1-8 carry the schematic's new label nets
     (/SWB_J7_49 ... /SWB_J8_8, tools/swboard_split.py); every "(net ...)" of the old name is renamed;
  2. J20 (ruling R24): KiCad stock Connector_IDC:IDC-Header_2x08_P2.54mm_Horizontal (fits Wurth
     61201621721: rows 2.54, inner row 1.84 from the body, body 9.0 deep, 27.98 long, hole 1.1+-0.15
     against the stock 1.0 drill), on B.Cu, rotation 270: pins in two rows along x, pin 1 at J20_PIN1,
     the shroud opening towards +y (the new bottom edge); linked to the J20 symbol (path, fields, units);
  3. review fix a: S7's units list loses the symbol pins 1 and 5 (ruling R16);
  4. prints the cut line: max courtyard bottom (F/B) of every footprint that stays + 2 mm, rounded up
     to 0.01 mm (Task 5a brief / ruling R24).
"""
import json
import math
import pathlib
import re
import sys
import tempfile
import uuid

import pcbnew

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from eurorack_cut import CUT_REFS  # noqa: E402
from splice import blocks_by_ref, drop_unit_pins, insert_after_last  # noqa: E402
import s7_symbol  # noqa: E402
from swboard_split import RIBBON, label_name  # noqa: E402

STOCK = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints/Connector_IDC.pretty"
J20_FP = ("Connector_IDC", "IDC-Header_2x08_P2.54mm_Horizontal")
J20_PIN1 = (207.7, 218.75)       # centred between J8 and J7, under J11; courtyard top 0.25 mm below J11's
J20_ROT = 270
NS = uuid.UUID("5a0d6c2e-1b0f-4e0a-9a4b-5ab1e1015a0c")


def mm(v):
    return pcbnew.ToMM(v)


def sch_symbol(sch_text, ref):
    for m in re.finditer(r"\n\t\(symbol\n", sch_text):
        i = m.start()
        j = sch_text.find("\n\t)", i + 1) + 3
        b = sch_text[i:j]
        if re.search(r'\n\t\t\(property "Reference" "' + ref + '"', b):
            fields = dict(re.findall(r'\n\t\t\(property "([^"]*)" "((?:[^"\\]|\\.)*)"', b))
            return re.search(r'\n\t\t\(uuid "([^"]*)"\)', b).group(1), fields
    raise SystemExit(f"{ref} not in the schematic")


def net_renames(board):
    """{old net name: new net name} for the ribbon pads on J7 / J8 (checked: the old net touches only
    those pads and the parts that leave the board)."""
    out = {}
    for ref, pin in RIBBON:
        fp = board.FindFootprintByReference(ref)
        pads = [p for p in fp.Pads() if p.GetNumber() == pin]
        if len(pads) != 1:
            raise SystemExit(f"{ref} pad {pin}: {len(pads)} pads")
        out[pads[0].GetNetname()] = "/" + label_name(ref, pin)
    allowed = {r for r, _ in RIBBON} | set(CUT_REFS)
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetNetname() in out and fp.GetReference() not in allowed:
                raise SystemExit(f"net {p.GetNetname()} also on {fp.GetReference()}.{p.GetNumber()}")
    if len(set(out.values())) != len(RIBBON):
        raise SystemExit("two ribbon pins share a net")
    return out


def build_j20(sym_uuid, fields):
    nb = pcbnew.BOARD()
    nets = {}
    for k in range(1, 17):
        name = "/" + label_name(*RIBBON[k - 1])
        nets[name] = pcbnew.NETINFO_ITEM(nb, name)
        nb.Add(nets[name])
    fp = pcbnew.FootprintLoad(STOCK, J20_FP[1])
    if fp is None:
        raise SystemExit("cannot load the stock IDC footprint")
    nb.Add(fp)
    fp.SetFPIDAsString(":".join(J20_FP))
    fp.SetReference("J20")
    fp.SetValue(fields["Value"])
    fp.SetPosition(pcbnew.VECTOR2I(0, 0))
    fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    fp.SetOrientationDegrees(J20_ROT)
    fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(J20_PIN1[0]), pcbnew.FromMM(J20_PIN1[1])))
    fp.SetPath(pcbnew.KIID_PATH("/" + sym_uuid))
    fp.SetSheetname("/")
    fp.SetSheetfile("sh-101_control_board.kicad_sch")
    for p in fp.Pads():
        p.SetNet(nets["/" + label_name(*RIBBON[int(p.GetNumber()) - 1])])
        p.SetPinFunction("Pin_" + p.GetNumber())
        p.SetPinType("passive")
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="j20_")) / "j20.kicad_pcb"
    nb.Save(str(tmp))
    blk = blocks_by_ref(tmp.read_text(), {"J20"})["J20"]
    # symbol fields (Datasheet / Description / MPN) and the unit pin list, as KiCad's update writes them
    for name in ("Datasheet", "Description"):
        blk, n = re.subn(r'(\n\t\t\(property "' + name + r'" )"[^"]*"', lambda m: m.group(1) + '"' + fields[name] + '"',
                         blk, count=1)
        if n != 1:
            raise SystemExit(f"J20 block has no {name} property")
    d = re.search(r'\n\t\t\(property "Description" "[^"]*"\n(?:\t\t\t[^\n]*\n)*?\t\t\)', blk)
    mpn = d.group(0).replace('(property "Description" "' + fields["Description"] + '"',
                             '(property "MPN" "' + fields["MPN"] + '"', 1)
    mpn = re.sub(r'\(uuid "[^"]*"\)', f'(uuid "{uuid.uuid5(NS, "J20/MPN")}")', mpn)
    blk = blk[:d.end()] + mpn + blk[d.end():]
    units = ('\n\t\t(units\n\t\t\t(unit\n\t\t\t\t(name "A")\n\t\t\t\t(pins '
             + " ".join(f'"{k}"' for k in range(1, 17)) + ")\n\t\t\t)\n\t\t)")
    s = re.search(r'\n\t\t\(sheetfile "[^"]*"\)', blk)
    blk = blk[:s.end()] + units + blk[s.end():]
    return blk


def courtyard_bottom(fp):
    bots = []
    for lay in (pcbnew.F_CrtYd, pcbnew.B_CrtYd):
        cy = fp.GetCourtyard(lay)
        if cy.OutlineCount():
            bots.append(mm(cy.BBox().GetBottom()))
    return max(bots) if bots else None


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    pcb, sch = map(pathlib.Path, sys.argv[1:3])
    work = (HERE.parents[2] / "sh101-control").resolve()
    if pcb.resolve().parent == work:
        raise SystemExit(f"refusing to edit the working project in place: {pcb}")
    text = pcb.read_text()
    if blocks_by_ref(text, {"J20"}):
        raise SystemExit("J20 already on the board (run on a fresh copy)")
    board = pcbnew.LoadBoard(str(pcb))
    ren = net_renames(board)
    rep = {"net_renames": ren}
    for old, new in ren.items():
        n = text.count(f'(net "{old}")')
        text = text.replace(f'(net "{old}")', f'(net "{new}")')
        rep.setdefault("renamed_items", {})[old] = n
    sym_uuid, fields = sch_symbol(sch.read_text(), "J20")
    text = insert_after_last(text, "footprint", [build_j20(sym_uuid, fields)])
    s7 = blocks_by_ref(text, {"S7"})["S7"]
    s7_new = drop_unit_pins(s7, s7_symbol.DROP_PINS)
    if s7_new == s7:
        raise SystemExit("S7 units list unchanged (already fixed?)")
    text = text.replace(s7, s7_new)
    pcb.write_text(text)
    # measure the written board
    board = pcbnew.LoadBoard(str(pcb))
    j20 = board.FindFootprintByReference("J20")
    cy = j20.GetCourtyard(pcbnew.B_CrtYd).BBox()
    rep["J20"] = dict(position=[mm(j20.GetPosition().x), mm(j20.GetPosition().y)], rot=j20.GetOrientationDegrees(),
                      layer=j20.GetLayerName(), fpid=j20.GetFPIDAsString(),
                      courtyard=[mm(cy.GetLeft()), mm(cy.GetTop()), mm(cy.GetRight()), mm(cy.GetBottom())],
                      pads={p.GetNumber(): [round(mm(p.GetPosition().x), 3), round(mm(p.GetPosition().y), 3),
                                            p.GetNetname()] for p in j20.Pads()})
    bottoms = sorted(((courtyard_bottom(f), f.GetReference()) for f in board.GetFootprints()
                      if f.GetReference() not in CUT_REFS and courtyard_bottom(f) is not None), reverse=True)
    top5 = bottoms[:5]
    cut = math.ceil(round((top5[0][0] + 2.0) * 100, 6)) / 100
    rep["deepest_courtyards"] = top5
    rep["cut_y"] = cut
    j = rep["J20"]
    print(f"J20 at {j['position']} rot {j['rot']} {j['layer']} courtyard {[round(v, 3) for v in j['courtyard']]}")
    print("deepest courtyards that stay:", [(r, round(b, 3)) for b, r in top5])
    print(f"cut y = {cut}  (outline height {round(cut - 132.4, 3)} mm)")
    if len(sys.argv) > 3:
        pathlib.Path(sys.argv[3]).write_text(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
