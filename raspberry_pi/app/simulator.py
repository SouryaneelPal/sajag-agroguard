"""Fake field so the whole app works before any hardware arrives.
Swap this for real sensor readers later (same output shape).

Every zone carries "simulated": True so fake numbers can never be mistaken
for real sensor readings on the dashboard or in saved data."""
import random


def make_field(seed=7, rows=4, cols=6):
    random_generator = random.Random(seed)
    return [{"zone": zone_index + 1, "x": zone_index % cols, "y": zone_index // cols,
             "ph": round(random_generator.uniform(5.6, 7.2), 2),
             "ec": round(random_generator.uniform(0.2, 1.4), 2),
             "moisture_pct": round(random_generator.uniform(14, 28), 1),
             "simulated": True}
            for zone_index in range(rows * cols)]
