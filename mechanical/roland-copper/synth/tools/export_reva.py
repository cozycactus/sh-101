"""Task 2a (KiCad Python): Rev-A board -> work/reva.json (frame "euro_mm").

    /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 \
        tools/export_reva.py [--out work/reva.json] [--tag Rev-A]

The board is read from the git tag (`git show Rev-A:sh-101.kicad_pcb` into a temp copy); the working board is never
opened. Coordinates are KiCad mm as in Rev-A (x right, y down). `rot` is KiCad's GetOrientationDegrees()
(counter-clockwise on screen, range (-180, 180]); it is NOT rc.deviation's clockwise `rot`.

Output:
  frame        "euro_mm"
  source       tag, commit, file, sha256 of the board text
  outline      bbox [x0, y0, x1, y1] of the edge line, bbox_stroke (incl. line width), shapes (Edge.Cuts primitives), polygon (outer outline, KiCad polygonised)
  holes        H1..H7: {ref, x, y, d (drill), pad (copper size or 0), plated}
  parts        every footprint with a reference (334): {ref, value, fpid, x, y, rot, side "F"|"B", pads}
               pad: {num, x, y, net, drill (round: diameter, oval: smaller side; 0 = SMD), drill_xy, size [w, h], shape, type, rot}
  connectors   J*: {ref, value, fpid, x, y, rot, side, pins, interboard, mate (control board connector)}
  unnamed_pads footprints without reference (252): {id, uuid, group "protoboard"|"other", x, y, num, net, drill, drill_xy,
               size, shape, type}. Protoboard = the netless 2.54 mm grid on the left of the board (x 22.86-50.80, y 177.80-208.28).
"""
import argparse
import hashlib
import json
import pathlib
import subprocess
import tempfile

import pcbnew

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]

# Inter-board connectors: synth -> control (plan, "Общие ограничения"; tools/check_fit.py)
MATES = {"J15": "J1", "J5": "J2", "J3": "J4", "J2": "J5", "J1": "J6", "J11": "J11"}
# Protoboard grid of Rev-A (measured on the board: 12 columns x 13 rows, pitch 2.54 mm, no net)
PROTO_X0, PROTO_Y0, PROTO_PITCH, PROTO_COLS, PROTO_ROWS = 22.86, 177.80, 2.54, 12, 13

ND = 6  # mm decimals (1 nm)


def mmv(x):
    return round(pcbnew.ToMM(x), ND)


def xy(p):
    return [mmv(p.x), mmv(p.y)]


def norm_rot(deg):
    r = round(deg % 360.0, 6)
    return r - 360.0 if r > 180.0 else r


PAD_TYPE = {pcbnew.PAD_ATTRIB_PTH: "pth", pcbnew.PAD_ATTRIB_SMD: "smd", pcbnew.PAD_ATTRIB_NPTH: "npth",
            pcbnew.PAD_ATTRIB_CONN: "conn"}
PAD_SHAPE = {getattr(pcbnew, k): k[len("PAD_SHAPE_"):].lower() for k in dir(pcbnew)
             if k.startswith("PAD_SHAPE_") and isinstance(getattr(pcbnew, k), int)}


def pad_layer(pad):
    return pcbnew.F_Cu if pad.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu


def pad_dict(pad):
    lay = pad_layer(pad)
    dr = pad.GetDrillSize()
    size = pad.GetSize(lay)
    d = {
        "num": pad.GetNumber(),
        "x": mmv(pad.GetPosition().x),
        "y": mmv(pad.GetPosition().y),
        "net": pad.GetNetname(),
        "drill": mmv(min(dr.x, dr.y)) if dr.x and dr.y else 0.0,
        "size": [mmv(size.x), mmv(size.y)],
        "shape": PAD_SHAPE.get(pad.GetShape(lay), str(pad.GetShape(lay))),
        "type": PAD_TYPE.get(pad.GetAttribute(), str(pad.GetAttribute())),
        "rot": norm_rot(pad.GetOrientationDegrees()),
    }
    d["drill_xy"] = [mmv(dr.x), mmv(dr.y)]
    return d


def shape_dict(s):
    t = s.GetShape()
    d = {"layer": s.GetLayerName(), "width": mmv(s.GetWidth())}
    if t == pcbnew.SHAPE_T_SEGMENT:
        d.update(type="segment", start=xy(s.GetStart()), end=xy(s.GetEnd()))
    elif t == pcbnew.SHAPE_T_ARC:
        d.update(type="arc", start=xy(s.GetStart()), mid=xy(s.GetArcMid()), end=xy(s.GetEnd()),
                 center=xy(s.GetCenter()), r=mmv(s.GetRadius()))
    elif t == pcbnew.SHAPE_T_CIRCLE:
        d.update(type="circle", center=xy(s.GetCenter()), r=mmv(s.GetRadius()))
    elif t == pcbnew.SHAPE_T_RECT:
        d.update(type="rect", start=xy(s.GetStart()), end=xy(s.GetEnd()))
    else:
        d.update(type=str(t), points=[xy(p) for p in s.GetCorners()] if hasattr(s, "GetCorners") else [])
    return d


def outline(board):
    shapes = [shape_dict(d) for d in board.GetDrawings()
              if isinstance(d, pcbnew.PCB_SHAPE) and d.GetLayer() == pcbnew.Edge_Cuts]
    bb = board.GetBoardEdgesBoundingBox()
    poly = []
    sps = pcbnew.SHAPE_POLY_SET()
    if board.GetBoardPolygonOutlines(sps, False):   # KiCad 10: (outlines, aInferOutlineIfNecessary)
        o = sps.Outline(0)
        poly = [xy(o.CPoint(i)) for i in range(o.PointCount())]
    stroke = [mmv(bb.GetLeft()), mmv(bb.GetTop()), mmv(bb.GetRight()), mmv(bb.GetBottom())]
    geo = ([min(p[0] for p in poly), min(p[1] for p in poly), max(p[0] for p in poly), max(p[1] for p in poly)]
           if poly else stroke)
    # bbox: the board edge itself (cut line centre); bbox_stroke: KiCad's bounding box incl. half the line width
    return {"bbox": geo, "bbox_stroke": stroke, "shapes": shapes, "polygon": poly}


def is_proto(p):
    if p["net"]:
        return None
    c = (p["x"] - PROTO_X0) / PROTO_PITCH
    r = (p["y"] - PROTO_Y0) / PROTO_PITCH
    ci, ri = round(c), round(r)
    if abs(c - ci) < 1e-3 and abs(r - ri) < 1e-3 and 0 <= ci < PROTO_COLS and 0 <= ri < PROTO_ROWS:
        return ri, ci
    return None


def export(board_path, source):
    board = pcbnew.LoadBoard(str(board_path))
    parts, connectors, holes, unnamed = [], [], [], []
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        pads = [pad_dict(p) for p in fp.Pads()]
        if not ref:
            assert len(pads) == 1, (fp.m_Uuid.AsString(), len(pads))
            u = dict(pads[0])
            u.pop("rot")
            u["uuid"] = fp.m_Uuid.AsString()
            unnamed.append(u)
            continue
        side = "B" if fp.GetLayer() == pcbnew.B_Cu else "F"
        part = {"ref": ref, "value": fp.GetValue(), "fpid": str(fp.GetFPID().GetUniStringLibId()),
                "x": mmv(fp.GetPosition().x), "y": mmv(fp.GetPosition().y),
                "rot": norm_rot(fp.GetOrientationDegrees()), "side": side, "pads": pads}
        parts.append(part)
        prefix = ref.rstrip("0123456789")
        if prefix == "H":
            drilled = [p for p in pads if p["drill"] > 0]
            assert drilled, ref
            p0 = max(drilled, key=lambda p: p["drill"])
            holes.append({"ref": ref, "x": part["x"], "y": part["y"], "d": p0["drill"],
                          "pad": max(p0["size"]) if p0["type"] != "npth" else 0.0, "plated": p0["type"] != "npth"})
        if prefix == "J":
            connectors.append({k: part[k] for k in ("ref", "value", "fpid", "x", "y", "rot", "side")}
                              | {"pins": len({p["num"] for p in pads if p["num"]}),
                                 "interboard": ref in MATES, "mate": MATES.get(ref)})
    # unnamed pads: stable ids (protoboard by grid cell, others by position)
    other = []
    for u in unnamed:
        rc = is_proto(u)
        if rc:
            u["group"] = "protoboard"
            u["id"] = f"proto-r{rc[0]:02d}c{rc[1]:02d}"
        else:
            u["group"] = "other"
            other.append(u)
    for i, u in enumerate(sorted(other, key=lambda u: (u["x"], u["y"]))):
        u["id"] = f"wp-{i + 1:03d}"
    key = ["id", "uuid", "group", "x", "y", "num", "net", "drill", "drill_xy", "size", "shape", "type"]
    unnamed = sorted(({k: u[k] for k in key} for u in unnamed), key=lambda u: u["id"])
    sort_ref = lambda d: (d["ref"].rstrip("0123456789"), int(d["ref"][len(d["ref"].rstrip("0123456789")):] or 0))
    return {
        "frame": "euro_mm",
        "source": source,
        "rot_convention": "KiCad GetOrientationDegrees (counter-clockwise on screen), not rc.deviation clockwise",
        "outline": outline(board),
        "holes": sorted(holes, key=sort_ref),
        "parts": sorted(parts, key=sort_ref),
        "connectors": sorted(connectors, key=sort_ref),
        "unnamed_pads": unnamed,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(SYNTH / "work" / "reva.json"))
    ap.add_argument("--tag", default="Rev-A")
    a = ap.parse_args()
    text = subprocess.run(["git", "-C", str(REPO), "show", f"{a.tag}:sh-101.kicad_pcb"],
                          capture_output=True, check=True).stdout
    commit = subprocess.run(["git", "-C", str(REPO), "rev-list", "-n", "1", a.tag],
                            capture_output=True, check=True, text=True).stdout.strip()
    source = {"tag": a.tag, "commit": commit, "file": "sh-101.kicad_pcb", "sha256": hashlib.sha256(text).hexdigest()}
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td) / "sh-101.kicad_pcb"
        tmp.write_bytes(text)
        data = export(tmp, source)
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    c = {k: len(data[k]) for k in ("parts", "holes", "connectors", "unnamed_pads")}
    print(out, c, "protoboard", sum(u["group"] == "protoboard" for u in data["unnamed_pads"]))


if __name__ == "__main__":
    main()
