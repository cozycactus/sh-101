"""Scan constants and windows.

MM_PX is a temporary scale (2.54 mm = 20.90 px, measured on DIP rows); Task 4 (sc.register) replaces it with the
registration scan px -> Roland mm.  Until then "roland_mm" = global scan px * MM_PX.
"""
import hashlib
import pathlib

import cv2

REPO = pathlib.Path(__file__).resolve().parents[4]
SCAN = REPO / "mechanical" / "routing" / "sm-p8-052H398-300dpi-gray.jpg"
SCAN_SHA256 = "1b0a19bc07ea8687264349fd71674237669bc08e8c597a45b7aa4bceb7050b69"

MM_PX = 2.54 / 20.90

# grey levels after median-3 (spec "Исходные данные"): ink < INK_MAX, copper CU_LO..CU_HI, paper > PAPER_MIN
INK_MAX = 105
CU_LO, CU_HI = 118, 218
PAPER_MIN = 230
MEDIAN = 3

# Task 7 (final, measured; work/reports/task-7.md, mirrored in data/params.json).  The levels above are the plan's
# and stay for Task 1-4 code (sc.mask.SPLIT_*, sc.holes); the region mask (sc.mask.region_mask) uses these:
#   MASK_LEVELS  class cores of the median-3 grey inside the synth board edge: the valleys between the peaks
#                (ink 56, copper 167, paper 254) are flat; the band where the 11-level smoothed histogram is within
#                10 % of the valley minimum is 95-121 (ink | copper, min 113) and 208-229 (copper | paper, min 218).
#   MASK_SPLITS  ink < s1 <= copper <= s2 < paper: s2 = 214, the centre of the band 204-224 where the pad
#                connectivity of the VCO window does not change; s1 = 115, between the valley minimum 113 and the
#                centre of the stable band 103-131; +-10 levels of both keep the VCO connectivity (tests/test_mask.py).
MASK_LEVELS = {"ink_max": 95, "cu_lo": 121, "cu_hi": 208, "paper_min": 229}
MASK_SPLITS = (115.0, 214.0)

# windows in global scan px (x0, y0, x1, y1)
WINDOWS = {
    "vco": {
        "box": (2650, 2170, 3150, 2600),
        "pad": 12,                      # extra margin read around the window, px
        "note": "VCO вокруг IC13 (CEM3340), пилот 1",
        # IC13 pins hidden under the package outline, completed on the DIP-16 grid by hand in pilot 1
        # (window px, frame of the padded crop); Task 3a/5b replace this with Rev-A footprints.
        "extra_holes": [[122.4, 190.07], [122.4, 336.58], [185.2, 190.07], [185.2, 211.0], [185.2, 231.93],
                        [185.2, 252.86], [185.2, 273.79], [185.2, 294.72], [185.2, 315.65]],
    },
}


def window(name):
    """Window definition: {"name", "box", "pad", "origin" (top-left of the padded crop), "extra_holes", "frame"}."""
    w = dict(WINDOWS[name])
    x0, y0, _, _ = w["box"]
    w.update(name=name, origin=(x0 - w["pad"], y0 - w["pad"]), frame="scan_px")
    return w


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def load_scan(path=SCAN, expect=SCAN_SHA256):
    """Grey scan, checked against its full SHA256."""
    got = sha256(path)
    if expect and got != expect:
        raise ValueError(f"{path}: SHA256 {got} != {expect}")
    img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise IOError(f"cannot read {path}")
    return img


def px_to_mm(xy_px, origin=(0, 0)):
    """Window px (relative to origin) -> roland_mm (temporary: global px * MM_PX)."""
    import numpy as np
    p = np.asarray(xy_px, float)
    return (p + np.asarray(origin, float)) * MM_PX


def mm_to_px(xy_mm, origin=(0, 0)):
    import numpy as np
    return np.asarray(xy_mm, float) / MM_PX - np.asarray(origin, float)
