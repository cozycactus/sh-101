"""Preview images of the panel graphics (Task 5): kicad-cli exports F.SilkS, Edge.Cuts and F.Mask (the NPTH pads =
drilled holes) as SVG, rsvg-convert rasterises them, and the layers are composed as made: black face, white silk, the
openings and drilled holes in grey (what shows through), the Edge.Cuts lines a lighter grey.

main([panel_pcb]) writes next to the board:
  preview.png       whole panel, 10 px/mm;
  preview_vcf.png   the VCF section frame (panel.json graphics.frames) at 20 px/mm (2x), with a 4 mm margin.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panels" / "sh101-panel-3u" / "sh101-panel-3u.kicad_pcb"
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
RSVG = "rsvg-convert"
PX_MM = 20                        # raster resolution (px / mm); preview.png is downscaled to 10 px / mm
FACE = (8, 8, 8)
THROUGH = (78, 78, 84)
EDGE = (150, 150, 150)
SILK = (255, 255, 255)


def _svg(panel, layers, out):
    subprocess.run([KICAD_CLI, "pcb", "export", "svg", "--layers", layers, "--mode-single", "--page-size-mode", "2",
                    "--exclude-drawing-sheet", "--black-and-white", "--drill-shape-opt", "0", "-o", str(out),
                    str(panel)], check=True, capture_output=True)


def _raster(svg, out):
    """Grey raster of an SVG export, ink = 255 (numpy uint8)."""
    dpi = str(PX_MM * 25.4)
    subprocess.run([RSVG, "-d", dpi, "-p", dpi, "-b", "white", "-o", str(out), str(svg)], check=True)
    return 255 - np.asarray(Image.open(out).convert("L"))


def render(panel=PANEL):
    """RGB image of the panel at PX_MM, page = the board (outline) area."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        _svg(panel, "F.SilkS", td / "silk.svg")
        _svg(panel, "Edge.Cuts", td / "edge.svg")
        _svg(panel, "F.Mask", td / "mask.svg")              # NPTH pads = the drilled holes
        silk, edge, mask = (_raster(td / f"{n}.svg", td / f"{n}.png") for n in ("silk", "edge", "mask"))
    if not silk.shape == edge.shape == mask.shape:
        raise ValueError(f"layer rasters differ in size: {silk.shape} {edge.shape} {mask.shape}")
    h, w = edge.shape
    lines = (edge > 96).astype(np.uint8) * 255
    # face = inside the outline, not an Edge.Cuts line and not inside a cutout: flood-fill from just inside the outline
    row = lines[h // 2]
    x = int(np.argmax(row > 0))
    while x < w and row[x]:
        x += 1
    face = lines.copy()
    ffmask = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(face, ffmask, (x + 1, h // 2), 128)
    face = face == 128
    img = np.empty((h, w, 3), np.uint8)
    img[:] = THROUGH
    img[face] = FACE
    img[mask > 96] = THROUGH
    img[lines > 0] = EDGE
    img[silk > 96] = SILK
    return Image.fromarray(img)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    panel = Path(argv[0]) if argv else PANEL
    img = render(panel)
    full = img.resize((img.width * 10 // PX_MM, img.height * 10 // PX_MM), Image.LANCZOS)
    full.save(panel.with_name("preview.png"), optimize=True)
    summary = json.loads(panel.with_name("panel.json").read_text())
    ox, oy = summary["outline"][0], summary["outline"][1]
    fx0, fy0, fx1, fy1 = summary["graphics"]["frames"]["VCF"]
    m = 4.0
    box = tuple(round((v - o) * PX_MM) for v, o in ((fx0 - m, ox), (fy0 - m, oy), (fx1 + m, ox), (fy1 + m, oy)))
    img.crop(box).save(panel.with_name("preview_vcf.png"), optimize=True)
    print(f"preview {panel.with_name('preview.png')} {full.size}, {panel.with_name('preview_vcf.png')}")


if __name__ == "__main__":
    main()
