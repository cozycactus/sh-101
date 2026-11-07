"""Task 9b run: work/copper_geom.json + work/board.json + work/jumpers.json + holes-curated.json ->
work/nets.json (Task 9 schema + unions / connection points), work/artefacts.json, work/nets/overview.png;
prints the real-data report.  The Task 9 rule (every today pad is a source) is rerun for the before column."""
import colorsys
import hashlib
import json
import pathlib
import re
import sys
from collections import Counter

import cv2
import numpy as np
from shapely.ops import unary_union

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.nets import assign, assign_unions, drop_artefacts, summarize, track_geom, zone_geom  # noqa: E402
from rc.vectorize import Copper, Track, Zone  # noqa: E402

WORK = ROOT / "work"
UNANCHORED = [(251.6, 300.6), (447.8, 546.0)]
TASK5 = {f"RV{i}" for i in range(9, 26)} | {"S2", "S3", "SW4", "SW5", "S6", "S7"}
NOT_SOURCE_RE = re.compile(r"^[JH]\d+$")
NOT_SOURCE = TASK5 | {"D37"}
# contact row -> (connector, first contact, last contact, pad number of the first contact).  Task 5h: the SW-board
# rows P26-P33 (J8) and P49-P56 (J7) are no net sources any more - J7 / J8 left the control board (the 1U tile cables
# go to synth J7 / J8); 51 contacts.
CONTACT_NET = {"P1": ("J1", 1, 12, 1), "P42": ("J11", 42, 48, 1),
               "P57": ("J2", 57, 61, 1), "P62": ("J4", 62, 69, 1), "P74": ("J5", 74, 82, 1), "P83": ("J6", 83, 92, 1)}
UNCONNECTED = "unconnected-"     # KiCad's pseudo-net of a pin wired to nothing (J1 pins of the external S1)
CONTACT_R = 0.8
RES = 4.0   # px per mm in the overview


def load():
    g = json.loads((WORK / "copper_geom.json").read_text())
    cu = Copper([Track(t["pts"], t["width"], t["component"]) for t in g["tracks"]],
                [Zone(z["polygon"], z["holes"], z["component"]) for z in g["zones"]])
    pads = json.loads((WORK / "board.json").read_text())
    return cu, pads["pads"], pads["outline"]


def in_unanchored(x):
    return any(a <= x <= b for a, b in UNANCHORED)


def color(net):
    h = int(hashlib.md5(net.encode()).hexdigest()[:6], 16)
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, 0.65, 0.85)
    return int(b * 255), int(g * 255), int(r * 255)


def render(cu, assigned, conflicts, pads, outline, path):
    xs = [p[0] for p in outline]; ys = [p[1] for p in outline]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    W, H = int((x1 - x0) * RES) + 1, int((y1 - y0) * RES) + 1
    img = np.full((H, W, 3), 255, np.uint8)

    def px(pts):
        return np.round((np.asarray(pts, float) - [x0, y0]) * RES).astype(np.int32)

    def paint(item, col):
        g = item.get("geom", item)
        if item["kind"] == "track":
            pts = px(g["pts"])
            cv2.polylines(img, [pts], False, col, max(1, int(round(g["width"] * RES))), cv2.LINE_AA)
        else:
            cv2.fillPoly(img, [px(g["polygon"])], col)
            for h in g["holes"]:
                cv2.fillPoly(img, [px(h)], (255, 255, 255))

    for a in assigned:
        paint(a, color(a["net"]))
    for c in conflicts:
        if c["kind"] in ("multi_net", "floating", "overlap"):
            for it in c["geom"]:
                paint(it, (0, 0, 230))
        elif c["kind"] == "contact_unconnected":
            for it in c["geom"]:
                paint(it, (160, 160, 160))
    for p in pads:
        cx, cy = px([[p["x"], p["y"]]])[0]
        cv2.circle(img, (int(cx), int(cy)), max(1, int(max(p["w"], p["h"]) / 2 * RES)), (60, 60, 60), 1, cv2.LINE_AA)
    for c in conflicts:
        if c["kind"] == "touches_no_net_pad":
            cx, cy = px([[c["x"], c["y"]]])[0]
            cv2.circle(img, (int(cx), int(cy)), 8, (0, 140, 255), 1)
    cv2.polylines(img, [px(outline)], True, (0, 0, 0), 2)
    path.parent.mkdir(exist_ok=True)
    cv2.imwrite(str(path), img)


def not_source(ref):
    return ref in NOT_SOURCE or bool(NOT_SOURCE_RE.match(ref))


def virtual_contacts(curated, pads):
    """Original contact positions with the net of today's connector pin of the same index in the row.
    A contact whose pin has only a pseudo-net "unconnected-(...)" is flagged "unconnected" (rc.nets: own
    kind, no net source)."""
    by = {(p["ref"], p["num"]): p for p in pads}
    out = []
    for name, (xy) in sorted(curated["contacts"].items(), key=lambda kv: int(kv[0][1:])):
        n = int(name[1:])
        row = next(((r, f, p1) for r, f, l, p1 in CONTACT_NET.values() if f <= n <= l), None)
        if row is None:                 # a contact of a connector that left the board (Task 5h: P26-P33, P49-P56)
            continue
        ref, first, pad1 = row
        pin = by[(ref, str(n - first + pad1))]
        out.append({"ref": "P", "num": str(n), "x": xy[0], "y": xy[1], "net": pin["net"],
                    "w": 2 * CONTACT_R, "h": 2 * CONTACT_R, "shape": "circle", "from": f"{ref}.{pin['num']}",
                    "unconnected": pin["net"].startswith(UNCONNECTED)})
    return out


ORIG_LAND_MM = 1.6   # an original hole of a replaced part stands for a land of this diameter (as a virtual contact)


def artefact_pads(pads, curated, to_board=None):
    """Task 9c fix round 1 (R52): the pads the artefact rule (R29, "no pad within 1 mm") looks at: the net sources
    (today's pads of the kept parts, R33), the virtual connector contacts, and the ORIGINAL holes (pins and lugs,
    holes-curated "parts" / "lugs", drawing mm -> board mm by `to_board`, default the registration) of the replaced
    parts as ORIG_LAND_MM lands.  A replaced part's today pad sits mm away from the copper it replaces (Task 5d moved
    the sliders), so it must not keep a sliver of original copper alive."""
    if to_board is None:
        import numpy as np
        from rc.geom import mm_to_px
        from rc.register import REG_JSON, Warp
        warp = Warp.load(REG_JSON)

        def to_board(xy):
            return tuple(float(v) for v in warp.apply(np.array([mm_to_px(*xy)], float))[0])
    out = [p for p in pads if not not_source(p["ref"])] + virtual_contacts(curated, pads)
    for kind, tag in (("parts", "orig"), ("lugs", "lug")):
        for ref in sorted(TASK5):
            for k, xy in enumerate(curated.get(kind, {}).get(ref, [])):
                x, y = to_board(xy)
                out.append({"ref": ref, "num": f"{tag}{k}", "x": round(x, 4), "y": round(y, 4), "net": "",
                            "w": ORIG_LAND_MM, "h": ORIG_LAND_MM, "shape": "circle"})
    return out


def function_report(res, curated, pads):
    """Per slide pot (and RV9): the nets that reached each original pin and the pin(s) of today's part that
    carry that net (1/3 = end, 2 = wiper).  The original wiper position is not assumed: it is the modal
    function per position over the pots that have one; rows that deviate from it, rows whose net is on no pin
    of today's part and rows tied end+wiper are listed separately."""
    fn_today = {"1": "end", "2": "wiper", "3": "end"}
    rows = []
    for ref in [f"RV{i}" for i in range(9, 26)]:
        today = {p["num"]: p for p in pads if p["ref"] == ref and p["num"]}
        for k, cp in enumerate(curated["parts"][ref]):
            hit = [u for u in res["unions"] for c in u["connection_points"] if c["ref"] == ref and c["index"] == k]
            nets = sorted({u["net"] for u in hit if u["net"]})
            pins = sorted({n for n, p in today.items() if p["net"] in nets})
            fns = sorted({fn_today[n] for n in pins})
            rows.append({"ref": ref, "orig_index": k, "x": cp[0], "y": cp[1], "unions": [u["id"] for u in hit],
                         "kinds": sorted({u["kind"] for u in hit}), "nets": nets, "today_pins_with_net": pins,
                         "today_functions": fns, "status": "no net" if not nets else
                         "net on no pin of today's part" if not pins else "tied end+wiper" if len(fns) > 1 else "ok"})
    tally = {k: Counter(r["today_functions"][0] for r in rows
                        if r["orig_index"] == k and r["ref"] != "RV9" and r["status"] == "ok") for k in range(3)}
    modal = {k: (t.most_common(1)[0][0] if t else None) for k, t in tally.items()}
    mism = []
    for r in rows:
        r["expected_function"] = None if r["ref"] == "RV9" else modal[r["orig_index"]]
        if r["status"] == "ok" and r["ref"] != "RV9" and r["today_functions"] != [r["expected_function"]]:
            r["status"] = "function deviates from position"
        if r["status"] not in ("ok", "no net"):
            mism.append(r)
    return rows, mism, {k: dict(t) for k, t in tally.items()}


def main():
    cu, pads, outline = load()
    curated = json.loads((ROOT / "holes-curated.json").read_text())
    jumpers = json.loads((WORK / "jumpers.json").read_text())
    cu2, art, zero = drop_artefacts(cu, artefact_pads(pads, curated))      # R52: not the replaced parts' today pads

    # before: Task 9 rule on the same data (every today pad is a source, no unions)
    b_assigned, b_conflicts = assign(cu2, pads)
    comp_geom = {}
    for t in cu2.tracks:
        comp_geom.setdefault(t.component, []).append(track_geom(t))
    for z in cu2.zones:
        comp_geom.setdefault(z.component, []).append(zone_geom(z))
    area = {c: unary_union(g).area for c, g in comp_geom.items()}
    total = sum(area.values())
    b_comps = {a["component"] for a in b_assigned}
    b_kinds = Counter(c["kind"] for c in b_conflicts)
    b_nonet_only = len({c["component"] for c in b_conflicts if c["kind"] == "touches_no_net_pad"} - b_comps
                       - {c["component"] for c in b_conflicts if c["kind"] in ("multi_net", "floating")})
    before = {"assigned_components": len(b_comps), "assigned_share": round(sum(area[c] for c in b_comps) / total, 4),
              "conflicts": dict(b_kinds), "only_no_net_pad": b_nonet_only}

    sources = [p for p in pads if not not_source(p["ref"])]
    contacts = virtual_contacts(curated, pads)
    replaced_pads = [p for p in pads if p["ref"] in TASK5]
    pins = {r: curated["parts"][r] for r in TASK5 if r in curated["parts"]}
    res = assign_unions(cu2, sources, contacts=contacts, jumpers=jumpers, pins=pins, replaced_pads=replaced_pads)
    assigned, conflicts = res["assigned"], res["conflicts"]
    summary = summarize(cu2, res)
    summary.update({"artefacts": len(art), "zero_length": len(zero), "sources": len(sources),
                    "virtual_contacts": len(contacts), "jumpers": len(jumpers)})
    (WORK / "artefacts.json").write_text(json.dumps({"artefacts": art, "zero_length": zero}, indent=1))
    (WORK / "nets.json").write_text(json.dumps({"assigned": assigned, "conflicts": conflicts, "unions": res["unions"],
                                                "summary": summary, "before_task9": before}))
    rows, mism, tally = function_report(res, curated, pads)
    (WORK / "nets").mkdir(exist_ok=True)
    (WORK / "nets" / "pots.json").write_text(json.dumps(rows, indent=1))

    print(json.dumps(summary, indent=1))
    print("before (Task 9 rule, same data):", json.dumps(before))
    for k in ("multi_net", "contact_unconnected", "floating", "touches_no_net_pad", "overlap"):
        print(f"{k}: before {b_kinds.get(k, 0)} -> after {summary['conflict_entries'].get(k, 0)} entries "
              f"({summary['conflict_unions'].get(k, 0)} unions)")
    print("\ncontacts:", ", ".join(f"P{c['num']}={c['net']}" for c in contacts[:3]), "...")
    print("contacts without a net (own kind contact_unconnected):",
          ", ".join(f"P{c['num']}={c['from']}" for c in contacts if c["unconnected"]))
    print("\npots (original pin index 0/1 = lower left/right, 2 = top):")
    for r in rows:
        print(f"  {r['ref']}[{r['orig_index']}] ({r['x']},{r['y']}) nets {r['nets']} {r['kinds']} today pins "
              f"{r['today_pins_with_net']} {r['today_functions']} -> {r['status']}")
    print("function tally per original index (today's function of the net):", tally)
    print(f"flagged: {len(mism)}")
    render(cu2, assigned, conflicts, sources, outline, WORK / "nets" / "overview.png")


if __name__ == "__main__":
    main()
