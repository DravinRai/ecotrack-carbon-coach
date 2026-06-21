import os
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

# Set a fake API key before importing agents to prevent EnvironmentError from being raised
os.environ["GEMINI_API_KEY"] = "mock-key-for-testing"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from agents.classifier_agent import classify_log_entry
from agents.coach_agent import generate_coach_message, FALLBACK_MESSAGE


@patch("agents.classifier_agent.genai.Client")
def test_classify_log_entry_success(mock_client_class):
    # Setup mock client
    mock_client = MagicMock()
    mock_client_class.return_value = mock_client
    
    # Mock response
    mock_response = MagicMock()
    mock_response.text = '{"date": "2026-06-21", "transport": [{"mode": "car", "distance_km": 10.0}], "electricity_kwh": 5.0, "diet": "vegan"}'
    mock_client.models.generate_content.return_value = mock_response
    
    raw_text = "rode car for 10 km, used 5 units electricity and had a vegan lunch"
    result = classify_log_entry(raw_text)
    
    assert result == {
        "date": "2026-06-21",
        "transport": [{"mode": "car", "distance_km": 10.0}],
        "electricity_kwh": 5.0,
        "diet": "vegan"
    }
    mock_client.models.generate_content.assert_called_once()


@patch("agents.classifier_agent.genai.Client")
def test_classify_log_entry_failure_fallback(mock_client_class):
    # Setup mock client to raise exception on content generation (simulating API failure)
    mock_client = MagicMock()
    mock_client_class.return_value = mock_client
    mock_client.models.generate_content.side_effect = ValueError("API connection failed")
    
    raw_text = "some text"
    result = classify_log_entry(raw_text)
    
    # Should fall back to empty dict after self-correction fails
    assert result == {}
    # Both first attempt and self-correction retry attempt should have been made and failed
    assert mock_client.models.generate_content.call_count == 2


@patch("agents.coach_agent.genai.Client")
def test_generate_coach_message_success(mock_client_class):
    # Setup mock client
    mock_client = MagicMock()
    mock_client_class.return_value = mock_client
    
    mock_response = MagicMock()
    mock_response.text = "You saved a lot of CO2 today by riding the bus! Keep it up."
    mock_client.models.generate_content.return_value = mock_response
    
    selected = {
        "category": "transport",
        "kg_co2_savings": 2.5,
        "friction_weight": 2,
        "impact_score": 1.25
    }
    persona = {
        "transit_access": True,
        "diet_openness": "open_to_cutting",
        "wfh_days": 1,
        "two_wheeler_mileage": 40.0
    }
    
    message = generate_coach_message(selected, persona)
    assert message == "You saved a lot of CO2 today by riding the bus! Keep it up."
    mock_client.models.generate_content.assert_called_once()


@patch("agents.coach_agent.genai.Client")
def test_generate_coach_message_failure_fallback(mock_client_class):
    # Setup mock client to fail
    mock_client = MagicMock()
    mock_client_class.return_value = mock_client
    mock_client.models.generate_content.side_effect = ValueError("API error")
    
    selected = {
        "category": "transport",
        "kg_co2_savings": 2.5,
        "friction_weight": 2,
        "impact_score": 1.25
    }
    persona = {
        "transit_access": True,
        "diet_openness": "open_to_cutting",
        "wfh_days": 1,
        "two_wheeler_mileage": 40.0
    }
    
    message = generate_coach_message(selected, persona)
    assert message == FALLBACK_MESSAGE
    mock_client.models.generate_content.assert_called_once()
