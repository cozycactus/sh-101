"""Run segment() on the full drawing and save masks + zoomed raw|mask comparison crops to work/masks/."""
import pathlib
import sys
import time

import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.geom import load_ref_gray, mm_to_px  # noqa: E402
from rc.segment import segment  # noqa: E402

WINDOWS = dict(VR12=(200, 155, 230, 215), VR13=(230, 155, 270, 215), VR14=(225, 155, 250, 215),
               VR15=(250, 155, 270, 215), S2=(105, 160, 135, 205), IC17=(311, 185, 323, 204),
               J1=(70, 210, 125, 218))


def main():
    out = ROOT / "work" / "masks"
    out.mkdir(parents=True, exist_ok=True)
    g = load_ref_gray()
    t = time.time()
    m = segment(g)
    print(f"segment: {time.time() - t:.1f} s")
    for k in m._fields:
        cv2.imwrite(str(out / f"{k}.png"), getattr(m, k).astype(np.uint8) * 255)
    for n, (x0, y0, x1, y1) in WINDOWS.items():
        a, b = mm_to_px(x0, y0), mm_to_px(x1, y1)
        sl = (slice(int(a[1]), int(b[1])), slice(int(a[0]), int(b[0])))
        raw = cv2.cvtColor(g[sl], cv2.COLOR_GRAY2BGR)
        o = np.full(raw.shape, 255, np.uint8)
        o[m.copper[sl]] = (0, 170, 255)
        o[m.silk[sl] & ~m.copper[sl]] = (60, 60, 60)
        o[m.jumper[sl]] = (255, 0, 0)
        o[m.holes[sl]] = (0, 0, 255)
        cv2.imwrite(str(out / f"cmp_{n}.png"), np.hstack([raw, o]))


if __name__ == "__main__":
    main()
