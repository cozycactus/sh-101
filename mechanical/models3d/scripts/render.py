"""Orthographic views of a STEP (read back from disk) by projecting its tessellation."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.patches import Circle, Ellipse, Rectangle, FancyBboxPatch
from cqlib import read_step, mesh

# view: (name, horizontal axis vector, vertical axis vector, toward-viewer vector)
VIEWS = {
    "top (from +z)": (np.array([1, 0, 0]), np.array([0, 1, 0]), np.array([0, 0, 1])),
    "front (from -y)": (np.array([1, 0, 0]), np.array([0, 0, 1]), np.array([0, -1, 0])),
    "side (from +x)": (np.array([0, 1, 0]), np.array([0, 0, 1]), np.array([1, 0, 0])),
    "bottom (from -z)": (np.array([1, 0, 0]), np.array([0, -1, 0]), np.array([0, 0, -1])),
    "rear (from -z, y up, as datasheet rear view)": (np.array([-1, 0, 0]), np.array([0, 1, 0]), np.array([0, 0, -1])),
}


def load_tris(step_path, lin=0.03):
    parts = read_step(step_path)
    T, C = [], []
    for p in parts:
        tr = mesh(p["solid"], lin=lin)
        if not tr:
            continue
        T.append(np.array(tr, dtype=float))
        C.append(np.tile(np.array(p["color"] or (0.6, 0.6, 0.6)), (len(tr), 1)))
    return np.concatenate(T), np.concatenate(C), parts


def draw_view(ax, T, C, view, pads=None, title="", grid=True):
    h, v, w = view
    P = T @ np.stack([h, v, w], axis=1)  # (n,3,3): screen x, y, depth
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    nn = np.linalg.norm(n, axis=1)
    ok = nn > 1e-12
    P, Cc, n, nn = P[ok], C[ok], n[ok], nn[ok]
    n = n / nn[:, None]
    facing = n @ w
    keep = facing > -1e-6           # back-face cull
    P, Cc, facing = P[keep], Cc[keep], facing[keep]
    shade = 0.35 + 0.65 * np.clip(facing, 0, 1)
    cols = np.clip(Cc * shade[:, None], 0, 1)
    order = np.argsort(P[:, :, 2].mean(axis=1))
    polys = P[order][:, :, :2]
    pc = PolyCollection(polys, facecolors=cols[order], edgecolors=cols[order], linewidths=0.35)
    ax.add_collection(pc)
    if pads:
        for pd in pads:
            x, y = pd["x"], -pd["y"]
            dx, dy, oval = pd["drill"]
            if oval:
                ax.add_patch(FancyBboxPatch((x - dx / 2, y - dy / 2), dx, dy,
                             boxstyle="round,pad=0,rounding_size=%f" % (min(dx, dy) / 2),
                             fill=False, ec="red", lw=0.8, zorder=5))
            else:
                ax.add_patch(Circle((x, y), dx / 2, fill=False, ec="red", lw=0.8, zorder=5))
            ax.plot([x], [y], "r+", ms=4, zorder=6)
    xs, ys = polys[:, :, 0], polys[:, :, 1]
    pad = 1.0
    ax.set_xlim(xs.min() - pad, xs.max() + pad)
    ax.set_ylim(ys.min() - pad, ys.max() + pad)
    ax.set_aspect("equal")
    ax.set_title(title, fontsize=9)
    ax.tick_params(labelsize=7)
    if grid:
        ax.grid(True, lw=0.3, alpha=0.4)


def render(step_path, out_png, pads=None, views=("top (from +z)", "front (from -y)", "side (from +x)"),
           suptitle="", lin=0.03):
    T, C, _ = load_tris(step_path, lin=lin)
    fig, axs = plt.subplots(1, len(views), figsize=(5.2 * len(views), 5.6))
    for ax, vn in zip(axs, views):
        draw_view(ax, T, C, VIEWS[vn], pads=pads if vn.startswith("top") else None,
                  title=vn + (" + footprint drills (red)" if pads and vn.startswith("top") else ""))
        ax.set_xlabel("mm", fontsize=7)
    fig.suptitle(suptitle, fontsize=10)
    fig.tight_layout()
    fig.savefig(out_png, dpi=110)
    plt.close(fig)


if __name__ == "__main__":
    render(sys.argv[1], sys.argv[2])
