"""Original lever axis and mid-point of the slide pots RV10-RV25 from the drawing (Task 5d, ruling R48).

usage: slider_bodies.py measure [--write]          (.venv; prints, with --write stores holes-curated "bodies")
       slider_bodies.py crops <placement.json> <out_dir> REF [REF ...]   (drawing crops with the evidence and
                                                                         the placed 30 mm part)

Method (numbers measured on the drawing, see Task 5d report):
  1. Axis = the line through the part's 2 original lug holes (holes-curated "lugs").  The pin 1/2 pair centre
     lies on it (-0.06 +- 0.06 mm over the 16 parts), so it is the part's symmetry line.
  2. Body outline = the drawn ~38 x 7 mm rectangle, edges fitted on the stroke centres (rc.bodies.fit_rect).
  3. The drawing's silkscreen is offset from its drill holes: resistor zigzags and jumper dashes, drawn
     centred between their two holes, sit (sx, sy) off that line (rc.bodies.silk_shift, medians over the
     axis-aligned resistors of work/registration.json and the hole-to-hole jumpers of work/jumpers.json).
     The outline is moved back by (sx, sy) into the hole frame.
  4. The 16 parts are one part type, so the body centre relative to its holes is one constant: T = the mean,
     over the 16 parts, of (shifted outline centre - lug midpoint) along the axis.  Mid-point of part i =
     lug midpoint_i + T * axis direction_i (direction from the pin 1/2 end towards pin 3).  Per-part outline
     scatter (hand drawing) is reported, not used.
"""
import json
import math
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc import geom  # noqa: E402
from rc.bodies import dark_mask, fit_rect, lug_line, perp_offset, silk_shift  # noqa: E402

CURATED = ROOT / "holes-curated.json"
WORK = ROOT / "work"
REFS = [f"RV{i}" for i in range(10, 26)]
# expected outline relative to the lug midpoint (mm): measured on RV13, the same for all 16 parts
BOX = (-3.4, -19.6, 3.6, 18.6)


def silk_features():
    """Axis-aligned symbols drawn centred between two holes: resistors with both holes paired in the
    registration (Task 7) and jumpers with both ends on holes (Task 10)."""
    reg = json.loads((WORK / "registration.json").read_text())
    px = {p["ref"]: geom.px_to_mm(*p["src_px"]) for p in reg["pairs"]}
    segs = []
    for ref in sorted({k.split(".")[0] for k in px}):
        if ref.startswith("R") and ref[1:].isdigit() and f"{ref}.1" in px and f"{ref}.2" in px:
            segs.append((ref, px[f"{ref}.1"], px[f"{ref}.2"]))
    for j in json.loads((WORK / "jumpers.json").read_text()):
        if j["flag_a"] == "hole" and j["flag_b"] == "hole":
            segs.append((f"J{j['id']}", tuple(j["a"]), tuple(j["b"])))
    return [s for s in segs if math.dist(s[1], s[2]) >= 5.0]


def measure():
    cur = json.loads(CURATED.read_text())
    dark = dark_mask(geom.load_ref_gray())
    feats = []
    for name, a, b in silk_features():
        o, u, n, npx = perp_offset(dark, a, b)
        if o is None or npx < 30 or (abs(u[0]) < 0.9 and abs(u[1]) < 0.9):
            continue
        feats.append({"what": name, "a": [round(v, 3) for v in a], "b": [round(v, 3) for v in b],
                      "offset": o, "u": u.tolist(), "n": n.tolist(), "pixels": npx})
    (sx, sy), smx, smy = silk_shift(feats)
    shift = np.array([sx, sy])
    parts, along = {}, []
    for ref in REFS:
        mid, u = lug_line(cur["lugs"][ref])
        n = np.array([-u[1], u[0]])
        x0, y0, x1, y1 = BOX
        r = fit_rect(dark, (mid[0] + x0, mid[1] + y0, mid[0] + x1, mid[1] + y1))
        rc = np.array(r["centre_mm"])
        pins = np.array(cur["parts"][ref], float)
        t = float(np.dot(rc - shift - mid, u))
        along.append(t)
        parts[ref] = {"lug_mid": mid.tolist(), "dir": u.tolist(),
                      "direction_deg": math.degrees(math.atan2(u[1], u[0])),
                      "rect_centre": rc.tolist(), "rect_size": [r["length"], r["width"]],
                      "rect_angle_deg": r["angle_deg"], "rect_samples": r["samples"],
                      "rect_along": t, "rect_lateral": float(np.dot(rc - shift - mid, n)),
                      "rect_raw_along": float(np.dot(rc - mid, u)), "rect_raw_lateral": float(np.dot(rc - mid, n)),
                      "pinpair_lateral": float(np.dot(pins[:2].mean(0) - mid, n))}
    T = float(np.mean(along))
    for ref, p in parts.items():
        p["centre"] = (np.array(p["lug_mid"]) + T * np.array(p["dir"])).tolist()
    return {"shift": [sx, sy], "shift_samples_x": smx, "shift_samples_y": smy, "features": feats,
            "along": T, "along_std": float(np.std(along)), "parts": parts}


def r3(v):
    return [round(float(x), 3) for x in v] if isinstance(v, (list, tuple, np.ndarray)) else round(float(v), 3)


def curated_entry(m):
    method = ("Task 5d (R48). Axis = line through the 2 original lug holes (lugs). Body outline = the drawn "
              "rectangle (rc.bodies.fit_rect), moved back by silk_shift_mm (drawing silk vs drill offset: medians "
              "of resistor zigzags / jumper dashes drawn between their 2 holes, silk_features). Mid-point = lug "
              "midpoint + along_mm along the axis towards pin 3 (along_mm = mean over the 16 parts of the shifted "
              "outline centre along the axis). Tool: tools/slider_bodies.py.")
    parts = {}
    for ref, p in m["parts"].items():
        parts[ref] = {"centre": r3(p["centre"]), "direction_deg": r3(p["direction_deg"]),
                      "lug_mid": r3(p["lug_mid"]), "rect_centre": r3(p["rect_centre"]),
                      "rect_size": r3(p["rect_size"]), "rect_angle_deg": r3(p["rect_angle_deg"]),
                      "rect_along": r3(p["rect_along"]), "rect_lateral": r3(p["rect_lateral"])}
    feats = [{"what": f["what"], "axis": "y" if abs(f["u"][0]) > 0.9 else "x",
              "shift": r3(f["offset"] * (f["n"][1] if abs(f["u"][0]) > 0.9 else f["n"][0]))} for f in m["features"]]
    return {"method": method, "silk_shift_mm": r3(m["shift"]), "silk_features": feats,
            "along_mm": r3(m["along"]), "along_std_mm": r3(m["along_std"]), "parts": parts}


def print_measure(m):
    print(f"silk shift (sx, sy) = ({m['shift'][0]:+.3f}, {m['shift'][1]:+.3f}) mm; "
          f"x samples {np.round(m['shift_samples_x'], 3).tolist()}, y samples {np.round(m['shift_samples_y'], 3).tolist()}")
    for f in m["features"]:
        print(f"  {f['what']:5s} a={f['a']} b={f['b']} offset {f['offset']:+.3f} pixels {f['pixels']}")
    print(f"along T = {m['along']:+.3f} mm (std over parts {m['along_std']:.3f})")
    print("ref   centre              lug_mid             rect_centre         rect LxW      angle  "
          "along_i lat_i(shifted) lat_raw pinpair_lat")
    for ref, p in m["parts"].items():
        print(f"{ref:5s} ({p['centre'][0]:8.3f},{p['centre'][1]:8.3f}) ({p['lug_mid'][0]:8.3f},{p['lug_mid'][1]:8.3f}) "
              f"({p['rect_centre'][0]:8.3f},{p['rect_centre'][1]:8.3f}) {p['rect_size'][0]:5.2f}x{p['rect_size'][1]:4.2f} "
              f"{p['rect_angle_deg']:+5.2f} {p['rect_along']:+6.3f} {p['rect_lateral']:+6.3f} {p['rect_raw_lateral']:+6.3f} "
              f"{p['pinpair_lateral']:+6.3f}")


# ------------------------------------------------------------------------------------------- crops
def crops(placement_json, out_dir, refs):
    """Drawing crop per ref (x6): original pins (green), lugs (orange), fitted outline (blue), outline moved
    back by the silk shift (cyan), chosen axis + mid-point (red), the placed part: body (magenta), pads
    (magenta circles), lever travel and its mid-point (magenta)."""
    import cv2
    cur = json.loads(CURATED.read_text())
    body = cur["bodies"]
    pl = json.loads(pathlib.Path(placement_json).read_text())
    img = geom.load_ref_gray()
    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    S = 6
    paths = []
    for ref in refs:
        b = body["parts"][ref]
        cx, cy = b["centre"]
        x0, y0, x1, y1 = cx - 8, cy - 25, cx + 8, cy + 25
        X0, Y0 = (int(v) for v in geom.mm_to_px(x0, y0))
        X1, Y1 = (int(v) for v in geom.mm_to_px(x1, y1))
        crop = cv2.cvtColor(img[Y0:Y1, X0:X1], cv2.COLOR_GRAY2BGR)
        crop = cv2.resize(crop, None, fx=S, fy=S, interpolation=cv2.INTER_NEAREST)

        def P(x, y):
            px, py = geom.mm_to_px(x, y)
            return int(round((px - X0) * S)), int(round((py - Y0) * S))

        def poly(pts, col, th=2, closed=True):
            cv2.polylines(crop, [np.array([P(*q) for q in pts], np.int32)], closed, col, th, cv2.LINE_AA)

        L, W = b["rect_size"]
        rcx, rcy = b["rect_centre"]
        rect = [(rcx - W / 2, rcy - L / 2), (rcx + W / 2, rcy - L / 2), (rcx + W / 2, rcy + L / 2), (rcx - W / 2, rcy + L / 2)]
        poly(rect, (255, 80, 0))
        sx, sy = body["silk_shift_mm"]
        poly([(x - sx, y - sy) for x, y in rect], (230, 200, 0))
        for x, y in cur["parts"][ref]:
            cv2.drawMarker(crop, P(x, y), (0, 170, 0), cv2.MARKER_CROSS, 28, 3)
        for x, y in cur["lugs"][ref]:
            cv2.drawMarker(crop, P(x, y), (0, 140, 255), cv2.MARKER_DIAMOND, 28, 3)
        u = np.array([math.cos(math.radians(b["direction_deg"])), math.sin(math.radians(b["direction_deg"]))])
        c = np.array(b["centre"])
        poly([c - 22 * u, c + 22 * u], (0, 0, 230), 1, False)
        cv2.drawMarker(crop, P(*c), (0, 0, 230), cv2.MARKER_TILTED_CROSS, 40, 3)
        m = pl["measured"][ref]
        poly(m["body"], (200, 0, 200), 2)
        poly(m["travel"], (200, 0, 200), 2, False)
        cv2.drawMarker(crop, P(*m["mid"]), (200, 0, 200), cv2.MARKER_CROSS, 50, 2)
        for num, x, y in m["pads"]:
            cv2.circle(crop, P(x, y), int(0.6 / geom.K * S), (200, 0, 200), 2, cv2.LINE_AA)
        txt = [f"{ref}: blue = drawn outline, cyan = outline - silk shift ({sx:+.2f},{sy:+.2f})",
               "green + pins, orange <> lugs, red = axis (lug line) + mid-point",
               f"magenta = placed {pl['placement'][ref]['footprint'].split(':')[1][:40]}",
               f"mid offset {m['mid_offset'][0]:+.3f},{m['mid_offset'][1]:+.3f} mm  axis err {m['axis_err']:.3f} mm"]
        for i, t in enumerate(txt):
            cv2.putText(crop, t, (10, 40 + 34 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 4, cv2.LINE_AA)
            cv2.putText(crop, t, (10, 40 + 34 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 1, cv2.LINE_AA)
        p = out_dir / f"t5d_axis_{ref}.png"
        cv2.imwrite(str(p), crop)
        paths.append(p)
    return paths


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "measure":
        m = measure()
        print_measure(m)
        if "--write" in sys.argv:
            cur = json.loads(CURATED.read_text())
            cur["bodies"] = curated_entry(m)
            CURATED.write_text(json.dumps(cur, indent=1))
            print(f"written: {CURATED} bodies")
    elif len(sys.argv) >= 5 and sys.argv[1] == "crops":
        for p in crops(sys.argv[2], sys.argv[3], sys.argv[4:]):
            print(p)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
