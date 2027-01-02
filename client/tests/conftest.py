from concurrent.futures import ThreadPoolExecutor

import pytest

from kartei import work


@pytest.fixture(autouse=True)
def scans_in_threads(monkeypatch):
    """New processes would not see what a test puts in place of `crops`."""
    monkeypatch.setattr(work, "ProcessPoolExecutor", lambda n, *_: ThreadPoolExecutor(n))
