"""Find the columns and text lines of a scanned address book page, with very little computing.

page() turns the page upright, columns() finds where columns begin, lines() cuts a column into lines.
Works on grey images (dark print on light paper). Needs `numpy` and `opencv-python-headless`.
"""

import cv2
import numpy as np


def paper(im):
    """Box of the light page inside a dark scan border: left, top, right, bottom."""
    whole = (0, 0, im.shape[1], im.shape[0])
    s = cv2.resize(im, None, fx=.1, fy=.1, interpolation=cv2.INTER_AREA)
    s = cv2.morphologyEx(s, cv2.MORPH_CLOSE, np.ones((7, 7)))
    _, b = cv2.threshold(s, 0, 255, cv2.THRESH_OTSU)
    if (b == 0).all() or (b > 0).all() or s[b > 0].mean() - s[b == 0].mean() < 50:
        return whole
    _, _, st, _ = cv2.connectedComponentsWithStats(b)
    x, y, w, h, _ = st[1 + st[1:, 4].argmax()]
    return x * 10, y * 10, min(im.shape[1], (x + w) * 10), min(im.shape[0], (y + h) * 10)


def ink(im):
    """1 where there is print, compared with the paper around it."""
    small = cv2.resize(im, None, fx=.25, fy=.25, interpolation=cv2.INTER_AREA)
    d = cv2.resize(cv2.medianBlur(small, 31), im.shape[::-1]).astype(np.int16) - im
    return (d > max(18, .35 * np.percentile(d, 99.5))).astype(np.uint8)


def height(b) -> int:
    """Rough height of a text line, from the size of the letters."""
    _, _, st, _ = cv2.connectedComponentsWithStats(b)
    h = st[1:, 3]
    h = h[(h > 8) & (h < 120) & (st[1:, 2] < 150)]
    return int(np.median(h) * 1.9) if len(h) > 50 else 40


def tilt(b, L: int) -> float:
    """Slope of the text lines, from how far they shift between neighbouring strips."""
    H, W = b.shape
    w = 3 * L
    m = max(3, int(.03 * w) + 2)
    if H < 4 * m:
        return 0.
    strips = [np.convolve(b[:, x:x + w].sum(1).astype(np.float32), np.ones(3) / 3, "same") for x in range(0, W - w, w)]
    found = []
    for c, d in zip(strips, strips[1:]):
        c, d = c - c.mean(), d - d.mean()
        r = np.array([(c[m:H - m] * d[m + k:H - m + k]).sum() for k in range(-m, m + 1)])
        r /= np.sqrt((c * c).sum() * (d * d).sum()) + 1e-6
        i = int(r.argmax())
        if r[i] > .35 and 0 < i < 2 * m:
            found.append((i - m + (r[i - 1] - r[i + 1]) / (2 * (r[i - 1] - 2 * r[i] + r[i + 1]) - 1e-9)) / w)
    return float(np.median(found)) if len(found) >= 4 else 0.


def page(im):
    """The upright page without its dark border, its ink, and the line height."""
    x0, y0, x1, y1 = paper(im)
    p = im[y0:y1, x0:x1]
    b = ink(p)
    L = height(b)
    t = tilt(b, L)
    if abs(t) > .002:
        H, W = p.shape
        turn = cv2.getRotationMatrix2D((W / 2, H / 2), np.degrees(np.arctan(t)), 1)
        p = cv2.warpAffine(p, turn, (W, H), borderMode=cv2.BORDER_REPLICATE)
        b = ink(p)
    return p, b, L


def columns(b, L: int) -> list[int]:
    """Where the columns begin, and where the last one ends.

    Lines of a column begin at the same place but end anywhere. So the share of lines with print rises
    sharply at the left edge of a column; the cut lies in the emptiest place just before."""
    H, W = b.shape
    # Rules and the edge of the book do not count as print
    rules = cv2.morphologyEx(b, cv2.MORPH_OPEN, np.ones((int(L * 2.2), 1), np.uint8))
    text = b & (1 - cv2.dilate(rules, np.ones((L, 3), np.uint8)))
    n = H // L
    if n < 3 or W < 8 * L:
        return [0, W]
    rows = (text[:n * L].reshape(n, L, W).sum(1) > 0).astype(np.float32)
    full = rows.mean(1) > .05
    rows = rows[full] if full.sum() > 10 else rows
    s = cv2.blur(rows.mean(0).reshape(1, -1), (max(3, L // 5), 1))[0]
    top = np.percentile(s, 80)
    on = np.flatnonzero(s > .12 * top)
    if top <= 0 or not len(on):
        return [0, W]
    k = max(4, int(L * .8))
    c = np.r_[0, np.cumsum(s)]
    i = np.arange(k, W - k)
    rise = np.zeros(W)
    rise[i] = ((c[i + k] - c[i]) - (c[i] - c[i - k])) / k
    a, z = max(0, on[0] - L), min(W, on[-1] + L)
    cuts = set()
    for x in np.flatnonzero(rise > .22 * top):
        if rise[x] == rise[max(0, x - 3 * L):x + 3 * L + 1].max() and s[max(0, x - k):x + 1].min() < .5 * top:
            j = max(0, x - 3 * L)
            gap = s[j:x + 1]
            cuts.add(max(a, j + int(np.flatnonzero(gap <= gap.min() + .025 * top)[-1]) - 1))
    e = sorted(cuts) or [a]
    if e[0] - a > 5 * L:
        e = [a] + e
    keep = [e[0]]
    for x in e[1:]:
        if x - keep[-1] >= 5 * L:
            keep.append(x)
    if len(keep) > 1 and z - keep[-1] < 5 * L:
        keep.pop()
    return [int(x) for x in keep] + [int(z)]


def _rows(q) -> list[int]:
    """Heights of the text lines: hills of the ink profile that a clear valley separates."""
    hills = [y for y in range(1, len(q) - 1) if q[y] > q[y - 1] and q[y] >= q[y + 1] and q[y] > 3]
    valleys = [float(q[a:b].min()) for a, b in zip(hills, hills[1:])]
    while valleys:  # join the two hills with the shallowest valley first
        r = [v / min(q[a], q[b]) for v, a, b in zip(valleys, hills, hills[1:])]
        i = int(np.argmax(r))
        if r[i] < .5:
            break
        valleys.pop(i)
        hills.pop(i if q[hills[i]] < q[hills[i + 1]] else i + 1)
    if len(hills) < 4:
        return hills
    usual = np.median(np.diff(hills))
    while True:  # specks and descenders close to a real line are not lines
        g = [9**9] + [b - a for a, b in zip(hills, hills[1:])] + [9**9]
        close = [(q[y], i) for i, y in enumerate(hills) if min(g[i], g[i + 1]) < .5 * usual]
        if not close:
            return hills
        hills.pop(min(close)[1])


def lines(col, L: int) -> list:
    """The text lines of one column, top to bottom, each with the space before it: a dash may be faint."""
    H, W = col.shape
    if H < 2 * L or W < L:
        return []
    b = ink(col)
    rules = cv2.morphologyEx(b, cv2.MORPH_OPEN, np.ones((L * 3, 1), np.uint8))
    b = b & (1 - cv2.dilate(rules, np.ones((1, 3), np.uint8)))
    k = max(3, L // 8)
    q = np.convolve(b.sum(1).astype(np.float32), np.ones(k) / k, "same")
    at = _rows(q)
    P = int(np.median(np.diff(at))) if len(at) > 3 else L
    out = []
    for i, y in enumerate(at):
        near_above = i and y - at[i - 1] < 1.6 * P
        near_below = i + 1 < len(at) and at[i + 1] - y < 1.6 * P
        a = at[i - 1] + int(q[at[i - 1]:y].argmin()) if near_above else y - int(.62 * P)
        z = y + int(q[y:at[i + 1]].argmin()) if near_below else y + int(.62 * P)
        a, z = max(0, a - P // 12), min(H, z + P // 12)
        xs = np.flatnonzero(b[a:z].sum(0) > 1)
        if len(xs) > 5 and z - a > .4 * P:
            out.append(col[a:z, (0 if xs[0] < 4 * L else xs[0] - L):xs[-1] + 7])
    return out
