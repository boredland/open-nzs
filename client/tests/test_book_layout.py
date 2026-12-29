"""Columns and lines of a drawn address book page."""
import sys
from pathlib import Path

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import address_book_layout as layout  # noqa: E402

ROWS = 40


def draw(turn=0.0, border=0):
    """Two columns; every third entry begins with a dash, continued lines are indented."""
    rng = np.random.default_rng(1)
    im = np.full((1500, 1200), 225, np.uint8)
    for left in (60, 640):
        for r in range(ROWS):
            y = 80 + r * 34
            words = " ".join("".join(rng.choice(list("aenrstiu"), rng.integers(4, 8))) for _ in range(rng.integers(2, 5)))
            if r % 3 == 1:
                cv2.line(im, (left, y - 6), (left + 18, y - 6), 40, 2)
            cv2.putText(im, words, (left + (30 if r % 3 else 0), y), cv2.FONT_HERSHEY_SIMPLEX, .75, 40, 2)
    if turn:
        m = cv2.getRotationMatrix2D((600, 750), turn, 1)
        im = cv2.warpAffine(im, m, (1200, 1500), borderMode=cv2.BORDER_REPLICATE)
    return cv2.copyMakeBorder(im, *[border] * 4, cv2.BORDER_CONSTANT, value=15) if border else im


@pytest.mark.parametrize("turn,border", [(0, 0), (0.7, 0), (-0.7, 0), (0, 150)])
def test_two_columns_and_all_lines(turn, border):
    p, b, L = layout.page(draw(turn, border))
    edges = layout.columns(b, L)
    assert len(edges) == 3
    for x, y in zip(edges, edges[1:]):
        assert abs(len(layout.lines(p[:, x:y], L)) - ROWS) <= 1


def test_the_dash_stays_on_the_line():
    p, b, L = layout.page(draw())
    first, second, _ = layout.columns(b, L)
    line = layout.lines(p[:, first:second], L)[1]
    assert (line[:, :40] < 120).any()


@pytest.mark.parametrize("im", [np.full((900, 700), 230, np.uint8), np.zeros((900, 700), np.uint8), np.full((60, 40), 200, np.uint8)])
def test_empty_pages_do_not_fail(im):
    p, b, L = layout.page(im)
    edges = layout.columns(b, L)
    assert [x for a, z in zip(edges, edges[1:]) for x in layout.lines(p[:, a:z], L)] == []
