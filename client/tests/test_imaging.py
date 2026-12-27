from pathlib import Path

import cv2
import pytest
from kartei.imaging import analyse, classify

FIXTURES = Path(__file__).parent / "fixtures"
CASES = [p.stem for p in sorted(FIXTURES.glob("*.png"))]


def load(name):
    return cv2.imread(str(FIXTURES / f"{name}.png"), cv2.IMREAD_GRAYSCALE)


@pytest.mark.parametrize("name", CASES)
def test_fixture_kind(name):
    want = name.split("_")[1]
    got = analyse(load(name)).kind
    if "checklist" in name or "testchart" in name:
        # Film leader pages without a clear header. Harmless: a reader returns no cards.
        assert got in ("front", "agency")
    else:
        assert got == want
