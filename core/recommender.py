"""Friction-aware recommendation engine.

Ranks potential next actions not by raw CO2 savings alone, but by
CO2 saved per unit of "friction" -- how hard that change is for THIS
user, based on their onboarding answers. Produces a reasoning trace
so the ranking is inspectable on screen, not just asserted in a README.
"""

from __future__ import annotations

from typing import Optional

FRICTION_EASY = 1
FRICTION_MEDIUM = 3
FRICTION_HARD = 5


def compute_friction_weights(profile: dict) -> dict:
    """Translate onboarding answers into a friction weight per category.

    profile keys:
        transit_access (bool): realistic access to public transit/bike
        diet_openness (str): "already_veg" | "open_to_cutting" | "not_interested"
        wfh_days (int): work-from-home days per week, 0-7
    """
    weights = {}

    weights["transport"] = FRICTION_EASY if profile.get("transit_access") else FRICTION_HARD

    diet_openness = profile.get("diet_openness", "not_interested")
    if diet_openness == "already_veg":
        # Little realistic room left -- treat as high friction so we don't
        # keep nagging someone about a category they've already solved.
        weights["diet"] = FRICTION_HARD
    elif diet_openness == "open_to_cutting":
        weights["diet"] = FRICTION_EASY
    else:
        weights["diet"] = FRICTION_HARD

    weights["electricity"] = FRICTION_MEDIUM if profile.get("wfh_days", 0) == 0 else FRICTION_EASY

    return weights


def estimate_potential_savings(current_breakdown: dict, factors: dict) -> dict:
    """Estimate plausible kg CO2e/day savings available in each category.

    Compares the user's logged category total against a realistic
    "one-step-better" alternative, not an unrealistic best case.
    """
    savings = {}

    transport_total = current_breakdown.get("transport", 0.0)
    # Ballpark: shifting a car/two-wheeler leg to bus/train cuts ~40%.
    savings["transport"] = round(transport_total * 0.4, 4) if transport_total > 0 else 0.0

    diet_total = current_breakdown.get("diet", 0.0)
    veg_factor = factors["diet"]["vegetarian"]
    savings["diet"] = round(max(diet_total - veg_factor, 0.0), 4)

    electricity_total = current_breakdown.get("electricity", 0.0)
    # Ballpark: typical efficiency-habit savings (switching off standby, etc).
    savings["electricity"] = round(electricity_total * 0.15, 4)

    return savings


def rank_recommendations(
    potential_savings: dict,
    friction_weights: dict,
    recently_improved: Optional[set] = None,
) -> dict:
    """Rank categories by impact_score = savings / friction, with a trace.

    Returns:
        {
            "selected": {category, kg_co2_savings, friction_weight, impact_score} | None,
            "trace": [ {category, kg_co2_savings, friction_weight, impact_score, status}, ... ]
        }
    """
    recently_improved = recently_improved or set()
    trace = []

    for category, savings in potential_savings.items():
        friction = friction_weights.get(category, FRICTION_MEDIUM)

        if category in recently_improved:
            trace.append({
                "category": category,
                "kg_co2_savings": savings,
                "friction_weight": friction,
                "impact_score": None,
                "status": "suppressed_recently_improved",
            })
            continue

        if savings <= 0:
            trace.append({
                "category": category,
                "kg_co2_savings": savings,
                "friction_weight": friction,
                "impact_score": 0.0,
                "status": "no_potential",
            })
            continue

        impact_score = round(savings / friction, 4)
        trace.append({
            "category": category,
            "kg_co2_savings": savings,
            "friction_weight": friction,
            "impact_score": impact_score,
            "status": "considered",
        })

    considered = [t for t in trace if t["status"] == "considered"]
    considered.sort(key=lambda t: t["impact_score"], reverse=True)

    selected = considered[0] if considered else None
    if selected:
        for t in trace:
            if t["category"] == selected["category"]:
                t["status"] = "selected"

    return {"selected": selected, "trace": trace}
