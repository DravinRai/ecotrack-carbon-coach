import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.calculator import (
    calculate_daily_total,
    calculate_diet_emission,
    calculate_electricity_emission,
    calculate_transport_emission,
    calculate_two_wheeler_factor,
    load_emission_factors,
)

FACTORS_PATH = Path(__file__).resolve().parents[1] / "core" / "emission_factors.json"


@pytest.fixture
def factors():
    return load_emission_factors(FACTORS_PATH)


def test_zero_distance_returns_zero(factors):
    assert calculate_transport_emission("car", 0, factors) == 0.0


def test_negative_distance_raises(factors):
    with pytest.raises(ValueError):
        calculate_transport_emission("car", -5, factors)


def test_unknown_mode_raises(factors):
    with pytest.raises(ValueError):
        calculate_transport_emission("teleporter", 5, factors)


def test_car_emission_matches_factor(factors):
    result = calculate_transport_emission("car", 10, factors)
    assert result == pytest.approx(1.70, abs=0.01)


def test_two_wheeler_uses_default_mileage_when_not_given(factors):
    result = calculate_transport_emission("two_wheeler", 10, factors)
    assert result > 0


def test_two_wheeler_personalized_mileage_changes_result(factors):
    efficient = calculate_transport_emission(
        "two_wheeler", 10, factors, two_wheeler_mileage_km_per_litre=60
    )
    inefficient = calculate_transport_emission(
        "two_wheeler", 10, factors, two_wheeler_mileage_km_per_litre=30
    )
    assert efficient < inefficient


def test_two_wheeler_factor_formula():
    assert calculate_two_wheeler_factor(45) == pytest.approx(2.31 / 45, abs=0.0001)


def test_two_wheeler_factor_rejects_zero_mileage():
    with pytest.raises(ValueError):
        calculate_two_wheeler_factor(0)


def test_electricity_negative_raises(factors):
    with pytest.raises(ValueError):
        calculate_electricity_emission(-1, factors)


def test_diet_unknown_raises(factors):
    with pytest.raises(ValueError):
        calculate_diet_emission("carnivore_extreme", factors)


def test_diet_vegan_lower_than_meat(factors):
    vegan = calculate_diet_emission("vegan", factors)
    meat = calculate_diet_emission("meat", factors)
    assert vegan < meat


def test_daily_total_combines_all_categories(factors):
    entry = {
        "transport": [{"mode": "bus", "distance_km": 10}],
        "electricity_kwh": 5,
        "diet": "vegetarian",
    }
    result = calculate_daily_total(entry, factors)
    assert result["total"] == pytest.approx(
        result["transport"] + result["electricity"] + result["diet"], abs=0.001
    )
    assert result["total"] > 0


def test_daily_total_with_missing_fields_defaults_to_zero(factors):
    result = calculate_daily_total({}, factors)
    assert result["total"] == 0.0


def test_daily_total_with_multiple_transport_legs_sums_correctly(factors):
    entry = {
        "transport": [
            {"mode": "car", "distance_km": 5},
            {"mode": "bus", "distance_km": 5},
        ]
    }
    result = calculate_daily_total(entry, factors)
    expected = calculate_transport_emission("car", 5, factors) + calculate_transport_emission(
        "bus", 5, factors
    )
    assert result["transport"] == pytest.approx(expected, abs=0.001)
