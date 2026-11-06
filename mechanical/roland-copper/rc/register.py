"""Local warp from drawing pixels to board millimetres (Task 7).

The scan is distorted by up to ~1.3 mm, so the global rc.geom transform is refined by pairing
detected drill holes with the pads of parts that were not replaced or moved, then fitting
  - skimage PiecewiseAffineTransform inside the convex hull of the pairs;
  - one global affine (least squares over the same pairs) outside it.

Residuals: a piecewise-affine fit passes through its own pairs, so the residual of a pair is
its leave-one-out error (fit without the pair, predict the pair; pairs outside the hull of the
others are predicted by the affine).  Outlier removal drops the worst pair while its LOO
residual exceeds DROP_MM and refits (one at a time: an outlier inflates its neighbours' LOO).
"""
import json
import pathlib

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.spatial import Delaunay
from skimage.transform import PiecewiseAffineTransform

from . import geom

ROOT = pathlib.Path(__file__).resolve().parents[1]
BOARD_JSON = ROOT / "work" / "board.json"
HOLES_JSON = ROOT / "work" / "holes.json"
REG_JSON = ROOT / "work" / "registration.json"

DROP_MM = 1.0
PAIR_MM = 2.0
EXCLUDE = ({f"RV{i}" for i in range(9, 26)} | {"S2", "S3", "SW4", "SW5", "S6", "S7", "D37", "R14", "R172"})


def _excluded(ref):
    return ref in EXCLUDE or ref[0] in "JH" and ref[1:].isdigit()


def _affine_fit(src, dst):
    A = np.c_[src, np.ones(len(src))]
    return np.linalg.lstsq(A, dst, rcond=None)[0]          # (3, 2)


def _affine_apply(M, px):
    return np.c_[px, np.ones(len(px))] @ M


def _predict(src, dst, M, q):
    """Piecewise-affine inside hull(src), affine M outside.  q (M,2) -> (M,2)."""
    out = _affine_apply(M, q)
    if len(src) >= 3:
        try:
            tri = Delaunay(src)
        except Exception:
            return out
        s = tri.find_simplex(q)
        ins = s >= 0
        if ins.any():
            T = tri.transform[s[ins]]
            b = np.einsum("nij,nj->ni", T[:, :2], q[ins] - T[:, 2])
            b = np.c_[b, 1 - b.sum(1)]
            verts = dst[tri.simplices[s[ins]]]
            out[ins] = np.einsum("ni,nij->nj", b, verts)
    return out


SMOOTHINGS = (0.0, 1e-3, 1e-2, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 100.0, 300.0, 1000.0, 1e4)   # TPS, coords in 1000 px
TAPER_PX = 400.0   # TPS correction fades out (gaussian) with distance outside the pair hull
TIE = 0.005                                                                 # p95 tie band, mm


def _predict_model(model, smooth, src, dst, q):
    """model: 'affine' | 'pw' (piecewise inside hull, affine outside) | 'tps' (affine + smoothing
    thin-plate spline of the remaining displacement; continuous at the hull, and outside it the
    correction is tapered to zero by Warp.apply so the far field is the global affine)."""
    M = _affine_fit(src, dst)
    if model == "affine":
        return _affine_apply(M, q)
    if model == "pw":
        return _predict(src, dst, M, q)
    from scipy.interpolate import RBFInterpolator
    k = RBFInterpolator(src / 1000.0, dst - _affine_apply(M, src), kernel="thin_plate_spline",
                        smoothing=smooth)
    return _affine_apply(M, q) + k(q / 1000.0)


def _loo(src, dst, model="pw", smooth=0.0):
    n = len(src)
    res = np.empty(n)
    for i in range(n):
        m = np.arange(n) != i
        p = _predict_model(model, smooth, src[m], dst[m], src[i:i + 1])[0]
        res[i] = np.hypot(*(p - dst[i]))
    return res


def compare_models(src, dst):
    """LOO median / p95 / max of every candidate model on the same pairs."""
    out = []
    cands = [("affine", 0.0), ("pw", 0.0)] + [("tps", sm) for sm in SMOOTHINGS]
    for model, sm in cands:
        r = _loo(src, dst, model, sm)
        out.append({"model": model, "smoothing": sm, "median_mm": float(np.median(r)),
                    "p95_mm": float(np.percentile(r, 95)), "max_mm": float(r.max())})
    return out


def _choose(table):
    """Lowest LOO p95.  Within TIE of the best: prefer the simplest truthful model, affine, then
    tps, then pw.  So a TPS whose p95 is within TIE of the affine's is reported as "affine"
    (a heavily smoothed TPS is a degenerate affine)."""
    best = min(t["p95_mm"] for t in table)
    near = [t for t in table if t["p95_mm"] <= best + TIE]
    order = {"affine": 0, "tps": 1, "pw": 2}
    near.sort(key=lambda t: (order[t["model"]], t["p95_mm"], t["median_mm"]))
    return near[0]


class Warp:
    def __init__(self, src, dst, residuals, dropped=(), coverage=None, model="pw", smoothing=0.0,
                 models=None):
        self.src = np.asarray(src, float)
        self.dst = np.asarray(dst, float)
        self.residuals = np.asarray(residuals, float)
        self.dropped = [(np.asarray(s, float), np.asarray(d, float), float(r)) for s, d, r in dropped]
        self.coverage = coverage
        self.model, self.smoothing, self.models = model, smoothing, models
        self.affine = _affine_fit(self.src, self.dst)
        if model == "pw":
            self._pw = PiecewiseAffineTransform()
            self._pw.estimate(self.src, self.dst)
            self._tri = Delaunay(self.src)
        elif model == "tps":
            from scipy.interpolate import RBFInterpolator
            from shapely.geometry import MultiPoint
            self._tri = Delaunay(self.src)
            self._hull = MultiPoint(self.src.tolist()).convex_hull
            self._rbf = RBFInterpolator(self.src / 1000.0, self.dst - _affine_apply(self.affine, self.src),
                                        kernel="thin_plate_spline", smoothing=smoothing)

    def apply(self, px):
        q = np.atleast_2d(np.asarray(px, float))
        out = _affine_apply(self.affine, q)
        if self.model == "tps":
            corr = self._rbf(q / 1000.0)
            ins = self._tri.find_simplex(q) >= 0
            if not ins.all():
                import shapely
                d = shapely.distance(self._hull, shapely.points(q[~ins]))
                corr[~ins] *= np.exp(-(d / TAPER_PX) ** 2)[:, None]    # far field -> global affine
            out = out + corr
        elif self.model == "pw":
            ins = self._tri.find_simplex(q) >= 0
            if ins.any():
                out[ins] = self._pw(q[ins])
        return out

    def worst(self, k=5):
        return [{"src_px": self.src[i].tolist(), "dst_mm": self.dst[i].tolist(),
                 "loo_mm": float(self.residuals[i]), **({"ref": self.refs[i]} if getattr(self, "refs", None) else {})}
                for i in np.argsort(-self.residuals)[:k]]

    def stats(self):
        r = self.residuals
        return {"n_pairs": int(len(r)), "n_dropped": len(self.dropped),
                "model": self.model, "smoothing": self.smoothing,
                "median_mm": float(np.median(r)), "p90_mm": float(np.percentile(r, 90)),
                "p95_mm": float(np.percentile(r, 95)), "max_mm": float(r.max()),
                "residual_kind": "leave-one-out"}

    def to_dict(self):
        refs = getattr(self, "refs", None) or [None] * len(self.src)
        return {**self.stats(), "worst5": self.worst(5), "model_comparison": self.models,
                "coverage": self.coverage, "notes": getattr(self, "notes", None),
                "pairs": [{"ref": f, "src_px": s.tolist(), "dst_mm": d.tolist(), "loo_mm": float(r)}
                          for f, s, d, r in zip(refs, self.src, self.dst, self.residuals)],
                "dropped": [{"ref": (getattr(self, "dropped_refs", None) or [None] * len(self.dropped))[k],
                             "src_px": s.tolist(), "dst_mm": d.tolist(), "loo_mm": r}
                            for k, (s, d, r) in enumerate(self.dropped)]}

    def save(self, path=REG_JSON):
        pathlib.Path(path).write_text(json.dumps(self.to_dict(), indent=1))

    @classmethod
    def from_dict(cls, d):
        return cls([p["src_px"] for p in d["pairs"]], [p["dst_mm"] for p in d["pairs"]],
                   [p["loo_mm"] for p in d["pairs"]],
                   [(p["src_px"], p["dst_mm"], p["loo_mm"]) for p in d["dropped"]], d.get("coverage"),
                   d.get("model", "pw"), d.get("smoothing", 0.0), d.get("model_comparison"))

    @classmethod
    def load(cls, path=REG_JSON):
        return cls.from_dict(json.loads(pathlib.Path(path).read_text()))


def fit_warp(src_px, dst_mm, drop_mm=DROP_MM):
    """Robust fit.  Each round: pick the model (affine / piecewise / smoothing TPS) with the lowest
    LOO p95, drop the worst pair if its LOO residual exceeds drop_mm, repeat until stable."""
    src = np.asarray(src_px, float).copy()
    dst = np.asarray(dst_mm, float).copy()
    dropped = []
    while True:
        table = compare_models(src, dst)
        ch = _choose(table)
        res = _loo(src, dst, ch["model"], ch["smoothing"])
        worst = int(np.argmax(res))
        if res[worst] <= drop_mm or len(src) <= 10:
            break
        dropped.append((src[worst], dst[worst], float(res[worst])))
        keep = np.arange(len(src)) != worst
        src, dst = src[keep], dst[keep]
    return Warp(src, dst, res, dropped, model=ch["model"], smoothing=ch["smoothing"], models=table)


def _ranges(edges, cnt, min_pairs):
    out = []
    for i, c in enumerate(cnt):
        if c < min_pairs:
            if out and abs(out[-1][1] - edges[i]) < 1e-9:
                out[-1][1] = float(edges[i + 1])
            else:
                out.append([float(edges[i]), float(edges[i + 1])])
    return out


def coverage(dst_mm, x0, x1, bins=10, min_pairs=3):
    x = np.sort(np.asarray(dst_mm)[:, 0])
    edges = np.linspace(x0, x1, bins + 1)
    cnt, _ = np.histogram(x, edges)
    return {"x_range": [float(x0), float(x1)], "bin_edges": edges.tolist(), "pairs_per_bin": cnt.tolist(),
            "flagged_bins": [i for i, c in enumerate(cnt) if c < min_pairs],
            "unanchored_x_ranges_mm": _ranges(edges, cnt, min_pairs),
            "largest_x_gap_mm": float(np.diff(x).max()) if len(x) > 1 else None}


def build_pairs(board, holes):
    """holes: Hole list (x, y in board mm via rc.geom).  Returns (src_px, dst_mm, info)."""
    pads = [p for p in board["pads"] if p.get("drill") and max(p["drill"]) > 0]
    P = np.array([[p["x"], p["y"]] for p in pads])
    H = np.array([[h.x, h.y] for h in holes])
    d = np.hypot(H[:, None, 0] - P[None, :, 0], H[:, None, 1] - P[None, :, 1])
    cost = np.where(d <= PAIR_MM, d, 1e6)
    r, c = linear_sum_assignment(cost)
    src, dst, refs = [], [], []
    for i, j in zip(r, c):
        if cost[i, j] >= 1e6 or _excluded(pads[j]["ref"]):
            continue
        src.append(geom.mm_to_px(*H[i]))
        dst.append(P[j])
        refs.append(f'{pads[j]["ref"]}.{pads[j]["num"]}')
    return np.array(src), np.array(dst), {"refs": refs, "n_holes": len(H), "n_pads": len(pads),
                                         "x_range": [float(P[:, 0].min()), float(P[:, 0].max())]}


def real_pairs(board_path=BOARD_JSON, holes_path=HOLES_JSON):
    from .holes import Hole
    from .targets import apply_curation, load_curated
    raw = json.loads(pathlib.Path(holes_path).read_text())
    holes = apply_curation([Hole(h["x"], h["y"], h["r"], h["pad_r"]) for h in raw], load_curated())
    board = json.loads(pathlib.Path(board_path).read_text())
    src, dst, _ = build_pairs(board, holes)
    return src, dst


def build_registration(out=REG_JSON):
    from .holes import Hole
    from .targets import apply_curation, load_curated
    raw = json.loads(HOLES_JSON.read_text())
    holes = apply_curation([Hole(h["x"], h["y"], h["r"], h["pad_r"]) for h in raw], load_curated())
    board = json.loads(BOARD_JSON.read_text())
    src, dst, info = build_pairs(board, holes)
    w = fit_warp(src, dst)
    refmap = {tuple(np.round(a, 6)): r for a, r in zip(src, info['refs'])}
    w.refs = [refmap[tuple(np.round(a, 6))] for a in w.src]
    w.dropped_refs = [refmap.get(tuple(np.round(a, 6))) for a, _, _ in w.dropped]
    w.coverage = coverage(w.dst, *info["x_range"])
    w.coverage["n_pairs_found"] = int(len(src))
    w.coverage["n_holes"] = info["n_holes"]
    w.coverage["n_pads"] = info["n_pads"]
    w.save(out)
    return w
