"""Rendering, cropping and classification of microfilm frames.

Detection runs at 150 dpi (the scale of the nzs templates). Reading and DjVu
building use 300 dpi, the resolution of the ink layer in NARA's PDFs.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files

import cv2
import numpy as np

from . import script

DETECT_DPI = 150
READ_DPI = 300


@dataclass(frozen=True)
class Frame:
    kind: str  # front | back | photo | agency | blank
    crop: tuple[float, float, float, float]  # x0, y0, x1, y1 as fractions of the page
    hand: float | None = None  # fronts only: how likely the card was filled in by hand


def render(pdf, frame: int, dpi: int) -> np.ndarray:
    """Render a 1-based frame of a pypdfium2 document to 8-bit grey."""
    page = pdf[frame - 1]
    try:
        return page.render(scale=dpi / 72, grayscale=True).to_numpy().squeeze().copy()
    finally:
        page.close()


@lru_cache
def _templates():
    root = files("kartei") / "templates"
    load = lambda p: cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    backs = [load(p) for p in sorted(root.iterdir(), key=lambda p: p.name) if p.name.startswith("back_")]
    return backs, load(root / "agency_header.png")


def _match(roi, tpl) -> float:
    if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max())


def find_window(grey: np.ndarray) -> tuple[int, int, int, int]:
    """Bounding box of the lit film window inside the black surround."""
    h, w = grey.shape
    _, lit = cv2.threshold(cv2.GaussianBlur(grey, (5, 5), 0), 185, 255, cv2.THRESH_BINARY)
    lit = cv2.morphologyEx(lit, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    contours, _ = cv2.findContours(lit, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if contours:
        x, y, cw, ch = cv2.boundingRect(max(contours, key=cv2.contourArea))
        if cw > 0.4 * w and ch > 0.4 * h:
            return x, y, x + cw, y + ch
    return 0, 0, w, h


def content_box(window: np.ndarray) -> tuple[int, int, int, int] | None:
    """Box around ALL marks in the window.

    nzs cropped to the largest quadrilateral, which loses a card whenever a
    frame shows two people (common in MFOK).
    """
    h, w = window.shape
    m = int(0.025 * w)  # ignore the dark, slightly skewed window edge
    ink = np.zeros_like(window)
    ink[m : h - m, m : w - m] = (window[m : h - m, m : w - m] < 170) * np.uint8(255)
    n, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    keep = [s for s in stats[1:n] if s[cv2.CC_STAT_AREA] >= 12]
    if sum(int(s[cv2.CC_STAT_AREA]) for s in keep) < 0.0006 * h * w:
        return None
    pad = int(0.03 * w)
    x0 = min(s[0] for s in keep) - pad
    y0 = min(s[1] for s in keep) - pad
    x1 = max(s[0] + s[2] for s in keep) + pad
    y1 = max(s[1] + s[3] for s in keep) + pad
    return max(0, x0), max(0, y0), min(w, x1), min(h, y1)


def _is_photo(img: np.ndarray) -> bool:
    """A passport photo mounted on an otherwise nearly empty card."""
    dark = ((img < 150) * np.uint8(255))
    solid = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((15, 15), np.uint8))
    solid = cv2.morphologyEx(solid, cv2.MORPH_CLOSE, np.ones((41, 41), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(solid)
    if n < 2:
        return False
    x, y, w, h, area = stats[1:][np.argmax(stats[1:, cv2.CC_STAT_AREA])]
    if w < 90 or h < 90 or area < 12000:
        return False
    rest = dark.copy()
    rest[max(0, y - 25) : y + h + 25, max(0, x - 25) : x + w + 25] = 0
    return float(np.count_nonzero(rest)) < 0.012 * img.size


def classify(img: np.ndarray) -> str:
    """Classify a cropped 150 dpi grey image."""
    h = img.shape[0]
    backs, header = _templates()
    if _match(img[: int(h * 0.35)], header) > 0.6:
        return "agency"
    if _is_photo(img):
        return "photo"
    if any(_match(img[int(h * 0.3) :], t) > 0.65 for t in backs):
        return "back"
    return "agency" if float(np.mean(img < 100)) > 0.18 else "front"


def analyse(page: np.ndarray) -> Frame:
    """Full analysis of an uncropped 150 dpi page."""
    H, W = page.shape
    x0, y0, x1, y1 = find_window(page)
    box = content_box(page[y0:y1, x0:x1])
    if box is None:
        return Frame("blank", (x0 / W, y0 / H, x1 / W, y1 / H))
    cx0, cy0, cx1, cy1 = x0 + box[0], y0 + box[1], x0 + box[2], y0 + box[3]
    image = page[cy0:cy1, cx0:cx1]
    kind = classify(image)
    return Frame(kind, tuple(round(v, 5) for v in (cx0 / W, cy0 / H, cx1 / W, cy1 / H)),
                 script.handwriting(image) if kind == "front" else None)


def crop(page: np.ndarray, box) -> np.ndarray:
    H, W = page.shape
    return page[int(box[1] * H) : int(box[3] * H), int(box[0] * W) : int(box[2] * W)]
