"""Train the typed/handwritten classifier (client/src/kartei/script.json).

Usage, from client/:
  uv run --with "scikit-learn>=1.10" python ../tools/train_script.py <folder> <labels.jsonl> [--test <folder> <labels.jsonl>]

Folders come from `kartei sample`; train on a training folder, measure on the test
folder. Labels: one {"id": ..., "cards": ["typed" | "hand", ...]} per image.
"""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from kartei import script
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold, cross_val_predict


def one(job):
    """The whole image at 150 dpi, the resolution used when reels are prepared."""
    path, scale = job
    im = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    im = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return [script.features(c) for c in script.cards(im)]


def load(folder, labels):
    """One row per card half. Halves whose label is not certain are left out."""
    rows = [json.loads(x) for x in Path(labels).read_text().splitlines()]
    with ProcessPoolExecutor(8) as pool:
        feats = list(pool.map(one, [(Path(folder) / "images" / f"{r['id']}.png", 0.5) for r in rows]))
    X, y, reel, image = [], [], [], []
    for k, (r, f) in enumerate(zip(rows, feats)):
        kinds = r["cards"]
        if len(f) == 2 and len(kinds) == 1:
            kinds = [kinds[0], "typed"]  # one large card: the lower half is empty form
        if len(kinds) != len(f):
            continue
        for x, kind in zip(f, kinds):
            X.append(x), y.append(kind == "hand"), reel.append(r["id"][:-6]), image.append(k)
    return np.array(X), np.array(y), reel, np.array(image)


def report(name, p, y, image):
    ids = np.unique(image)
    P, Y = np.array([p[image == i].max() for i in ids]), np.array([y[image == i].any() for i in ids])
    print(f"{name}: {len(ids)} images, {Y.sum()} with handwriting")
    for t in (0.2, 0.3, 0.4, 0.5, 0.6):
        typed = P < t
        print(f"  below {t}: {typed.sum()} called typed, {(typed & Y).sum()} of them handwritten;"
              f" {(~typed & ~Y).sum()} typed ones sent to strong models")


def main():
    a = sys.argv[1:]
    X, y, reel, image = load(a[0], a[1])
    mean, scale = X.mean(0), X.std(0) + 1e-6
    Z = ((X - mean) / scale).clip(-5, 5)
    model = LogisticRegression(alpha=10, max_iter=5000, class_weight="balanced")
    p = cross_val_predict(model, Z, y, groups=reel, cv=GroupKFold(8), method="predict_proba")[:, 1]
    report("cross-validation", p, y, image)
    model.fit(Z, y)
    if "--test" in a:
        k = a.index("--test")
        T, ty, _, ti = load(a[k + 1], a[k + 2])
        report("test cards", model.predict_proba(((T - mean) / scale).clip(-5, 5))[:, 1], ty, ti)
    old = Path("src/kartei/script.json")
    limit = json.loads(old.read_text())["hand_from"] if old.exists() else 0.2
    r = lambda v: [round(float(x), 5) for x in v]
    old.write_text(json.dumps({"hand_from": limit, "mean": r(mean), "scale": [max(x, 1e-5) for x in r(scale)],
                               "weights": r(model.coef_[0]), "bias": round(float(model.intercept_[0]), 5)}) + "\n")


if __name__ == "__main__":
    main()
