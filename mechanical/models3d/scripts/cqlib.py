"""Shared helpers: read/write coloured STEP (XCAF), measure, section, render."""
import math, re
from collections import Counter

from OCP.STEPCAFControl import STEPCAFControl_Reader, STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_AsIs
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ColorSurf, XCAFDoc_ColorGen
from OCP.TDF import TDF_LabelSequence, TDF_Label
from OCP.TDataStd import TDataStd_Name
from OCP.Quantity import Quantity_Color, Quantity_TOC_sRGB
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.TopLoc import TopLoc_Location
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp
from OCP.gp import gp_Trsf, gp_Ax1, gp_Pnt, gp_Dir, gp_Vec
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopExp import TopExp


def solids_of(shape):
    out = []
    ex = TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        out.append(TopoDS.Solid_s(ex.Current()))
        ex.Next()
    return out


def faces_of(shape):
    out = []
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        out.append(TopoDS.Face_s(ex.Current()))
        ex.Next()
    return out


def _rgb(c):
    r, g, b = c.Values(Quantity_TOC_sRGB)
    return (round(r, 3), round(g, 3), round(b, 3))


def read_step(path):
    """Return list of dicts {name, solid, color} for every solid, with locations applied."""
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    rd = STEPCAFControl_Reader()
    rd.SetColorMode(True)
    rd.SetNameMode(True)
    if rd.ReadFile(str(path)) != IFSelect_RetDone:
        raise RuntimeError("read failed " + str(path))
    rd.Transfer(doc)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    out = []

    def label_name(lab):
        from OCP.TDataStd import TDataStd_Name as N
        attr = N()
        if lab.FindAttribute(N.GetID_s(), attr):
            return attr.Get().ToExtString()
        return ""

    def color_of(shape_or_label, is_label=False):
        c = Quantity_Color()
        for kind in (XCAFDoc_ColorSurf, XCAFDoc_ColorGen):
            if is_label:
                from OCP.XCAFDoc import XCAFDoc_ColorTool
                if XCAFDoc_ColorTool.GetColor_s(shape_or_label, kind, c):
                    return _rgb(c)
            else:
                if ct.GetColor(shape_or_label, kind, c):
                    return _rgb(c)
        return None

    def walk(lab, loc, inh_color, name):
        if st.IsReference_s(lab):
            ref = TDF_Label()
            st.GetReferredShape_s(lab, ref)
            c = color_of(lab, True) or inh_color
            nloc = loc.Multiplied(st.GetLocation_s(lab))
            walk(ref, nloc, c, label_name(lab) or name)
            return
        c = color_of(lab, True) or inh_color
        nm = label_name(lab) or name
        if st.IsAssembly_s(lab):
            comps = TDF_LabelSequence()
            st.GetComponents_s(lab, comps)
            for i in range(1, comps.Length() + 1):
                walk(comps.Value(i), loc, c, nm)
            return
        shp = st.GetShape_s(lab)
        for s in solids_of(shp):
            sc = color_of(s) or None
            if sc is None:
                fc = Counter()
                for f in faces_of(s):
                    x = color_of(f)
                    if x:
                        fc[x] += f.__hash__() * 0 + 1
                if fc:
                    sc = fc.most_common(1)[0][0]
            sc = sc or c
            out.append({"name": nm, "solid": s.Moved(loc), "color": sc})

    roots = TDF_LabelSequence()
    st.GetFreeShapes(roots)
    for i in range(1, roots.Length() + 1):
        walk(roots.Value(i), TopLoc_Location(), None, "")
    return out


def write_step(parts, path, product="model"):
    """parts: list of (name, shape, (r,g,b) sRGB 0..1). Writes one assembly with coloured parts."""
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    top = st.NewShape()
    TDataStd_Name.Set_s(top, TCollection_ExtendedString(product))
    for name, shape, rgb in parts:
        lab = st.AddShape(shape, False)
        TDataStd_Name.Set_s(lab, TCollection_ExtendedString(name))
        col = Quantity_Color(rgb[0], rgb[1], rgb[2], Quantity_TOC_sRGB)
        ct.SetColor(lab, col, XCAFDoc_ColorSurf)
        comp = st.AddComponent(top, lab, TopLoc_Location())
        TDataStd_Name.Set_s(comp, TCollection_ExtendedString(name))
    st.UpdateAssemblies()
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    Interface_Static.SetCVal_s("write.step.schema", "AP214IS")
    Interface_Static.SetCVal_s("write.step.product.name", product)
    w = STEPCAFControl_Writer()
    w.SetColorMode(True)
    w.SetNameMode(True)
    w.Transfer(doc, STEPControl_AsIs)
    if w.Write(str(path)) != IFSelect_RetDone:
        raise RuntimeError("write failed")


def bbox(shape):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    x0, y0, z0, x1, y1, z1 = b.Get()
    return (x0, y0, z0, x1, y1, z1)


def volume(shape):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    return p.Mass()


def centroid(shape):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    c = p.CentreOfMass()
    return (c.X(), c.Y(), c.Z())


def transform(shape, trsf):
    return BRepBuilderAPI_Transform(shape, trsf, True).Shape()


def rot(shape, axis, deg, origin=(0, 0, 0)):
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(*origin), gp_Dir(*axis)), math.radians(deg))
    return transform(shape, t)


def move(shape, v):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*v))
    return transform(shape, t)


def slab_common(shape, z0, z1, big=500):
    box = BRepPrimAPI_MakeBox(gp_Pnt(-big, -big, z0), gp_Pnt(big, big, z1)).Shape()
    return BRepAlgoAPI_Common(shape, box).Shape()


def vertices(shape):
    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_VERTEX, m)
    pts = []
    for i in range(1, m.Extent() + 1):
        p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(m.FindKey(i)))
        pts.append((p.X(), p.Y(), p.Z()))
    return pts


def mesh(shape, lin=0.04, ang=0.25):
    """Triangles (list of 3x3 tuples) of a shape."""
    BRepMesh_IncrementalMesh(shape, lin, False, ang, True)
    tris = []
    for f in faces_of(shape):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None:
            continue
        tr = loc.Transformation()
        nodes = []
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(tr)
            nodes.append((p.X(), p.Y(), p.Z()))
        rev = f.Orientation() == 1  # TopAbs_REVERSED
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            if rev:
                b, c = c, b
            tris.append((nodes[a - 1], nodes[b - 1], nodes[c - 1]))
    return tris


# ---------------- footprint pads (read-only parse) ----------------
def read_pads(kicad_mod):
    txt = open(kicad_mod).read()
    pads = []
    for m in re.finditer(r'\(pad\s+"([^"]*)"\s+(\w+)\s+(\w+)(.*?)\n\t\)', txt, re.S):
        num, kind, shape, body = m.groups()
        at = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+([-\d.]+))?\)', body)
        size = re.search(r'\(size\s+([-\d.]+)\s+([-\d.]+)\)', body)
        drill = re.search(r'\(drill\s+(oval\s+)?([-\d.]+)(?:\s+([-\d.]+))?\)', body)
        d = None
        if drill:
            dx = float(drill.group(2))
            dy = float(drill.group(3)) if drill.group(3) else dx
            d = (dx, dy, bool(drill.group(1)))
        pads.append({"num": num, "kind": kind, "shape": shape,
                     "x": float(at.group(1)), "y": float(at.group(2)),
                     "size": (float(size.group(1)), float(size.group(2))), "drill": d})
    return pads
