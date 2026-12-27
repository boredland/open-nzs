import cv2
import numpy as np
import pytest
from kartei import script


def card(draw):
    img = np.full((700, 1100), 245, np.uint8)
    for y in range(80, 330, 50):
        cv2.line(img, (60, y + 12), (1000, y + 12), 190, 1)
        draw(img, y)
    return img


def typed(img, y):
    for x in range(120, 700, 22):  # even, separate letters
        cv2.putText(img, "aehnorstu"[(x // 22 + y) % 9], (x, y + 8), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 30, 2)


def written(img, y):
    x = np.arange(120, 800)  # long joined strokes
    line = y - 8 + 18 * np.sin(x / 9 + y) + 14 * np.sin(x / 31)
    cv2.polylines(img, [np.stack([x + 0.4 * (y - line), line], 1).astype(np.int32)], False, 40, 2, cv2.LINE_AA)


def test_two_cards_count_as_handwritten_if_one_is():
    t, w = card(typed), card(written)
    assert script.handwriting(w) > script.handwriting(t)
    both = np.vstack([t, w])
    assert len(script.cards(both)) == 2
    assert script.handwriting(both) == pytest.approx(script.handwriting(w), abs=0.02)


def test_empty_image_does_not_crash():
    assert 0 <= script.handwriting(np.full((400, 600), 255, np.uint8)) <= 1
