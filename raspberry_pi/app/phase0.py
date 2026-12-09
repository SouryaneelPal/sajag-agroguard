"""Phase 0: soil map (IDW) and crop ranking. Crop ranges below are EXAMPLES
only; replace them with values agreed with your KVK."""

def idw(points, x, y, p=2):
    """points = [(px, py, value)]. z = sum(w*z) / sum(w), w = 1 / d^p."""
    num = den = 0.0
    for px, py, v in points:
        d2 = (px - x) ** 2 + (py - y) ** 2
        if d2 == 0:
            return v
        w = 1 / (d2 ** (p / 2))
        num += w * v
        den += w
    return num / den

def membership(v, ideal_lo, ideal_hi, limit_lo, limit_hi):
    """1 inside the ideal range, falling linearly to 0 at the limits."""
    if ideal_lo <= v <= ideal_hi:
        return 1.0
    if v <= limit_lo or v >= limit_hi:
        return 0.0
    if v < ideal_lo:
        return (v - limit_lo) / (ideal_lo - limit_lo)
    return (limit_hi - v) / (limit_hi - ideal_hi)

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
    out = []
    for name, f in CROPS.items():
        m = {"ph": membership(ph, *f["ph"]), "ec": membership(ec, *f["ec"])}
        vetoed = any(v == 0 for v in m.values())   # hard veto
        score = 0.0 if vetoed else sum(WEIGHTS[k] * m[k] for k in m)
        out.append({"crop": name, "score": round(score, 2), "vetoed": vetoed})
    return sorted(out, key=lambda r: -r["score"])[:top]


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

def _range_fit(v, lo, hi, tol):
    if lo <= v <= hi:
        return 1.0
    d = lo - v if v < lo else v - hi
    return max(0.0, 1 - d / tol)

def _colour_fit(seen, expected):
    return 1.0 if seen == expected else _NEAR_COLOUR.get(frozenset((seen, expected)), 0.0)

def _texture_fit(seen, allowed):
    i = TEXTURES.index(seen)
    return max(0.0, 1 - min(abs(i - TEXTURES.index(a)) for a in allowed) / 2)

def score_icar_soil_type(ph, ec, organic_carbon, colour, texture, threshold=0.70):
    """Scores the 6 ICAR types. Returns 'Check with KVK' when overall confidence is
    below `threshold`, or when chemistry (pH, EC, carbon) points to one type and
    what the eye sees (colour, texture) points to a different one."""
    if colour not in COLOURS or texture not in TEXTURES:
        raise ValueError(f"colour must be one of {COLOURS}; texture one of {TEXTURES}")
    w = W_ICAR
    rows = []
    for name, p in ICAR_TYPES.items():
        f = {"ph": _range_fit(ph, *p["ph"], 0.5), "ec": _range_fit(ec, *p["ec"], 1.0),
             "oc": _range_fit(organic_carbon, *p["oc"], 0.3),
             "colour": _colour_fit(colour, p["colour"]), "texture": _texture_fit(texture, p["texture"])}
        chem = (w["ph"] * f["ph"] + w["ec"] * f["ec"] + w["oc"] * f["oc"]) / (w["ph"] + w["ec"] + w["oc"])
        vis = (w["colour"] * f["colour"] + w["texture"] * f["texture"]) / (w["colour"] + w["texture"])
        total = sum(w[k] * f[k] for k in w)
        rows.append({"type": name, "score": round(total, 2), "chem": round(chem, 2), "visual": round(vis, 2)})
    rows.sort(key=lambda r: -r["score"])
    best = rows[0]
    chem_ok = [r for r in rows if r["chem"] >= 0.8]
    vis_ok = [r for r in rows if r["visual"] >= 0.8]
    conflict = bool(chem_ok) and bool(vis_ok) and not any(r["chem"] >= 0.8 and r["visual"] >= 0.8 for r in rows)
    low = best["score"] < threshold
    if conflict:
        reason = (f"Chemistry fits {', '.join(r['type'] for r in chem_ok)} but colour/texture fit "
                  f"{', '.join(r['type'] for r in vis_ok)}: readings conflict")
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
    sand, silt, clay = (round(v / total * 100, 1) for v in (sand_mm, silt_mm, clay_mm))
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
    out = {}
    for key, raw in readings.items():
        f = factors.get(key)
        val = f.get("slope", 1.0) * raw + f.get("offset", 0.0) if f else raw
        lo, hi = _LIMITS.get(key, (0.0, float("inf")))
        out[key] = round(min(max(val, lo), hi), 3)
    return out

def fit_kvk_factors(pairs):
    """Turn lab results [(probe, lab), ...] into slope/offset. One pair -> shift only."""
    n = len(pairs)
    if n == 0:
        raise ValueError("need at least one (probe, lab) pair")
    xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if n == 1 or sxx < 1e-9:
        return {"slope": 1.0, "offset": my - mx}
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx
    return {"slope": slope, "offset": my - slope * mx}
