"""Multi-trace SVG plots with Russian axis labels and optional PNG rendering."""

from html import escape
from math import ceil, floor
from pathlib import Path
import shutil
import subprocess

import numpy as np


_COLORS = ("#1565c0", "#bf4416", "#28804b", "#7636a0", "#007c8c", "#a34363",
           "#4e5a2c", "#3c5268")


def to_png(svg_path, png_path=None, *, timeout=30) -> Path:
    svg_path = Path(svg_path)
    png_path = Path(png_path) if png_path is not None else svg_path.with_suffix(".png")
    executable = shutil.which("rsvg-convert")
    if executable is None:
        raise FileNotFoundError("rsvg-convert is required to render PNG")
    png_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([executable, "-o", str(png_path.resolve()), str(svg_path.resolve())],
                   check=True, timeout=timeout, capture_output=True)
    return png_path


def _axis(limits, values, scale):
    log = scale == "log"
    lo, hi = (min(float(v.min()) for v in values), max(float(v.max()) for v in values)
              ) if limits is None else map(float, limits)
    if not np.isfinite([lo, hi]).all() or lo > hi or (log and lo <= 0) or (
            limits is not None and lo == hi):
        raise ValueError(f"invalid {scale} axis limits: {(lo, hi)}")
    if log:
        lo, hi = np.log10([lo, hi])
    if lo == hi:
        delta = 0.25 if log else 0.05 * abs(lo) if lo else 0.5
        lo, hi = lo - delta, hi + delta
    if log:
        decades = np.arange(ceil(lo), floor(hi) + 1)
        if len(decades) < 2:
            ticks = np.linspace(lo, hi, 5)
        else:
            ticks = decades[::max(1, ceil(len(decades) / 9))]
        labels = 10.0 ** ticks
    else:
        ticks = np.linspace(lo, hi, 6)
        labels = ticks
    return lo, hi, zip(ticks, labels)


def chart(path, curves, *, title, xlabel, ylabel, xscale="linear", yscale="linear",
          xlim=None, ylim=None, width=960, height=540, png=True) -> Path:
    """Write SVG for a mapping {label: (x, y)} and optionally render a sibling PNG."""
    if xscale not in ("linear", "log") or yscale not in ("linear", "log"):
        raise ValueError("chart scales must be 'linear' or 'log'")
    if width < 400 or height < 300:
        raise ValueError("chart dimensions must be at least 400 × 300")
    series = []
    for name, (x, y) in curves.items():
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        if x.ndim != 1 or y.shape != x.shape:
            raise ValueError(f"{name}: x and y must be one-dimensional and have equal length")
        valid = np.isfinite(x) & np.isfinite(y)
        if xscale == "log":
            valid &= x > 0
        if yscale == "log":
            valid &= y > 0
        if not valid.any():
            raise ValueError(f"{name}: no finite points in the selected scales")
        series.append((name, x, y, valid))
    if not series:
        raise ValueError("chart requires at least one curve")
    xlo, xhi, x_ticks = _axis(xlim, [x[ok] for _, x, _, ok in series], xscale)
    ylo, yhi, y_ticks = _axis(ylim, [y[ok] for _, _, y, ok in series], yscale)

    left, top, right, bottom = 102, 62, width - 30, height - 76
    columns = max(1, (right - left) // 205)
    rows = ceil(len(series) / columns)
    sheet_height = height + rows * 24
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{sheet_height}" '
           f'viewBox="0 0 {width} {sheet_height}" role="img">',
           f"<title>{escape(title)}</title>",
           f'<rect width="{width}" height="{sheet_height}" fill="#fff"/>',
           f'<defs><clipPath id="axes"><rect x="{left}" y="{top}" width="{right-left}" '
           f'height="{bottom-top}"/></clipPath></defs>',
           '<g font-family="system-ui, sans-serif" fill="#202d3b">']

    def label(x, y, text, *, size=13, anchor="start", extra=""):
        svg.append(f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" '
                   f'text-anchor="{anchor}" {extra}>{escape(text)}</text>')

    def line(x1, y1, x2, y2, color, stroke=1):
        svg.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                   f'stroke="{color}" stroke-width="{stroke}"/>')

    def px(value):
        return left + (value - xlo) * (right - left) / (xhi - xlo)

    def py(value):
        return bottom - (value - ylo) * (bottom - top) / (yhi - ylo)

    label(left, 34, title, size=22, extra='font-weight="600"')
    for value, tick in x_ticks:
        x = px(value)
        line(x, top, x, bottom, "#e1e7ee")
        label(x, bottom + 21, f"{tick:.4g}".replace(".", ","), anchor="middle")
    for value, tick in y_ticks:
        y = py(value)
        line(left, y, right, y, "#e1e7ee")
        label(left - 10, y + 4, f"{tick:.4g}".replace(".", ","), anchor="end")
    line(left, top, left, bottom, "#8d9aaa")
    line(left, bottom, right, bottom, "#8d9aaa")
    label((left + right) / 2, bottom + 48, xlabel, size=15, anchor="middle")
    mid = (top + bottom) / 2
    label(25, mid, ylabel, size=15, anchor="middle", extra=f'transform="rotate(-90 25 {mid})"')

    for index, (name, x, y, valid) in enumerate(series):
        color = _COLORS[index % len(_COLORS)]
        dash = ("", ' stroke-dasharray="6 3"', ' stroke-dasharray="2 3"')[
            (index // len(_COLORS)) % 3]
        indices = np.flatnonzero(valid)
        x, y = x[indices], y[indices]
        x = px(np.log10(x) if xscale == "log" else x)
        y = py(np.log10(y) if yscale == "log" else y)
        starts = np.r_[True, np.diff(indices) != 1]
        path_data = " ".join(f"{'M' if start else 'L'}{a:.2f},{b:.2f}"
                             for a, b, start in zip(x, y, starts))
        svg.append(f'<path d="{path_data}" fill="none" stroke="{color}" stroke-width="1.7" '
                   f'clip-path="url(#axes)"{dash}/>')
        if np.all(starts):
            for a, b in zip(x, y):
                svg.append(f'<circle cx="{a:.2f}" cy="{b:.2f}" r="2.8" fill="{color}" '
                           'clip-path="url(#axes)"/>')
        lx = left + (index % columns) * ((right - left) / columns)
        ly = height - 7 + (index // columns) * 24
        svg.append(f'<line x1="{lx:.1f}" y1="{ly:.1f}" x2="{lx + 20:.1f}" y2="{ly:.1f}" '
                   f'stroke="{color}" stroke-width="2"{dash}/>')
        label(lx + 27, ly + 4, str(name))
    svg.extend(("</g>", "</svg>"))

    path = Path(path)
    if path.suffix.lower() != ".svg":
        raise ValueError("chart path must end in .svg")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(svg) + "\n", encoding="utf-8")
    if png:
        to_png(path)
    return path


def oscilloscope(path, curves, *, title="Осциллограмма", **kwargs) -> Path:
    """Plot voltage traces {label: (time in seconds, voltage)}."""
    return chart(path, curves, title=title, xlabel="Время, с", ylabel="Напряжение, В", **kwargs)


def spectrum(path, spectra, *, title="Спектр", floor_db=-140, xscale="log", **kwargs) -> Path:
    """Plot {label: meas.Spectrum} in dB relative to a peak amplitude of 1 V."""
    if not np.isfinite(floor_db):
        raise ValueError("spectrum floor must be finite")
    curves = {label: (data.frequency, np.maximum(data.db, floor_db)) for label, data in spectra.items()}
    return chart(path, curves, title=title, xlabel="Частота, Гц",
                 ylabel="Уровень, дБ от 1 В (пик)", xscale=xscale, **kwargs)
