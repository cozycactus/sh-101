"""Pixel <-> mm transform for the service-manual drawing of board 052H398-1."""
import hashlib
import pathlib

IMG_W, IMG_H = 8573, 1296
CENTER_MM = (304.000001, 184.107373)
SCALE = 0.688842                      # drawing scale at 300 ppi
K = 25.4 / 300 * SCALE                # mm per pixel (~0.058322)

REPO = pathlib.Path(__file__).resolve().parents[3]
REF_PNG = REPO / "mechanical" / "routing" / "kicad_pcb-reference-1.png"
REF_SHA256 = "d2100d957bb95d0f73b7b8982c85912e1bfaa2698e022ae81893b87c1cd0a4fe"


def mm_to_px(x, y):
    return ((x - CENTER_MM[0]) / K + IMG_W / 2, (y - CENTER_MM[1]) / K + IMG_H / 2)


def px_to_mm(px, py):
    return (CENTER_MM[0] + (px - IMG_W / 2) * K, CENTER_MM[1] + (py - IMG_H / 2) * K)


ORIG_REGION = (*px_to_mm(0, 0), *px_to_mm(IMG_W, IMG_H))


def load_ref_gray(path=REF_PNG):
    """Load the drawing as a uint8 grayscale array; raise if the file is not the expected one."""
    import cv2
    data = pathlib.Path(path).read_bytes()
    got = hashlib.sha256(data).hexdigest()
    if got != REF_SHA256:
        raise ValueError(f"{path}: sha256 {got} != expected {REF_SHA256}")
    import numpy as np
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None or img.shape != (IMG_H, IMG_W):
        raise ValueError(f"{path}: unexpected image shape")
    return img
