"""Deterministic carbon footprint calculation engine.

No LLM calls. No network calls. Every function here is a pure function:
the same input always produces the same output, so it can be fully
unit tested without mocking anything.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional, Union

VALID_TRANSPORT_MODES = {"walking", "cycling", "two_wheeler", "bus", "train", "car"}
VALID_DIET_TYPES = {"vegan", "vegetarian", "pescatarian", "meat"}

# Standard combustion factor: kg CO2 released per litre of petrol burned.
PETROL_COMBUSTION_FACTOR_KG_PER_LITRE = 2.31


def load_emission_factors(path: Union[str, Path]) -> dict[str, Any]:
    """Load and return the emission factors JSON as a dict.

    Args:
        path (Union[str, Path]): Path to the JSON file.

    Returns:
        dict[str, Any]: The loaded JSON data.

    """
    with open(path, "r", encoding="utf-8") as f:
        data: dict[str, Any] = json.load(f)
        return data


def calculate_two_wheeler_factor(mileage_km_per_litre: float) -> float:
    """Derive a kg CO2e/km factor for a two-wheeler from its real mileage.

    Uses the standard petrol combustion factor divided by the vehicle's
    fuel efficiency, so a user's actual bike mileage personalizes the
    factor instead of relying on a generic borrowed average.

    Args:
        mileage_km_per_litre (float): The actual fuel efficiency.

    Returns:
        float: The calculated emission factor.

    """
    if mileage_km_per_litre <= 0:
        raise ValueError("mileage_km_per_litre must be positive")
    return round(PETROL_COMBUSTION_FACTOR_KG_PER_LITRE / mileage_km_per_litre, 4)


def calculate_transport_emission(
    mode: str,
    distance_km: float,
    factors: dict[str, Any],
    two_wheeler_mileage_km_per_litre: Optional[float] = None,
) -> float:
    """Return kg CO2e for a single transport leg.

    Raises ValueError for unknown modes or negative distances.

    Args:
        mode (str): Transport mode.
        distance_km (float): Distance in km.
        factors (dict[str, Any]): Emission factors.
        two_wheeler_mileage_km_per_litre (Optional[float]): Optional bike mileage.

    Returns:
        float: The calculated emission in kg CO2e.

    """
    if mode not in VALID_TRANSPORT_MODES:
        raise ValueError(f"Unknown transport mode: {mode!r}")
    if distance_km < 0:
        raise ValueError("distance_km cannot be negative")
    if distance_km == 0:
        return 0.0

    if mode == "two_wheeler":
        mileage = float(
            two_wheeler_mileage_km_per_litre
            or factors["transport"]["two_wheeler"]["default_mileage_km_per_litre"]
        )
        factor = calculate_two_wheeler_factor(mileage)
    else:
        factor = float(factors["transport"][mode])

    return round(distance_km * factor, 4)


def calculate_electricity_emission(kwh: float, factors: dict[str, Any]) -> float:
    """Return kg CO2e for a given electricity usage in kWh.

    Args:
        kwh (float): Energy used in kWh.
        factors (dict[str, Any]): Emission factors.

    Returns:
        float: The calculated emission in kg CO2e.

    """
    if kwh < 0:
        raise ValueError("kwh cannot be negative")
    grid_factor = float(factors["electricity"]["grid_factor_kg_per_kwh"])
    return round(kwh * grid_factor, 4)


def calculate_diet_emission(diet_type: str, factors: dict[str, Any]) -> float:
    """Return kg CO2e for one day's diet category.

    Args:
        diet_type (str): Diet category.
        factors (dict[str, Any]): Emission factors.

    Returns:
        float: The calculated emission in kg CO2e.

    """
    if diet_type not in VALID_DIET_TYPES:
        raise ValueError(f"Unknown diet type: {diet_type!r}")
    return round(float(factors["diet"][diet_type]), 4)


def calculate_daily_total(entry: dict[str, Any], factors: dict[str, Any]) -> dict[str, Any]:
    """Calculate a full daily breakdown + total from a structured log entry.

    Expected entry shape (all keys optional):
    {
        "transport": [{"mode": "two_wheeler", "distance_km": 8.0}, ...],
        "electricity_kwh": 4.5,
        "diet": "vegetarian",
        "two_wheeler_mileage_km_per_litre": 45  # optional personalization
    }

    Args:
        entry (dict[str, Any]): The structured log entry.
        factors (dict[str, Any]): Emission factors.

    Returns:
        dict[str, Any]: The full daily breakdown and total.

    """
    breakdown = {"transport": 0.0, "electricity": 0.0, "diet": 0.0}

    for leg in entry.get("transport", []):
        breakdown["transport"] += calculate_transport_emission(
            leg["mode"],
            leg["distance_km"],
            factors,
            entry.get("two_wheeler_mileage_km_per_litre"),
        )

    if "electricity_kwh" in entry:
        breakdown["electricity"] = calculate_electricity_emission(
            entry["electricity_kwh"], factors
        )

    if "diet" in entry:
        breakdown["diet"] = calculate_diet_emission(entry["diet"], factors)

    breakdown = {k: round(v, 4) for k, v in breakdown.items()}
    breakdown["total"] = round(sum(breakdown.values()), 4)
    return breakdown
