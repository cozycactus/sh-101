import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from render import render
from cqlib import read_pads
FP="/Users/ruslanmigirov/cozycactus/sh-101/lib/footprints/sh-101.pretty/"
render(sys.argv[1], sys.argv[2], pads=read_pads(FP+sys.argv[3]) if len(sys.argv)>3 else None, suptitle=os.path.basename(sys.argv[1]))
