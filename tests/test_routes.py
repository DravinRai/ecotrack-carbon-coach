import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

# Ensure app can find modules
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
import app

@pytest.fixture(autouse=True)
def disable_rate_limiting():
    """Bypass the rate limiter for route tests."""
    with patch("app._limiter.is_allowed", return_value=True):
        yield

@pytest.fixture
def client():
    """Create a Flask test client with a clean temporary database."""
    # Create a temporary file path for the SQLite database
    db_fd, db_path_str = tempfile.mkstemp()
    original_db_path = app.DB_PATH
    app.DB_PATH = Path(db_path_str)
    
    # Re-initialize database schema inside the temp DB
    app._init_db()
    
    app.app.config["TESTING"] = True
    with app.app.test_client() as client:
        yield client
        
    # Restore original path and cleanup
    app.DB_PATH = original_db_path
    os.close(db_fd)
    try:
        os.unlink(db_path_str)
    except OSError:
        pass


def test_post_log_valid(client):
    """Test POST /log with a fully valid payload."""
    payload = {
        "date": "2026-06-21",
        "transport": [
            {"mode": "car", "distance_km": 15.0},
            {"mode": "cycling", "distance_km": 5.0}
        ],
        "electricity_kwh": 10.0,
        "diet": "vegan"
    }
    
    response = client.post("/log", json=payload)
    assert response.status_code == 201
    
    data = response.get_json()
    assert data["status"] == "ok"
    assert data["date"] == "2026-06-21"
    assert "breakdown" in data
    
    breakdown = data["breakdown"]
    assert breakdown["transport"] > 0
    assert breakdown["electricity"] > 0
    assert breakdown["diet"] > 0
    assert breakdown["total"] == pytest.approx(
        breakdown["transport"] + breakdown["electricity"] + breakdown["diet"]
    )


def test_post_log_invalid_payload_returns_400(client):
    """Test POST /log with various invalid payloads, ensuring clean 400 errors."""
    # 1. Invalid transport mode
    payload_bad_mode = {
        "date": "2026-06-21",
        "transport": [{"mode": "submarine", "distance_km": 20.0}]
    }
    response = client.post("/log", json=payload_bad_mode)
    assert response.status_code == 400
    assert "Validation failed." in response.get_json()["error"]
    
    # 2. Negative distance
    payload_negative_distance = {
        "transport": [{"mode": "car", "distance_km": -10.0}]
    }
    response = client.post("/log", json=payload_negative_distance)
    assert response.status_code == 400
    assert "Validation failed." in response.get_json()["error"]
    
    # 3. Invalid date format
    payload_bad_date = {
        "date": "21-06-2026",
        "transport": []
    }
    response = client.post("/log", json=payload_bad_date)
    assert response.status_code == 400
    assert "Validation failed." in response.get_json()["error"]
    
    # 4. Invalid non-JSON request body
    response = client.post("/log", data="not json", content_type="text/plain")
    assert response.status_code == 400
    assert "must be valid JSON" in response.get_json()["error"]


def test_post_simulate_math(client):
    """Test POST /simulate and verify recomputed math correctness."""
    # Scenario A: Driving a car 10 km
    payload_car = {
        "transport": [{"mode": "car", "distance_km": 10.0}],
        "electricity_kwh": 0.0,
        "diet": "vegan"
    }
    response_car = client.post("/simulate", json=payload_car)
    assert response_car.status_code == 200
    total_car = response_car.get_json()["simulated_breakdown"]["total"]
    
    # Scenario B: Walking 10 km instead of driving
    payload_walk = {
        "transport": [{"mode": "walking", "distance_km": 10.0}],
        "electricity_kwh": 0.0,
        "diet": "vegan"
    }
    response_walk = client.post("/simulate", json=payload_walk)
    assert response_walk.status_code == 200
    total_walk = response_walk.get_json()["simulated_breakdown"]["total"]
    
    # Walking must have zero transport emissions, so total should be lower than car driving
    assert total_walk < total_car
    assert response_walk.get_json()["simulated_breakdown"]["transport"] == 0.0
