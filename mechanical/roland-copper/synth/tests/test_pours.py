"""Task 1: local pours keep white channels (rings stay rings, slots stay slots)."""
import numpy as np
from shapely.geometry import Point, Polygon

from sc import pours
from sc.geom import MM_PX


def px(mm):
    return int(round(mm / MM_PX))


def grid(w_mm, h_mm):
    h, w = px(h_mm), px(w_mm)
    yy, xx = np.mgrid[0:h, 0:w]
    return yy, xx


def test_ring_keeps_its_channel():
    yy, xx = grid(16, 16)
    c = px(8)
    r = np.hypot(xx - c, yy - c) * MM_PX
    filled = (r <= 6.0) & (r >= 1.2)                     # 4.8 mm wide copper ring, white channel inside
    pour = pours.local_pours(filled, disc_mm=2.0)
    assert not pour[(r < 1.2)].any()                     # the channel stays white
    assert pour.sum() >= 0.9 * filled.sum()
    zones = pours.pour_zones(pour, origin_px=(0, 0))
    assert len(zones) == 1
    z = zones[0]
    assert z["frame"] == "roland_mm" and len(z["holes"]) == 1
    poly = Polygon(z["outline"], z["holes"])
    centre = Point(c * MM_PX, c * MM_PX)
    assert not poly.contains(centre)                     # the cut-out reaches KiCad as a hole
    assert Polygon(z["holes"][0]).contains(centre)


def test_slot_in_wide_pour_is_kept():
    yy, xx = grid(14, 10)
    filled = np.zeros(yy.shape, bool)
    filled[px(1):px(9), px(1):px(13)] = True
    slot = (yy >= px(4.8)) & (yy < px(4.8) + 4) & (xx >= px(4)) & (xx < px(10))   # 4 px = 0.49 mm channel
    filled &= ~slot
    pour = pours.local_pours(filled, disc_mm=2.0)
    assert not pour[slot].any()
    zones = pours.pour_zones(pour, origin_px=(0, 0))
    assert len(zones) == 1 and len(zones[0]["holes"]) == 1


def test_narrow_track_joined_to_pour_stays_a_track():
    yy, xx = grid(16, 10)
    filled = np.zeros(yy.shape, bool)
    filled[px(2):px(8), px(1):px(7)] = True              # 6 x 6 mm pour
    filled[px(4.7):px(5.3), px(7):px(15)] = True         # 0.6 mm track leaving it
    pour = pours.local_pours(filled, disc_mm=2.0)
    assert not pour[:, px(8):].any()
    assert pour[px(3):px(7), px(2):px(6)].all()
