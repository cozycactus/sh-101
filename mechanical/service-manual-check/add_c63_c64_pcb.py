"""Place C63/C64 footprints on the control PCB, linked to the schematic symbols.

C63 sits where the 052H398-1 drawing has it (right of VR12/RV12). C64's drawn spot,
between MOD and KYBD, is narrower on this board (PTA3043 slide pots, 3.6 mm gap), so
it goes to the nearest free spot right of RV21, next to Q42/R195 of the same KYBD
circuit. Both stand with + up, as drawn. No tracks are added: routing stays manual.
Usage: kicad-python add_c63_c64_pcb.py <pcb> <sch>
"""
import re
import sys
import pcbnew

PCB, SCH = sys.argv[1], sys.argv[2]
LIB = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints/Capacitor_THT.pretty"
NAME = "CP_Radial_D5.0mm_P2.00mm"
PLACE = {  # ref: (value, + net, pad-1 x, pad-1 y)
    "C63": ("2.2u 50V", "+5V", 218.60, 194.90),
    "C64": ("1u 50V", "+14V", 430.50, 175.50),
}

sch = open(SCH).read()
uuids = {}
for ref in PLACE:
    m = re.search(r'\n\t\(symbol\n\t\t\(lib_id "Device:C_Polarized"\).*?\n\t\t\(uuid "([0-9a-f-]+)"\)\n\t\t\(property "Reference" "%s"' % ref, sch, re.S)
    uuids[ref] = m.group(1)

board = pcbnew.LoadBoard(PCB)
assert not any(f.GetReference() in PLACE for f in board.GetFootprints())
gnd = board.FindNet("GNDPWR")
for ref, (value, plus, x, y) in PLACE.items():
    fp = pcbnew.FootprintLoad(LIB, NAME)
    fp.SetFPID(pcbnew.LIB_ID("Capacitor_THT", NAME))
    fp.SetReference(ref)
    fp.SetValue(value)
    fp.SetPath(pcbnew.KIID_PATH("/" + uuids[ref]))
    fp.SetSheetname("/")
    fp.SetSheetfile("sh-101_control_board.kicad_sch")
    fp.SetField("Description", "Polarized capacitor")  # same as the symbol
    board.Add(fp)
    fp.SetOrientationDegrees(-90)          # pad 2 below pad 1: + on top
    fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
    for p in fp.Pads():
        p.SetNet(board.FindNet(plus) if p.GetNumber() == "1" else gnd)
    print(ref, uuids[ref], [(p.GetNumber(), p.GetNetname(), round(pcbnew.ToMM(p.GetPosition().x), 2), round(pcbnew.ToMM(p.GetPosition().y), 2)) for p in fp.Pads()])
board.Save(PCB)
