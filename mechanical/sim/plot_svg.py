#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Hand-made SVG plots for the SH-101 CONTROL board simulation.
No matplotlib is installed in mechanical/roland-copper/.venv, so this file
writes SVG directly.  rsvg-convert (if present) is used to make PNG copies.
"""

import csv
import html
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")
PLOTS = os.path.join(HERE, "plots")

COLORS = [
    "#1f77b4", "#d62728", "#2ca02c", "#ff7f0e",
    "#9467bd", "#8c564b", "#e377c2", "#17becf",
]

POT_FUNC = {
    "RV9": "TUNE", "RV10": "RATE (LFO)", "RV11": "RANGE",
    "RV12": "PULSE WIDTH", "RV13": "PULSE", "RV14": "SAW",
    "RV15": "SUB", "RV16": "NOISE", "RV17": "VCF FREQ",
    "RV18": "VCF RES", "RV19": "VCF ENV", "RV20": "VCF LFO",
    "RV21": "VCF KYBD", "RV22": "ENV A", "RV23": "ENV D",
    "RV24": "ENV S", "RV25": "ENV R",
}


class SVG(object):
    def __init__(self, w, h, bg="#ffffff"):
        self.w = w
        self.h = h
        self.bg = bg
        self.items = []

    def rect(self, x, y, w, h, fill="#ffffff", stroke="none", sw=1, rx=0):
        self.items.append(
            '<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
            'fill="%s" stroke="%s" stroke-width="%.2f" rx="%d"/>' % (
                x, y, w, h, fill, stroke, sw, rx))

    def line(self, x1, y1, x2, y2, stroke="#000000", sw=1, dash=None):
        d = ' stroke-dasharray="%s"' % dash if dash else ""
        self.items.append(
            '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" '
            'stroke="%s" stroke-width="%.2f"%s/>' % (
                x1, y1, x2, y2, stroke, sw, d))

    def poly(self, xs, ys, stroke, sw=1.5, dash=None):
        if len(xs) == 0:
            return
        pts = " ".join("%.2f,%.2f" % (x, y) for x, y in zip(xs, ys))
        d = ' stroke-dasharray="%s"' % dash if dash else ""
        self.items.append(
            '<polyline points="%s" fill="none" stroke="%s" '
            'stroke-width="%.2f" stroke-linejoin="round"%s/>' % (
                pts, stroke, sw, d))

    def text(self, x, y, s, size=10, anchor="start", fill="#000000",
             weight="normal", rotate=None):
        tr = ' transform="rotate(%s %.2f %.2f)"' % (rotate, x, y) if rotate else ""
        self.items.append(
            '<text x="%.2f" y="%.2f" font-family="Helvetica,Arial,sans-serif" '
            'font-size="%.1f" text-anchor="%s" fill="%s" font-weight="%s"%s>%s'
            '</text>' % (x, y, size, anchor, fill, weight, tr, html.escape(str(s))))

    def save(self, path):
        with open(path, "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n')
            f.write('<svg xmlns="http://www.w3.org/2000/svg" '
                    'width="%d" height="%d" viewBox="0 0 %d %d">\n' % (
                        self.w, self.h, self.w, self.h))
            f.write('<rect width="100%%" height="100%%" fill="%s"/>\n' % self.bg)
            f.write("\n".join(self.items))
            f.write("\n</svg>\n")


def nice_ticks(vmin, vmax, n=4):
    if vmax - vmin < 1e-12:
        vmax = vmin + 1.0
    span = vmax - vmin
    raw = span / max(1, n)
    mag = 10 ** np.floor(np.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        step = m * mag
        if span / step <= n + 1:
            break
    start = np.floor(vmin / step) * step
    end = np.ceil(vmax / step) * step
    ticks = []
    v = start
    while v <= end + step * 1e-9:
        ticks.append(v)
        v += step
    return ticks


def read_csv(path):
    with open(path) as f:
        return list(csv.DictReader(f))


def panel(svg, x, y, w, h, title, series, xlabel="", ylabel="",
          xlim=None, ylim=None, xticks=None, yticks=None, legend=True,
          legend_ncol=1, font=9):
    """series: list of (label, xs, ys, color, dash)."""
    ml, mr = 48, 10
    mt, mb = (46, 34) if legend else (24, 34)
    px, py = x + ml, y + mt
    pw, ph = w - ml - mr, h - mt - mb
    svg.rect(x, y, w, h, "#ffffff", "#cccccc", 1, 4)
    svg.text(x + 6, y + 15, title, 10, "start", "#000000", "bold")

    allx = np.concatenate([np.asarray(s[1], dtype=float) for s in series]) if series else np.array([0, 1])
    ally = np.concatenate([np.asarray(s[2], dtype=float) for s in series]) if series else np.array([0, 1])
    if xlim is None:
        xmin, xmax = float(np.min(allx)), float(np.max(allx))
    else:
        xmin, xmax = xlim
    if ylim is None:
        ymin, ymax = float(np.min(ally)), float(np.max(ally))
        pad = max((ymax - ymin) * 0.08, 1e-6)
        ymin -= pad
        ymax += pad
    else:
        ymin, ymax = ylim
    if xmax <= xmin:
        xmax = xmin + 1
    if ymax <= ymin:
        ymax = ymin + 1

    def sx(v):
        return px + (v - xmin) / (xmax - xmin) * pw

    def sy(v):
        return py + ph - (v - ymin) / (ymax - ymin) * ph

    # grid
    if xticks is None:
        xticks = nice_ticks(xmin, xmax, 5)
    if yticks is None:
        yticks = nice_ticks(ymin, ymax, 4)
    for t in xticks:
        if xmin - 1e-12 <= t <= xmax + 1e-12:
            svg.line(sx(t), py, sx(t), py + ph, "#e6e6e6", 0.8)
    for t in yticks:
        if ymin - 1e-12 <= t <= ymax + 1e-12:
            svg.line(px, sy(t), px + pw, sy(t), "#e6e6e6", 0.8)

    # axes
    svg.line(px, py, px, py + ph, "#333333", 1)
    svg.line(px, py + ph, px + pw, py + ph, "#333333", 1)

    for t in xticks:
        if xmin - 1e-12 <= t <= xmax + 1e-12:
            svg.line(sx(t), py + ph, sx(t), py + ph + 4, "#333333", 1)
            svg.text(sx(t), py + ph + 15, "%.6g" % t, font, "middle", "#333333")
    for t in yticks:
        if ymin - 1e-12 <= t <= ymax + 1e-12:
            svg.line(px - 4, sy(t), px, sy(t), "#333333", 1)
            svg.text(px - 7, sy(t) + 3, "%.6g" % t, font, "end", "#333333")

    if xlabel:
        svg.text(px + pw / 2, y + h - 8, xlabel, font, "middle", "#333333")
    if ylabel:
        svg.text(x + 10, py + ph / 2, ylabel, font, "middle", "#333333",
                 rotate=-90)

    for label, xs, ys, color, dash in series:
        svg.poly([sx(float(v)) for v in xs], [sy(float(v)) for v in ys],
                 color, 1.6, dash)

    if legend and series:
        rows = int(np.ceil(len(series) / float(legend_ncol)))
        lw = max(70, pw / legend_ncol)
        for i, (label, _, _, color, dash) in enumerate(series):
            col = i % legend_ncol
            row = i // legend_ncol
            lx = px + col * lw
            ly = y + 31 + row * 10
            svg.line(lx, ly, lx + 16, ly, color, 2, dash)
            svg.text(lx + 20, ly + 3, label, 7.5, "start", "#333333")


def load_pot_data():
    data = {}
    for r in read_csv(os.path.join(RESULTS, "pot_sweep.csv")):
        key = (r["pot"], r["contact"], r["load"])
        data.setdefault(key, ([], []))
        data[key][0].append(float(r["travel_pct"]))
        data[key][1].append(float(r["voltage"]))
    for key in data:
        x, y = data[key]
        order = np.argsort(x)
        data[key] = (np.array(x)[order], np.array(y)[order])
    return data


def pot_grid():
    data = load_pot_data()
    pots = ["RV%d" % i for i in range(10, 26)]
    cols, rows = 4, 4
    pw, ph = 280, 245
    svg = SVG(cols * pw + 30, rows * ph + 80)
    svg.text(15, 24, "SH-101 CONTROL board — voltage vs slider travel (all other pots at 50 %)",
             15, "start", "#000000", "bold")
    svg.text(15, 42, "solid = 100 kΩ load on the output contact, dashed = 1 GΩ (open). "
                     "Travel 0 % = wiper at pin 3, 100 % = pin 1.",
             9, "start", "#444444")
    for i, pot in enumerate(pots):
        cx = 15 + (i % cols) * pw
        cy = 55 + (i // cols) * ph
        contacts = []
        for (p, c, l) in sorted(data, key=lambda k: (k[1], k[2])):
            if p == pot:
                contacts.append(c)
        contacts = sorted(set(contacts))
        series = []
        for ci, c in enumerate(contacts):
            color = COLORS[ci % len(COLORS)]
            for load, dash, lname in (("100k", None, "100k"),
                                      ("open", "5,3", "open")):
                key = (pot, c, load)
                if key not in data:
                    continue
                x, y = data[key]
                series.append(("%s %s" % (c, lname), x, y, color, dash))
        panel(svg, cx, cy, pw - 8, ph - 8,
              "%s — %s" % (pot, POT_FUNC.get(pot, "")),
              series, "", "V, В", xlim=(0, 100),
              legend_ncol=2, font=8)
    svg.save(os.path.join(PLOTS, "pot_travel_grid.svg"))


def pot_rv9():
    data = load_pot_data()
    svg = SVG(620, 360)
    svg.text(15, 24, "RV9 TUNE — voltage vs travel", 15, "start", "#000000", "bold")
    series = []
    for load, dash, color in (("100k", None, COLORS[0]), ("open", "5,3", COLORS[1])):
        x, y = data[("RV9", "J4.1", load)]
        series.append(("J4.1 %s" % load, x, y, color, dash))
    panel(svg, 15, 40, 590, 300, "RV9 TUNE (100 kB), contact J4.1",
          series, "travel, %", "V, В", xlim=(0, 100), legend_ncol=2, font=9)
    svg.save(os.path.join(PLOTS, "pot_RV9.svg"))


def tran_data(name):
    rows = read_csv(os.path.join(RESULTS, name))
    t = np.array([float(r["time_ms"]) for r in rows])
    cols = {k: np.array([float(r[k]) for r in rows]) for k in rows[0] if k != "time_ms"}
    return t, cols


def transient():
    tf, cf = tran_data("tran_fast.csv")
    ts, cs = tran_data("tran_slow.csv")
    _, c2 = tran_data("tran_sub_2oct.csv")
    _, cb = tran_data("tran_sub_both.csv")

    svg = SVG(1240, 5 * 262 + 90)
    svg.text(15, 24, "SH-101 CONTROL board — active nodes, ngspice transient",
             15, "start", "#000000", "bold")
    svg.text(15, 42, "Models: 2SC1815/2SA1015 community Gummel-Poon, CD4013 XSPICE d_dff, "
                     "TL022 generic macro. All pots at 50 %, SW4 = LFO.",
             9, "start", "#444444")

    # 1. clock divider
    series = [
        ("J2.1 SAW (0-5 V, 220 Hz)", tf, cf["J2_1_saw"], "#999999", None),
        ("Q41 collector", tf, cf["Q41_C"], "#8c564b", None),
        ("U17B Q = clock/2 (110 Hz)", tf, cf["U17B_Q"], "#1f77b4", None),
        ("U17A Q = clock/4 (55 Hz)", tf, cf["U17A_Q"], "#d62728", None),
        ("SUB pot bottom", tf, cf["SUB_bottom"], "#2ca02c", None),
        ("J4.4 SUB output", tf, cf["J4_4_SUB"], "#9467bd", None),
    ]
    panel(svg, 15, 55, 1210, 252,
          "1. Clock divider TR41 → IC17 (CD4013): 220 Hz SAW → Q41 → 110 Hz → 55 Hz",
          series, "time, ms", "V, В", xlim=(0, 20), legend_ncol=3, font=8)

    # 2. sub switch
    series = [
        ("SW5 1 OCT: bottom", tf, cf["SUB_bottom"], "#1f77b4", None),
        ("SW5 1 OCT: J4.4", tf, cf["J4_4_SUB"], "#1f77b4", "5,3"),
        ("SW5 2 OCT: bottom", tf, c2["SUB_bottom"], "#d62728", None),
        ("SW5 2 OCT: J4.4", tf, c2["J4_4_SUB"], "#d62728", "5,3"),
        ("SW5 BOTH: bottom", tf, cb["SUB_bottom"], "#2ca02c", None),
        ("SW5 BOTH: J4.4", tf, cb["J4_4_SUB"], "#2ca02c", "5,3"),
    ]
    panel(svg, 15, 315, 1210, 252,
          "2. SUB switch SW5: 1 OCT (Q of U17B), 2 OCT (Q of U17A), BOTH (diode OR D38/D39)",
          series, "time, ms", "V, В", xlim=(0, 20), legend_ncol=3, font=8)

    # 3. power indicator
    series = [
        ("J1.4 power/battery drive", ts, cs["J1_4_PWR"], "#999999", None),
        ("Q38 base", ts, cs["Q38_B"], "#ff7f0e", None),
        ("Q38 collector / D37 A", ts, cs["Q38_C"], "#8c564b", None),
        ("Q39 emitter (+14 side)", ts, cs["Q39_E"], "#e377c2", None),
        ("Q40 collector / D36 A", ts, cs["Q40_C"], "#9467bd", None),
        ("J11.6 LED chain", ts, cs["J11_6_LED"], "#17becf", None),
    ]
    panel(svg, 15, 575, 1210, 252,
          "3. Power/battery indicator TR38/TR39/TR40 and LED chain (J1.4 pulse 0→14 V)",
          series, "time, ms", "V, В", xlim=(0, 200), legend_ncol=3, font=8)

    # 4. VCF CV
    series = [
        ("J5.6 KYBD CV (0-4.5 V steps)", ts, cs["J5_6_KYBD"], "#999999", None),
        ("Q42 emitter", ts, cs["Q42_E"], "#ff7f0e", None),
        ("U18B inverting input", ts, cs["U18B_IN"], "#2ca02c", None),
        ("J5.5 VCF CV output", ts, cs["J5_5_VCFCV"], "#d62728", None),
    ]
    panel(svg, 15, 835, 1210, 252,
          "4. VCF CV summer IC18B (TL022) with TR42 keyboard buffer",
          series, "time, ms", "V, В", xlim=(0, 200), legend_ncol=2, font=8)

    # 5. ENV / PWM / VCA
    series = [
        ("J6.3 ENV input", ts, cs["J6_3_ENV"], "#999999", None),
        ("J6.6 envelope cap node", ts, cs["J6_6_ENVCAP"], "#1f77b4", "5,3"),
        ("J5.7 VCA mode output", ts, cs["J5_7_VCA"], "#d62728", None),
        ("J2.3 PWM output", ts, cs["J2_3_PWM"], "#2ca02c", None),
        ("U18A LFO buffer output", ts, cs["U18A_OUT"], "#9467bd", None),
    ]
    panel(svg, 15, 1095, 1210, 252,
          "5. ENV / PWM / VCA mode: J6.3 envelope, SW4 = LFO, S6 = ENV",
          series, "time, ms", "V, В", xlim=(0, 200), legend_ncol=2, font=8)

    svg.save(os.path.join(PLOTS, "transient.svg"))


def main():
    os.makedirs(PLOTS, exist_ok=True)
    pot_grid()
    pot_rv9()
    transient()
    print("SVG written to %s" % PLOTS)
    for name in ("pot_travel_grid", "pot_RV9", "transient"):
        svg = os.path.join(PLOTS, name + ".svg")
        png = os.path.join(PLOTS, name + ".png")
        try:
            subprocess.run(["rsvg-convert", "-d", "150", "-p", "150",
                            svg, "-o", png], check=True)
        except Exception as e:
            print("PNG conversion skipped for %s: %s" % (name, e))
    print("done")


if __name__ == "__main__":
    main()
