# EcoTrack Data Schemas

> Canonical reference for every structured payload the app reads or writes.
> All field names use **snake_case**. All dates follow **ISO 8601** (`YYYY-MM-DD`).

---

## 1. Onboarding Profile

Collected once during sign-up. Feeds the **friction-aware recommender** so it
ranks suggestions by what is actually achievable for _this_ user — not a
generic top-ten list.

| Field | Type | Required | Constraints | Why We Ask |
| --- | --- | --- | --- | --- |
| `transit_access` | `bool` | yes | — | If `false`, "take the bus" advice gets max friction weight and won't be nagged. |
| `diet_openness` | `str` | yes | `"already_veg"` \| `"open_to_cutting"` \| `"not_interested"` | Controls whether diet-shift tips surface at all. |
| `wfh_days` | `int` | yes | `0 – 7` | More WFH days → easier to reduce home electricity via habit nudges. |
| `two_wheeler_mileage` | `float \| null` | no | `> 0` when provided | Personalises the two-wheeler emission factor (`2.31 / mileage km/l`) instead of using the default 45 km/l. |

### Example (Aanya's profile)

```json
{
  "transit_access": true,
  "diet_openness": "open_to_cutting",
  "wfh_days": 1,
  "two_wheeler_mileage": 42.0
}
```

### How Onboarding Maps to Core Functions

- `transit_access`, `diet_openness`, `wfh_days` → `core.recommender.compute_friction_weights(profile)`
- `two_wheeler_mileage` → passed as `two_wheeler_mileage_km_per_litre` to `core.calculator.calculate_transport_emission()`

---

## 2. Daily Log Entry

One entry per day, submitted via free-text (parsed by the **Classifier Agent**)
or structured form. Drives the **calculator engine** for that day's footprint.

| Field | Type | Required | Constraints | Notes |
| --- | --- | --- | --- | --- |
| `date` | `str` | yes | ISO 8601 date (`YYYY-MM-DD`) | Defaults to today if omitted by the classifier. |
| `transport` | `list[TransportLeg]` | no | See sub-schema below | Defaults to `[]` (no travel logged). |
| `electricity_kwh` | `float` | no | `≥ 0` | Omit if the user didn't mention electricity. |
| `diet` | `str` | no | `"vegan"` \| `"vegetarian"` \| `"pescatarian"` \| `"meat"` | Omit if the user didn't mention food. |

### 2a. TransportLeg Sub-Schema

| Field | Type | Required | Constraints |
| --- | --- | --- | --- |
| `mode` | `str` | yes | `"walking"` \| `"cycling"` \| `"two_wheeler"` \| `"bus"` \| `"train"` \| `"car"` |
| `distance_km` | `float` | yes | `≥ 0` |

### Example (Aanya's Tuesday)

```json
{
  "date": "2026-06-17",
  "transport": [
    { "mode": "two_wheeler", "distance_km": 8.0 },
    { "mode": "bus", "distance_km": 3.5 }
  ],
  "electricity_kwh": 4.2,
  "diet": "vegetarian"
}
```

### How Daily Log Maps to Core Functions

```text
daily_log  ──►  core.calculator.calculate_daily_total(entry, factors)
                    │
                    ▼
           { "transport": 0.7356, "electricity": 2.982, "diet": 2.45, "total": 6.1676 }
                    │
                    ▼
           core.recommender.estimate_potential_savings(breakdown, factors)
                    │
                    ▼
           core.recommender.rank_recommendations(savings, friction_weights)
                    │
                    ▼
           { "selected": { "category": "transport", ... }, "trace": [...] }
```

---

## 3. Validation Rules Summary

| Rule | Enforced By |
| --- | --- |
| `distance_km ≥ 0` | `core.calculator.calculate_transport_emission` raises `ValueError` |
| `electricity_kwh ≥ 0` | `core.calculator.calculate_electricity_emission` raises `ValueError` |
| `mode ∈ VALID_TRANSPORT_MODES` | `core.calculator.calculate_transport_emission` raises `ValueError` |
| `diet ∈ VALID_DIET_TYPES` | `core.calculator.calculate_diet_emission` raises `ValueError` |
| `two_wheeler_mileage > 0` | `core.calculator.calculate_two_wheeler_factor` raises `ValueError` |
| Free-text → JSON structure | `agents.classifier_agent` Pydantic validation + self-correction |
| `diet_openness ∈ enum` | Pydantic validation at onboarding |
| `wfh_days 0–7` | Pydantic validation at onboarding |
