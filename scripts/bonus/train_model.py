#!/usr/bin/env python3
"""Train the bonus model and predict every pixel out of fold.

Stage 1, land use per 10 m pixel, 8 classes:
  building  Overture footprint covers >= 60 % of the pixel
  paved     WorldCover built-up, no Overture footprint (roads, squares, yards)
  trees     WorldCover tree cover or shrubland
  grass     WorldCover grassland
  crops     WorldCover cropland
  bare      WorldCover bare or sparse ground
  water     WorldCover permanent water
  wetland   WorldCover herbaceous wetland
WorldCover labels need a 20 m cell that is >= 75 % one class and a pixel with
no more than 2 % footprint. Pixels that fit no rule are not used.

Stage 2, liveable area per pixel of built land:
  liveable      GHSL 2025 counts >= 120 residents per hectare
  not liveable  <= 5 residents per hectare although GHSL or WorldCover says built
Inputs are the image features plus stage-1 probabilities around the pixel.

Validation: the clip is cut into 640 m blocks, each block is put in one of
five folds at random, and each fold is predicted by a model trained on the
other four. Every probability written here therefore comes from a model that
never saw the labels of its own block, and the metrics are measured on all
labelled pixels of the held-out blocks at their natural frequency.

Outputs: data/bonus/<city>/cache/stage1_proba.npy, stage2_proba.npy
(float16), data/bonus/<city>/metrics.json, data/bonus/<city>/prediction_10m.tif.

Usage: python scripts/bonus/train_model.py [--city valencia]
"""
from __future__ import annotations

import argparse
import json
import time

import numpy as np
import rasterio
from sklearn.ensemble import HistGradientBoostingClassifier

import config
from features import context_features, image_features

CLASSES = ["building", "paved", "trees", "grass", "crops", "bare", "water", "wetland"]
BLOCK = 64          # pixels, 640 m
FOLDS = 5
SEED = 7
PER_CLASS = 40_000  # training pixels per class and fold, at most
THRESHOLDS = (0.5, 0.8, 0.9, 0.95)


def stage1_labels(lab: dict) -> np.ndarray:
    inside = lab["in_boundary"] > 0
    bf = lab["building_frac"]
    y = np.full(bf.shape, -1, np.int8)
    shares = np.stack([
        lab["lc_built"], lab["lc_tree"] + lab["lc_shrub"], lab["lc_grass"], lab["lc_crop"],
        lab["lc_bare"], lab["lc_water"], lab["lc_wetland"],
    ])
    shares = np.nan_to_num(shares)
    best, top = shares.argmax(axis=0), shares.max(axis=0)
    clean = inside & (bf <= 0.02) & (top >= 0.75)
    for k in range(7):                      # WorldCover classes -> stage-1 1..7
        y[clean & (best == k)] = k + 1
    y[inside & (bf >= 0.6)] = 0             # building wins
    return y


def stage2_labels(lab: dict) -> np.ndarray:
    inside = lab["in_boundary"] > 0
    dens = np.nan_to_num(lab["residents_per_ha"])
    built = (lab["building_frac"] >= 0.3) | (np.nan_to_num(lab["lc_built"]) >= 0.5)
    y = np.full(dens.shape, -1, np.int8)
    y[inside & built & (dens >= 120)] = 1
    nonres = inside & built & (dens <= 5) & (
        (np.nan_to_num(lab["ghsl_built_share"]) >= 0.3) | (np.nan_to_num(lab["lc_built"]) >= 0.75))
    y[nonres] = 0
    return y


def fold_map(h: int, w: int) -> np.ndarray:
    rng = np.random.default_rng(SEED)
    nby, nbx = -(-h // BLOCK), -(-w // BLOCK)
    folds = rng.integers(0, FOLDS, size=(nby, nbx))
    return np.repeat(np.repeat(folds, BLOCK, 0), BLOCK, 1)[:h, :w]


def sample(y: np.ndarray, mask: np.ndarray, n_classes: int, per_class: int, rng) -> np.ndarray:
    idx = []
    for c in range(n_classes):
        cand = np.flatnonzero(mask & (y == c))
        if len(cand) > per_class:
            cand = rng.choice(cand, per_class, replace=False)
        idx.append(cand)
    return np.concatenate(idx)


def model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=300, learning_rate=0.1, max_leaf_nodes=63, min_samples_leaf=40,
        l2_regularization=1.0, early_stopping=True, validation_fraction=0.1,
        n_iter_no_change=15, random_state=SEED)


def oof_predict(X: np.ndarray, y: np.ndarray, folds: np.ndarray, n_classes: int,
                per_class: int, tag: str, predict_mask: np.ndarray | None = None) -> np.ndarray:
    """X (F, N) flat features; returns out-of-fold probabilities (C, N)."""
    rng = np.random.default_rng(SEED)
    n = X.shape[1]
    proba = np.zeros((n_classes, n), np.float32)
    flat_folds = folds.ravel()
    for k in range(FOLDS):
        t0 = time.time()
        train_idx = sample(y, flat_folds != k, n_classes, per_class, rng)
        clf = model().fit(X[:, train_idx].T, y[train_idx])
        test = flat_folds == k
        if predict_mask is not None:
            test &= predict_mask
        test_idx = np.flatnonzero(test)
        for start in range(0, len(test_idx), 500_000):
            part = test_idx[start:start + 500_000]
            # A class missing from the training folds gets probability 0.
            proba[np.ix_(clf.classes_.astype(int), part)] = clf.predict_proba(X[:, part].T).T
        print(f"  {tag} fold {k}: {len(train_idx)} train px, {clf.n_iter_} trees, "
              f"{len(test_idx)} px predicted, {time.time() - t0:.0f} s")
    return proba


def class_metrics(y: np.ndarray, proba: np.ndarray, names: list[str]) -> dict:
    lab = y >= 0
    yt, p = y[lab], proba[:, lab]
    pred, conf = p.argmax(axis=0), p.max(axis=0)
    out = {"labelled_pixels": int(lab.sum()), "accuracy": float((pred == yt).mean()), "classes": {}}
    for c, name in enumerate(names):
        row = {"support": int((yt == c).sum()),
               "precision": float(((pred == c) & (yt == c)).sum() / max((pred == c).sum(), 1)),
               "recall": float(((pred == c) & (yt == c)).sum() / max((yt == c).sum(), 1))}
        for t in THRESHOLDS:
            sel = (pred == c) & (conf >= t)
            row[f"precision_at_{t}"] = float((yt[sel] == c).mean()) if sel.any() else None
            row[f"pixels_at_{t}"] = int(sel.sum())
        out["classes"][name] = row
    return out


def main() -> None:
    ns = config.city_arg(argparse.ArgumentParser()).parse_args()
    city = config.load(ns.city)
    CACHE, METRICS, PRED_TIF = city.cache, city.out / "metrics.json", city.out / "prediction_10m.tif"
    t0 = time.time()
    with rasterio.open(city.scene_path("main")) as src:
        rgb = src.read()
        profile = src.profile.copy()
    lab = dict(np.load(CACHE / "labels_10m.npz"))
    h, w = rgb.shape[1:]
    folds = fold_map(h, w)

    feats, fnames = image_features(rgb)
    X = feats.reshape(len(fnames), -1)
    print(f"image features: {len(fnames)} x {h} x {w} ({time.time() - t0:.0f} s)")

    # Stage 1
    y1 = stage1_labels(lab).ravel()
    print("stage-1 labelled pixels per class:",
          {c: int((y1 == i).sum()) for i, c in enumerate(CLASSES)})
    p1 = oof_predict(X, y1, folds, len(CLASSES), PER_CLASS, "stage1")
    m1 = class_metrics(y1, p1, CLASSES)
    np.save(CACHE / "stage1_proba.npy", p1.reshape(len(CLASSES), h, w).astype(np.float16))

    # Stage 2
    ctx, cnames = context_features(p1.reshape(len(CLASSES), h, w), CLASSES)
    X2 = np.concatenate([X, ctx.reshape(len(cnames), -1)])
    y2 = stage2_labels(lab).ravel()
    print("stage-2 labelled pixels:", {"not liveable": int((y2 == 0).sum()),
                                       "liveable": int((y2 == 1).sum())})
    p2 = oof_predict(X2, y2, folds, 2, 60_000, "stage2")
    m2 = class_metrics(y2, p2, ["not_liveable", "liveable"])
    np.save(CACHE / "stage2_proba.npy", p2[1].reshape(h, w).astype(np.float16))

    # Trees or grass together, the vegetation a park find is made of.
    veg, lab1 = p1[2] + p1[3], y1 >= 0
    park_veg = {}
    for t in (0.9, 0.95):
        sel = lab1 & (veg >= t)
        park_veg[f"precision_at_{t}"] = float(np.isin(y1[sel], [2, 3]).mean()) if sel.any() else None
        park_veg[f"pixels_at_{t}"] = int(sel.sum())

    metrics = {
        "city": city.name,
        "scene": f"{city.scene('main')['href'].split('/')[-2]} TCI, find_scenes call {city.scene_call}",
        "validation": f"{FOLDS}-fold spatial cross-validation on {BLOCK * 10} m blocks; "
                      "metrics over all labelled pixels of held-out blocks",
        "features": fnames + cnames,
        "stage1": m1, "stage1_trees_or_grass": park_veg, "stage2_liveable": m2,
    }
    METRICS.write_text(json.dumps(metrics, indent=1))

    # Keep sufficient counts to replay the published high-confidence precision.
    # Only labelled pixels predicted out of fold enter these tallies.
    validation = {}
    fold_ids = folds.ravel()
    for name, labels, confidence, truth in (
        ("building", y1, p1[0], y1 == 0),
        ("park_vegetation", y1, veg, np.isin(y1, [2, 3])),
        ("liveable", y2, p2[1], y2 == 1),
    ):
        selected = (labels >= 0) & (confidence >= 0.9)
        predicted = np.bincount(fold_ids[selected], minlength=FOLDS)
        correct = np.bincount(fold_ids[selected & truth], minlength=FOLDS)
        validation[name] = [
            {"fold": fold, "predicted": int(predicted[fold]), "correct": int(correct[fold])}
            for fold in range(FOLDS)
        ]
    (city.out / "precision_counts.json").write_text(json.dumps(validation, indent=2) + "\n")

    # Compact map for the twin: band 1 stage-1 class (0-7, 255 outside),
    # band 2 its confidence x 100, band 3 liveable probability x 100.
    cls = p1.argmax(axis=0).reshape(h, w).astype(np.uint8)
    conf = (p1.max(axis=0).reshape(h, w) * 100).round().astype(np.uint8)
    live = (p2[1].reshape(h, w) * 100).round().astype(np.uint8)
    profile.update(count=3, dtype="uint8", compress="deflate", predictor=1, nodata=None)
    profile.pop("photometric", None)
    with rasterio.open(PRED_TIF, "w", **profile) as dst:
        dst.write(np.stack([cls, conf, live]))
        dst.set_band_description(1, "class: " + ", ".join(f"{i}={c}" for i, c in enumerate(CLASSES)))
        dst.set_band_description(2, "class confidence x100")
        dst.set_band_description(3, "liveable-area probability x100")
    print(json.dumps({k: {c: {kk: (round(vv, 3) if isinstance(vv, float) else vv)
                              for kk, vv in row.items() if kk in ("support", "precision", "recall", "precision_at_0.9", "pixels_at_0.9")}
                          for c, row in m["classes"].items()}
                      for k, m in (("stage1", m1), ("stage2", m2))}, indent=1))
    print(f"done in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
