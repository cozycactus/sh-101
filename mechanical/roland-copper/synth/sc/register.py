"""Scan px -> Roland mm (Task 4).  The single owner of this conversion: other tasks only apply the Warp.

There is no drawing of the board in mm, so the destination is not a set of points but the geometry of packages:
a DIP row has its pins 2.54 mm apart on a straight axis-aligned line, the two rows of a DIP are 7.62 / 15.24 mm
apart, a long base has a known length.  Each group of pads is a rigid body with a known layout L (mm, in board
orientation) and an unknown pose; the warp W and the poses are solved together:

    min  sum_i  w_i |W(src_i) - pose_g(i)(L_i)|^2  +  regularisation(W)

pose kinds: "fixed" (translation only: layout, scale and orientation known), "scale" (pitch unknown, e.g. the
2.50 / 2.54 mm wire strips: orientation and straightness only), "similar" (scale and rotation free),
"xonly" (a long base known only along x).  Assumption: Roland parts are axis-aligned, so the orientation of every
"fixed" / "scale" group is known; scan rotation and bending are in W.  The translation of the whole system is a
gauge: W(GAUGE_PX) = GAUGE_PX * MM_PX (the frame stays next to the temporary roland_mm = px * MM_PX of Task 1).

Models of W: similarity, affine, piecewise-affine (node grid, small second-difference regularisation), and a
thin-plate spline with small smoothing.  The TPS joint solve is the scipy RBFInterpolator system with the pose
columns added (at the optimum G^T w = 0), so the stored Warp is RBFInterpolator(src, posed dst, smoothing):
restorable from data/roland_warp.json.

Model choice is by hold-out error, never by residuals on the pairs: every 20 x 20 mm block of the board (and,
separately, every whole package) is left out, the rest is fitted, and the held-out pads are predicted.  A held-out
pad of a group that keeps pads in the training set is predicted absolutely (its pose comes from the rest of the
group); a group left out completely is checked by its shape (its pose is refitted to the prediction).
"""
import hashlib
import json
import pathlib

import numpy as np
from scipy.interpolate import RBFInterpolator
from scipy.spatial import Delaunay

from . import geom

MM_PX = geom.MM_PX
SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = geom.REPO
WARP_JSON = SYNTH / "data" / "roland_warp.json"

GAUGE_PX = (2420.0, 2510.0)            # synth board centre on the scan: W(GAUGE_PX) = GAUGE_PX * MM_PX
Q = 1000.0                             # TPS coordinates are px / Q (as rc.register)
MODELS = ("similarity", "affine", "pw", "tps")
SMOOTHINGS = (1e-5, 1e-4, 1e-3, 1e-2, 1e-1)
PW_PARAMS = ((25.0, 1e-2), (50.0, 1e-2))         # node spacing mm, second-difference weight
BLOCK_MM = 20.0
TIE_MM = 0.005
ORDER = {"similarity": 0, "affine": 1, "tps": 2, "pw": 3}
PREFILTER_MM = 0.25                    # pad off its own package shape by more than this: misread hole
DROP_MIN_MM = 0.25                     # hold-out error floor for dropping a pair after the fit
DROP_SIGMAS = 6.0
NEED = {"fixed": 1, "scale": 2, "similar": 2, "xonly": 2}


# ---------------------------------------------------------------- poses

def kind_of(opt):
    opt = opt or {}
    if opt.get("kind"):
        return opt["kind"]
    if opt.get("rot", "fixed") == "free":
        return "similar"
    return "scale" if opt.get("scale", "fixed") == "free" else "fixed"


def _pose_cols(L, kind):
    """d0 (n,2), Gx (n,m), Gy (n,m), names: pose_g(L) = d0 + [Gx; Gy] theta_g."""
    L = np.asarray(L, float)
    n = len(L)
    one, zero = np.ones(n), np.zeros(n)
    if kind == "fixed":
        return L.copy(), np.c_[one, zero], np.c_[zero, one], ["tx", "ty"]
    if kind == "scale":
        return np.zeros((n, 2)), np.c_[one, zero, L[:, 0]], np.c_[zero, one, L[:, 1]], ["tx", "ty", "scale"]
    if kind == "similar":
        return (np.zeros((n, 2)), np.c_[one, zero, L[:, 0], -L[:, 1]], np.c_[zero, one, L[:, 1], L[:, 0]],
                ["tx", "ty", "a", "b"])
    if kind == "xonly":                # x known along the base, y free per point
        d0 = np.c_[L[:, 0], zero]
        return d0, np.c_[one, np.zeros((n, n))], np.c_[zero, np.eye(n)], ["tx"] + [f"y{i}" for i in range(n)]
    raise ValueError(kind)


def _pose_predict(L, kind, theta):
    d0, Gx, Gy, _ = _pose_cols(L, kind)
    return d0 + np.c_[Gx @ theta, Gy @ theta]


def _pose_fit(L, kind, target, w=None):
    """Least-squares pose of layout L onto target points (n,2)."""
    d0, Gx, Gy, _ = _pose_cols(L, kind)
    A = np.r_[Gx, Gy]
    b = np.r_[target[:, 0] - d0[:, 0], target[:, 1] - d0[:, 1]]
    if w is not None:
        s = np.sqrt(np.r_[w, w])
        A, b = A * s[:, None], b * s
    return np.linalg.lstsq(A, b, rcond=None)[0]


def _pose_err(L, kind, pred, target):
    d = pred - target
    return np.abs(d[:, 0]) if kind == "xonly" else np.hypot(d[:, 0], d[:, 1])


# ---------------------------------------------------------------- models of W

def _tps_kernel(a, b):
    r = np.hypot(a[:, None, 0] - b[None, :, 0], a[:, None, 1] - b[None, :, 1])
    with np.errstate(divide="ignore", invalid="ignore"):
        k = r * r * np.log(r)
    k[r == 0] = 0.0
    return k


class _PW:
    """Piecewise-affine on a rectangular node grid (Delaunay of the nodes).  Points outside the grid use the
    affine of the triangle of the clamped point (continuous extrapolation)."""

    def __init__(self, nodes):
        self.nodes = np.asarray(nodes, float)
        self.tri = Delaunay(self.nodes)
        self.lo, self.hi = self.nodes.min(0), self.nodes.max(0)

    @classmethod
    def grid(cls, lo, hi, spacing_px):
        nx = max(2, int(np.ceil((hi[0] - lo[0]) / spacing_px)) + 1)
        ny = max(2, int(np.ceil((hi[1] - lo[1]) / spacing_px)) + 1)
        xs = np.linspace(lo[0], hi[0], nx)
        ys = np.linspace(lo[1], hi[1], ny)
        X, Y = np.meshgrid(xs, ys)
        o = cls(np.c_[X.ravel(), Y.ravel()])
        o.shape = (ny, nx)
        return o

    def bary(self, q):
        q = np.atleast_2d(np.asarray(q, float))
        qc = np.clip(q, self.lo + 1e-9, self.hi - 1e-9)
        s = self.tri.find_simplex(qc)
        if (s < 0).any():
            s[s < 0] = self.tri.find_simplex(qc[s < 0], tol=1e-6)
        T = self.tri.transform[s]
        b = np.einsum("nij,nj->ni", T[:, :2], q - T[:, 2])
        b = np.c_[b, 1 - b.sum(1)]
        B = np.zeros((len(q), len(self.nodes)))
        rows = np.repeat(np.arange(len(q)), 3)
        np.add.at(B, (rows, self.tri.simplices[s].ravel()), b.ravel())
        return B

    def second_diff(self):
        ny, nx = self.shape
        idx = np.arange(ny * nx).reshape(ny, nx)
        rows = []
        for j in range(ny):
            for i in range(1, nx - 1):
                rows.append((idx[j, i - 1], idx[j, i], idx[j, i + 1]))
        for j in range(1, ny - 1):
            for i in range(nx):
                rows.append((idx[j - 1, i], idx[j, i], idx[j + 1, i]))
        D = np.zeros((len(rows), ny * nx))
        for r, (a, b, c) in enumerate(rows):
            D[r, a] += 1
            D[r, b] -= 2
            D[r, c] += 1
        return D


def _param_design(model, state, q):
    """Ax, Ay (k, m): W(q) = (Ax theta, Ay theta) for the parametric models."""
    q = np.atleast_2d(np.asarray(q, float))
    k = len(q)
    if model in ("similarity", "affine"):
        u = (q - state["c0"]) / Q
        one, zero = np.ones(k), np.zeros(k)
        if model == "similarity":
            return np.c_[u[:, 0], -u[:, 1], one, zero], np.c_[u[:, 1], u[:, 0], zero, one]
        Z = np.zeros((k, 3))
        return np.c_[u, one, Z], np.c_[Z, u, one]
    if model == "pw":
        B = state["pw"].bary(q)
        Z = np.zeros_like(B)
        return np.c_[B, Z], np.c_[Z, B]
    raise ValueError(model)


def _affine_ls(src, dst):
    A = np.c_[src, np.ones(len(src))]
    return np.linalg.lstsq(A, dst, rcond=None)[0]


# ---------------------------------------------------------------- the joint solve

class _Fit:
    """One joint solve on a set of pairs: W (callable), posed dst, pose per group."""

    def __init__(self, f, dst, poses, kinds, layouts):
        self.f, self.dst, self.poses, self.kinds, self.layouts = f, dst, poses, kinds, layouts

    def apply(self, q):
        return self.f(np.atleast_2d(np.asarray(q, float)))


def _assemble_G(L, groups, kinds, order):
    """G (2n, M) and d0 (n,2); the first group's translation is dropped (gauge).  Returns G, d0, slices."""
    n = len(L)
    cols, d0, slices, off = [], np.zeros((n, 2)), {}, 0
    for gi, g in enumerate(order):
        idx = np.where(groups == g)[0]
        dd, Gx, Gy, names = _pose_cols(L[idx], kinds[g])
        d0[idx] = dd
        m = Gx.shape[1]
        C = np.zeros((2 * n, m))
        C[idx] = Gx
        C[n + idx] = Gy
        keep = np.ones(m, bool)
        if gi == 0:
            keep[[j for j, nm in enumerate(names) if nm in ("tx", "ty")]] = False
        cols.append(C[:, keep])
        slices[g] = (off, off + keep.sum(), keep)
        off += keep.sum()
    G = np.concatenate(cols, axis=1) if cols else np.zeros((2 * n, 0))
    return G, d0, slices


def _thetas(theta, slices):
    out = {}
    for g, (a, b, keep) in slices.items():
        t = np.zeros(len(keep))
        t[keep] = theta[a:b]
        out[g] = t
    return out


def _gauge(fit_f, dst, poses, kinds, gauge_px):
    gp = np.asarray(gauge_px, float)[None]
    delta = (gp * MM_PX - fit_f(gp))[0]
    for g, t in poses.items():
        t[0] += delta[0]
        if kinds[g] != "xonly":
            t[1] += delta[1]
        else:
            t[1:] += delta[1]
    return (lambda q: fit_f(q) + delta), dst + delta


def solve(src, L, groups, kinds, omega, model, param, gauge_px=GAUGE_PX):
    """Joint least squares of W (model, param) and the group poses."""
    src, L = np.asarray(src, float), np.asarray(L, float)
    groups = np.asarray(groups)
    order = list(dict.fromkeys(groups.tolist()))
    order.sort(key=lambda g: kinds[g] != "fixed")          # gauge: the first group's translation is dropped
    n = len(src)
    G, d0, slices = _assemble_G(L, groups, kinds, order)
    om = np.ones(n) if omega is None else np.asarray(omega, float)
    if model == "tps":
        lam = float(param)
        q = src / Q
        K = _tps_kernel(q, q)
        P = np.c_[np.ones(n), q]
        Kb = np.zeros((2 * n, 2 * n))
        Kb[:n, :n] = K + np.diag(lam / om)
        Kb[n:, n:] = K + np.diag(lam / om)
        P2 = np.zeros((2 * n, 6))
        P2[:n, :3] = P
        P2[n:, 3:] = P
        M = G.shape[1]
        N = 2 * n + 6 + M
        A = np.zeros((N, N))
        A[:2 * n, :2 * n] = Kb
        A[:2 * n, 2 * n:2 * n + 6] = P2
        A[2 * n:2 * n + 6, :2 * n] = P2.T
        A[:2 * n, 2 * n + 6:] = -G
        A[2 * n + 6:, :2 * n] = -G.T
        rhs = np.zeros(N)
        rhs[:n], rhs[n:2 * n] = d0[:, 0], d0[:, 1]
        try:
            x = np.linalg.solve(A, rhs)
        except np.linalg.LinAlgError:
            x = np.linalg.lstsq(A, rhs, rcond=None)[0]
        theta = x[2 * n + 6:]
        dst = d0 + np.c_[(G @ theta)[:n], (G @ theta)[n:]]
        rbf = RBFInterpolator(q, dst, kernel="thin_plate_spline", smoothing=lam / om, degree=1)
        f = lambda qq: rbf(np.atleast_2d(qq) / Q)        # noqa: E731
        state = {"smoothing": lam / om}
    else:
        state = {"c0": np.asarray(gauge_px, float)}
        reg = None
        if model == "pw":
            spacing_mm, lam_pw = param
            lo = src.min(0) - spacing_mm / MM_PX / 2
            hi = src.max(0) + spacing_mm / MM_PX / 2
            state["pw"] = _PW.grid(lo, hi, spacing_mm / MM_PX)
            D = state["pw"].second_diff()
            Z = np.zeros_like(D)
            reg = np.sqrt(lam_pw) * np.r_[np.c_[D, Z], np.c_[Z, D]]
        Ax, Ay = _param_design(model, state, src)
        mW = Ax.shape[1]
        A = np.r_[np.c_[Ax, -G[:n]], np.c_[Ay, -G[n:]]]
        b = np.r_[d0[:, 0], d0[:, 1]]
        s = np.sqrt(np.r_[om, om])
        A, b = A * s[:, None], b * s
        if reg is not None:
            A = np.r_[A, np.c_[reg, np.zeros((len(reg), G.shape[1]))]]
            b = np.r_[b, np.zeros(len(reg))]
        x = np.linalg.lstsq(A, b, rcond=None)[0]
        tw, theta = x[:mW], x[mW:]
        dst = d0 + np.c_[(G @ theta)[:n], (G @ theta)[n:]]
        state["theta_w"] = tw

        def f(qq, state=state, tw=tw):
            ax, ay = _param_design(model, state, qq)
            return np.c_[ax @ tw, ay @ tw]
    poses = _thetas(theta, slices)
    f2, dst = _gauge(f, dst, poses, kinds, gauge_px)
    fit = _Fit(f2, dst, poses, kinds, {g: L[groups == g] for g in order})
    fit.state = state
    fit.delta = (f2(np.asarray(gauge_px, float)[None]) - f(np.asarray(gauge_px, float)[None]))[0]
    return fit


# ---------------------------------------------------------------- hold-out errors

def _folds_block(src, block_mm=BLOCK_MM):
    key = np.floor(np.asarray(src) * MM_PX / block_mm).astype(int)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    return [inv.ravel() == k for k in range(inv.max() + 1)]


def _folds_group(groups):
    return [groups == g for g in dict.fromkeys(groups.tolist())]


def holdout_errors(src, L, groups, kinds, omega, model, param, folds):
    """Hold-out error per pair (mm); NaN where the pair cannot be checked."""
    src, L, groups = np.asarray(src, float), np.asarray(L, float), np.asarray(groups)
    om = np.ones(len(src)) if omega is None else np.asarray(omega, float)
    err = np.full(len(src), np.nan)
    for m in folds:
        train = ~m
        for g in set(groups[train].tolist()):
            gi = train & (groups == g)
            if gi.sum() < NEED[kinds[g]]:
                train[gi] = False
        if not train.any() or len(set(groups[train].tolist())) < 1:
            continue
        fit = solve(src[train], L[train], groups[train], kinds, om[train], model, param)
        pred = fit.apply(src[m])
        idx = np.where(m)[0]
        for g in set(groups[m].tolist()):
            sel = groups[idx] == g
            ii = idx[sel]
            k = kinds[g]
            if g in fit.poses and k == "fixed":              # absolute: pose from the rest of the group
                tgt = _pose_predict(L[ii], k, fit.poses[g])
                err[ii] = _pose_err(L[ii], k, pred[sel], tgt)
            elif len(ii) > NEED[k]:
                # shape: pose refitted on the held-out pads.  Also for a partly held-out group of free scale: its
                # pose from a few remaining pads extrapolates the pitch and would measure the pose, not the warp.
                th = _pose_fit(L[ii], k, pred[sel], om[ii])
                err[ii] = _pose_err(L[ii], k, pred[sel], _pose_predict(L[ii], k, th))
    return err


def _pct(e, p):
    e = e[np.isfinite(e)]
    return float(np.percentile(e, p)) if len(e) else float("nan")


def _summ(e):
    e = np.asarray(e, float)
    f = e[np.isfinite(e)]
    if not len(f):
        return {"n": 0, "median_mm": None, "p95_mm": None, "max_mm": None}
    return {"n": int(len(f)), "median_mm": float(np.median(f)), "p95_mm": float(np.percentile(f, 95)),
            "max_mm": float(f.max())}


# ---------------------------------------------------------------- Warp

class Warp:
    """px -> Roland mm.  .apply(px) -> mm, .residuals (hold-out errors per pair), .model."""

    def __init__(self, model, src, dst, groups, params, state=None):
        self.model = model
        self.src = np.asarray(src, float)
        self.dst = np.asarray(dst, float)
        self.groups = np.asarray(groups)
        self.params = params
        self.residual_kind = "hold-out (20 x 20 mm block)"
        self.residuals = np.full(len(self.src), np.nan)
        self.residuals_group = np.full(len(self.src), np.nan)
        self.fit_residuals = np.full(len(self.src), np.nan)
        self.comparison, self.dropped, self.poses, self.meta = [], [], {}, {}
        self._build(state)
        self._aff = _affine_ls(self.src, self.dst)

    def _build(self, state):
        p = self.params
        if self.model == "tps":
            sm = np.asarray(p["smoothing"], float)
            self._rbf = RBFInterpolator(self.src / Q, self.dst, kernel="thin_plate_spline", smoothing=sm, degree=1)
            self._f = lambda q: self._rbf(q / Q)
        elif self.model in ("similarity", "affine"):
            st = {"c0": np.asarray(p["c0"], float)}
            tw = np.asarray(p["theta"], float)

            def f(q):
                ax, ay = _param_design(self.model, st, q)
                return np.c_[ax @ tw, ay @ tw]
            self._f = f
        elif self.model == "pw":
            pw = _PW.grid(np.asarray(p["lo"]), np.asarray(p["hi"]), p["spacing_px"])
            V = np.asarray(p["node_mm"], float)
            self._pw = pw
            self._f = lambda q: pw.bary(q) @ V
        else:
            raise ValueError(self.model)

    def apply(self, px):
        q = np.atleast_2d(np.asarray(px, float))
        out = self._f(q)
        return out[0] if np.ndim(px) == 1 else out

    def affine_apply(self, px):
        q = np.atleast_2d(np.asarray(px, float))
        return np.c_[q, np.ones(len(q))] @ self._aff

    def jacobian(self, px, h=2.0):
        """d mm / d px, (k, 2, 2)."""
        q = np.atleast_2d(np.asarray(px, float))
        jx = (self.apply(q + [h, 0]) - self.apply(q - [h, 0])) / (2 * h)
        jy = (self.apply(q + [0, h]) - self.apply(q - [0, h])) / (2 * h)
        return np.stack([jx, jy], axis=2)

    def stretch(self, px, ref=None):
        """Singular values of the Jacobian against ref (default: median scale over px); returns (stretch, s1, s2)."""
        J = self.jacobian(px)
        s = np.linalg.svd(J, compute_uv=False)
        if ref is None:
            ref = float(np.median(np.sqrt(s[:, 0] * s[:, 1])))
        st = np.maximum(s[:, 0] / ref - 1, 1 - s[:, 1] / ref)
        return st, s[:, 0], s[:, 1], ref

    def stats(self):
        return {"model": self.model, **{k: v for k, v in self.params.items() if k in ("smoothing_base", "spacing_mm",
                                                                                       "lambda")},
                "n_pairs": int(len(self.src)), "n_dropped": len(self.dropped),
                "residual_kind": self.residual_kind, **_summ(self.residuals),
                "group_holdout": _summ(self.residuals_group), "fit": _summ(self.fit_residuals)}

    def to_dict(self):
        p = {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in self.params.items()}
        pairs = []
        for i in range(len(self.src)):
            pairs.append({"group": str(self.groups[i]), "src_px": self.src[i].tolist(), "dst_mm": self.dst[i].tolist(),
                          "holdout_block_mm": _f(self.residuals[i]), "holdout_group_mm": _f(self.residuals_group[i]),
                          "fit_mm": _f(self.fit_residuals[i]),
                          **({"layout_mm": self.layout[i].tolist()} if getattr(self, "layout", None) is not None
                             else {})})
        return {"frame_in": "scan_px", "frame": "roland_mm", "model": self.model, "params": p,
                "gauge": {"px": list(GAUGE_PX), "mm": (np.asarray(GAUGE_PX) * MM_PX).tolist()},
                "stats": self.stats(), "comparison": self.comparison, "pairs": pairs, "dropped": self.dropped,
                "poses": {g: v for g, v in self.poses.items()}, **self.meta}

    @classmethod
    def from_dict(cls, d):
        pairs = d["pairs"]
        w = cls(d["model"], [p["src_px"] for p in pairs], [p["dst_mm"] for p in pairs], [p["group"] for p in pairs],
                d["params"])
        w.residuals = np.array([np.nan if p.get("holdout_block_mm") is None else p["holdout_block_mm"] for p in pairs])
        w.residuals_group = np.array([np.nan if p.get("holdout_group_mm") is None else p["holdout_group_mm"]
                                      for p in pairs])
        w.fit_residuals = np.array([np.nan if p.get("fit_mm") is None else p["fit_mm"] for p in pairs])
        w.comparison, w.dropped, w.poses = d.get("comparison", []), d.get("dropped", []), d.get("poses", {})
        return w

    @classmethod
    def load(cls, path=WARP_JSON):
        return cls.from_dict(json.loads(pathlib.Path(path).read_text()))


def _f(x):
    return None if x is None or not np.isfinite(x) else float(x)


def _warp_from_fit(model, param, fit, src, groups, omega):
    if model == "tps":
        params = {"smoothing": (param / (np.ones(len(src)) if omega is None else np.asarray(omega))).tolist(),
                  "smoothing_base": float(param), "kernel": "thin_plate_spline", "degree": 1, "coords": f"px / {Q:g}"}
    elif model == "pw":
        pw = fit.state["pw"]
        V = fit.apply(pw.nodes)
        params = {"spacing_mm": param[0], "lambda": param[1], "spacing_px": float(param[0] / MM_PX),
                  "lo": pw.lo.tolist(), "hi": pw.hi.tolist(), "node_mm": V.tolist()}
    else:
        tw = np.asarray(fit.state["theta_w"], float).copy()
        # the gauge shift goes into the constant terms
        if model == "similarity":
            tw[2] += fit.delta[0]
            tw[3] += fit.delta[1]
        else:
            tw[2] += fit.delta[0]
            tw[5] += fit.delta[1]
        params = {"c0": fit.state["c0"].tolist(), "theta": tw.tolist()}
    return Warp(model, src, fit.dst, groups, params)


# ---------------------------------------------------------------- prefilter, selection, drops

def prefilter(src, L, groups, kinds, thr_mm=PREFILTER_MM):
    """Pads that do not lie on their own package shape (free similarity on nominal mm): [(index, err_mm)]."""
    src, L, groups = np.asarray(src, float), np.asarray(L, float), np.asarray(groups)
    out = []
    for g in dict.fromkeys(groups.tolist()):
        idx = list(np.where(groups == g)[0])
        k = "xonly" if kinds[g] == "xonly" else "similar"
        while len(idx) >= 3:
            ii = np.array(idx)
            tgt = src[ii] * MM_PX
            th = _pose_fit(L[ii], k, tgt)
            e = _pose_err(L[ii], k, _pose_predict(L[ii], k, th), tgt)
            j = int(np.argmax(e))
            if e[j] <= thr_mm:
                break
            out.append((int(ii[j]), float(e[j])))
            idx.pop(j)
    return out


def _candidates(models, smoothings, pw_params):
    out = []
    for m in models:
        if m == "tps":
            out += [("tps", s) for s in smoothings]
        elif m == "pw":
            out += [("pw", tuple(p)) for p in pw_params]
        else:
            out.append((m, None))
    return out


def _choose(table):
    ok = [t for t in table if t["score_mm"] is not None and np.isfinite(t["score_mm"])]
    best = min(t["score_mm"] for t in ok)
    near = [t for t in ok if t["score_mm"] <= best + TIE_MM]
    def key(t):
        p = t["param"]
        smooth = -(p if isinstance(p, float) else (p[0] if isinstance(p, (tuple, list)) else 0))
        return (ORDER[t["model"]], smooth, t["score_mm"])
    near.sort(key=key)
    return near[0]


def fit_roland(src_px, dst_mm, groups, *, opts=None, weights=None, models=MODELS, smoothings=SMOOTHINGS,
               pw_params=PW_PARAMS, cv=True, drop=True, block_mm=BLOCK_MM, gauge_px=GAUGE_PX, log=None):
    """Fit scan px -> Roland mm.

    src_px (n,2): pad centres on the scan.  dst_mm (n,2): each pad in its group's own layout (mm, board orientation).
    groups (n,): group label per pad.  opts: {group: {"scale": "fixed"|"free", "rot": "fixed"|"free"} or
    {"kind": "xonly"}}.  weights (n,): relative weights (1 = a measured pad centre).
    """
    src = np.asarray(src_px, float)
    L = np.asarray(dst_mm, float)
    groups = np.asarray(groups).astype(str)
    opts = opts or {}
    kinds = {g: kind_of(opts.get(g)) for g in dict.fromkeys(groups.tolist())}
    omega = np.ones(len(src)) if weights is None else np.asarray(weights, float)
    if not any(k in ("fixed",) for k in kinds.values()):
        raise ValueError("at least one group with fixed scale and orientation is needed")
    say = log or (lambda *a: None)
    keep = np.ones(len(src), bool)
    dropped = []
    if drop:
        for i, e in prefilter(src, L, groups, kinds):
            keep[i] = False
            dropped.append({"index": i, "group": groups[i], "src_px": src[i].tolist(), "err_mm": e,
                            "why": f"не ложится в свой корпус: {e:.3f} мм от формы группы (порог {PREFILTER_MM} мм)"})
        say(f"prefilter dropped {len(dropped)}")
    cands = _candidates(models, smoothings, pw_params)

    def evaluate(cand, k):
        model, param = cand
        s, l, g, om = src[k], L[k], groups[k], omega[k]
        fit = solve(s, l, g, kinds, om, model, param, gauge_px)
        fr = np.hypot(*(fit.apply(s) - fit.dst).T)
        row = {"model": model, "smoothing": param if model == "tps" else None,
               "param": param, "fit_p95_mm": _pct(fr, 95), "fit_max_mm": float(fr.max())}
        if cv:
            eb = holdout_errors(s, l, g, kinds, om, model, param, _folds_block(s, block_mm))
            eg = holdout_errors(s, l, g, kinds, om, model, param, _folds_group(g))
            pooled = np.r_[eb, eg]
            row.update({"cv_block": _summ(eb), "cv_group": _summ(eg), "cv_p95_mm": _pct(pooled, 95),
                        "cv_median_mm": _pct(pooled, 50), "score_mm": _pct(pooled, 95)})
        else:
            eb = eg = np.full(len(s), np.nan)
            row["score_mm"] = 0.0
        return row, fit, fr, eb, eg

    def select(k):
        rows, res = [], {}
        for c in cands:
            row, fit, fr, eb, eg = evaluate(c, k)
            rows.append(row)
            res[(c[0], str(c[1]))] = (fit, fr, eb, eg)
            say(f"{c}: fit p95 {row['fit_p95_mm']:.4f}" + (f", hold-out p95 {row['score_mm']:.4f}" if cv else ""))
        ch = _choose(rows) if cv else rows[0]
        return ch, rows, res[(ch["model"], str(ch["param"]))]

    k = np.where(keep)[0]
    ch, table, (fit, fr, eb, eg) = select(k)
    if cv and drop:
        before = {"block": _summ(eb), "group": _summ(eg)}
        while True:
            e = np.fmax(eb, eg)
            fin = e[np.isfinite(e)]
            med = float(np.median(fin))
            mad = float(np.median(np.abs(fin - med))) * 1.4826
            thr = max(DROP_MIN_MM, med + DROP_SIGMAS * mad)
            j = int(np.nanargmax(e))
            if e[j] <= thr or len(dropped) > 0.1 * len(src):
                break
            i = int(k[j])
            keep[i] = False
            dropped.append({"index": i, "group": groups[i], "src_px": src[i].tolist(), "err_mm": float(e[j]),
                            "why": f"выброс после подгонки: ошибка с отложенной парой {e[j]:.3f} мм > порога {thr:.3f} мм"
                                   f" (медиана + {DROP_SIGMAS:g}·σ, не меньше {DROP_MIN_MM} мм)"})
            say(f"drop {i} {groups[i]} {e[j]:.3f}")
            k = np.where(keep)[0]
            row, fit, fr, eb, eg = evaluate((ch["model"], ch["param"]), k)
        if any(d["why"].startswith("выброс") for d in dropped):
            ch, table, (fit, fr, eb, eg) = select(k)        # re-select on the cleaned pairs
    else:
        before = None
    w = _warp_from_fit(ch["model"], ch["param"], fit, src[k], groups[k], omega[k])
    w.residual_kind = "hold-out (20 x 20 mm block)" if cv else "fit (no hold-out)"
    w.residuals = eb if cv else fr
    w.residuals_group = eg
    w.fit_residuals = fr
    w.layout = L[k]
    w.index = k
    w.kinds = kinds
    w.comparison = [{kk: (list(v) if isinstance(v, tuple) else v) for kk, v in t.items()} for t in table]
    w.dropped = dropped
    w.before_drop = before
    w.poses = {g: {"kind": kinds[g], **{nm: float(v) for nm, v in zip(_pose_cols(fit.layouts[g], kinds[g])[3],
                                                                         fit.poses[g])}}
               for g in fit.poses}
    w.chosen = ch
    return w


# ---------------------------------------------------------------- the real scan

def _sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


P254_PX = (20.78, 21.02)               # a row with this pitch and >= 5 pads is a 2.54 mm row
FREE_PX = (20.10, 21.30)               # other pitches in this range: pitch unknown (2.50 strips, short rows)
BASE_1_92_MM = 426.2                   # wire pad 1 -> 92, measured on the control board drawing (spec)
BASE_SIGMA_MM = 0.25
PAD_SIGMA_MM = 0.05


def scan_groups(holes_path=SYNTH / "work" / "holes.json", scale_path=SYNTH / "work" / "scale.json",
                wire_path=SYNTH / "data" / "wire_pads.json"):
    """Pairs of the real scan: (src_px, layout_mm, groups, opts, weights, info)."""
    hj = json.loads(pathlib.Path(holes_path).read_text())
    sj = json.loads(pathlib.Path(scale_path).read_text())
    wj = json.loads(pathlib.Path(wire_path).read_text())
    cand = hj["candidates"]
    C = np.array([[c["x"], c["y"]] for c in cand])
    scale_rows = {r["row"] for r in sj["rows"]}
    src, lay, grp, opts, wts, info = [], [], [], {}, [], {"rows": [], "skipped_rows": []}

    def board_of(pts):
        d = np.hypot(C[:, None, 0] - pts[None, :, 0], C[:, None, 1] - pts[None, :, 1])
        j = d.argmin(0)
        return {cand[i]["board"] for i in j}, {cand[i]["class"] for i in j}, [cand[i]["id"] for i in j]

    rows = hj["rows"]
    used = set()
    # the visible DIP-40 (80C49): both rows as one rigid body, 15.24 mm apart
    for d in hj["dips"]:
        if d["hidden"] or d["n_per_row"] != 20:
            continue
        r0, r1 = rows[d["rows"][0]], rows[d["rows"][1]]
        if abs(r0["a"] - r1["a"]) > 3.0:
            continue
        sgn = 1.0 if r1["perp"][0] > r0["perp"][0] else -1.0
        name = f"dip40_rows{d['rows'][0]}_{d['rows'][1]}"
        for rr, off in ((r0, 0.0), (r1, sgn * 15.24)):
            for k, p in zip(rr["k"], rr["pts"]):
                src.append(p)
                lay.append((k * 2.54, off) if rr["axis"] == "x" else (off, k * 2.54))
                grp.append(name)
                wts.append(1.0)
        used |= set(d["rows"])
        info["rows"].append({"group": name, "rows": d["rows"], "kind": "fixed", "pitch_mm": 2.54, "across_mm": 15.24,
                             "n": r0["n"] + r1["n"], "why": "видимый DIP-40 (80C49), оба ряда"})
    for i, r in enumerate(rows):
        if i in used:
            continue
        pts = np.asarray(r["pts"], float)
        boards, classes, ids = board_of(pts)
        if boards != {"synth"}:
            info["skipped_rows"].append({"row": i, "why": f"не synth board: {sorted(boards)}"})
            continue
        p = r["p"]
        if i in scale_rows or (r["n"] >= 5 and P254_PX[0] <= p <= P254_PX[1]):
            kind, pitch, why = "fixed", 2.54, ("ряд DIP из масштаба 3a" if i in scale_rows
                                               else f"ряд ≥ 5 отверстий, шаг {p:.2f} пикс ≈ 2.54 мм")
        elif FREE_PX[0] <= p <= FREE_PX[1]:
            kind, pitch, why = "scale", 2.54, f"шаг {p:.2f} пикс: 2.50 или 2.54 не решить — шаг свободный"
        else:
            info["skipped_rows"].append({"row": i, "why": f"шаг {p:.2f} пикс вне {FREE_PX}: случайный ряд"})
            continue
        name = f"row{i}"
        for k, q in zip(r["k"], pts):
            src.append(q)
            lay.append((k * pitch, 0.0) if r["axis"] == "x" else (0.0, k * pitch))
            grp.append(name)
            wts.append(1.0)
        if kind == "scale":
            opts[name] = {"scale": "free"}
        info["rows"].append({"group": name, "rows": [i], "kind": kind, "pitch_mm": pitch, "pitch_px": p,
                             "n": r["n"], "axis": r["axis"], "why": why})
    # long base: ribbon pad 1 -> 92 (tick ends: x only, weak)
    pads = {p["roland_no"]: p for p in wj["pads"]}
    if 1 in pads and 92 in pads:
        for no, x in ((1, 0.0), (92, BASE_1_92_MM)):
            src.append(pads[no]["src_xy"])
            lay.append((x, 0.0))
            grp.append("base_1_92")
            wts.append((PAD_SIGMA_MM / BASE_SIGMA_MM) ** 2)
        opts["base_1_92"] = {"kind": "xonly"}
        info["rows"].append({"group": "base_1_92", "kind": "xonly", "n": 2, "length_mm": BASE_1_92_MM,
                             "sigma_mm": BASE_SIGMA_MM,
                             "why": "длинная база шлейфа 1 → 92 по засечкам (не кольца), только x, вес (0.05/0.25)²"})
    info["inputs"] = {str(pathlib.Path(p).resolve().relative_to(REPO)): _sha(p)
                      for p in (holes_path, scale_path, wire_path)}
    return np.array(src, float), np.array(lay, float), np.array(grp), opts, np.array(wts), info


# ---------------------------------------------------------------- run: data/roland_warp.json and the converted files

TARGETS = {"p95_mm": 0.15, "max_mm": 0.30, "stretch": 0.05}
REGION_MM = 40.0


def load_warp(path=WARP_JSON):
    return Warp.load(path)


def _hull_grid(poly_px, step=20.0):
    import shapely
    P = shapely.Polygon(poly_px)
    x0, y0, x1, y1 = P.bounds
    gx, gy = np.meshgrid(np.arange(x0, x1, step), np.arange(y0, y1, step))
    q = np.c_[gx.ravel(), gy.ravel()]
    return q[shapely.contains_xy(P, q[:, 0], q[:, 1])]


def _regions(w, src_all, groups_all, x0_mm, x1_mm, step=REGION_MM):
    """Per x-band of the board: pairs, hold-out median / p95 / max."""
    xm = w.src[:, 0] * MM_PX
    out = []
    for a in np.arange(np.floor(x0_mm / step) * step, x1_mm, step):
        s = (xm >= a) & (xm < a + step)
        e = np.fmax(w.residuals[s], w.residuals_group[s])
        out.append({"x_mm": [float(a), float(a + step)], "n_pairs": int(s.sum()),
                    "n_groups": int(len(set(w.groups[s].tolist()))), **_summ(e)})
    return out


def residual_map(w, gray, out_png, regions, dropped_px=(), box=(430, 2110, 4520, 2920), vec_scale=100.0):
    """Scan crop with each pair coloured by its hold-out error (worse of block and package) and the error vector."""
    import cv2
    x0, y0, x1, y1 = box
    img = cv2.cvtColor(gray[y0:y1, x0:x1], cv2.COLOR_GRAY2BGR)
    img = (img * 0.55 + 110).astype(np.uint8)
    head = np.full((150, img.shape[1], 3), 255, np.uint8)
    foot = np.full((120, img.shape[1], 3), 255, np.uint8)
    e = np.fmax(w.residuals, w.residuals_group)
    pred = w.apply(w.src)
    for i, (p, ee) in enumerate(zip(w.src, e)):
        c = (160, 160, 160) if not np.isfinite(ee) else ((0, 170, 0) if ee < 0.10 else (0, 200, 230) if ee < 0.15
                                                          else (0, 120, 255) if ee < 0.30 else (0, 0, 230))
        x, y = p - (x0, y0)
        cv2.circle(img, (int(round(x)), int(round(y))), 5, c, -1, cv2.LINE_AA)
        v = (w.dst[i] - pred[i]) * vec_scale / MM_PX
        cv2.line(img, (int(round(x)), int(round(y))), (int(round(x + v[0])), int(round(y + v[1]))), c, 2, cv2.LINE_AA)
    for p in dropped_px:
        x, y = np.asarray(p) - (x0, y0)
        cv2.drawMarker(img, (int(round(x)), int(round(y))), (200, 0, 200), cv2.MARKER_TILTED_CROSS, 14, 2)
    for r in regions:
        xa = int(round(r["x_mm"][0] / MM_PX - x0))
        if 0 <= xa < img.shape[1]:
            cv2.line(img, (xa, 0), (xa, img.shape[0]), (120, 120, 120), 1)
            cv2.line(foot, (xa, 0), (xa, foot.shape[0]), (120, 120, 120), 1)
        t1 = f"{r['x_mm'][0]:.0f}-{r['x_mm'][1]:.0f} mm  n={r['n_pairs']}"
        t2 = "no pairs" if not r["n"] else f"med {r['median_mm']:.3f} p95 {r['p95_mm']:.3f}"
        t3 = "" if not r["n"] else f"max {r['max_mm']:.3f}"
        for k, t in enumerate((t1, t2, t3)):
            cv2.putText(foot, t, (max(xa, 0) + 6, 30 + 34 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2, cv2.LINE_AA)
    st = w.stats()
    lines = [f"Task 4: scan px -> Roland mm, model {w.model}; hold-out error per pair (worse of 20x20 mm block and"
             f" whole package): green < 0.10, yellow < 0.15, orange < 0.30, red >= 0.30 mm; grey: not checkable;"
             f" magenta x: dropped",
             f"block hold-out: median {st['median_mm']:.3f}  p95 {st['p95_mm']:.3f}  max {st['max_mm']:.3f} mm;"
             f"  package hold-out: p95 {st['group_holdout']['p95_mm']:.3f}  max {st['group_holdout']['max_mm']:.3f} mm;"
             f"  vectors x{vec_scale:g} (0.1 mm = {0.1 * vec_scale:g} mm on the drawing)"]
    for k, t in enumerate(lines):
        cv2.putText(head, t, (10, 50 + 55 * k), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2, cv2.LINE_AA)
    cv2.imwrite(str(out_png), np.vstack([head, img, foot]))


def _rel(p):
    return str(pathlib.Path(p).resolve().relative_to(REPO))


def convert(w, warp_path, holes_path, outline_path, wire_path, out_holes, out_outline, out_wire):
    """holes (class "hole" and grid candidates), outline and wire pads -> "frame": "roland_mm"."""
    import shapely
    ref = {"path": _rel(warp_path), "sha256": _sha(warp_path)}
    hull = shapely.MultiPoint(w.src).convex_hull

    def mm(p):
        return [round(float(v), 5) for v in w.apply(np.asarray(p, float))]

    def outside(p):
        return round(float(shapely.distance(hull, shapely.Point(p))) * MM_PX, 3)

    hj = json.loads(pathlib.Path(holes_path).read_text())
    hs = [c for c in hj["candidates"] if c["class"] == "hole"]
    out = {"frame": "roland_mm", "task": "4", "warp": ref,
           "source": {"path": _rel(holes_path), "sha256": _sha(holes_path), "frame": "scan_px"},
           "note": "src_px — оригинал в пикселях скана (work/holes.json); xy_mm — через Warp. outside_support_mm — "
                   "расстояние до оболочки опорных пар (0 — внутри; больше — экстраполяция). Классы и статусы — как в 3a.",
           "holes": [], "grid_candidates": []}
    for c in hs:
        out["holes"].append({"id": c["id"], "board": c["board"], "class": c["class"], "why": c.get("why"),
                             "src": c["src"], "src_px": [c["x"], c["y"]], "xy_mm": mm([c["x"], c["y"]]),
                             "r_px": c.get("r_px"), "outside_support_mm": outside([c["x"], c["y"]])})
    for c in hj["grid_candidates"]:
        out["grid_candidates"].append({"id": c["id"], "board": c["board"], "class": c["class"], "src": c["src"],
                                       "grid": c.get("grid"), "src_px": [c["x"], c["y"]], "xy_mm": mm([c["x"], c["y"]]),
                                       "status": "кандидат для 5b, не отверстие"})
    out["counts"] = {"holes": len(out["holes"]), "grid_candidates": len(out["grid_candidates"])}
    pathlib.Path(out_holes).write_text(json.dumps(out, ensure_ascii=False, indent=1))

    oj = json.loads(pathlib.Path(outline_path).read_text())
    o = {"frame": "roland_mm", "task": "4", "warp": ref,
         "source": {"path": _rel(outline_path), "sha256": _sha(outline_path), "frame": "scan_px"},
         "note": "Полигоны и центры переведены через Warp; статусы — как в data/outline.json (край платы — оценка)."}
    for key in ("copper_hull", "edge"):
        d = {k: v for k, v in oj[key].items() if k not in ("polygon", "bbox_px")}
        poly = np.asarray(oj[key]["polygon"], float)
        pm = w.apply(poly)
        d.update(polygon_mm=np.round(pm, 5).tolist(), bbox_mm=[*np.round(pm.min(0), 4).tolist(),
                                                               *np.round(pm.max(0), 4).tolist()],
                 max_outside_support_mm=max(outside(p) for p in poly[::5]))
        o[key] = d
    o["mounting_holes"] = []
    for m in oj["mounting_holes"]:
        d = {k: v for k, v in m.items() if k not in ("x", "y", "mm")}
        d.update(src_px=[m["x"], m["y"]], xy_mm=mm([m["x"], m["y"]]), outside_support_mm=outside([m["x"], m["y"]]))
        o["mounting_holes"].append(d)
    o["other_rings"] = [{**{k: v for k, v in r.items() if k not in ("x", "y")}, "src_px": [r["x"], r["y"]],
                         "xy_mm": mm([r["x"], r["y"]]), "note": "не synth board: перевод для справки"}
                        for r in oj["other_rings"]]
    o["decisions"] = oj.get("decisions")
    pathlib.Path(out_outline).write_text(json.dumps(o, ensure_ascii=False, indent=1))

    wj = json.loads(pathlib.Path(wire_path).read_text())
    pads = []
    for p in wj["pads"]:
        q = dict(p)
        q["src_px"] = p["src_xy"]
        q["xy_mm"] = mm(p["src_xy"])
        q["outside_support_mm"] = outside(p["src_xy"])
        pads.append(q)
    wo = {"frame": "roland_mm", "task": "4", "warp": ref,
          "source": {"path": _rel(wire_path), "sha256": _sha(wire_path), "frame": "scan_px"},
          "note": "Все поля 3b сохранены; src_xy / src_px — пиксели скана, xy_mm — через Warp. coordinate_status не "
                  "меняется: засечки шлейфа остаются ambiguous (это не центры площадок).",
          "pads": pads}
    pathlib.Path(out_wire).write_text(json.dumps(wo, ensure_ascii=False, indent=1))
    return out, o, wo


def check_3b(w, wire_path, holes_path, near_px=3.0):
    """Independent check of Task 3b wire pad centres against the ring centres of Task 3a (holes.json)."""
    wj = json.loads(pathlib.Path(wire_path).read_text())
    hj = json.loads(pathlib.Path(holes_path).read_text())
    C = np.array([[c["x"], c["y"]] for c in hj["candidates"]])
    cls = [c["class"] for c in hj["candidates"]]
    by = {}
    for p in wj["pads"]:
        d = np.hypot(*(C - p["src_xy"]).T)
        j = int(np.argmin(d))
        by.setdefault(p["coordinate_status"], []).append(
            {"no": p["roland_no"], "group": p["group"], "d_px": float(d[j]), "class": cls[j],
             "dxy_px": (C[j] - p["src_xy"]).tolist()})
    summ = {}
    for st, rows in by.items():
        d = np.array([r["d_px"] for r in rows])
        hit = [r for r in rows if r["d_px"] <= near_px]
        summ[st] = {"n": len(rows), "ring_within_px": near_px, "n_with_ring": len(hit),
                    "median_d_px": float(np.median(d)), "max_d_px_of_hits": max((r["d_px"] for r in hit), default=None),
                    "hit_classes": sorted({r["class"] for r in hit}),
                    "far": [r for r in rows if r["d_px"] > near_px]}
    # ribbon ticks: pitch in mm through the warp, per group
    groups = {}
    for p in wj["pads"]:
        if p["family"] == "control":
            groups.setdefault(p["group"], []).append(p)
    ribbon = {}
    for g, ps in groups.items():
        ps.sort(key=lambda p: p["roland_no"])
        xy = w.apply(np.array([p["src_xy"] for p in ps]))
        nos = np.array([p["roland_no"] for p in ps], float)
        A = np.c_[nos, np.ones(len(nos))]
        sol, *_ = np.linalg.lstsq(A, xy[:, 0], rcond=None)
        res = xy[:, 0] - A @ sol
        ribbon[g] = {"n": len(ps), "pitch_mm": float(sol[0]), "rms_mm": float(np.sqrt(np.mean(res ** 2))),
                     "y_spread_mm": float(np.ptp(xy[:, 1]))}
    pads = {p["roland_no"]: p for p in wj["pads"]}
    b = w.apply(np.array([pads[1]["src_xy"], pads[92]["src_xy"]]))
    return {"by_status": summ, "ribbon": ribbon, "base_1_92_mm": (b[1] - b[0]).tolist()}


def run(out_data=SYNTH / "data", out_work=SYNTH / "work", log=print, images=True):
    holes_path, scale_path = out_work / "holes.json", out_work / "scale.json"
    wire_path, outline_path = out_data / "wire_pads.json", out_data / "outline.json"
    src, L, g, opts, wts, info = scan_groups(holes_path, scale_path, wire_path)
    w = fit_roland(src, L, g, opts=opts, weights=wts, log=log)
    kinds = {k: kind_of(opts.get(k)) for k in dict.fromkeys(g.tolist())}
    oj = json.loads(outline_path.read_text())
    hull_px = np.asarray(oj["copper_hull"]["polygon"], float)
    q = _hull_grid(hull_px)
    st, s1, s2, ref = w.stretch(q)
    st_nom = np.maximum(s1 / MM_PX - 1, 1 - s2 / MM_PX)
    # model uncertainty: the runner-up flexible model against the chosen one, over the board
    alt = {}
    for t in w.comparison:
        if t["model"] == w.model:
            continue
        key = t["model"] if t["model"] != "tps" else f"tps {t['param']:g}"
        if t["model"] in ("tps", "pw") and t["score_mm"] > w.chosen["score_mm"] + 0.02:
            continue
        param = tuple(t["param"]) if isinstance(t["param"], list) else t["param"]
        k = w.index
        fa = solve(w.src, w.layout, w.groups, kinds, wts[k], t["model"], param)
        d = np.hypot(*(fa.apply(q) - w.apply(q)).T)
        alt[key] = {"holdout_p95_mm": t["score_mm"], "diff_max_mm": float(d.max()), "diff_p95_mm": float(np.percentile(d, 95))}
    # long base without the base itself
    nb = w.groups != "base_1_92"
    base_check = None
    if (~nb).sum() == 2:
        f2 = solve(w.src[nb], w.layout[nb], w.groups[nb], kinds, wts[w.index][nb], w.model,
                   w.chosen["param"] if not isinstance(w.chosen["param"], list) else tuple(w.chosen["param"]))
        b2 = f2.apply(w.src[~nb])
        b1 = w.apply(w.src[~nb])
        base_check = {"nominal_mm": BASE_1_92_MM, "with_base_dx_mm": float(b1[1, 0] - b1[0, 0]),
                      "without_base_dx_mm": float(b2[1, 0] - b2[0, 0])}
    free_pitch = {gname: {"n": int((w.groups == gname).sum()), "pitch_mm": round(v["scale"] * 2.54, 4)}
                  for gname, v in w.poses.items() if v["kind"] == "scale"}
    x0_mm, x1_mm = hull_px[:, 0].min() * MM_PX, hull_px[:, 0].max() * MM_PX
    regions = _regions(w, src, g, x0_mm, x1_mm)
    stats = w.stats()
    gh = stats["group_holdout"]
    verdict = {
        "p95_block": stats["p95_mm"] <= TARGETS["p95_mm"], "max_block": stats["max_mm"] <= TARGETS["max_mm"],
        "p95_package": gh["p95_mm"] <= TARGETS["p95_mm"], "max_package": gh["max_mm"] <= TARGETS["max_mm"],
        "stretch": float(st.max()) <= TARGETS["stretch"]}
    w.meta = {"task": "4", "inputs": {**info["inputs"], "scan": {"path": _rel(geom.SCAN), "sha256": geom.SCAN_SHA256},
                                      _rel(pathlib.Path(__file__)): _sha(pathlib.Path(__file__))},
              "groups": info["rows"], "skipped_rows": info["skipped_rows"], "kinds": kinds,
              "targets": TARGETS, "verdict": verdict, "before_drop": w.before_drop,
              "stretch": {"grid": "copper hull, 20 px", "n": int(len(q)), "ref_mm_per_px": ref,
                          "max": float(st.max()), "p99": float(np.percentile(st, 99)),
                          "max_vs_MM_PX": float(st_nom.max()), "scale_rel_MM_PX": ref / MM_PX - 1},
              "model_uncertainty": alt, "base_1_92": base_check, "free_pitch_rows": free_pitch, "regions": regions,
              "assumptions": ["Детали Roland стоят по осям: ориентация групп fixed/scale известна, поворот скана — в W.",
                              "Ряд ≥ 5 отверстий с шагом 20.78–21.02 пикс и ряды DIP из 3a — шаг 2.54 мм; остальные "
                              "ряды 20.10–21.30 пикс — шаг свободный (2.50 или 2.54).",
                              "DIP-40 80C49: ряды 15.24 мм.",
                              "База шлейфа 1 → 92 = 426.2 мм — по засечкам (не кольцам), только x, σ 0.25 мм.",
                              "Калибр сдвига: W(GAUGE_PX) = GAUGE_PX · MM_PX."]}
    warp_path = out_data / "roland_warp.json"
    warp_path.write_text(json.dumps(w.to_dict(), ensure_ascii=False, indent=1))
    # restorability
    w2 = Warp.load(warp_path)
    assert np.abs(w2.apply(q) - w.apply(q)).max() < 1e-6
    conv = convert(w2, warp_path, holes_path, outline_path, wire_path, out_work / "holes_mm.json",
                   out_data / "outline_mm.json", out_data / "wire_pads_mm.json")
    chk = check_3b(w2, wire_path, holes_path)
    (out_work / "register-check-3b.json").write_text(json.dumps(chk, ensure_ascii=False, indent=1))
    if images:
        dropped_px = [d["src_px"] for d in w.dropped]
        residual_map(w, geom.load_scan(), out_work / "register-residuals.png", regions, dropped_px)
    return w, conv, chk


if __name__ == "__main__":
    import sys
    run(images="--no-images" not in sys.argv)
