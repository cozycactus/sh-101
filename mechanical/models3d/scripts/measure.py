"""Measure the written STEP files (read back from disk) against datasheet values and check
pins against footprint drills. Writes results JSON."""
import sys, os, json, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from cqlib import *
from OCP.TopoDS import TopoDS_Compound
from OCP.BRep import BRep_Builder

M = "/Users/ruslanmigirov/cozycactus/sh-101/lib/3dmodels/sh101_made/"
FP = "/Users/ruslanmigirov/cozycactus/sh-101/lib/footprints/sh-101.pretty/"
IN = 25.4


def compound(shapes):
    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


class Model:
    def __init__(self, path):
        self.path = path
        self.parts = read_step(path)

    def get(self, prefix):
        ss = [p["solid"] for p in self.parts if p["name"].startswith(prefix)]
        assert ss, prefix
        return compound(ss)

    def all(self):
        return compound([p["solid"] for p in self.parts])


def box_common(shape, x0=-500, y0=-500, z0=-500, x1=500, y1=500, z1=500):
    b = BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape()
    return BRepAlgoAPI_Common(shape, b).Shape()


def ext(shape, axis):
    b = bbox(shape)
    i = "xyz".index(axis)
    return b[i + 3] - b[i]


def section_pieces(shape, z=-0.8, h=0.01):
    c = box_common(shape, z0=z - h / 2, z1=z + h / 2)
    out = []
    for s in solids_of(c):
        cx, cy, _ = centroid(s)
        vs = [(x, y) for x, y, _ in vertices(s)]
        out.append({"cx": cx, "cy": cy, "area": volume(s) / h, "verts": vs, "bbox": bbox(s)})
    return out


def pin_pad_check(model, fp_file, z=-0.8):
    pads = read_pads(FP + fp_file)
    pieces = section_pieces(model.all(), z)
    rows = []
    for pc in pieces:
        fx, fy = pc["cx"], -pc["cy"]            # model -> footprint coords
        best = min(pads, key=lambda p: math.hypot(p["x"] - fx, p["y"] - fy))
        d = math.hypot(best["x"] - fx, best["y"] - fy)
        dx, dy, oval = best["drill"]
        # fit: every section vertex inside the drill (round or oval slot)
        worst = -1e9
        for vx, vy in pc["verts"]:
            px, py = vx - best["x"], -vy - best["y"]
            if oval:
                a, b = dx / 2, dy / 2
                r = min(a, b)
                if a >= b:
                    qx, qy = max(abs(px) - (a - r), 0), abs(py)
                else:
                    qx, qy = abs(px), max(abs(py) - (b - r), 0)
                worst = max(worst, math.hypot(qx, qy) - r)
            else:
                worst = max(worst, math.hypot(px, py) - dx / 2)
        rows.append({"pad": best["num"] or "(np)", "pad_xy": (best["x"], best["y"]),
                     "pin_xy": (round(fx, 4), round(fy, 4)), "dist": d, "drill": dx if not oval else (dx, dy),
                     "clear": -worst, "area": pc["area"]})
    rows.sort(key=lambda r: (r["pad_xy"][0], r["pad_xy"][1]))
    unmatched = [p for p in pads if not any(abs(r["pad_xy"][0] - p["x"]) < 1e-9 and abs(r["pad_xy"][1] - p["y"]) < 1e-9 for r in rows)]
    return rows, unmatched


def width_at(shape, z, axis="x"):
    c = box_common(shape, z0=z - 0.005, z1=z + 0.005)
    return ext(c, axis) if solids_of(c) else 0.0


def kc34():
    m = Model(M + "KC34A30.001NPS.step")
    R = []
    body = m.get("body"); straps = m.get("straps"); pl = m.get("plate_lug"); bush = m.get("bushing")
    nut = m.get("hex_nut"); shaft = m.get("shaft"); terms = m.get("term_")
    bb_body = bbox(body)
    R.append(("Body diameter", 26.20, ext(body, "x"), "body bbox x"))
    # over straps along the 60 deg diagonal
    u = (math.cos(math.radians(60)), math.sin(math.radians(60)))
    pr = [x * u[0] + y * u[1] for x, y, _ in vertices(straps)]
    R.append(("Over straps (diagonal)", 27.50, max(pr) - min(pr), "strap vertices projected on 60 deg"))
    plate = box_common(pl, -6, -6, -500, 6, 6, 500)
    mount = bbox(plate)[5]
    tabs = bbox(straps)[2]
    R.append(("Mounting face above rear tab tips", 14.10, mount - tabs, "plate top z - strap min z"))
    R.append(("Front plate thickness", 2.00, ext(plate, "z"), "plate z extent"))
    lug = box_common(pl, -500, -500, mount + 0.05, 500, 500, 500)
    lb = bbox(lug)
    R.append(("Lug diameter", 3.05, ext(lug, "x"), "lug x extent"))
    R.append(("Lug offset from shaft axis", 9.50, -(lb[1] + lb[4]) / 2, "lug centre -y"))
    R.append(("Lug proud of mounting face", 2.00, lb[5] - mount, "lug top - plate top"))
    tmin = bbox(terms)[2]
    R.append(("Body front face to terminal tips", 15.9, bb_body[5] - tmin, "body max z - terminal min z"))
    R.append(("Body rear face to terminal tips", 5.40, bb_body[2] - tmin, "body min z - terminal min z"))
    R.append(("Bushing diameter (3/8-32)", 9.50, ext(bush, "x"), "bushing x extent"))
    R.append(("Bushing length (mounting face to bushing end)", 8.00, bbox(bush)[5] - mount, "bushing top - plate top"))
    sb = bbox(shaft)
    R.append(("Shaft length beyond bushing", 30.0, sb[5] - bbox(bush)[5], "shaft tip - bushing top (tol +-0.5)"))
    R.append(("Mounting face to shaft tip", 38.00, sb[5] - mount, "shaft tip - plate top"))
    R.append(("Shaft diameter", 6.35, width_at(shaft, 30.0, "x"), "section z=30, x extent"))
    R.append(("Across flat", 5.50, width_at(shaft, 48.0, "y"), "section z=48, y extent"))
    V = np.array(vertices(shaft))
    zc = V[np.isclose(np.hypot(V[:, 0], V[:, 1]), 6.35 / 2, atol=1e-3)][:, 2].max()
    R.append(("Tip chamfer (axial, 45 deg)", 1.3, sb[5] - zc, "tip z - highest full-radius vertex z"))
    pcs = section_pieces(terms, -0.8)
    rad = sorted([math.hypot(p["cx"], p["cy"]) for p in pcs])
    outer = [r for r in rad if r > 8]; inner = [r for r in rad if r < 8]
    R.append(("Terminal PCD (12 on 30 deg)", 22.2, 2 * np.mean(outer), "mean of %d section centroids" % len(outer)))
    R.append(("Common terminal PCD (A, B, C)", 7.70, 2 * np.mean(inner), "mean of %d section centroids" % len(inner)))
    angs = sorted([math.degrees(math.atan2(-p["cy"], p["cx"])) % 360 for p in pcs if math.hypot(p["cx"], p["cy"]) > 8])
    # angle of terminal 1 measured from the footprint +x axis (footprint y down): datasheet 90+15 = 105 deg
    t1 = min(angs, key=lambda a: abs(a - 105))
    R.append(("T1 angle from vertical (front view)", 15.0, t1 - 90, "section centroid angle"))
    steps = np.diff(sorted(angs))
    R.append(("Terminal angular pitch", 30.0, float(np.mean(steps)), "mean centroid angle step"))
    # terminal blade size from one outer section
    p = [q for q in pcs if math.hypot(q["cx"], q["cy"]) > 8][0]
    rdir = np.array([p["cx"], p["cy"]]); rdir /= np.linalg.norm(rdir); tdir = np.array([-rdir[1], rdir[0]])
    V = np.array(p["verts"])
    R.append(("Terminal width (tangential)", 1.1, float(np.ptp(V @ tdir)), "section vertices"))
    R.append(("Terminal thickness (radial)", 0.51, float(np.ptp(V @ rdir)), "section vertices"))
    R.append(("Hex nut across flats (scaled from drawing, not dimensioned)", 14.2, ext(nut, "y"), "nut y extent"))
    R.append(("Body / housing height: mounting-face height", 14.10, mount, "seated: tab tips on PCB z=0"))
    return m, R


def ckl(kind, actuator="01"):
    f = "%s%s1MS02Q.step" % (kind, actuator)
    m = Model(M + f)
    R = []
    h = m.get("housing"); a = m.get("actuator"); t = m.get("terminal_")
    hb = bbox(h)
    L = 0.941 * IN if kind == "L203" else 0.752 * IN          # L102 / L202: 2-position housing
    R.append(("Housing length", L, ext(h, "y"), "housing y extent"))
    R.append(("Housing width", 0.425 * IN, ext(h, "x"), "housing x extent"))
    R.append(("Housing top above seating plane", 0.358 * IN if kind == "L203" else (0.288 + 0.070) * IN, hb[5], "housing max z (seating z=0)"))
    core = box_common(h, -500, -L / 2 + 3, -500, 500, L / 2 - 3, 500)
    R.append(("Stand-off height (housing bottom above seating)", 0.070 * IN, bbox(core)[2], "housing min z away from the end bars"))
    if kind != "L203":
        R.append(("Housing height (top to housing bottom)", 0.288 * IN, hb[5] - bbox(core)[2], ""))
    ab = bbox(a)
    act_h = {"01": 0.200, "02": 0.335, "03": 0.375}[actuator] * IN
    R.append(("Actuator %s height above housing (p.I-20)" % actuator, act_h, ab[5] - hb[5], "actuator max z - housing max z"))
    R.append(("Actuator top above seating plane", 0.358 * IN + act_h, ab[5], "actuator max z (seating z=0)"))
    R.append(("Actuator width", 0.125 * IN, ext(a, "x"), "actuator x extent"))
    R.append(("Actuator length (along slide)", 0.200 * IN, ext(a, "y"), "actuator y extent"))
    tl = 0.226 * IN if kind == "L203" else 0.221 * IN
    R.append(("Terminal length below housing", tl, bbox(core)[2] - bbox(t)[2], "housing bottom - terminal min z"))
    pcs = section_pieces(t, -0.8)
    ys = sorted(set(round(p["cy"], 4) for p in pcs))
    R.append(("Terminal pitch (rows)", 0.181 * IN, float(np.mean(np.diff(ys))), "section centroids"))
    xs = sorted(set(round(p["cx"], 4) for p in pcs))
    if len(xs) > 1:
        R.append(("Terminal column spacing", 0.225 * IN, xs[-1] - xs[0], "section centroids"))
    b = pcs[0]["bbox"]
    R.append(("Terminal width", 0.050 * IN, b[4] - b[1], "section y extent"))
    R.append(("Terminal thickness", 0.020 * IN, b[3] - b[0], "section x extent"))
    R.append(("Terminal count", {"L203": 8, "L102": 3, "L202": 6}[kind], len(pcs), "section pieces"))
    tr = (0.160 * IN if kind == "L203" else 0.150 * IN)
    return m, R


def ptv(L=20):
    m = Model(M + "PTV09A-40%dF-B104.step" % L)
    F = {20: 7.0, 25: 12.0}[L]                  # p.2 F-type table
    R = []
    sh = m.get("shaft"); br = m.get("bracket"); pins = m.get("pin_")
    sb = bbox(sh)
    R.append(("L: seating plane to shaft tip (L=%d +-0.5)" % L, float(L), sb[5], "shaft max z"))
    # flat start: scan the section area
    full = None
    zs = np.arange(8.5, sb[5] - 0.6, 0.05)
    areas = []
    for z in zs:
        c = box_common(sh, z0=z - 0.005, z1=z + 0.005)
        areas.append(volume(c) / 0.01)
    areas = np.array(areas)
    flat_z = zs[np.argmax(areas < areas[0] - 1.0)]
    R.append(("F: flat length (F-type, L=%d -> F=%g)" % (L, F), F, sb[5] - flat_z, "tip - first z with reduced section (0.05 scan)"))
    R.append(("Shaft diameter (6.0 +0/-0.1)", 6.0, width_at(sh, 10.0, "x"), "section z=10"))
    c = box_common(sh, z0=16.995, z1=17.005)
    wmin, amin = min((ext(rot(c, (0, 0, 1), a), "x"), a) for a in np.arange(0, 180, 0.5))
    R.append(("Across flat (F-type 4.5)", 4.5, wmin, "section z=17, min width over 0.5 deg steps (flat normal at %.1f deg)" % (-amin % 180)))
    R.append(("Over bracket tabs", 11.4, ext(br, "x"), "bracket x extent"))
    plate = box_common(br, -500, 2.0, 3.0, 500, 5.0, 500)
    R.append(("Body (bracket) width", 10.0, ext(plate, "x"), "bracket x extent at y 2..5"))
    R.append(("Shaft axis to body top", 5.5, bbox(br)[4], "bracket max y"))
    R.append(("Seating plane to bracket front face", 6.8, bbox(br)[5], "bracket max z"))
    R.append(("Bracket legs below seating plane", 3.8, -bbox(br)[2], "bracket min z"))
    pcs = section_pieces(pins, -0.8)
    pys = [-p["cy"] for p in pcs]
    R.append(("Pin row from shaft axis", 7.0, float(np.mean(pys)), "pin section centroids (footprint y)"))
    pxs = sorted(p["cx"] for p in pcs)
    R.append(("Pin pitch", 2.5, float(np.mean(np.diff(pxs))), "pin section centroids"))
    legs = section_pieces(box_common(br, z1=0), -0.8)
    R.append(("Bracket leg width", 2.0, float(np.mean([p["bbox"][4] - p["bbox"][1] for p in legs])), "leg section y extent"))
    pw = box_common(pins, z0=1.0, z1=1.01)
    R.append(("Pin width at body (3 PLCS 1.5)", 1.5, float(np.mean([ext(s, "x") for s in solids_of(box_common(pins, z0=3.0, z1=3.01))])), "pin section z=3"))
    return m, R


def pta():
    m = Model(M + "PTA3043-2015DP.step")
    R = []
    fr = m.get("frame"); base = m.get("base"); pins = m.get("pin_"); lev = m.get("lever")
    fb = bbox(fr)
    R.append(("A: housing length", 45.0, ext(fr, "x"), "frame x extent"))
    R.append(("Housing width", 9.0, ext(fr, "y"), "frame y extent"))
    R.append(("Width over base (end view 9.4)", 9.4, ext(base, "y"), "base y extent"))
    R.append(("Housing top above seating plane", 6.5, fb[5], "frame max z"))
    R.append(("Housing top to base underside", 5.7, fb[5] - bbox(base)[2], "frame max z - base min z"))
    R.append(("Pins below seating plane", 3.7, -bbox(pins)[2], "pin min z"))
    R.append(("Mount lugs below seating plane", 3.0, -fb[2], "frame min z"))
    pp = section_pieces(pins, -0.8)
    P = {round(-p["cy"], 3): p for p in pp}
    xs = sorted(p["cx"] for p in pp)
    R.append(("E: pin 1 to pin 3", 43.5, xs[-1] - xs[0], "pin section centroids"))
    left = sorted([-p["cy"] for p in pp if p["cx"] < 20])
    R.append(("Pin 1 to pin 2", 3.5, left[-1] - left[0], "pin section centroids"))
    b = pp[0]["bbox"]
    R.append(("Pin thickness (x)", 0.5, b[3] - b[0], "pin section"))
    R.append(("Pin width (y)", 0.8, b[4] - b[1], "pin section"))
    lugs = section_pieces(box_common(fr, z1=0.0), -0.8)
    cside = sorted([p["cx"] for p in lugs if -p["cy"] < 1.75])
    dside = sorted([p["cx"] for p in lugs if -p["cy"] > 1.75])
    R.append(("C: lug spacing, pin-1 side row", 32.8, cside[-1] - cside[0], "lug section centroids"))
    R.append(("D: lug spacing, far row", 35.2, dside[-1] - dside[0], "lug section centroids"))
    ly = sorted(set(round(-p["cy"], 3) for p in lugs))
    R.append(("Lug rows apart", 8.5, ly[-1] - ly[0], "lug section centroids"))
    R.append(("Lug width (1.5 +-0.3)", 1.5, float(np.mean([p["bbox"][3] - p["bbox"][0] for p in lugs])), "lug section x extent"))
    R.append(("Lug thickness", 0.5, float(np.mean([p["bbox"][4] - p["bbox"][1] for p in lugs])), "lug section y extent"))
    lb = bbox(lev)
    R.append(("Lever L (flange bottom to tip)", 15.0, lb[5] - lb[2], "lever z extent"))
    # widths at heights
    z0 = lb[2]
    R.append(("Lever flange width", 6.6, width_at(lev, z0 + 0.5), "section"))
    R.append(("Lever flange height", 1.0, None, "see shank: width changes at z0+1.0"))
    R.append(("Lever shank width", 5.0, width_at(lev, z0 + 2.0), "section"))
    R.append(("Lever width at taper start", 4.0, width_at(lev, lb[5] - 10.0 + 0.02), "section just above tip-H"))
    R.append(("Lever tip width", 3.0, width_at(lev, lb[5] - 0.02), "section at the tip"))
    # H: highest vertex where width is 4.0 (taper start)
    V = np.array(vertices(lev))
    xc = (lb[0] + lb[3]) / 2
    zt = V[np.isclose(np.abs(V[:, 0] - xc), 2.0, atol=1e-4)][:, 2].max()
    R.append(("H (taper start to tip)", 10.0, lb[5] - zt, "vertices with half-width 2.0"))
    zs = V[np.isclose(np.abs(V[:, 0] - xc), 2.5, atol=1e-4)][:, 2].max()
    R.append(("Notch (shank top to taper start)", 1.0, zt - zs, "vertices"))
    zf = V[np.isclose(np.abs(V[:, 0] - xc), 3.3, atol=1e-4)][:, 2].max()
    R.append(("Flange height", 1.0, zf - z0, "vertices"))
    R = [r for r in R if r[2] is not None]
    R.append(("Lever thickness (end view 0.9)", 0.9, ext(lev, "y"), "lever y extent"))
    bodyc = (fb[0] + fb[3]) / 2
    R.append(("Lever offset from body centre = half travel (30/2)", -15.0, xc - bodyc, "lever at the pin-1 end"))
    return m, R


ALL = [
        ("L203031MS02Q", lambda: ckl("L203", "03"), ["SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T.kicad_mod",
                                                    "SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap.kicad_mod"]),
        ("L102021MS02Q", lambda: ckl("L102", "02"), ["SW_Slide_CK_L102011MS02Q_SPDT.kicad_mod"]),
        ("PTV09A-4025F-B104", lambda: ptv(25), ["Potentiometer_Bourns_PTV09A-4_Single_RearMount.kicad_mod"]),
]

if __name__ == "__main__":
    # usage: measure.py out.json [KEY ...]   (no keys: the Task 5e set; keys from ALL (Task 5f) or the 5e set)
    out = {}
    TASK5E = [
        ("KC34A30.001NPS", kc34, ["SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap.kicad_mod"]),
        ("L203011MS02Q", lambda: ckl("L203"), ["SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T.kicad_mod",
                                              "SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap.kicad_mod"]),
        ("L102011MS02Q", lambda: ckl("L102"), ["SW_Slide_CK_L102011MS02Q_SPDT.kicad_mod"]),
        ("PTV09A-4020F-B104", ptv, ["Potentiometer_Bourns_PTV09A-4_Single_RearMount.kicad_mod"]),
        ("PTA3043-2015DP", pta, ["Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5.kicad_mod"]),
    ]
    keys = sys.argv[2:]
    todo = [it for it in TASK5E + ALL if it[0] in keys] if keys else TASK5E
    for key, fn, fp in todo:
        m, R = fn()
        rows = [{"feature": a, "ds": b, "meas": c, "diff": c - b, "how": d} for a, b, c, d in R]
        checks = {}
        for f in fp:
            pr, un = pin_pad_check(m, f)
            checks[f] = {"pins": pr, "unmatched": [(p["num"], p["x"], p["y"]) for p in un]}
        out[key] = {"file": m.path, "size": os.path.getsize(m.path), "dims": rows, "pins": checks,
                    "solids": [(p["name"], p["color"]) for p in m.parts]}
        print("==", key, os.path.getsize(m.path))
        for r in rows:
            print("  %-55s ds %8.3f  meas %8.3f  diff %+7.3f" % (r["feature"], r["ds"], r["meas"], r["diff"]))
        for f, c in checks.items():
            md = max(r["dist"] for r in c["pins"])
            print("  pins vs %s: n=%d max dist %.3f min clear %.3f unmatched %s" % (
                f, len(c["pins"]), md, min(r["clear"] for r in c["pins"]), c["unmatched"]))
            for r in c["pins"]:
                print("     pad %-5s pad(%.4f,%.4f) pin(%.4f,%.4f) d=%.3f drill=%s clear=%.3f" % (r["pad"], *r["pad_xy"], *r["pin_xy"], r["dist"], r["drill"], r["clear"]))
    json.dump(out, open(sys.argv[1], "w"), indent=1, default=float)
