"""Fake field so the whole app works before any hardware arrives.
Swap this for real sensor readers later (same output shape)."""
import random


def make_field(seed=7, rows=4, cols=6):
    rng = random.Random(seed)
    return [{"zone": i + 1, "x": i % cols, "y": i // cols,
             "ph": round(rng.uniform(5.6, 7.2), 2),
             "ec": round(rng.uniform(0.2, 1.4), 2),
             "moisture_pct": round(rng.uniform(14, 28), 1)}
            for i in range(rows * cols)]
