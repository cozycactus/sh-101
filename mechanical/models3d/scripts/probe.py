import sys
sys.path.append('/Applications/FreeCAD.app/Contents/Resources/lib')
import FreeCAD, Part
print(FreeCAD.Version())
import Import
for fn in sys.argv[1:]:
    print("=====", fn)
    sh = Part.Shape(); sh.read(fn)
    print("bbox", sh.BoundBox)
    print("nsolids", len(sh.Solids))
    for i,s in enumerate(sh.Solids):
        bb=s.BoundBox
        print(i, "vol %.2f"%s.Volume, "x[%.2f,%.2f] y[%.2f,%.2f] z[%.2f,%.2f]"%(bb.XMin,bb.XMax,bb.YMin,bb.YMax,bb.ZMin,bb.ZMax), "faces", len(s.Faces))
