"""Recompute the three submitted precision figures from held-out fold counts."""

import argparse
import json
from pathlib import Path

from config import ROOT, city_arg


def precision(counts: list[dict[str, int]]) -> float:
    """Pool held-out pixels across folds before dividing by the prediction count."""
    if len(counts) != 5 or {row["fold"] for row in counts} != set(range(5)):
        raise ValueError("expected five distinct validation folds")
    if any(not 0 <= row["correct"] <= row["predicted"] for row in counts):
        raise ValueError("correct predictions must fall within the prediction count")
    predicted = sum(row["predicted"] for row in counts)
    if not predicted:
        raise ValueError("no predictions met the confidence threshold")
    return sum(row["correct"] for row in counts) / predicted


def main() -> None:
    args = city_arg(argparse.ArgumentParser(description=__doc__)).parse_args()
    city: Path = ROOT / "data" / "bonus" / args.city
    counts = json.loads((city / "precision_counts.json").read_text())
    result = {name: precision(counts[name]) for name in ("building", "park_vegetation", "liveable")}
    (city / "precision_replay.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
