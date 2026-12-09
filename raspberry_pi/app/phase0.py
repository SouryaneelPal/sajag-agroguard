"""Phase 0: soil map (IDW) and crop ranking. Crop ranges below are EXAMPLES
only; replace them with values agreed with your KVK.

Sources and status:
    The ICAR soil-type profiles (ICAR_TYPES) and the crop pH / EC ranges (CROPS)
    in this file are example values, not checked against any published source.
    They must be confirmed with our KVK and checked against ICAR / NBSS&LUP
    references before any result is shown to a farmer as advice.
"""

def idw(points, target_x, target_y, power=2):
    """points = [(px, py, value)]. z = sum(w*z) / sum(w), w = 1 / d^p."""
    weighted_sum = weight_total = 0.0
    for point_x, point_y, point_value in points:
        squared_distance = (point_x - target_x) ** 2 + (point_y - target_y) ** 2
        if squared_distance == 0:
            return point_value
        weight = 1 / (squared_distance ** (power / 2))
        weighted_sum += weight * point_value
        weight_total += weight
    return weighted_sum / weight_total

def membership(value, ideal_lo, ideal_hi, limit_lo, limit_hi):
    """1 inside the ideal range, falling linearly to 0 at the limits."""
    if ideal_lo <= value <= ideal_hi:
        return 1.0
    if value <= limit_lo or value >= limit_hi:
        return 0.0
    if value < ideal_lo:
        return (value - limit_lo) / (ideal_lo - limit_lo)
    return (limit_hi - value) / (limit_hi - ideal_hi)

# crop: factor -> (ideal_lo, ideal_hi, limit_lo, limit_hi); EC in dS/m
CROPS = {
    "Maize":     {"ph": (5.8, 7.0, 5.0, 8.0), "ec": (0, 1.0, -1, 1.7)},
    "Rice":      {"ph": (5.8, 6.8, 5.0, 7.8), "ec": (0, 1.5, -1, 3.0)},
    "Groundnut": {"ph": (6.0, 7.0, 5.2, 8.0), "ec": (0, 1.5, -1, 3.2)},
    "Wheat":     {"ph": (6.2, 7.5, 5.5, 8.5), "ec": (0, 3.0, -1, 6.0)},
    "Cotton":    {"ph": (6.2, 8.0, 5.5, 8.8), "ec": (0, 4.0, -1, 7.7)},
}
WEIGHTS = {"ph": 0.5, "ec": 0.5}

def rank_crops(ph, ec, top=3):
    crop_results = []
    for crop_name, crop_ranges in CROPS.items():
        memberships = {"ph": membership(ph, *crop_ranges["ph"]), "ec": membership(ec, *crop_ranges["ec"])}
        vetoed = any(membership_value == 0 for membership_value in memberships.values())   # hard veto
        score = 0.0 if vetoed else sum(WEIGHTS[factor] * memberships[factor] for factor in memberships)
        crop_results.append({"crop": crop_name, "score": round(score, 2), "vetoed": vetoed})
    return sorted(crop_results, key=lambda crop_result: -crop_result["score"])[:top]


# ---------------------------------------------------------------------------
# ICAR soil-type scorer
# Profiles are EXAMPLES from the proposal's soil-type table. Confirm with KVK.
# colour: grey_brown, very_dark, red_orange, dark_red, pale_sandy, dark_brown
# texture: Sandy, Loamy, Clayey
# ---------------------------------------------------------------------------
ICAR_TYPES = {
    "Alluvial":        dict(ph=(6.5, 8.0), ec=(0, 1.0), oc=(0.3, 0.75), colour="grey_brown", texture=("Loamy",)),
    "Black/Regur":     dict(ph=(7.5, 8.5), ec=(0, 2.0), oc=(0.4, 0.9),  colour="very_dark",  texture=("Clayey",)),
    "Red":             dict(ph=(5.5, 7.0), ec=(0, 1.0), oc=(0.2, 0.6), colour="red_orange", texture=("Sandy", "Loamy")),
    "Laterite":        dict(ph=(4.5, 6.0), ec=(0, 0.5), oc=(0.2, 0.6), colour="dark_red",   texture=("Sandy", "Loamy")),
    "Arid/Desert":     dict(ph=(7.5, 8.5), ec=(0, 3.0), oc=(0.0, 0.3),  colour="pale_sandy", texture=("Sandy",)),
    "Forest/Mountain": dict(ph=(4.5, 6.5), ec=(0, 0.5), oc=(0.75, 3.0), colour="dark_brown", texture=("Loamy",)),
}
W_ICAR = {"ph": 0.25, "ec": 0.15, "oc": 0.15, "colour": 0.25, "texture": 0.20}
COLOURS = ("grey_brown", "very_dark", "red_orange", "dark_red", "pale_sandy", "dark_brown")
TEXTURES = ("Sandy", "Loamy", "Clayey")
_NEAR_COLOUR = {frozenset(("red_orange", "dark_red")): 0.5,
                frozenset(("very_dark", "dark_brown")): 0.5,
                frozenset(("grey_brown", "dark_brown")): 0.3}

def _range_fit(value, low, high, tolerance):
    if low <= value <= high:
        return 1.0
    distance_outside = low - value if value < low else value - high
    return max(0.0, 1 - distance_outside / tolerance)

def _colour_fit(seen, expected):
    return 1.0 if seen == expected else _NEAR_COLOUR.get(frozenset((seen, expected)), 0.0)

def _texture_fit(seen, allowed):
    seen_index = TEXTURES.index(seen)
    return max(0.0, 1 - min(abs(seen_index - TEXTURES.index(allowed_texture)) for allowed_texture in allowed) / 2)

def score_icar_soil_type(ph, ec, organic_carbon, colour, texture, threshold=0.70):
    """Scores the 6 ICAR types. Returns 'Check with KVK' when overall confidence is
    below `threshold`, or when chemistry (pH, EC, carbon) points to one type and
    what the eye sees (colour, texture) points to a different one."""
    if colour not in COLOURS or texture not in TEXTURES:
        raise ValueError(f"colour must be one of {COLOURS}; texture one of {TEXTURES}")
    weights = W_ICAR
    rows = []
    for soil_type_name, profile in ICAR_TYPES.items():
        fits = {"ph": _range_fit(ph, *profile["ph"], 0.5), "ec": _range_fit(ec, *profile["ec"], 1.0),
                "oc": _range_fit(organic_carbon, *profile["oc"], 0.3),
                "colour": _colour_fit(colour, profile["colour"]),
                "texture": _texture_fit(texture, profile["texture"])}
        chemistry_score = ((weights["ph"] * fits["ph"] + weights["ec"] * fits["ec"] + weights["oc"] * fits["oc"])
                           / (weights["ph"] + weights["ec"] + weights["oc"]))
        visual_score = ((weights["colour"] * fits["colour"] + weights["texture"] * fits["texture"])
                        / (weights["colour"] + weights["texture"]))
        total = sum(weights[factor] * fits[factor] for factor in weights)
        rows.append({"type": soil_type_name, "score": round(total, 2), "chem": round(chemistry_score, 2),
                     "visual": round(visual_score, 2)})
    rows.sort(key=lambda row: -row["score"])
    best = rows[0]
    chemistry_matches = [row for row in rows if row["chem"] >= 0.8]
    visual_matches = [row for row in rows if row["visual"] >= 0.8]
    conflict = (bool(chemistry_matches) and bool(visual_matches)
                and not any(row["chem"] >= 0.8 and row["visual"] >= 0.8 for row in rows))
    low = best["score"] < threshold
    if conflict:
        reason = (f"Chemistry fits {', '.join(row['type'] for row in chemistry_matches)} but colour/texture fit "
                  f"{', '.join(row['type'] for row in visual_matches)}: readings conflict")
    elif low:
        reason = f"Confidence {best['score']} is below the {threshold} threshold"
    else:
        reason = "Chemistry and appearance agree"
    return {"result": "Check with KVK" if (conflict or low) else best["type"],
            "best_guess": best["type"], "confidence": best["score"], "conflict": conflict,
            "reason": reason, "ranking": rows}


# ---------------------------------------------------------------------------
# Jar test + 48 h drain-down
# ---------------------------------------------------------------------------
def usda_texture_class(sand, silt, clay):
    """USDA texture triangle (percentages that add to ~100)."""
    if silt + 1.5 * clay < 15:
        return "Sand"
    if silt + 2 * clay < 30:
        return "Loamy sand"
    if (7 <= clay < 20 and sand > 52 and silt + 2 * clay >= 30) or (clay < 7 and silt < 50 and silt + 2 * clay >= 30):
        return "Sandy loam"
    if 7 <= clay < 27 and 28 <= silt < 50 and sand <= 52:
        return "Loam"
    if (silt >= 50 and 12 <= clay < 27) or (50 <= silt < 80 and clay < 12):
        return "Silt loam"
    if silt >= 80 and clay < 12:
        return "Silt"
    if 20 <= clay < 35 and silt < 28 and sand > 45:
        return "Sandy clay loam"
    if 27 <= clay < 40 and 20 < sand <= 45:
        return "Clay loam"
    if 27 <= clay < 40 and sand <= 20:
        return "Silty clay loam"
    if clay >= 35 and sand > 45:
        return "Sandy clay"
    if clay >= 40 and silt >= 40:
        return "Silty clay"
    if clay >= 40:
        return "Clay"
    return "Loam"

_COARSE = {"Sand": "Sandy", "Loamy sand": "Sandy", "Sandy loam": "Sandy", "Clay": "Clayey", "Silty clay": "Clayey",
           "Sandy clay": "Clayey", "Clay loam": "Clayey", "Silty clay loam": "Clayey"}   # all others: Loamy

def analyze_jar_and_draindown(sand_mm, silt_mm, clay_mm, drain_curve=None):
    """Jar layers (mm) -> sand/silt/clay %, USDA class, coarse class for the ICAR scorer.
    drain_curve = [(hours, moisture_pct), ...] over ~48 h -> water-retention advice."""
    total = sand_mm + silt_mm + clay_mm
    if total <= 0:
        raise ValueError("layer heights must add up to more than 0")
    sand, silt, clay = (round(layer_mm / total * 100, 1) for layer_mm in (sand_mm, silt_mm, clay_mm))
    usda = usda_texture_class(sand, silt, clay)
    out = {"sand_pct": sand, "silt_pct": silt, "clay_pct": clay, "usda_class": usda,
           "coarse_class": _COARSE.get(usda, "Loamy")}
    if drain_curve:
        first, last = drain_curve[0][1], drain_curve[-1][1]
        if first <= 0:
            raise ValueError("starting moisture must be above 0")
        drop = (first - last) / first
        if drop >= 0.70:
            kind, advice = "Sandy", "Drains fast and holds little water: irrigate little and often, and add compost."
        elif drop <= 0.45:
            kind, advice = "Clayey", "Holds water for long: irrigate less often and make sure the field can drain."
        else:
            kind, advice = "Loamy", "Moderate retention: a normal irrigation schedule suits this soil."
        out.update({"drain_drop_fraction": round(drop, 2), "drain_class": kind, "retention_advice": advice,
                    "complete_48h": drain_curve[-1][0] >= 47,
                    "jar_and_drain_agree": kind == out["coarse_class"]})
    return out


# ---------------------------------------------------------------------------
# KVK lab calibration:  calibrated = slope * raw + offset
# ---------------------------------------------------------------------------
_LIMITS = {"ph": (0.0, 14.0)}

def calibrate_with_kvk(readings, factors):
    """readings = {'ph': 6.1, 'N': 210}; factors = {'ph': {'slope': 0.95, 'offset': 0.3}, ...}.
    Parameters without factors pass through unchanged. Results are kept in a sane range."""
    calibrated_readings = {}
    for parameter_name, raw_value in readings.items():
        parameter_factors = factors.get(parameter_name)
        if parameter_factors:
            adjusted_value = parameter_factors.get("slope", 1.0) * raw_value + parameter_factors.get("offset", 0.0)
        else:
            adjusted_value = raw_value
        lowest_allowed, highest_allowed = _LIMITS.get(parameter_name, (0.0, float("inf")))
        calibrated_readings[parameter_name] = round(min(max(adjusted_value, lowest_allowed), highest_allowed), 3)
    return calibrated_readings

def fit_kvk_factors(pairs):
    """Turn lab results [(probe, lab), ...] into slope/offset. One pair -> shift only."""
    pair_count = len(pairs)
    if pair_count == 0:
        raise ValueError("need at least one (probe, lab) pair")
    probe_values = [pair[0] for pair in pairs]
    lab_values = [pair[1] for pair in pairs]
    probe_mean = sum(probe_values) / pair_count
    lab_mean = sum(lab_values) / pair_count
    probe_spread = sum((probe_value - probe_mean) ** 2 for probe_value in probe_values)
    if pair_count == 1 or probe_spread < 1e-9:
        return {"slope": 1.0, "offset": lab_mean - probe_mean}
    slope = sum((probe_value - probe_mean) * (lab_value - lab_mean)
                for probe_value, lab_value in zip(probe_values, lab_values, strict=True)) / probe_spread
    return {"slope": slope, "offset": lab_mean - slope * probe_mean}
