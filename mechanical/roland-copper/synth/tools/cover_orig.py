"""Check a finished orig board's B.Cu export against the hole-filled scan."""
import argparse
from collections import defaultdict, deque
import json
import math
from pathlib import Path
import re
import sys
from zipfile import BadZipFile

import cv2
import numpy as np
from shapely.errors import ShapelyError
from shapely.geometry import Point

SYNTH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYNTH))
from sc import board, fit, register, report  # noqa: E402

# Task 14 coverage criteria 6–10 (work/task-14/criteria.md).
STRICT_MIN_COVERED = 0.90
STRICT_MAX_EXTRA = 0.10
TOL1_MIN_COVERED = 0.95
TOL1_MAX_EXTRA = 0.05
TILE_MM = 10.0
TILE_MIN_COVERED = 0.85
MAX_MASK_SHARE = 0.05
MAX_KINK_DEG = 0.1  # Also used by sc.board.chain_kinks.
MIN_ARC_RADIUS_RATIO = 1.5

WORK = SYNTH / "work"
DATA = SYNTH / "data"
ACCEPTED_PATH = DATA / "pair-accepted.json"
PROFILES = {
    "synth": {"graph_npz": WORK / "graph.npz", "mask_npz": WORK / "mask.npz", "graph_json": WORK / "graph.json"},
    "control": {"graph_npz": WORK / "control-c4c/graph/graph-control-c4c.npz",
                "mask_npz": WORK / "control-c4c/mask/mask.npz",
                "graph_json": WORK / "control-c4c/graph/graph-control-c4c.json"},
}
CHAIN_ELEMENT = re.compile(r"t\d+\.\d+$")
INPUT_ERRORS = (OSError, EOFError, BadZipFile, KeyError, TypeError, ValueError, IndexError, OverflowError,
                cv2.error, ShapelyError)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_raster(path, *keys):
    with np.load(path, allow_pickle=False) as doc:
        return {key: doc[key] for key in keys}


def read_accepted(path, profile):
    try:
        accepted = read_json(path)
    except FileNotFoundError:
        return {}
    if not isinstance(accepted, dict) or not isinstance(accepted.get("cover", {}), dict):
        raise ValueError(f"{path}: invalid cover decisions")
    decisions = accepted.get("cover", {}).get(profile, {})
    if not isinstance(decisions, dict) or not all(isinstance(v, str) and v.strip() for v in decisions.values()):
        raise ValueError(f"{path}: invalid decisions for {profile}")
    return decisions


def attempt(function, *args):
    """Keep missing or unreadable inputs local to the measurements that need them."""
    for arg in args:
        if isinstance(arg, Exception):
            return arg
    try:
        return function(*args)
    except INPUT_ERRORS as error:
        return error


def coverage_variants(original, new, variants):
    copper = original | new
    result = {}
    for name, keep in variants.items():
        o, n = original & keep, new & keep
        strict, tol1 = report.coverage(o, n), report.coverage(o, n, 1)
        result[name] = {
            **strict, **{f"{k}_tol1": v for k, v in tol1.items()},
            "O_px": int(o.sum()), "N_px": int(n.sum()),
            "excluded_share_of_copper_area": round(float((copper & ~keep).sum() / max(copper.sum(), 1)), 4),
            "excluded_share_of_region": round(float((~keep).sum() / keep.size), 4),
        }
    return result


def tile_metrics(original, new, tile_px, p2m):
    tl = report.tiles(original, new, tile_px)
    rows = sorted(tl["rows"], key=lambda r: r["orig_covered"])
    for r in rows:
        centre = [r["x"] + tile_px / 2, r["y"] + tile_px / 2]
        r["centre_mm"] = [round(float(v), 1) for v in p2m(centre)[0]]
    heavy = [r for r in rows if r["orig_px"] >= 400]
    return {
        "tiles": tl["tiles"], "below_0.85": tl["below_0.85"], "min": tl["min"],
        "below_0.85_tol1": sum(r["orig_covered_tol1"] < TILE_MIN_COVERED for r in rows),
        "extra_above_0.10": sum(r["extra"] > STRICT_MAX_EXTRA for r in rows),
        "heavy_tiles_O>=400px": len(heavy),
        "heavy_below_0.85": sum(r["orig_covered"] < TILE_MIN_COVERED for r in heavy),
        "heavy_below_0.85_tol1": sum(r["orig_covered_tol1"] < TILE_MIN_COVERED for r in heavy),
        "worst": rows[:40],
    }


def difference_places(original, new, ink, scale, p2m):
    places = report.places(original, new, 1, n=20)
    for kind, losses in places.items():
        losses["area_mm2"] = round(losses["px"] * scale * scale, 2)
        for place in losses["top"]:
            place["xy_mm"] = [round(float(v), 2) for v in p2m(place["xy_px"])[0]]
            place["area_mm2"] = round(place["area_px"] * scale * scale, 3)
            x0, y0, x1, y1 = place["bbox_px"]
            mask = (original & ~report._dil(new, 1)) if kind == "missing" else (new & ~report._dil(original, 1))
            window = mask[y0:y1, x0:x1]
            place["ink_share"] = round(float((window & ink[y0:y1, x0:x1]).sum() / max(window.sum(), 1)), 2)
    return places


def overlay(original, new, ink, excluded, places):
    """Draw the same copper comparison and loss markers as the Task 14 measurement."""
    scale = 2
    image = np.full(original.shape + (3,), 255, np.uint8)
    image[ink] = (255, 235, 215)
    image[original & new] = (190, 190, 190)
    image[original & ~new] = (0, 0, 255)
    image[new & ~original] = (0, 160, 0)
    image[excluded & ~(original | new)] = (240, 240, 240)
    image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    for kind, color in (("missing", (0, 0, 160)), ("extra", (0, 90, 0))):
        for i, place in enumerate(places[kind]["top"][:10], 1):
            x, y = (np.array(place["xy_px"]) * scale).astype(int)
            cv2.circle(image, (int(x), int(y)), 14, color, 2)
            cv2.putText(image, f"{kind[0].upper()}{i}", (int(x) + 16, int(y) + 6),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
    return image


def adaptation_mask(shape, pads, m2p, adaptation):
    mask = np.zeros(shape, bool)
    note = "none defined"
    if adaptation is not None:
        refs, power_place = adaptation
        points = np.array([p["xy"] for p in pads if p["ref"] in refs], float)
        if len(points):
            x0, y0 = points.min(axis=0) - 2
            x1, y1 = points.max(axis=0) + 2
            q = m2p([[x0, y0], [x1, y1]])
            a, b = np.floor(q.min(axis=0)).astype(int), np.ceil(q.max(axis=0)).astype(int)
            mask[max(a[1], 0):b[1], max(a[0], 0):b[0]] = True
            note = (f"6b-2 power block: bounding box of the pads of its {len(refs)} parts + 2 mm "
                    f"= x {x0:.1f}..{x1:.1f}, y {y0:.1f}..{y1:.1f} mm ({power_place.get('task')})")
    return mask, note


def measure_rasters(copper, graph_raster, mask_raster, warp, adaptation):
    origin = np.asarray(graph_raster["origin"], float)
    original = graph_raster["filled"].astype(bool)
    ink = (mask_raster["ink"] | mask_raster["restored"]).astype(bool)
    height, width = original.shape
    scale = float(math.sqrt(abs(np.linalg.det(warp.jacobian(np.array([origin + (width / 2, height / 2)]))[0]))))

    def m2p(points):
        points = np.asarray(points, float)
        return fit._mm_to_px(warp, points.reshape(-1, 2)).reshape(points.shape) - origin

    def p2m(points):
        return warp.apply(np.asarray(points, float).reshape(-1, 2) + origin)

    board_items = {key: len(copper[key]) for key in ("tracks", "pads", "zones")}
    board_items["zones_filled"] = sum(bool(z["filled"]) for z in copper["zones"])
    new = report.board_raster(copper, m2p, original.shape)
    pads = np.zeros(original.shape, np.uint8)
    for p in copper["pads"]:
        centre = m2p(p["xy"])
        board._fill(pads, Point(*centre).buffer((max(p["size"]) / 2 + 1.0) / scale, quad_segs=16), 1)
    pads = pads.astype(bool)
    adapt, note = adaptation_mask(original.shape, copper["pads"], m2p, adaptation)
    keep = ~pads & ~adapt
    variants = {
        "all": np.ones(original.shape, bool),
        "no_pads_1mm": ~pads,
        "no_pads_no_adapt": keep,
        "no_pads_no_adapt_no_ink": keep & ~ink,
    }
    metrics = {
        "mm_per_px": round(scale, 6), "shape_px": [height, width],
        "O": "graph.npz filled (9a hole-filled scan copper)", "N": "filled KiCad board, B.Cu, pixel centres",
        "adaptation_mask": note, "board_items": board_items, "variants": coverage_variants(original, new, variants),
        "tiles_10mm": tile_metrics(original & keep, new & keep, int(round(TILE_MM / scale)), p2m),
    }
    places = difference_places(original & keep, new & keep, ink, scale, p2m)
    metrics["places_tol1"] = places
    return metrics, overlay(original, new, ink, pads | adapt, places)


def identify_tracks(copper, build):
    ids = defaultdict(deque)
    for track_id, start, end in build["items"]:
        ids[tuple(start), tuple(end)].append(track_id)
    out = []
    for track in copper["tracks"]:
        matches = ids[tuple(track["start_nm"]), tuple(track["end_nm"])]
        out.append(dict(track, id=matches.popleft() if matches else None))
    return out


def measure_kinks(tracks, graph_doc):
    chain_tracks = [t for t in tracks if t["id"] and CHAIN_ELEMENT.match(t["id"])]
    return {**board.chain_kinks({"tracks": chain_tracks}, graph_doc),
            "tracks": len(tracks), "tracks_of_9c_chains": len(chain_tracks)}


def measure_arcs(tracks):
    arcs = []
    for track in tracks:
        if track["type"] != "arc":
            continue
        arc = fit.nm_piece({"type": "arc", "start": track["start_nm"], "mid": track["mid_nm"], "end": track["end_nm"]})
        if arc.get("type") == "arc" and arc.get("r"):
            arcs.append((arc["r"], track["width_nm"] / 1e6, track.get("id"), [v / 1e6 for v in track["mid_nm"]]))
    low = sorted((a for a in arcs if a[0] < MIN_ARC_RADIUS_RATIO * a[1] - 1e-6), key=lambda a: a[0] / a[1])
    return {"arcs": len(arcs), "below_1.5_width": len(low),
            "min_ratio": round(min((a[0] / a[1] for a in arcs), default=0), 3),
            "worst": [{"r_mm": round(r, 3), "width_mm": w, "id": i, "mid_mm": [round(v, 2) for v in mid]}
                      for r, w, i, mid in low[:12]]}


def row(status, note, **facts):
    return {"status": status, "note": note, **facts}


def coverage_check(metrics, min_covered, max_extra, suffix=""):
    values = metrics["variants"]["no_pads_1mm"]
    covered, extra = values[f"orig_covered{suffix}"], values[f"extra{suffix}"]
    return row(int(covered < min_covered or extra > max_extra),
               f"Покрыто {covered:.4f} (≥ {min_covered:.2f}), лишнее {extra:.4f} (≤ {max_extra:.2f})",
               orig_covered=covered, extra=extra)


def tiles_check(metrics):
    tiles = metrics["tiles_10mm"]
    strict, tol1 = tiles["below_0.85"], tiles["below_0.85_tol1"]
    heavy, heavy_tol1 = tiles["heavy_below_0.85"], tiles["heavy_below_0.85_tol1"]
    return row(int(strict > 0), f"Ниже {TILE_MIN_COVERED:.2f}: {strict} из {tiles['tiles']} строго, "
               f"{tol1} с допуском; тяжёлых {heavy}/{heavy_tol1}",
               **{k: v for k, v in tiles.items() if k != "worst"})


def mask_check(metrics):
    share = metrics["variants"]["no_pads_no_adapt"]["excluded_share_of_copper_area"]
    return row(int(share > MAX_MASK_SHARE), f"Исключено {share:.2%} площади меди (≤ {MAX_MASK_SHARE:.0%})",
               excluded_share_of_copper_area=share)


def kinks_check(metrics):
    kinks = metrics["kinks"]
    count = kinks[f"kinks_over_{MAX_KINK_DEG:g}deg_visible"]
    return row(int(count > 0), f"Вне узлов > {MAX_KINK_DEG:g}°: {count} из {kinks['joins']} стыков, "
               f"максимум {kinks['kink_max_visible_deg']:.4f}°", **kinks)


def arcs_check(metrics):
    arcs = metrics["arc_radius"]
    count = arcs["below_1.5_width"]
    return row(int(count > 0), f"Ниже {MIN_ARC_RADIUS_RATIO:g} ширины: {count} из {arcs['arcs']} дуг, "
               f"минимальное отношение {arcs['min_ratio']:.3f}", **arcs)


def assess_checks(metrics, accepted=None):
    """Turn the measured numbers and optional decisions into table rows."""
    checks = {}
    for key, function, args in (
        ("overall_strict", coverage_check, (STRICT_MIN_COVERED, STRICT_MAX_EXTRA)),
        ("overall_tol1", coverage_check, (TOL1_MIN_COVERED, TOL1_MAX_EXTRA, "_tol1")),
        ("tiles", tiles_check, ()),
        ("mask_share", mask_check, ()),
        ("kinks", kinks_check, ()),
        ("arc_radius", arcs_check, ()),
    ):
        measured = attempt(function, metrics, *args)
        if isinstance(measured, Exception):
            note = metrics.get("measurement_error", str(measured))
            source = metrics.get(key, {})
            if "error" in source:
                note = source["error"]
            measured = row(2, note)
        if isinstance(accepted, Exception):
            measured.update(status=2, note=f"{measured['note']}; {accepted}")
        elif accepted and key in accepted and measured["status"] == 1:    # a decision accepts a measured miss only:
            measured.update(status=0, note=f"по решению {accepted[key]}; {measured['note']}")   # never "not measured"
        checks[key] = measured
    return checks


def analyze_cover(profile, copper, build, graph_raster, mask_raster, graph_doc, warp,
                  adaptation=None, accepted=None, copper_path=None):
    """Measure loaded exports, then return the result and the BGR overlay."""
    result = {"profile": profile, "copper_json": str(copper_path) if copper_path is not None else None}
    measured = attempt(measure_rasters, copper, graph_raster, mask_raster, warp, adaptation)
    image = None
    if isinstance(measured, Exception):
        result["measurement_error"] = str(measured)
    else:
        raster_metrics, image = measured
        result.update(raster_metrics)

    tracks = attempt(identify_tracks, copper, build)
    kinks = attempt(measure_kinks, tracks, graph_doc)
    arc_tracks = attempt(lambda doc: doc["tracks"], copper) if isinstance(tracks, Exception) else tracks
    arcs = attempt(measure_arcs, arc_tracks)
    for name, measurement in (("kinks", kinks), ("arc_radius", arcs)):
        result[name] = {"error": str(measurement)} if isinstance(measurement, Exception) else measurement

    checks = assess_checks(result, accepted)
    result.update(exit_code=max(r["status"] for r in checks.values()), checks=checks)
    return result, image


def read_adaptation():
    refs = set(read_json(DATA / "variants.json")["variants"]["orig"]["power_6b2"]["refs"])
    return refs, read_json(DATA / "power-place.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("--copper", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    paths = PROFILES[args.profile]
    result, image = analyze_cover(
        args.profile, attempt(read_json, args.copper), attempt(read_json, args.build),
        attempt(read_raster, paths["graph_npz"], "origin", "filled"),
        attempt(read_raster, paths["mask_npz"], "ink", "restored"),
        attempt(read_json, paths["graph_json"]), attempt(register.Warp.load),
        adaptation=attempt(read_adaptation) if args.profile == "synth" else None,
        accepted=attempt(read_accepted, ACCEPTED_PATH, args.profile), copper_path=args.copper,
    )
    args.out.mkdir(parents=True, exist_ok=True)
    stem = args.out / f"cover-{args.profile}"
    if image is not None and not cv2.imwrite(str(stem.with_suffix(".png")), image):
        raise OSError(f"Could not write {stem.with_suffix('.png')}")
    stem.with_suffix(".json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("| Проверка | Состояние | Результат |")
    print("|---|---:|---|")
    for key, check in result["checks"].items():
        note = check["note"].replace("|", r"\|").replace("\n", " ")
        print(f"| {key} | {check['status']} | {note} |")
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
