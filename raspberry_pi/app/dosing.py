"""Dose maths from the proposal. Numbers must be confirmed with the KVK."""

def water_litres(full_pct, now_pct, root_depth_m, area_m2):
    """(field capacity - now) x root depth x area. 1 m3 = 1000 L."""
    return max(0.0, (full_pct - now_pct) / 100 * root_depth_m * area_m2 * 1000)

def valve_minutes(litres, dripper_count, litres_per_hour_each):
    return litres / (dripper_count * litres_per_hour_each) * 60

def urea_grams(n_kg_per_ha, area_m2):
    """Urea is 46% nitrogen."""
    return n_kg_per_ha * area_m2 / 10000 / 0.46 * 1000

def enforce_cap(amount, cap):
    """Hard ceiling. Returns (final_amount, was_capped). Never goes UP."""
    return (cap, True) if amount > cap else (amount, False)
