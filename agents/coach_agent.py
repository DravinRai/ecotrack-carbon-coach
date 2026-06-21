"""Coach Agent — turns a selected recommendation into a friendly nudge.

Uses the Gemini Pro model to generate a warm, 2-3 sentence message that
explains the *selected* recommendation from core.recommender in Aanya-friendly
language. The LLM is constrained to rephrase only the data it receives — it
must not invent new numbers, new categories, or alternative recommendations.

Fail-safe: if the Gemini API is unreachable or returns garbage, the function
returns a static fallback string so the user always gets *something*.
"""

from __future__ import annotations

import os
from typing import Any

from google import genai
from google.genai.errors import APIError

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MODEL_NAME = "gemini-2.0-flash"

FALLBACK_MESSAGE = "Logged — check back after your next entry for a suggestion."

_SYSTEM_PROMPT = """\
You are a friendly carbon footprint coach for an app called EcoTrack.
Your user is a busy young professional in an Indian city.

You will receive a JSON object with:
- "category": the area where they can improve (transport, diet, or electricity)
- "kg_co2_savings": the estimated daily CO2 savings in kg
- "friction_weight": how hard this change is for them (1 = easy, 5 = hard)
- "impact_score": savings divided by friction

You will also receive a persona_context JSON with onboarding details about
the user.

Your job:
1. Write exactly 2-3 sentences. Be warm, specific, and encouraging.
2. Reference ONLY the category and savings number you were given.
   Do NOT invent new numbers, percentages, or recommendations.
3. Keep the tone casual — like a supportive friend, not a lecture.
4. If the friction_weight is high (4-5), acknowledge the difficulty.
5. Do NOT use markdown formatting. Plain text only.
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


def generate_coach_message(
    selected: dict[str, Any], persona_context: dict[str, Any]
) -> str:
    """Generate a 2-3 sentence coaching nudge for the selected recommendation.

    Returns a plain-text message or a fallback string if the API fails.

    Args:
        selected (dict[str, Any]): The selected recommendation.
        persona_context (dict[str, Any]): The user's persona context.

    Returns:
        str: The generated coaching message.
    """
    if not selected:
        return FALLBACK_MESSAGE

    user_prompt = (
        f"Selected recommendation:\n{selected}\n\n"
        f"User persona context:\n{persona_context}\n\n"
        "Write your 2-3 sentence coaching message now."
    )

    try:
        client = _get_client()
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=[
                {
                    "role": "user",
                    "parts": [{"text": _SYSTEM_PROMPT + "\n\n" + user_prompt}],
                },
            ],  # type: ignore[arg-type]
        )

        if response.text is None:
            return FALLBACK_MESSAGE
        message = response.text.strip()

        # Basic sanity check: if the model returned something unusably short
        # or suspiciously long, fall back.
        if len(message) < 20 or len(message) > 1000:
            return FALLBACK_MESSAGE

        return message

    except (ValueError, APIError, EnvironmentError):
        return FALLBACK_MESSAGE
