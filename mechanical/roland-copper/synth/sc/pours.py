"""Local pours (pilot 1, decision R6): wide copper is poured where a disc_mm disc fits, white channels are kept.

local_pours(filled, disc_mm=2.0) -> bool mask (window px)
    morphological opening of the hole-filled copper with a disc of diameter disc_mm, plus the small slivers the
    opening shaved off its corners (< SLIVER_MM2, touching the pour).  The opening never adds copper, so every white
    channel stays white; narrow tracks joined to a pour stay tracks.
pour_zones(pour, origin_px, comp_lab=None) -> [{"id", "comp", "outline", "holes", "frame": "roland_mm"}]
    outer ring and every hole (>= POUR_HOLE_MIN_PX) of each pour piece, smoothed (sigma POUR_SIGMA_PX) and
    simplified, converted to Roland mm.
"""
import cv2
import numpy as np

from .geom import MM_PX, px_to_mm

SLIVER_MM2 = 1.5
POUR_SIGMA_PX = 1.2
POUR_HOLE_MIN_PX = 4
SIMPLIFY_PX = 0.25


def local_pours(filled, disc_mm=2.0):
    r = disc_mm / 2 / MM_PX
    k = 2 * int(round(r)) + 1
    wide = cv2.morphologyEx(filled.astype(np.uint8), cv2.MORPH_OPEN,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool)
    rest = filled & ~wide
    n, lab, st, _ = cv2.connectedComponentsWithStats(rest.astype(np.uint8), connectivity=8)
    near = cv2.dilate(wide.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    small = st[:, 4] * MM_PX * MM_PX < SLIVER_MM2
    small[0] = False
    touch = np.zeros(n, bool)
    touch[np.unique(lab[near & rest])] = True
    return wide | (small & touch)[lab]


def smooth_ring(ring, sigma=POUR_SIGMA_PX):
    k = int(3 * sigma) * 2 + 1
    k = min(k, (len(ring) // 2) * 2 - 1)
    if k < 3:
        return ring
    ext = np.r_[ring[-k:], ring, ring[:k]]
    sm = np.c_[cv2.GaussianBlur(ext[:, 0].reshape(-1, 1), (1, k), sigma)[k:-k, 0],
               cv2.GaussianBlur(ext[:, 1].reshape(-1, 1), (1, k), sigma)[k:-k, 0]]
    return cv2.approxPolyDP(sm.astype(np.float32).reshape(-1, 1, 2), SIMPLIFY_PX, True)[:, 0, :].astype(float)


def pour_zones(pour, origin_px=(0, 0), comp_lab=None):
    zones = []
    n, plab = cv2.connectedComponents(pour.astype(np.uint8), connectivity=8)
    for c in range(1, n):
        m = plab == c
        comp = int(np.bincount(comp_lab[m]).argmax()) if comp_lab is not None else 0
        cs, hier = cv2.findContours(m.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        for ci, cnt in enumerate(cs):
            if hier[0][ci][3] != -1 or len(cnt) < 8:
                continue
            holes = []
            ch = hier[0][ci][2]
            while ch != -1:
                if cv2.contourArea(cs[ch]) >= POUR_HOLE_MIN_PX and len(cs[ch]) >= 6:
                    holes.append(px_to_mm(smooth_ring(cs[ch][:, 0, :].astype(float)), origin_px).tolist())
                ch = hier[0][ch][0]
            zones.append({"id": f"z{len(zones) + 1}", "comp": comp,
                          "outline": px_to_mm(smooth_ring(cnt[:, 0, :].astype(float)), origin_px).tolist(),
                          "holes": holes, "frame": "roland_mm"})
    return zones
