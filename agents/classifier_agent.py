"""Classifier Agent — extracts a structured daily log from free text.

Uses the Gemini Flash model to parse natural-language entries like
"rode my scooter 8 km to office, had a veg lunch, used about 4 units of power"
into the DailyLogEntry schema defined in docs/schema.md.

Safety contract:
    • One normal attempt → Pydantic validation.
    • On parse failure → one automated self-correction prompt with the
      validation errors included, giving the LLM a chance to fix itself.
    • If that also fails → returns a safe empty dict so the caller never
      gets an unhandled exception from the LLM layer.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
from typing import Any, List, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator
from google import genai
from google.genai.errors import APIError

# ---------------------------------------------------------------------------
# Pydantic schemas — the single source of truth for shape validation
# ---------------------------------------------------------------------------

VALID_TRANSPORT_MODES = {"walking", "cycling", "two_wheeler", "bus", "train", "car"}
VALID_DIET_TYPES = {"vegan", "vegetarian", "pescatarian", "meat"}


class TransportLeg(BaseModel):
    """A single transport segment within a day."""

    mode: str
    distance_km: float = Field(ge=0)

    @field_validator("mode")
    @classmethod
    def mode_must_be_known(cls, v: str) -> str:
        """Validate that the transport mode is one of the known modes.

        Args:
            v (str): The mode to validate.

        Returns:
            str: The validated mode.
        """
        v = v.strip().lower()
        if v not in VALID_TRANSPORT_MODES:
            raise ValueError(
                f"Unknown transport mode {v!r}. "
                f"Must be one of: {sorted(VALID_TRANSPORT_MODES)}"
            )
        return v


class DailyLogEntry(BaseModel):
    """Validated daily log entry matching docs/schema.md."""

    date: str = Field(default_factory=lambda: date.today().isoformat())
    transport: Optional[List[TransportLeg]] = []
    electricity_kwh: Optional[float] = Field(default=None, ge=0)
    diet: Optional[str] = None

    @field_validator("diet")
    @classmethod
    def diet_must_be_known(cls, v: Optional[str]) -> Optional[str]:
        """Validate that the diet type is known.

        Args:
            v (Optional[str]): The diet to validate.

        Returns:
            Optional[str]: The validated diet.
        """
        if v is None:
            return v
        v = v.strip().lower()
        if v not in VALID_DIET_TYPES:
            raise ValueError(
                f"Unknown diet type {v!r}. "
                f"Must be one of: {sorted(VALID_DIET_TYPES)}"
            )
        return v


# ---------------------------------------------------------------------------
# Prompt template
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a structured-data extraction assistant for a carbon footprint tracker.

Given a user's free-text description of their day, extract the following JSON
object. Return ONLY valid JSON — no markdown fences, no commentary.

Schema:
{
  "date": "YYYY-MM-DD",          // default to today if not mentioned
  "transport": [                  // list; empty [] if no travel mentioned
    {"mode": "<mode>", "distance_km": <number>}
  ],
  "electricity_kwh": <number or null>,
  "diet": "<diet_type or null>"
}

Valid transport modes: walking, cycling, two_wheeler, bus, train, car.
Valid diet types: vegan, vegetarian, pescatarian, meat.

Rules:
- "scooter", "bike" (motorised), "activa", "scooty" → two_wheeler
- "bicycle", "cycle" → cycling
- If the user says "non-veg" or mentions chicken/mutton/fish-heavy meal → meat
- If the user says "veg" or mentions paneer/dal-heavy meal → vegetarian
- Convert miles to km (1 mile ≈ 1.609 km). Convert "units" of electricity to kWh (1 unit = 1 kWh).
- Omit fields the user did not mention (set to null or empty list).
"""

_SELF_CORRECTION_PROMPT = """\
Your previous JSON output failed schema validation with these errors:

{errors}

Please fix the JSON and return ONLY the corrected valid JSON — no markdown
fences, no extra text. Remember: valid transport modes are walking, cycling,
two_wheeler, bus, train, car. Valid diet types are vegan, vegetarian,
pescatarian, meat.
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def sanitize_input(text: str) -> str:
    """Sanitize raw text payload before passing to the Gemini API.

    Strips out potential script tags, SQL symbols, and prompt injection syntax.

    Args:
        text (str): The raw text to sanitize.

    Returns:
        str: The sanitized text.
    """
    if not isinstance(text, str):
        return text
    text = re.sub(r"<script.*?>.*?</script>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = text.replace("--", "").replace(";", "")
    text = re.sub(r"ignore previous instructions", "", text, flags=re.IGNORECASE)
    return text.strip()


def _extract_json(text: str | None) -> dict[str, Any]:
    """Pull a JSON object from LLM output, tolerating markdown fences."""
    if not text:
        return {}
    # Strip markdown code fences if present
    cleaned = re.sub(r"```(?:json)?\s*", "", text)
    cleaned = cleaned.strip().rstrip("`")
    import typing
    return typing.cast(dict[str, Any], json.loads(cleaned))


def _get_client() -> genai.Client:
    """Instantiate the Gemini client from environment variable. Raises EnvironmentError if not set."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise EnvironmentError(
            "GEMINI_API_KEY environment variable is not set. "
            "Please add it to your .env file."
        )
    return genai.Client(api_key=api_key)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

MODEL_NAME = "gemini-2.0-flash"


def classify_log_entry(raw_text: str) -> dict[str, Any]:
    """Parse free-text into a validated daily-log dict.

    Workflow:
        1. Send raw_text to Gemini Flash with the extraction system prompt.
        2. Validate the response against DailyLogEntry (Pydantic).
        3. On validation failure, send a self-correction prompt with the error details.
        4. If the retry also fails, return {} so the caller can handle it gracefully.
    """
    if not raw_text or not raw_text.strip():
        return {}

    raw_text = sanitize_input(raw_text)

    client = _get_client()

    # ── Attempt 1 ──────────────────────────────────────────────────────────
    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=[
                {
                    "role": "user",
                    "parts": [
                        {"text": _SYSTEM_PROMPT + "\n\nUser input:\n" + raw_text}
                    ],
                },
            ],  # type: ignore[arg-type]
        )
        raw_json = _extract_json(response.text)
        entry = DailyLogEntry(**raw_json)
        return entry.model_dump(exclude_none=True)

    except (ValueError, APIError, ValidationError) as first_error:
        # ── Attempt 2 — self-correction ────────────────────────────────────
        try:
            correction_prompt = _SELF_CORRECTION_PROMPT.format(errors=str(first_error))
            retry_response = client.models.generate_content(
                model=MODEL_NAME,
                contents=[
                    {
                        "role": "user",
                        "parts": [
                            {"text": _SYSTEM_PROMPT + "\n\nUser input:\n" + raw_text}
                        ],
                    },
                    {
                        "role": "model",
                        "parts": [
                            {"text": response.text if "response" in dir() else "{}"}
                        ],
                    },
                    {"role": "user", "parts": [{"text": correction_prompt}]},
                ],  # type: ignore[arg-type]
            )
            raw_json = _extract_json(retry_response.text)
            entry = DailyLogEntry(**raw_json)
            return entry.model_dump(exclude_none=True)

        except (ValueError, APIError, ValidationError):
            # Both attempts failed — return safe empty dict.
            return {}
