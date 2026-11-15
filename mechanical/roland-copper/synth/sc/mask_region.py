"""Task 7c: the copper mask run for any board region of page 8 (Task 7 rules, sc.mask.region_mask), with the
threshold check made on that region.

Everything region-specific comes from data files, nothing from the code:
    outline     C-0 / 3a outline JSON (scan_px, "edge"."polygon")  -> the region (bbox + clip polygon);
    holes       C-0 / 3a holes JSON (candidates with "class" and "board") -> pads for the connectivity check;
    curation    the region's curation JSON: bridge_accept / bridge_reject / cuts (as Task 7), "reviewed" places and
                "check_windows" ([{"name", "box" scan px, "why"}]: windows for the +-levels connectivity check);
    params      the region's params.json, only when its splits differ from the common ones (sc.geom.MASK_SPLITS,
                mirrored in data/params.json); its keys are Task 7's (mask_split_ink_cu, mask_split_cu_paper).

Outputs (out_dir): mask.npz (layers as Task 7), gaps.json, mask-overview.png, restored-under-ink.png,
mask-windows/*.png, mask-summary.json, mask-levels.json (grey levels of the region and of 60 mm tiles; +-levels
connectivity of the check windows and of the whole region), review/*.png (300 dpi x8 with the mask contour beside the
400 ppi scan registered locally; written by --review).

    python -m sc.mask_region --outline data/control/outline.json --name control --holes data/control/holes.json \
        --curation data/control/curation.json --params data/control/params.json --out work/control --sweep --review
"""
import hashlib
import json
import math
import pathlib

import cv2
import numpy as np

from . import geom, mask

SCAN_400 = geom.REPO / "mechanical" / "routing" / "sm-p8-052H398-400ppi-bw.jp2"
SCAN_400_SHA256 = "cfba62624aa2d6a60befdbafded17093fb013543248f1141bc690fc8fc1a2385"
DELTAS = (-10, -5, 5, 10)
CHECK_PAD = 12


def _sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def load_splits(region_params=None):
    """{"splits": (s1, s2), "source": "common" | path}: the region's params.json when it exists, else sc.geom."""
    p = pathlib.Path(region_params) if region_params else None
    if p is not None and p.exists():
        d = json.loads(p.read_text())
        if d.get("frame", "scan_px") != "scan_px":
            raise ValueError(f"{p}: frame {d.get('frame')!r}")
        return {"splits": (float(d["mask_split_ink_cu"]), float(d["mask_split_cu_paper"])), "source": str(p)}
    return {"splits": tuple(float(v) for v in geom.MASK_SPLITS), "source": "common"}


def board_holes(holes_path, board):
    """[(x, y)] scan px of the candidates of class "hole" on that board."""
    d = json.loads(pathlib.Path(holes_path).read_text())
    if d.get("frame") != "scan_px":
        raise ValueError(f"{holes_path}: frame {d.get('frame')!r}, need scan_px")
    return [(float(c["x"]), float(c["y"])) for c in d["candidates"] if c["class"] == "hole" and c.get("board") == board]


def load_curation(path):
    p = pathlib.Path(path)
    cur = json.loads(p.read_text()) if p.exists() else {}
    if cur and cur.get("frame") != "scan_px":
        raise ValueError(f"{p}: frame must be scan_px")
    if cur.get("scan_sha256") not in (None, geom.SCAN_SHA256):
        raise ValueError(f"{p}: scan_sha256 differs from sc.geom.SCAN_SHA256")
    return cur


def _mask_cur(cur):
    return {k: cur.get(k, []) for k in ("bridge_accept", "bridge_reject", "cuts")}


def _in_box(holes, box, pad):
    return [(x, y) for x, y in holes if box[0] - pad <= x < box[2] + pad and box[1] - pad <= y < box[3] + pad]


def flips(gray, reg, holes, box, base, splits, pad=CHECK_PAD, curation=None):
    """Pad connectivity of a window of the region (clipped by its polygon) at `splits` against `base`.
    Returns {"box", "holes", "groups", "differing_groups", "changes": [{"holes" (every hole of a changed group, scan
    px), "base" / "new" (the groups only in base / only in the new partition)}]}."""
    w = mask.region(box, pad=pad, polygon=reg.get("polygon"))
    hs = _in_box(holes, box, pad)
    r0 = mask.region_mask(gray, w, splits=tuple(base), curation=curation)
    ox, oy = r0["origin"]
    loc = [(x - ox, y - oy) for x, y in hs]
    P0 = set(mask.pad_partition(r0["copper"], loc))
    out = {"box": [int(v) for v in box], "base": list(base), "splits": list(splits), "holes": len(hs),
           "groups": len(P0), "differing_groups": 0, "changes": []}
    if tuple(splits) == tuple(base):
        return out
    P = set(mask.pad_partition(mask.region_mask(gray, w, splits=tuple(splits), curation=curation)["copper"], loc))
    d0, d1 = P0 - P, P - P0
    out["differing_groups"] = len(d0) + len(d1)
    if d0 or d1:
        xy = lambda g: [[round(hs[i][0], 1), round(hs[i][1], 1)] for i in g]      # noqa: E731
        idx = sorted({i for g in d0 | d1 for i in g})
        out["changes"].append({"holes": [[round(hs[i][0], 1), round(hs[i][1], 1)] for i in idx],
                               "base": [xy(g) for g in sorted(d0)], "new": [xy(g) for g in sorted(d1)]})
    return out


def stability(gray, reg, holes, box, base, deltas=DELTAS, curation=None):
    """+-levels of each split around base (the rules alone unless curation is given: hand entries name pieces of
    the base splits): {"holes", "groups", "s1": [[value, groups, differing]], "s2": ..., "changes"}."""
    out = {"box": [int(v) for v in box], "base": list(base), "s1": [], "s2": [], "changes": []}
    for key in ("s1", "s2"):
        for d in deltas:
            sp = (base[0] + d, base[1]) if key == "s1" else (base[0], base[1] + d)
            f = flips(gray, reg, holes, box, base, sp, curation=curation)
            out["holes"], out["groups"] = f["holes"], f["groups"]
            out[key].append([float(sp[0 if key == "s1" else 1]), f["groups"] + 0, f["differing_groups"]])
            for c in f["changes"]:
                out["changes"].append(dict(c, shift={key: d}))
    return out


FAINT_GREY = 190          # median grey of a copper island at or above this: listed as faint (measured on control:
FAINT_MM2 = 3.0           # copper peak 166, components with a pad have a median <= 199, print-through letters 190-209)
HOLE_R_PX = 4


def islands(copper, gray, holes, origin):
    """Copper components without a hole within HOLE_R_PX: {"with_hole", "without_hole", "faint": [{"at" scan px,
    "mm2", "median_grey"}]} - faint = without hole, <= FAINT_MM2 and median grey >= FAINT_GREY (print-through
    letters, light fragments): LISTED for review, the mask is not changed."""
    from scipy import ndimage as ndi
    ox, oy = origin
    lab, n = ndi.label(copper, np.ones((3, 3)))
    with_hole = set()
    for x, y in holes:
        xi, yi = int(round(x)) - ox, int(round(y)) - oy
        v = lab[max(yi - HOLE_R_PX, 0):yi + HOLE_R_PX + 1, max(xi - HOLE_R_PX, 0):xi + HOLE_R_PX + 1]
        with_hole |= set(v[v > 0].tolist())
    idx = np.arange(1, n + 1)
    area = ndi.sum(np.ones(lab.shape), lab, idx) * geom.MM_PX ** 2
    med = ndi.median(gray, lab, idx)
    cen = ndi.center_of_mass(copper, lab, idx)
    faint = [{"at": [round(float(cen[i][1] + ox), 1), round(float(cen[i][0] + oy), 1)], "mm2": round(float(area[i]), 2),
              "median_grey": int(med[i])}
             for i in range(n) if (i + 1) not in with_hole and area[i] <= FAINT_MM2 and med[i] >= FAINT_GREY]
    return {"components": int(n), "with_hole": len(with_hole), "without_hole": int(n - len(with_hole)),
            "faint_rule": {"median_grey_min": FAINT_GREY, "mm2_max": FAINT_MM2, "hole_r_px": HOLE_R_PX},
            "faint": faint}


def levels(g, inside, tiles, origin):
    """Grey levels (sc.mask.grey_levels) of the region and of each tile."""
    ox, oy = origin
    lv = {"board": mask.grey_levels(g, inside), "windows": []}
    for name, (x0, y0, x1, y1) in tiles:
        sl = (slice(y0 - oy, y1 - oy), slice(x0 - ox, x1 - ox))
        q = mask.grey_levels(g[sl], inside[sl])
        q.pop("hist")
        lv["windows"].append(dict(q, name=name, box_px=[x0, y0, x1, y1]))
    return lv


# ---- 400 ppi: local registration for review crops ---------------------------------------------------------------

class Zoom400:
    """The 400 ppi b/w scan registered to the 300 dpi grey scan near a region: a coarse match of the region at 1/4
    scale, then template matches at anchors (affine, least squares), then a local match per point."""
    SCALE0 = 4.0 / 3.0

    def __init__(self, gray, box, path=SCAN_400, expect=SCAN_400_SHA256):
        if expect and _sha(path) != expect:
            raise ValueError(f"{path}: SHA256 differs")
        bw = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if bw is None:
            raise IOError(f"cannot read {path}")
        self.bw = bw
        self.bwb = cv2.GaussianBlur(bw.astype(np.float32), (0, 0), 2.0)
        self.gray = gray.astype(np.float32)
        x0, y0, x1, y1 = box
        # coarse: the region at 1/4 against the 400 ppi image at 1/4, scales around 4/3
        q = 0.25
        G = cv2.resize(self.gray[y0:y1, x0:x1], None, fx=q, fy=q, interpolation=cv2.INTER_AREA)
        B = cv2.resize(self.bwb, None, fx=q, fy=q, interpolation=cv2.INTER_AREA)
        best = None
        for s in np.arange(1.28, 1.40, 0.01):
            T = cv2.resize(G, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
            if T.shape[0] >= B.shape[0] or T.shape[1] >= B.shape[1]:
                continue
            r = cv2.matchTemplate(B, T, cv2.TM_CCOEFF_NORMED)
            _, m, _, loc = cv2.minMaxLoc(r)
            if best is None or m > best[0]:
                best = (m, s, loc)
        _, s, loc = best
        self.A = np.array([[s, 0, loc[0] / q - s * x0], [0, s, loc[1] / q - s * y0]], float)
        # anchors on a grid inside the box, refined locally (patch 160 px, search +-40 px)
        src, dst = [], []
        for ax in np.linspace(x0 + 150, x1 - 150, 7):
            for ay in np.linspace(y0 + 120, y1 - 120, 3):
                m, p = self._match(ax, ay, half=80, search=40)
                if m >= 0.8:
                    src.append((ax, ay))
                    dst.append(p)
        if len(src) >= 4:
            S = np.c_[np.asarray(src), np.ones(len(src))]
            self.A = np.linalg.lstsq(S, np.asarray(dst), rcond=None)[0].T
        self.anchors = len(src)

    def predict(self, x, y):
        return self.A @ np.array([x, y, 1.0])

    def _match(self, x, y, half=32, search=12):
        s = float(np.sqrt(abs(np.linalg.det(self.A[:, :2]))))
        xi, yi = int(round(x)), int(round(y))
        P = self.gray[yi - half:yi + half, xi - half:xi + half]
        if P.shape != (2 * half, 2 * half) or P.std() < 1:
            return 0.0, self.predict(x, y)
        T = cv2.resize(P, None, fx=s, fy=s, interpolation=cv2.INTER_LINEAR)
        px, py = self.predict(xi, yi)
        hx, hy = T.shape[1] / 2, T.shape[0] / 2
        X0, Y0 = int(px - hx - search), int(py - hy - search)
        X0, Y0 = max(X0, 0), max(Y0, 0)
        S = self.bwb[Y0:Y0 + T.shape[0] + 2 * search, X0:X0 + T.shape[1] + 2 * search]
        if S.shape[0] <= T.shape[0] or S.shape[1] <= T.shape[1]:
            return 0.0, self.predict(x, y)
        r = cv2.matchTemplate(S, T, cv2.TM_CCOEFF_NORMED)
        _, m, _, loc = cv2.minMaxLoc(r)
        # centre of the patch = pixel (xi, yi) centre; offset back to (x, y)
        c = np.array([X0 + loc[0] + hx, Y0 + loc[1] + hy]) + self.A[:, :2] @ np.array([x - xi, y - yi])
        return float(m), c

    def crop(self, x, y, half_300):
        """(400 ppi crop around (x, y) covering +-half_300 300-dpi px, NCC of the local match)."""
        m, (cx, cy) = self._match(x, y)
        s = float(np.sqrt(abs(np.linalg.det(self.A[:, :2]))))
        h = int(round(half_300 * s))
        X, Y = int(round(cx)), int(round(cy))
        return self.bw[max(Y - h, 0):Y + h, max(X - h, 0):X + h], m


def review_image(r, zoom, at, half=24, scale=8):
    """300 dpi grey x scale with the copper contour (orange), restored (green), rejected (red), the point (blue),
    beside the 400 ppi crop of the same extent.  Returns (BGR image, NCC of the 400 ppi match)."""
    ox, oy = r["origin"]
    x, y = int(round(at[0])), int(round(at[1]))
    sl = (slice(max(y - half - oy, 0), y + half - oy), slice(max(x - half - ox, 0), x + half - ox))
    g = r["gray"][sl]
    v = cv2.resize(cv2.cvtColor(g, cv2.COLOR_GRAY2BGR), None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    for name, col in (("copper", (0, 120, 255)), ("restored", (0, 170, 0)), ("rejected", (0, 0, 230))):
        m = cv2.resize(r[name][sl].astype(np.uint8), None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        cs, _ = cv2.findContours(m, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(v, cs, -1, col, 2)
    c = (int((x - ox - sl[1].start + 0.5) * scale), int((y - oy - sl[0].start + 0.5) * scale))
    cv2.circle(v, c, 3 * scale, (255, 80, 0), 2)
    ncc = None
    if zoom is not None:
        z, ncc = zoom.crop(at[0], at[1], half)
        z = cv2.resize(cv2.cvtColor(z, cv2.COLOR_GRAY2BGR), (v.shape[1], v.shape[0]), interpolation=cv2.INTER_AREA)
        cv2.circle(z, (z.shape[1] // 2, z.shape[0] // 2), 3 * scale, (255, 80, 0), 2)
        cv2.putText(z, f"400 ppi NCC {ncc:.2f}", (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        v = np.hstack([v, np.full((v.shape[0], 8, 3), 255, np.uint8), z])
    return v, ncc


# ---- the run ----------------------------------------------------------------------------------------------------

def _region_step(scan, reg, curation, splits):
    return mask.region_mask(geom.load_scan(scan), reg, splits=splits, curation=curation)


def run(outline, name, holes, curation, out_dir, params=None, gray=None, cache_dir=None, sweep=False,
        deltas=DELTAS, review=False, log=print):
    from . import pipeline, register
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    reg = mask.outline_region(outline, name=name)
    cur = load_curation(curation)
    sp = load_splits(params)
    splits = sp["splits"]
    if gray is None:
        r = pipeline.step(f"mask-region-{name}", {"scan": geom.SCAN, "reg": reg, "curation": _mask_cur(cur),
                                                   "splits": splits},
                          _region_step, cache_dir=cache_dir, log=log, code_deps=(geom, mask))
        scan_sha = geom.SCAN_SHA256
    else:
        r = mask.region_mask(gray, reg, splits=splits, curation=_mask_cur(cur))
        scan_sha = None
    warp = register.load_warp()
    mm = lambda p: [round(float(v), 4) for v in warp.apply(np.asarray(p, float))]   # noqa: E731
    cur_p = pathlib.Path(curation)
    inputs = {"scan": {"path": str(geom.SCAN.relative_to(geom.REPO)), "sha256": scan_sha},
              "outline": {"path": str(outline), "sha256": _sha(outline)},
              "holes": {"path": str(holes), "sha256": _sha(holes)},
              "curation": {"path": str(curation), "sha256": _sha(cur_p) if cur_p.exists() else None},
              "params": {"path": str(params) if params else None, "source": sp["source"]},
              "warp": {"path": str(register.WARP_JSON.relative_to(geom.REPO)), "sha256": _sha(register.WARP_JSON)},
              "mask_code_sha256": _sha(mask.__file__), "run_code_sha256": _sha(__file__),
              "splits": list(splits)}
    np.savez_compressed(out / "mask.npz", frame="scan_px", origin=np.array(r["origin"]), box=np.array(r["box"]),
                        splits=np.array(r["splits"]), scan_sha256=scan_sha or "", region=name,
                        copper=r["copper"], restored=r["restored"], dropout=r["dropout"], rejected=r["rejected"],
                        ink=r["ink"], dropped=r["dropped"], jumper=r["jumper"])
    # gaps
    gl, _ = mask.gaps(r["copper"], r["ink"], origin=r["origin"], paper=r["gray"] > r["splits"][1])
    bins = np.round(np.arange(0, 2.05, 0.05), 2)

    def hist(sel):
        h, _ = np.histogram([g["gap_mm"] for g in sel], bins=bins)
        return [[float(bins[i]), float(bins[i + 1]), int(h[i])] for i in range(len(h))]
    paper = [g for g in gl if g["kind"] == "paper"]
    inky = [g for g in gl if g["kind"] != "paper"]
    gj = {"frame": "scan_px", "region": name, "inputs": inputs,
          "gap_def": "edge to edge = |nearest copper px centres| - 1 px; pairs of facing components (Voronoi "
                     "neighbours) within %d px; kind paper = paper-grey >= 0.5 of the segment (a real clearance); "
                     "ink / rim = an unbridged stroke or the copper-grey next to it" % mask.GAP_MAX_PX,
          "n_pairs": len(gl), "n_paper": len(paper), "n_ink_or_rim": len(inky),
          "hist_mm_paper": hist(paper), "hist_mm_ink": hist(inky),
          "narrowest_paper": [dict(g, rank=i + 1) for i, g in enumerate(paper[:30])],
          "narrowest_ink": [dict(g, rank=i + 1) for i, g in enumerate(inky[:30])]}
    for g in gj["narrowest_paper"] + gj["narrowest_ink"]:
        g["mm_a"], g["mm_b"], g["frame_mm"] = mm(g["pa"]), mm(g["pb"]), "roland_mm"
    (out / "gaps.json").write_text(json.dumps(gj, indent=1))
    # pictures
    cv2.imwrite(str(out / "mask-overview.png"), mask.overlay(r))
    cv2.imwrite(str(out / "restored-under-ink.png"), mask.overlay(r, layers=("restored", "rejected")))
    wdir = out / "mask-windows"
    wdir.mkdir(exist_ok=True)
    ox, oy = r["origin"]
    rb = r["box"]
    checks = [(w["name"], tuple(int(v) for v in w["box"])) for w in cur.get("check_windows", [])]
    tiles = [(f"w{i + 1:02d}", t) for i, t in enumerate(mask.tile_windows(rb))]
    wins = []
    for wname, (x0, y0, x1, y1) in checks + tiles:
        sl = (slice(y0 - oy, y1 - oy), slice(x0 - ox, x1 - ox))
        cv2.imwrite(str(wdir / f"{wname}.png"), mask.overlay(r, (x0, y0, x1, y1), scale=2))
        inw = [p for p in r["pieces"] if x0 <= p["at"][0] < x1 and y0 <= p["at"][1] < y1]
        ng = [g for g in paper if x0 <= g["pa"][0] < x1 and y0 <= g["pa"][1] < y1]
        wins.append({"name": wname, "box_px": [x0, y0, x1, y1], "image": f"mask-windows/{wname}.png",
                     "copper_px": int(r["copper"][sl].sum()), "restored_px": int(r["restored"][sl].sum()),
                     "rejected_px": int(r["rejected"][sl].sum()),
                     "pieces": {k: sum(p["rule"] == k for p in inw) for k in ("track", "pour", "many", "sideways")},
                     "narrowest_paper_gap_mm": ng[0]["gap_mm"] if ng else None})
    # locality: each check window on its own (clipped by the polygon) against the region run
    g_full = geom.load_scan() if gray is None else gray
    local = []
    for wname, box in checks:
        rv = mask.region_mask(g_full, mask.region(box, pad=CHECK_PAD, polygon=reg["polygon"]), splits=splits,
                              curation=_mask_cur(cur))
        vx0, vy0 = rv["origin"]
        a = rv["copper"][box[1] - vy0:box[3] - vy0, box[0] - vx0:box[2] - vx0]
        b = r["copper"][box[1] - oy:box[3] - oy, box[0] - ox:box[2] - ox]
        local.append({"window": wname, "differing_px": int((a ^ b).sum()), "copper_px": int(b.sum())})
    summ = {"frame": "scan_px", "region": name, "inputs": inputs, "box": list(r["box"]), "origin": list(r["origin"]),
            "splits": list(splits), "splits_source": sp["source"], "stats": r["stats"],
            "copper_mm2": round(float(r["copper"].sum()) * geom.MM_PX ** 2, 1),
            "curation_applied": r["curation_applied"],
            "islands": islands(r["copper"], r["gray"], board_holes(holes, name), r["origin"]),
            "windows": wins, "check_window_alone_vs_region": local,
            "jumper_lines": [dict(L, mm_a=mm(L["a"]), mm_b=mm(L["b"])) for L in r["jumper_lines"]],
            "pieces": r["pieces"]}
    (out / "mask-summary.json").write_text(json.dumps(summ, indent=1))
    lv = None
    if sweep:
        ins = np.zeros(r["gray"].shape, np.uint8)
        cv2.fillPoly(ins, [np.round((np.asarray(reg["polygon"]) - r["origin"]) * 8).astype(np.int32)], 1, shift=3)
        lv = {"frame": "scan_px", "region": name, "inputs": inputs, "splits": list(splits),
              **levels(r["gray"], ins.astype(bool), tiles, r["origin"]), "stability": {}}
        hs = board_holes(holes, name)
        cw = {w["name"]: w for w in cur.get("check_windows", [])}
        for wname, box in checks:
            st = stability(g_full, reg, hs, box, splits, deltas)          # the rules alone, as Task 7
            lv["stability"][wname] = dict(st, why=cw[wname].get("why"))
            log(f"stability {wname}: s1 {[row[2] for row in st['s1']]} s2 {[row[2] for row in st['s2']]}")
        if hs:
            st = stability(g_full, reg, hs, reg["box"], splits, deltas)
            lv["stability"]["region"] = st
            log(f"stability region: s1 {[row[2] for row in st['s1']]} s2 {[row[2] for row in st['s2']]}")
        (out / "mask-levels.json").write_text(json.dumps(lv))
    if review:
        rdir = out / "review"
        rdir.mkdir(exist_ok=True)
        zoom = Zoom400(g_full, rb)
        pts = [(f"gap-{g['rank']:02d}", g["pa"]) for g in gj["narrowest_paper"][:10]]
        pts += [(e["id"], e["at"]) for e in cur.get("reviewed", []) if not e["id"].startswith("gap-")]
        pts += [(e["id"], e["at"]) for k in ("bridge_accept", "bridge_reject") for e in cur.get(k, [])]
        rev = []
        for pid, at in pts:
            img, ncc = review_image(r, zoom, at)
            cv2.imwrite(str(rdir / f"{pid}.png"), img)
            rev.append({"id": pid, "at": [float(at[0]), float(at[1])], "ncc_400": None if ncc is None else round(ncc, 3)})
        (rdir / "index.json").write_text(json.dumps({"frame": "scan_px", "anchors_400": zoom.anchors,
                                                     "affine_300_to_400": zoom.A.tolist(), "points": rev}, indent=1))
    return {"mask": r, "summary": summ, "gaps": gj, "levels": lv}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="copper mask of a board region of page 8 (Task 7 rules), with checks")
    ap.add_argument("--outline", required=True)
    ap.add_argument("--name", required=True, help="region name = the 'board' of its hole candidates")
    ap.add_argument("--holes", required=True)
    ap.add_argument("--curation", required=True)
    ap.add_argument("--params", default=None, help="the region's params.json (used only if it exists)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sweep", action="store_true", help="grey levels and +-levels connectivity (check windows, region)")
    ap.add_argument("--review", action="store_true", help="300 dpi / 400 ppi crops of the narrowest gaps and reviewed places")
    a = ap.parse_args(argv)
    res = run(a.outline, a.name, a.holes, a.curation, a.out, params=a.params, sweep=a.sweep, review=a.review)
    s = res["summary"]
    print(json.dumps({"splits": s["splits"], "splits_source": s["splits_source"], "stats": s["stats"],
                      "curation_applied": s["curation_applied"], "alone_vs_region": s["check_window_alone_vs_region"],
                      "narrowest_paper_mm": [g["gap_mm"] for g in res["gaps"]["narrowest_paper"][:10]]}))


if __name__ == "__main__":
    main()
