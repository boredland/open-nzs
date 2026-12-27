"""Tell typed cards from handwritten ones, from pixels alone.

A logistic regression over simple shape statistics; no language model, no GPU. Typed
cards are easy for cheap models, handwriting needs strong ones. The numbers in
script.json come from tools/train_script.py.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files

import cv2
import numpy as np

SHARES = (10, 25, 50, 75, 90, 97)


@lru_cache
def _model() -> dict:
    m = json.loads((files("kartei") / "script.json").read_text())
    return {k: np.array(v) if isinstance(v, list) else v for k, v in m.items()}


def features(card: np.ndarray) -> np.ndarray:
    """Shape statistics of the top of a card, where name, job and birth date are."""
    h, w = card.shape
    top = card[int(0.03 * h) : int(0.42 * h), int(0.03 * w) : int(0.97 * w)]
    top = cv2.resize(top, (1000, max(50, int(1000 * top.shape[0] / top.shape[1]))), interpolation=cv2.INTER_AREA)
    _, ink = cv2.threshold(top, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    _, _, s, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    s = s[1:]
    s = s[(s[:, 4] > 12) & (s[:, 3] > 6) & (s[:, 3] < 160) & (s[:, 2] < 400)]
    if len(s) < 5:
        s = np.array([[0, 0, 10, 10, 50]] * 5)
    width, height, area = s[:, 2], s[:, 3], s[:, 4]
    thick = cv2.distanceTransform(ink, cv2.DIST_L2, 3)
    ridge = thick[(thick > 0) & (thick >= cv2.dilate(thick, np.ones((3, 3), np.uint8)))]
    gx, gy = cv2.Sobel(top, cv2.CV_32F, 1, 0), cv2.Sobel(top, cv2.CV_32F, 0, 1)
    edges = np.histogram(np.degrees(np.arctan2(gy, gx)) % 180, 18, (0, 180), weights=np.hypot(gx, gy))[0]
    big = area[(width > 45) | (height > 45)]
    parts = [np.percentile(v, SHARES) for v in (
        height, width, width / height, area / (width * height), ridge if len(ridge) else [0])]
    return np.concatenate([*parts, edges / (edges.sum() + 1),
                           [np.log(len(s)), np.log(len(big) + 1), big.sum() / (area.sum() + 1)]])


def cards(image: np.ndarray) -> list[np.ndarray]:
    """An upright image can hold two cards, one above the other. If it holds one large
    card instead, the lower half is empty form, which counts as typed and does no harm."""
    h, w = image.shape
    return [image[: h // 2], image[h // 2 :]] if h > w else [image]


def is_hand(likelihood: float) -> bool:
    """The limit is low: a typed card read by a strong model costs a little more, a
    handwritten one read by a weak model comes out wrong."""
    return likelihood >= _model()["hand_from"]


def handwriting(image: np.ndarray) -> float:
    """How likely it is (0 to 1) that a card on this image was filled in by hand."""
    m = _model()
    x = np.array([features(c) for c in cards(image)])
    score = ((x - m["mean"]) / m["scale"]).clip(-5, 5) @ m["weights"] + m["bias"]
    return round(float(1 / (1 + np.exp(-score.max()))), 2)
