import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.calculator import load_emission_factors
from core.recommender import (
    compute_friction_weights,
    estimate_potential_savings,
    rank_recommendations,
)

FACTORS_PATH = Path(__file__).resolve().parents[1] / "core" / "emission_factors.json"


def test_friction_weights_no_transit_access_is_hard():
    profile = {"transit_access": False, "diet_openness": "open_to_cutting", "wfh_days": 0}
    weights = compute_friction_weights(profile)
    assert weights["transport"] == 5


def test_friction_weights_transit_access_is_easy():
    profile = {"transit_access": True, "diet_openness": "open_to_cutting", "wfh_days": 0}
    weights = compute_friction_weights(profile)
    assert weights["transport"] == 1


def test_already_vegetarian_user_gets_high_diet_friction():
    profile = {"transit_access": True, "diet_openness": "already_veg", "wfh_days": 0}
    weights = compute_friction_weights(profile)
    assert weights["diet"] == 5


def test_low_friction_category_with_savings_is_selected_over_high_friction():
    potential_savings = {"transport": 4.2, "diet": 1.1, "electricity": 0.3}
    friction_weights = {"transport": 5, "diet": 1, "electricity": 3}
    result = rank_recommendations(potential_savings, friction_weights)
    assert result["selected"]["category"] == "diet"


def test_recently_improved_category_is_suppressed():
    potential_savings = {"transport": 4.2, "diet": 1.1}
    friction_weights = {"transport": 1, "diet": 1}
    result = rank_recommendations(
        potential_savings, friction_weights, recently_improved={"transport"}
    )
    assert result["selected"]["category"] == "diet"
    suppressed = [t for t in result["trace"] if t["category"] == "transport"][0]
    assert suppressed["status"] == "suppressed_recently_improved"


def test_no_positive_savings_returns_no_selection():
    potential_savings = {"transport": 0.0, "diet": 0.0}
    friction_weights = {"transport": 1, "diet": 1}
    result = rank_recommendations(potential_savings, friction_weights)
    assert result["selected"] is None


def test_estimate_potential_savings_diet_floor_at_zero():
    factors = load_emission_factors(FACTORS_PATH)
    breakdown = {"diet": 1.0, "transport": 0.0, "electricity": 0.0}  # already below vegetarian factor
    savings = estimate_potential_savings(breakdown, factors)
    assert savings["diet"] == 0.0
