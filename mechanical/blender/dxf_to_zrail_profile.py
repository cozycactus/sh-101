"""Convert the community Tiptop Z-rail profile DXF to zrail_profile.json (plain data, no execution of the file).

  python3 -I mechanical/blender/dxf_to_zrail_profile.py

Reads the single closed LWPOLYLINE (units mm, group codes 10/20 vertices, 42 bulge of the segment that starts at the
vertex), tessellates the bulge arcs (the M4 slot) every <= 10 degrees and writes the outline as [u, v] pairs
(u across the rail, v = height; the flange outer face is v = +5, the lip end u = -14.3).
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
DXF = (HERE.parent / "rails" / "downloads" / "other" / "rahji-eurorack-ears" / "rail_profiles" / "profile_2d_files"
       / "tip top audio zrail profile.dxf")


def read_polyline(path):
    lines = [x.strip() for x in path.read_text().splitlines()]
    i = lines.index("LWPOLYLINE") + 1
    pts, cur, closed = [], None, False
    for j in range(i, len(lines) - 1, 2):
        c, v = lines[j], lines[j + 1]
        if c == "10":
            cur = [float(v), None, 0.0]
            pts.append(cur)
        elif c == "20":
            cur[1] = float(v)
        elif c == "42":
            cur[2] = float(v)
        elif c == "70":
            closed = bool(int(v) & 1)
        elif c == "0":
            break
    return pts, closed


def arc(p, q, bulge, step_deg=10.0):
    (x1, y1), (x2, y2) = p, q
    th = 4 * math.atan(bulge)                                  # included angle, + = counter-clockwise
    c = math.hypot(x2 - x1, y2 - y1)
    r = c / (2 * math.sin(abs(th) / 2))
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    d = math.sqrt(max(r * r - (c / 2) ** 2, 0)) * (1 if (th > 0) == (abs(th) < math.pi) else -1)
    cx, cy = mx - d * (y2 - y1) / c, my + d * (x2 - x1) / c   # centre to the left of p->q for a short ccw arc
    a1 = math.atan2(y1 - cy, x1 - cx)
    n = max(2, math.ceil(abs(math.degrees(th)) / step_deg))
    return [(cx + r * math.cos(a1 + th * k / n), cy + r * math.sin(a1 + th * k / n)) for k in range(1, n)]


def main():
    pts, closed = read_polyline(DXF)
    out = []
    for k, (x, y, b) in enumerate(pts):
        out.append((x, y))
        if b:
            out += arc((x, y), tuple(pts[(k + 1) % len(pts)][:2]), b)
    us, vs = [p[0] for p in out], [p[1] for p in out]
    prof = {"source": str(DXF.relative_to(HERE.parents[1])), "units": "mm", "closed": closed,
            "bbox": [min(us), min(vs), max(us), max(vs)],
            "flange_outer_v": 5.0, "lip_end_u": -14.3,
            "pocket": {"u": [-11.5, -3.9], "v": [-2.0, 2.0]},
            "outline": [[round(u, 5), round(v, 5)] for u, v in out]}
    (HERE / "zrail_profile.json").write_text(json.dumps(prof, indent=1))
    print(len(pts), "vertices ->", len(out), "points; bbox", [round(x, 3) for x in prof["bbox"]], "closed", closed)


main()
