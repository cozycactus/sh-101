"""Task 13: overlay of the transferred Roland copper and the final control board, with metrics.

Two runtimes are used:
  * `python -m rc.report extract <board.kicad_pcb> <out.json.gz>` runs in KiCad's Python (pcbnew),
    refills the zones in memory and writes every copper track / arc / via / zone polygon in mm;
  * `python -m rc.report build ...` runs in mechanical/roland-copper/.venv (numpy, opencv,
    shapely, pillow): it rasterises the original drawing copper (`work/copper_geom.json`) and the
    final board on the same millimetre grid, writes the metrics and the two overlays.

The metric interface is the brief's: `metrics(orig_copper_mm, new_copper_mm, region)` with
boolean masks already rasterised at STEP_MM inside `region` (x0, y0, x1, y1).  `iou` is the
usual intersection / union; `orig_covered` is the part of the Roland copper covered by the new
board; `extra` is the part of the new copper that was not on the drawing (share of new copper).
"""
import gzip
import hashlib
import json
import math
import pathlib
import subprocess
import sys
from collections import Counter, defaultdict

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
STEP_MM = 0.05                       # brief: both masks are rasterised in mm with this step
ORIG_REGION = (54.002936606, 146.314745512, 553.997065394, 221.900000488)  # rc.geom, copied
UNANCHORED_X_MM = ((251.5836, 300.6470), (447.8372, 545.9640))             # registration coverage
DRAWING = ROOT / "work" / "copper_geom.json"
MASKS = ROOT / "work" / "masks" / "masks.npz"
REGISTRATION = ROOT / "work" / "registration.json"
ADAPTATIONS = ROOT / "adaptations" / "adaptations.json"
KICAD_PYTHON = pathlib.Path(
    "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3")
COPPER_LAYERS = ("F.Cu", "B.Cu")


# --------------------------------------------------------------------------- metrics
def region_shape(region, step=STEP_MM):
    """Grid shape (rows, cols) of a millimetre rectangle."""
    x0, y0, x1, y1 = (float(v) for v in region)
    if not (x1 > x0 and y1 > y0):
        raise ValueError(f"bad region {region!r}")
    nx, ny = int(round((x1 - x0) / step)), int(round((y1 - y0) / step))
    if nx <= 0 or ny <= 0:
        raise ValueError(f"region {region!r} is smaller than one cell")
    return ny, nx


def metrics(orig_copper_mm, new_copper_mm, region):
    """Compare two boolean masks on the same STEP_MM grid inside `region`.

    Keys: iou, orig_covered, extra (fractions) plus the same numbers in mm2 and the mask shape.
    `extra` = new copper outside the drawing / all new copper.  An empty mask gives a defined
    answer: iou = 1 for two empty masks, 0 if only one is empty; orig_covered = 1 only when the
    drawing is empty too; extra = 0 only when the new mask is empty too.
    """
    shape = region_shape(region)
    orig = np.asarray(orig_copper_mm) != 0
    new = np.asarray(new_copper_mm) != 0
    if orig.shape != new.shape:
        raise ValueError(f"mask shapes differ: {orig.shape} != {new.shape}")
    if orig.shape != shape:
        raise ValueError(f"mask shape {orig.shape} != {shape} for region {region!r} at {STEP_MM} mm")
    inter = int(np.count_nonzero(orig & new))
    o = int(np.count_nonzero(orig))
    n = int(np.count_nonzero(new))
    union = o + n - inter
    area = STEP_MM * STEP_MM
    return {
        "iou": 1.0 if union == 0 else inter / union,
        "orig_covered": 1.0 if o == 0 and n == 0 else (inter / o if o else 0.0),
        "extra": 0.0 if n == 0 else (n - inter) / n,
        "intersection_mm2": inter * area,
        "orig_mm2": o * area,
        "new_mm2": n * area,
        "missing_mm2": (o - inter) * area,
        "extra_mm2": (n - inter) * area,
        "union_mm2": union * area,
        "shape": list(shape),
        "step_mm": STEP_MM,
    }


def mask_without_strips(mask, region, strips=UNANCHORED_X_MM, step=STEP_MM):
    """Copy of `mask` with the x strips that have no registration points set to False."""
    out = np.array(mask, dtype=bool, copy=True)
    x0 = float(region[0])
    for a, b in strips:
        i0 = max(0, int(round((a - x0) / step)))
        i1 = min(out.shape[1], int(round((b - x0) / step)))
        if i1 > i0:
            out[:, i0:i1] = False
    return out


# --------------------------------------------------------------------------- raster tools
def _canvas(region, step):
    shape = region_shape(region, step)
    return np.zeros(shape, np.uint8)


def _fill(canvas, exterior, holes, region, step, value=1):
    """Fill one polygon (exterior + holes) given in mm into an integer canvas."""
    import cv2
    x0, y0 = float(region[0]), float(region[1])
    ext = np.round((np.asarray(exterior, float) - [x0, y0]) / step).astype(np.int32)
    if len(ext) < 3:
        return canvas
    cv2.fillPoly(canvas, [ext], value)
    for h in holes or ():
        hp = np.round((np.asarray(h, float) - [x0, y0]) / step).astype(np.int32)
        if len(hp) >= 3:
            cv2.fillPoly(canvas, [hp], 0)
    return canvas


def _clip_polygon(pts, box):
    """Fast bounding-box reject before handing a polygon to cv2."""
    p = np.asarray(pts, float)
    return (p[:, 0].max() >= box[0] and p[:, 0].min() <= box[2]
            and p[:, 1].max() >= box[1] and p[:, 1].min() <= box[3])


def orig_copper_mask(region, step=STEP_MM, path=DRAWING):
    """Rasterise the Roland copper (tracks + zones from work/copper_geom.json) in board mm."""
    from shapely.geometry import LineString, Point, Polygon
    data = json.loads(pathlib.Path(path).read_text())
    canvas = _canvas(region, step)
    box = tuple(float(v) for v in region)
    for t in data["tracks"]:
        pts = [tuple(map(float, p)) for p in t["pts"]]
        if not pts or not _clip_polygon(pts, box):
            continue
        w = float(t["width"])
        geom = Point(pts[0]).buffer(w / 2, quad_segs=8) if len(pts) == 1 \
            else LineString(pts).buffer(w / 2, quad_segs=8)
        geoms = getattr(geom, "geoms", [geom])
        for g in geoms:
            if g.is_empty or g.geom_type != "Polygon":
                continue
            _fill(canvas, np.asarray(g.exterior.coords), [np.asarray(h.coords) for h in g.interiors],
                  region, step)
    for z in data["zones"]:
        poly = np.asarray(z["polygon"], float)
        if len(poly) < 3 or not _clip_polygon(poly, box):
            continue
        _fill(canvas, poly, [np.asarray(h, float) for h in z.get("holes", ())], region, step)
    return canvas.astype(bool)


def orig_drawing_mask(region, step=STEP_MM, masks=MASKS, registration=REGISTRATION):
    """Rasterise the drawing's copper pixels (rc.segment mask) into board mm with the affine warp.

    This is the direct reading of the Roland copper: the Task 6 mask (work/masks/masks.npz, curated
    cuts and fills already applied) is sampled on the millimetre grid with the Task 7 affine warp.
    The vectorised work/copper_geom.json is a second opinion but carries the vectoriser's own
    ~95 % precision / 93 % recall; the report quotes both numbers.
    """
    import cv2
    if not pathlib.Path(masks).exists():
        from .geom import load_ref_gray
        from .segment import segment
        copper = segment(load_ref_gray()).copper
    else:
        with np.load(masks) as m:
            copper = m["copper"]
    from .register import Warp
    warp = Warp.load(registration)
    if warp.model != "affine":
        raise ValueError(f"the registration model is {warp.model!r}; this raster path is affine")
    m = warp.affine                      # mm = [px, 1] @ m
    a, t = m[:2].T, m[2]                 # mm = a @ px + t
    ai, ti = np.linalg.inv(a), -np.linalg.inv(a) @ t
    x0, y0 = float(region[0]), float(region[1])
    ny, nx = region_shape(region, step)
    affine = np.array([[ai[0, 0] * step, ai[0, 1] * step, ai[0, 0] * x0 + ai[0, 1] * y0 + ti[0]],
                       [ai[1, 0] * step, ai[1, 1] * step, ai[1, 0] * x0 + ai[1, 1] * y0 + ti[1]]])
    src = (np.asarray(copper) * 255).astype(np.uint8)
    out = cv2.warpAffine(src, affine, (nx, ny), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                         borderValue=0)
    return out > 127


def new_copper_mask(shapes, region, step=STEP_MM):
    """Rasterise the board polygons extracted by `extract` (list of {poly, holes})."""
    canvas = _canvas(region, step)
    box = tuple(float(v) for v in region)
    for s in shapes:
        poly = s.get("poly") or s.get("polygon")
        if not poly or len(poly) < 3 or not _clip_polygon(poly, box):
            continue
        _fill(canvas, poly, s.get("holes", ()), region, step)
    return canvas.astype(bool)


# --------------------------------------------------------------------------- pcbnew extraction
def extract(board_path, out_path):
    """KiCad Python: refill zones in memory and write all copper polygons of F.Cu/B.Cu to gzip JSON."""
    import pcbnew

    board = pcbnew.LoadBoard(str(board_path))
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    error = pcbnew.FromMM(0.005)
    layers = {name: [] for name in COPPER_LAYERS}
    n_items = 0

    def add_polyset(ps, layer_name):
        nonlocal n_items
        for i in range(ps.OutlineCount()):
            outline = ps.Outline(i)
            poly = [[round(pcbnew.ToMM(outline.CPoint(k).x), 4),
                     round(pcbnew.ToMM(outline.CPoint(k).y), 4)] for k in range(outline.PointCount())]
            if len(poly) < 3:
                continue
            holes = []
            for h in range(ps.HoleCount(i)):
                hole = ps.Hole(i, h)
                hp = [[round(pcbnew.ToMM(hole.CPoint(k).x), 4),
                       round(pcbnew.ToMM(hole.CPoint(k).y), 4)] for k in range(hole.PointCount())]
                if len(hp) >= 3:
                    holes.append(hp)
            layers[layer_name].append({"poly": poly, "holes": holes})
            n_items += 1

    for item in board.GetTracks():
        for name, layer in (("F.Cu", pcbnew.F_Cu), ("B.Cu", pcbnew.B_Cu)):
            if not item.IsOnLayer(layer):
                continue
            ps = pcbnew.SHAPE_POLY_SET()
            item.TransformShapeToPolygon(ps, layer, 0, error, pcbnew.ERROR_INSIDE)
            add_polyset(ps, name)
    for zone in board.Zones():
        for name, layer in (("F.Cu", pcbnew.F_Cu), ("B.Cu", pcbnew.B_Cu)):
            if not zone.IsOnLayer(layer) or not zone.HasFilledPolysForLayer(layer):
                continue
            add_polyset(zone.GetFilledPolysList(layer), name)

    xs = [p[0] for s in layers.values() for shape in s for p in shape["poly"]]
    ys = [p[1] for s in layers.values() for shape in s for p in shape["poly"]]
    data = {"board": str(board_path), "sha256": hashlib.sha256(pathlib.Path(board_path).read_bytes()).hexdigest(),
            "layers": layers, "polygons": n_items,
            "bbox": [min(xs), min(ys), max(xs), max(ys)] if xs else None}
    out_path = pathlib.Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_path, "wt") as f:
        json.dump(data, f, separators=(",", ":"))
    return data


def load_new_copper(path):
    with gzip.open(path, "rt") as f:
        d = json.load(f)
    shapes = []
    for name in COPPER_LAYERS:
        for s in d.get("layers", {}).get(name, []):
            s = dict(s)
            s["layer"] = name
            shapes.append(s)
    return d, shapes


# --------------------------------------------------------------------------- adaptations
BASE_PCB = ROOT / "work" / "t12" / "base.kicad_pcb"


def _block_length(block):
    m = __import__("re").search(r"\(start ([\d.]+) ([\d.]+)\)\s*\(end ([\d.]+) ([\d.]+)\)", block)
    if not m:
        return 0.0
    return math.dist((float(m.group(1)), float(m.group(2))), (float(m.group(3)), float(m.group(4))))


def _added_tracks(entry, base_uuids=None):
    """New copper of one adaptation: (length mm, vias, added blocks that are not base re-adds)."""
    import re
    length, vias = 0.0, 0
    for t in entry.get("add", ()):
        u = re.search(r'\(uuid "([^"]+)"\)', t)
        if base_uuids is not None and u and u.group(1) in base_uuids:
            continue
        if "segment" in t:
            length += _block_length(t)
        elif re.match(r"\s*\(via\b", t):
            vias += 1
    return length, vias


def adaptation_stats(path=ADAPTATIONS, base=BASE_PCB):
    """Per-entry numbers plus the reason table.  Removal counts base track centre-line length."""
    import re
    adaptations = json.loads(pathlib.Path(path).read_text())
    text = pathlib.Path(base).read_text() if pathlib.Path(base).exists() else ""
    base_uuids = set(re.findall(r'\(uuid "([^"]+)"\)', text))
    base_len = {}
    for m in re.finditer(r"\n\t\((segment|arc)\n(.*?)\n\t\)", text, re.S):
        u = re.search(r'\(uuid "([^"]+)"\)', m.group(2))
        if u:
            base_len[u.group(1)] = _block_length(m.group(0))
    rows = []
    for i, e in enumerate(adaptations, 1):
        add_len, vias = _added_tracks(e, base_uuids)
        readd = set()
        for t in e.get("add", ()):
            u = re.search(r'\(uuid "([^"]+)"\)', t)
            if u:
                readd.add(u.group(1))
        removed = sum(base_len.get(u, 0.0) for u in e.get("remove", ()) if u not in readd)
        rows.append({"n": i, "id": e["id"], "where": list(e["where"]), "reason": e["reason"],
                     "new_mm": round(add_len, 2), "vias": vias, "removed_mm": round(removed, 2),
                     "add_blocks": len(e.get("add", ())), "remove_blocks": len(e.get("remove", ())),
                     "entry": e})
    return adaptations, rows


# --------------------------------------------------------------------------- render
def _color_diff(orig, new):
    import numpy as np
    img = np.full((*orig.shape, 3), 255, np.uint8)
    img[orig & new] = (70, 165, 70)       # BGR green
    img[orig & ~new] = (40, 40, 225)      # BGR red
    img[~orig & new] = (225, 90, 40)      # BGR blue
    return img


def _color_overlay(orig, new):
    import numpy as np
    img = np.full((*orig.shape, 3), 255, np.uint8)
    img[orig] = (120, 190, 255)           # light orange (Roland)
    img[new] = (255, 190, 120)            # light blue (new board)
    img[orig & new] = (150, 130, 150)     # violet = both
    return img


def _font(size):
    from PIL import ImageFont
    for p in ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf"):
        if pathlib.Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _place_labels(img, points, font, color=(20, 20, 20), halo=(255, 255, 255)):
    """Draw numbered adaptation places; greedy spiral offsets keep the labels from overlapping."""
    from PIL import ImageDraw
    draw = ImageDraw.Draw(img)
    placed = []
    order = sorted(range(len(points)), key=lambda i: (points[i][1], points[i][0]))
    for i in order:
        x, y = points[i]
        text = str(i + 1)
        tw = draw.textlength(text, font=font)
        th = font.size + 2
        best = None
        for r in range(0, 90, 7):
            cand = [(x + 4 + r, y - th / 2), (x - 4 - tw - r, y - th / 2),
                    (x - tw / 2, y - th - 3 - r), (x - tw / 2, y + 3 + r),
                    (x + 5 + r, y - th - 2 - r), (x - 5 - tw - r, y - th - 2 - r),
                    (x + 5 + r, y + 2 + r), (x - 5 - tw - r, y + 2 + r)]
            for bx, by in cand:
                box = (bx - 1, by - 1, bx + tw + 1, by + th + 1)
                if box[0] < 0 or box[1] < 0 or box[2] >= img.width or box[3] >= img.height:
                    continue
                if any(not (box[2] < q[0] or box[0] > q[2] or box[3] < q[1] or box[1] > q[3]) for q in placed):
                    continue
                best = (bx, by, box)
                break
            if best:
                break
        if best is None:
            bx, by, box = x + 3, y - th / 2, (x + 2, y - th / 2 - 1, x + tw + 5, y + th / 2 + 1)
            if box[2] >= img.width or box[3] >= img.height or box[0] < 0 or box[1] < 0:
                continue
        else:
            bx, by, box = best
        placed.append(box)
        draw.line((x, y, bx + tw / 2, by + th / 2), fill=color, width=1)
        draw.text((bx, by), text, font=font, fill=color, stroke_width=1, stroke_fill=halo)
    return img


def render(orig, new, region, step, points=None, numbers=True, title=None, legend=None, out=None,
           scale_mm=50):
    """Colour an overlay/diff mask, add labels and a header band, write a PNG; return the image."""
    from PIL import Image
    arr = _color_diff(orig, new)
    img = Image.fromarray(arr[:, :, ::-1]).convert("RGB")
    if points:
        _place_labels(img, points, _font(max(7, int(round(img.width / 760)))))
    header = 96 if (title or legend) else 0
    canvas = Image.new("RGB", (img.width, img.height + header), (255, 255, 255))
    canvas.paste(img, (0, header))
    if header:
        from PIL import ImageDraw
        d = ImageDraw.Draw(canvas)
        f = _font(26)
        y = 8
        if title:
            d.text((10, y), title, font=f, fill=(0, 0, 0))
            y += 34
        for line, col in legend or ():
            d.rectangle((10, y + 3, 26, y + 19), fill=col)
            d.text((34, y), line, font=f, fill=(0, 0, 0))
            y += 30
    # scale bar, bottom left of the map
    from PIL import ImageDraw
    d = ImageDraw.Draw(canvas)
    px = int(round(scale_mm / step))
    x0, y0 = 14, canvas.height - 18
    d.line((x0, y0, x0 + px, y0), fill=(0, 0, 0), width=3)
    d.text((x0, y0 - 22), f"{scale_mm} мм", font=_font(18), fill=(0, 0, 0))
    if out:
        pathlib.Path(out).parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out, "PNG", optimize=True)
    return canvas


# --------------------------------------------------------------------------- build
def write_adaptation_index(path, rows):
    """Numbered index of every adaptation, so the numbers on overlay-diff.png can be looked up."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = ["# Правки adaptations.json по номерам", "",
           "Номера совпадают с подписями на `report/overlay-diff-small.png` (полный размер —",
           "`work/overlay-diff.png`). `новая` — длина новых дорожек записи, мм; `удалено` —",
           "длина удалённых дорожек базовой платы (без повторно добавленных блоков), мм.", "",
           "| № | id | место, мм | причина | новая, мм | via | удалено, мм |",
           "|---:|---|---|---|---:|---:|---:|"]
    for r in rows:
        x, y = r["where"]
        out.append(f"| {r['n']} | `{r['id']}` | {x:.1f}, {y:.1f} | `{r['reason']}` | "
                   f"{r['new_mm']:.1f} | {r['vias']} | {r['removed_mm']:.1f} |")
    path.write_text("\n".join(out) + "\n")


def write_long_links(path, rows):
    """Actual final list of new links > 30 mm and deletions > 10 mm (work/ copy)."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Task 13: new copper > 30 mm and deletions > 10 mm, from adaptations.json", ""]
    lines.append("## New links > 30 mm")
    for r in sorted((r for r in rows if r["new_mm"] > 30), key=lambda r: -r["new_mm"]):
        lines.append(f"{r['n']:3d} {r['id']:<46} new {r['new_mm']:6.1f} mm  vias {r['vias']:2d}  "
                     f"{r['reason']}  at {r['where'][0]:.1f},{r['where'][1]:.1f}")
    lines.append("")
    lines.append("## Deletions > 10 mm (removed base track centre line)")
    for r in sorted((r for r in rows if r["removed_mm"] > 10), key=lambda r: -r["removed_mm"]):
        lines.append(f"{r['n']:3d} {r['id']:<46} removed {r['removed_mm']:6.1f} mm  "
                     f"new {r['new_mm']:5.1f} mm  {r['reason']}  at {r['where'][0]:.1f},{r['where'][1]:.1f}")
    path.write_text("\n".join(lines) + "\n")


def build(board, outdir=ROOT / "work" / "t13", overlay=ROOT / "work" / "overlay.png",
          overlay_diff=ROOT / "work" / "overlay-diff.png", small=None, step=STEP_MM,
          img_step=0.08, use_cached_extract=True):
    outdir = pathlib.Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    extract_path = outdir / "new_copper.json.gz"
    if not (use_cached_extract and extract_path.exists()):
        cmd = [str(KICAD_PYTHON), "-m", "rc.report", "extract", str(board), str(extract_path)]
        env = dict(__import__("os").environ, PYTHONPATH=str(ROOT))
        subprocess.run(cmd, cwd=ROOT, env=env, check=True)
    data, shapes = load_new_copper(extract_path)
    x0, y0, x1, y1 = ORIG_REGION
    region = (x0, y0, x1, y1)
    orig = orig_drawing_mask(region, step)
    new = new_copper_mask(shapes, region, step)
    all_m = metrics(orig, new, region)
    reg_m = metrics(mask_without_strips(orig, region, step=step),
                    mask_without_strips(new, region, step=step), region)
    geom_m = metrics(orig_copper_mask(region, step), new, region)
    geom_reg_m = metrics(mask_without_strips(orig_copper_mask(region, step), region, step=step),
                         mask_without_strips(new, region, step=step), region)

    adaptations, rows = adaptation_stats()
    reasons = Counter(e["reason"] for e in adaptations)
    long_entries = sorted((r for r in rows if r["new_mm"] > 30), key=lambda r: -r["new_mm"])
    delete_entries = sorted((r for r in rows if r["removed_mm"] > 10), key=lambda r: -r["removed_mm"])
    where = [tuple(map(float, e["where"])) for e in adaptations]

    # overlay.png: the whole new board plus the drawing area, both copper sets
    bbox = data.get("bbox") or [x0, y0, x1, y1]
    ax0 = min(x0, bbox[0], min(p[0] for p in where)) - 3
    ay0 = min(y0, bbox[1], min(p[1] for p in where)) - 3
    ax1 = max(x1, bbox[2], max(p[0] for p in where)) + 3
    ay1 = max(y1, bbox[3], max(p[1] for p in where)) + 3
    full_region = (ax0, ay0, ax1, ay1)
    orig_full = orig_drawing_mask(full_region, img_step)
    new_full = new_copper_mask(shapes, full_region, img_step)
    img = _color_overlay(orig_full, new_full)
    from PIL import Image
    overlay_img = Image.fromarray(img[:, :, ::-1]).convert("RGB")
    from PIL import ImageDraw
    dr = ImageDraw.Draw(overlay_img)
    dr.rectangle((int((bbox[0] - ax0) / img_step), int((bbox[1] - ay0) / img_step),
                  int((bbox[2] - ax0) / img_step), int((bbox[3] - ay0) / img_step)),
                 outline=(80, 80, 80), width=2)
    overlay_img.save(overlay, "PNG", optimize=True)

    # overlay-diff.png: comparison region (ORIG_REGION + all adaptation points)
    dx0 = min(x0, min(p[0] for p in where)) - 1.5
    dy0 = min(y0, min(p[1] for p in where)) - 1.5
    dx1 = max(x1, max(p[0] for p in where)) + 1.5
    dy1 = max(y1, max(p[1] for p in where)) + 1.5
    diff_region = (dx0, dy0, dx1, dy1)
    orig_d = orig_drawing_mask(diff_region, img_step)
    new_d = new_copper_mask(shapes, diff_region, img_step)
    pts = [((x - dx0) / img_step, (y - dy0) / img_step) for x, y in where]
    legend = [
        (f"Зелёный — медь Roland и новая совпали: {all_m['orig_covered'] * 100:.1f} % меди рисунка, IoU {all_m['iou']:.3f}",
         (70, 165, 70)),
        ("Красный — медь Roland, которой на новой плате нет", (225, 40, 40)),
        ("Синий — новая медь, которой не было на рисунке", (40, 90, 225)),
        ("Цифры — номера правок adaptations.json (полный список: report/adaptations.md)", (20, 20, 20)),
    ]
    diff_img = render(orig_d, new_d, diff_region, img_step, points=pts,
                      title="SH-101 control board: медь Roland (рисунок 052H398-1) против перенесённой",
                      legend=legend, out=overlay_diff)
    small_path = pathlib.Path(small) if small else ROOT / "report" / "overlay-diff-small.png"
    small_path.parent.mkdir(parents=True, exist_ok=True)
    w = min(3000, diff_img.width)
    h = int(round(diff_img.height * w / diff_img.width))
    diff_img.resize((w, h), Image.LANCZOS).save(small_path, "PNG", optimize=True)

    result = {"board": str(board), "board_sha256": data.get("sha256"), "extract": str(extract_path),
              "region": list(region), "step_mm": step,
              "metrics": all_m, "metrics_registered": reg_m,
              "metrics_geom_model": geom_m, "metrics_geom_model_registered": geom_reg_m,
              "adaptations": {"total": len(adaptations), "by_reason": dict(reasons),
                              "new_mm": round(sum(r["new_mm"] for r in rows), 1),
                              "removed_mm": round(sum(r["removed_mm"] for r in rows), 1),
                              "long_entries": [{k: r[k] for k in ("n", "id", "where", "reason", "new_mm", "vias")}
                                               for r in long_entries],
                              "delete_entries": [{k: r[k] for k in ("n", "id", "where", "reason", "removed_mm", "new_mm")}
                                                 for r in delete_entries]},
              "images": {"overlay": str(overlay), "overlay_diff": str(overlay_diff), "small": str(small_path)},
              "adaptation_index": str(ROOT / "report" / "adaptations.md")}
    (outdir / "report.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
    write_adaptation_index(ROOT / "report" / "adaptations.md", rows)
    write_long_links(outdir / "long_links_final.txt", rows)
    return result


# --------------------------------------------------------------------------- CLI
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("extract", "build"):
        print(__doc__)
        return 2
    if argv[0] == "extract":
        if len(argv) != 3:
            print("usage: python -m rc.report extract <board.kicad_pcb> <out.json.gz>")
            return 2
        d = extract(argv[1], argv[2])
        print(json.dumps({"polygons": d["polygons"], "bbox": d["bbox"], "sha256": d["sha256"]}))
        return 0
    board = argv[1] if len(argv) > 1 else str(ROOT / "work" / "t13" / "vp" / "sh101-control"
                                             / "sh-101_control_board.kicad_pcb")
    res = build(board)
    print(json.dumps({"metrics": res["metrics"], "metrics_registered": res["metrics_registered"],
                      "adaptations": {k: v for k, v in res["adaptations"].items()
                                      if k in ("total", "by_reason", "new_mm", "removed_mm")}},
                     indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
