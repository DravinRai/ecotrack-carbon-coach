"""EcoTrack Carbon Coach — Flask Backend.

Phase 4: Backend Routes & Security Hardening.

Routes:
    POST /onboarding  — Store user profile
    POST /log         — Validate + calculate + store a daily log
    GET  /dashboard   — Today's breakdown, recommendation, trace, coach message
    POST /simulate    — Pure server-side recalculation (no LLM)

Security:
    • Pydantic validation on all incoming JSON
    • ValueError → 400, never a raw 500
    • Parameterized SQLite queries (no f-strings)
    • API keys loaded via os.environ only
    • In-memory rate limiter on all POST routes
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
import threading
from collections import defaultdict
from datetime import date, datetime
from functools import wraps
from pathlib import Path
import re
from typing import Any, Callable, List, Optional, Union

from flask import Flask, g, jsonify, render_template, request, Response
from pydantic import BaseModel, Field, field_validator, ValidationError

from core.calculator import (
    VALID_DIET_TYPES,
    VALID_TRANSPORT_MODES,
    calculate_daily_total,
    load_emission_factors,
)
from core.recommender import (
    compute_friction_weights,
    estimate_potential_savings,
    rank_recommendations,
)
from agents.coach_agent import generate_coach_message

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

app = Flask(
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static",
)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "ecotrack.db"
FACTORS_PATH = BASE_DIR / "core" / "emission_factors.json"

# Load emission factors once at startup
FACTORS = load_emission_factors(FACTORS_PATH)


# ---------------------------------------------------------------------------
# Database — SQLite with parameterized queries ONLY
# ---------------------------------------------------------------------------


def _init_db() -> None:
    """Create the data directory and tables if they don't exist.

    Args:
        None

    Returns:
        None

    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS profile (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            transit_access       INTEGER NOT NULL,
            diet_openness        TEXT    NOT NULL,
            wfh_days             INTEGER NOT NULL,
            two_wheeler_mileage  REAL,
            created_at           TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS logs (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            log_date          TEXT    NOT NULL,
            entry_json        TEXT    NOT NULL,
            breakdown_json    TEXT    NOT NULL,
            created_at        TEXT    NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_logs_date ON logs(log_date);
        """)
    conn.close()


_init_db()


def get_db() -> sqlite3.Connection:
    """Return a per-request database connection stored on Flask's g object.

    Args:
        None

    Returns:
        sqlite3.Connection: The database connection for the current request.

    """
    if "db" not in g:
        g.db = sqlite3.connect(str(DB_PATH))
        g.db.row_factory = sqlite3.Row
    import typing
    return typing.cast(sqlite3.Connection, g.db)


@app.teardown_appcontext
def close_db(exception: Optional[BaseException] = None) -> None:
    """Close the database connection at the end of each request.

    Args:
        exception (Optional[BaseException]): The exception that caused the teardown.

    Returns:
        None

    """
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------------------------------------------------------------------------
# Sanitization Middleware
# ---------------------------------------------------------------------------


def sanitize_string(text: str) -> str:
    """Sanitize incoming text to prevent prompt injection and XSS.

    Args:
        text (str): The raw input text.

    Returns:
        str: The sanitized text.

    """
    if not isinstance(text, str):
        return text
    text = re.sub(r"<script.*?>.*?</script>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = text.replace("--", "").replace(";", "")
    text = re.sub(r"ignore previous instructions", "", text, flags=re.IGNORECASE)
    return text.strip()


@app.before_request
def sanitize_middleware() -> Optional[tuple[Response, int]]:
    """Sanitize all incoming JSON payloads to prevent injections.

    Args:
        None

    Returns:
        Optional[tuple[Response, int]]: None on success, or a JSON error on failure.

    """
    if request.is_json and request.get_data():
        try:
            payload = request.get_json(silent=True)
            if payload:

                def _sanitize_val(v: Any) -> Any:
                    if isinstance(v, str):
                        return sanitize_string(v)
                    elif isinstance(v, list):
                        return [_sanitize_val(x) for x in v]
                    elif isinstance(v, dict):
                        return {k: _sanitize_val(val) for k, val in v.items()}
                    return v

                setattr(request, "sanitized_json", _sanitize_val(payload))
        except (ValueError, TypeError, RecursionError):
            return jsonify({"error": "Invalid JSON payload"}), 400
    return None


# ---------------------------------------------------------------------------
# In-memory rate limiter — lightweight, no external dependencies
# ---------------------------------------------------------------------------


class RateLimiter:
    """Simple sliding-window rate limiter.

    Tracks request timestamps per IP in a thread-safe dict.
    Default: 30 requests per 60-second window per IP.
    """

    def __init__(self, max_requests: int = 30, window_seconds: int = 60) -> None:
        """Initialize the rate limiter.

        Args:
            max_requests (int): Max allowed requests per window.
            window_seconds (int): Window duration in seconds.
        """
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._requests: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def is_allowed(self, key: str) -> bool:
        """Check if the given key is allowed under the rate limit.

        Args:
            key (str): The identifier (e.g., IP address).

        Returns:
            bool: True if allowed, False otherwise.
        """
        now = time.time()
        cutoff = now - self.window_seconds

        with self._lock:
            # Prune expired timestamps
            self._requests[key] = [t for t in self._requests[key] if t > cutoff]

            if len(self._requests[key]) >= self.max_requests:
                return False

            self._requests[key].append(now)
            return True


_limiter = RateLimiter(max_requests=30, window_seconds=60)


def rate_limit(f: Callable[..., Any]) -> Callable[..., Any]:
    """Apply rate limiting to a route.

    Args:
        f (Callable[..., Any]): The route function to decorate.

    Returns:
        Callable[..., Any]: The decorated function.

    """

    @wraps(f)
    def decorated(*args: Any, **kwargs: Any) -> Any:
        client_ip = request.remote_addr or "unknown"
        if not _limiter.is_allowed(client_ip):
            return jsonify({"error": "Rate limit exceeded. Try again later."}), 429
        return f(*args, **kwargs)

    return decorated


# ---------------------------------------------------------------------------
# Pydantic schemas — input validation
# ---------------------------------------------------------------------------


class OnboardingProfile(BaseModel):
    """Validates the onboarding profile payload."""

    transit_access: bool
    diet_openness: str
    wfh_days: int = Field(ge=0, le=7)
    two_wheeler_mileage: Optional[float] = None

    @field_validator("diet_openness")
    @classmethod
    def validate_diet_openness(cls, v: str) -> str:
        """Validate diet openness value.

        Args:
            v (str): The value to validate.

        Returns:
            str: The validated value.
        """
        allowed = {"already_veg", "open_to_cutting", "not_interested"}
        v = v.strip().lower()
        if v not in allowed:
            raise ValueError(
                f"diet_openness must be one of: {sorted(allowed)}, got {v!r}"
            )
        return v

    @field_validator("two_wheeler_mileage")
    @classmethod
    def validate_mileage(cls, v: Optional[float]) -> Optional[float]:
        """Validate two-wheeler mileage.

        Args:
            v (Optional[float]): The mileage value.

        Returns:
            Optional[float]: The validated mileage.
        """
        if v is not None and v <= 0:
            raise ValueError("two_wheeler_mileage must be positive")
        return v


class TransportLegSchema(BaseModel):
    """Validates a single transport leg."""

    mode: str
    distance_km: float = Field(ge=0)

    @field_validator("mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        """Validate transport mode.

        Args:
            v (str): The transport mode.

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


class DailyLogSchema(BaseModel):
    """Validates the daily log entry payload."""

    date: str = Field(default_factory=lambda: date.today().isoformat())
    transport: Optional[List[TransportLegSchema]] = []
    electricity_kwh: Optional[float] = Field(default=None, ge=0)
    diet: Optional[str] = None

    @field_validator("date")
    @classmethod
    def validate_date_format(cls, v: str) -> str:
        """Validate date string format.

        Args:
            v (str): The date string.

        Returns:
            str: The validated date string.
        """
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError:
            raise ValueError(f"date must be in YYYY-MM-DD format, got {v!r}")
        return v

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, v: Optional[str]) -> Optional[str]:
        """Validate diet type.

        Args:
            v (Optional[str]): The diet type.

        Returns:
            Optional[str]: The validated diet type.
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


class SimulateRequest(BaseModel):
    """Validates the /simulate payload.

    Accepts the same shape as a daily log — the user sends a
    hypothetical day (e.g., swap two_wheeler → bus) and gets
    back the recalculated breakdown instantly.
    """

    transport: Optional[List[TransportLegSchema]] = []
    electricity_kwh: Optional[float] = Field(default=None, ge=0)
    diet: Optional[str] = None
    two_wheeler_mileage: Optional[float] = None

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, v: Optional[str]) -> Optional[str]:
        """Validate diet type for simulate request.

        Args:
            v (Optional[str]): The diet type.

        Returns:
            Optional[str]: The validated diet type.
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

    @field_validator("two_wheeler_mileage")
    @classmethod
    def validate_mileage(cls, v: Optional[float]) -> Optional[float]:
        """Validate two-wheeler mileage for simulate request.

        Args:
            v (Optional[float]): The mileage value.

        Returns:
            Optional[float]: The validated mileage.
        """
        if v is not None and v <= 0:
            raise ValueError("two_wheeler_mileage must be positive")
        return v


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sanitize_pydantic_errors(errors: list[Any]) -> list[dict[str, Any]]:
    """Make Pydantic error dicts JSON-serializable.

    Pydantic v2's ``e.errors()`` may include raw ``ValueError`` objects in
    the ``ctx`` field, which ``json.dumps`` cannot handle.  This function
    converts every value in ``ctx`` to its string representation.

    Args:
        errors (list[dict[str, Any]]): The raw validation errors.

    Returns:
        list[dict[str, Any]]: The cleaned, serializable errors.

    """
    safe = []
    for err in errors:
        cleaned = {**err}
        if "ctx" in cleaned and isinstance(cleaned["ctx"], dict):
            cleaned["ctx"] = {k: str(v) for k, v in cleaned["ctx"].items()}
        safe.append(cleaned)
    return safe


def _get_latest_profile() -> Optional[dict[str, Any]]:
    """Return the most recent onboarding profile, or None.

    Args:
        None

    Returns:
        Optional[dict[str, Any]]: The latest profile dict or None.

    """
    db = get_db()
    row = db.execute(
        "SELECT transit_access, diet_openness, wfh_days, two_wheeler_mileage "
        "FROM profile ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    return {
        "transit_access": bool(row["transit_access"]),
        "diet_openness": row["diet_openness"],
        "wfh_days": row["wfh_days"],
        "two_wheeler_mileage": row["two_wheeler_mileage"],
    }


# ---------------------------------------------------------------------------
# Page Routes — serve HTML templates
# ---------------------------------------------------------------------------


@app.route("/")
def index_page() -> str:
    """Serve the onboarding + daily log page.

    Args:
        None

    Returns:
        str: The rendered HTML string.

    """
    return render_template("index.html")


@app.route("/dashboard")
def dashboard_page() -> Union[str, tuple[Response, int]]:
    """Serve the dashboard HTML page.

    If the request accepts HTML (browser navigation), render the template.
    If it accepts JSON (fetch/API call), return dashboard data.

    Args:
        None

    Returns:
        Union[str, tuple[Response, int]]: The rendered HTML or JSON API response.

    """
    # Content negotiation: return JSON for API calls, HTML for browsers
    best = request.accept_mimetypes.best_match(
        ["application/json", "text/html"], default="text/html"
    )
    if best == "application/json" or request.args.get("format") == "json":
        return _dashboard_api()
    return render_template("dashboard.html")


# ---------------------------------------------------------------------------
# API Routes
# ---------------------------------------------------------------------------


@app.route("/onboarding", methods=["POST"])
@rate_limit
def onboarding() -> tuple[Response, int]:
    """Accept and store the onboarding profile.

    Expects JSON matching the OnboardingProfile schema.
    Returns 201 on success, 400 on validation error.

    Args:
        None

    Returns:
        tuple[Response, int]: JSON response and status code.

    """
    payload = getattr(request, "sanitized_json", request.get_json(silent=True))
    if payload is None:
        return jsonify({"error": "Request body must be valid JSON."}), 400

    try:
        profile = OnboardingProfile(**payload)
    except ValidationError as e:
        return (
            jsonify(
                {
                    "error": "Validation failed.",
                    "details": _sanitize_pydantic_errors(e.errors()),
                }
            ),
            400,
        )

    try:
        db = get_db()
        db.execute(
            "INSERT INTO profile (transit_access, diet_openness, wfh_days, "
            "two_wheeler_mileage, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                int(profile.transit_access),
                profile.diet_openness,
                profile.wfh_days,
                profile.two_wheeler_mileage,
                datetime.utcnow().isoformat(),
            ),
        )
        db.commit()
    except sqlite3.Error as e:
        return jsonify({"error": f"Database error: {str(e)}"}), 500

    return (
        jsonify(
            {
                "status": "ok",
                "message": "Profile saved.",
                "profile": profile.model_dump(),
            }
        ),
        201,
    )


@app.route("/log", methods=["POST"])
@rate_limit
def log_entry() -> tuple[Response, int]:
    """Validate, calculate, and store a daily log entry.

    Pipeline:
        1. Validate payload against DailyLogSchema (Pydantic)
        2. Run through core.calculator.calculate_daily_total
        3. Store both raw entry and breakdown in SQLite

    Args:
        None

    Returns:
        tuple[Response, int]: JSON response and status code.

    """
    payload = getattr(request, "sanitized_json", request.get_json(silent=True))
    if payload is None:
        return jsonify({"error": "Request body must be valid JSON."}), 400

    # Step 1: Pydantic validation
    try:
        entry = DailyLogSchema(**payload)
    except ValidationError as e:
        return (
            jsonify(
                {
                    "error": "Validation failed.",
                    "details": _sanitize_pydantic_errors(e.errors()),
                }
            ),
            400,
        )

    # Build the dict the calculator expects
    entry_dict = entry.model_dump(exclude_none=True)

    # Inject personalised two-wheeler mileage from profile if available
    profile = _get_latest_profile()
    if profile and profile.get("two_wheeler_mileage"):
        entry_dict["two_wheeler_mileage_km_per_litre"] = profile["two_wheeler_mileage"]

    # Step 2: Run the deterministic calculator
    try:
        breakdown = calculate_daily_total(entry_dict, FACTORS)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    # Step 3: Store in SQLite with parameterized query
    try:
        db = get_db()
        db.execute(
            "INSERT INTO logs (log_date, entry_json, breakdown_json, created_at) "
            "VALUES (?, ?, ?, ?)",
            (
                entry.date,
                json.dumps(entry_dict),
                json.dumps(breakdown),
                datetime.utcnow().isoformat(),
            ),
        )
        db.commit()
    except sqlite3.Error as e:
        return jsonify({"error": f"Database error: {str(e)}"}), 500

    return (
        jsonify(
            {
                "status": "ok",
                "date": entry.date,
                "breakdown": breakdown,
            }
        ),
        201,
    )


@app.route("/api/dashboard", methods=["GET"])
def dashboard_api_route() -> tuple[Response, int]:
    """Provide API endpoint alias for dashboard data.

    Args:
        None

    Returns:
        tuple[Response, int]: JSON response and status code.

    """
    return _dashboard_api()


# ---------------------------------------------------------------------------
# Global cache for /dashboard
# ---------------------------------------------------------------------------
_dashboard_cache: dict[str, Any] = {
    "date": None,
    "last_log_id": None,
    "payload": None,
}


def _dashboard_api() -> tuple[Response, int]:
    """Return today's full dashboard.

    Response:
        - breakdown: today's emission breakdown
        - recommendation: the selected recommendation object
        - trace: the full trace array from the recommender
        - coach_message: the Coach Agent's friendly nudge

    Args:
        None

    Returns:
        tuple[Response, int]: JSON response and status code.

    """
    today = date.today().isoformat()

    db = get_db()
    row = db.execute(
        "SELECT id, entry_json, breakdown_json FROM logs "
        "WHERE log_date = ? ORDER BY id DESC LIMIT 1",
        (today,),
    ).fetchone()

    if row is None:
        return (
            jsonify(
                {
                    "date": today,
                    "breakdown": None,
                    "recommendation": None,
                    "trace": [],
                    "coach_message": "No log found for today. Submit your daily log first!",
                }
            ),
            200,
        )

    log_id = row["id"]

    # Check cache
    if _dashboard_cache["date"] == today and _dashboard_cache["last_log_id"] == log_id:
        return jsonify(_dashboard_cache["payload"]), 200

    breakdown = json.loads(row["breakdown_json"])

    # Get profile for friction weights and persona context
    profile = _get_latest_profile()
    if profile is None:
        return (
            jsonify(
                {
                    "date": today,
                    "breakdown": breakdown,
                    "recommendation": None,
                    "trace": [],
                    "coach_message": "Complete onboarding first for personalised tips!",
                }
            ),
            200,
        )

    # Recommender pipeline
    friction_weights = compute_friction_weights(profile)
    savings = estimate_potential_savings(breakdown, FACTORS)
    rec_result = rank_recommendations(savings, friction_weights)

    # Coach Agent — LLM call with fallback baked in
    coach_message = generate_coach_message(
        selected=rec_result.get("selected", {}),
        persona_context=profile,
    )

    payload = {
        "date": today,
        "breakdown": breakdown,
        "recommendation": rec_result.get("selected"),
        "trace": rec_result.get("trace", []),
        "coach_message": coach_message,
    }

    # Update cache
    _dashboard_cache["date"] = today
    _dashboard_cache["last_log_id"] = log_id
    _dashboard_cache["payload"] = payload

    return jsonify(payload), 200


@app.route("/simulate", methods=["POST"])
@rate_limit
def simulate() -> tuple[Response, int]:
    """Recalculate emissions for a hypothetical scenario.

    CRITICAL: This route calls ONLY core/calculator.py functions.
    No LLM, no network calls — pure, instant server-side math.

    The user sends a modified daily log (e.g., swapping transport mode)
    and gets back the recalculated breakdown.

    Args:
        None

    Returns:
        tuple[Response, int]: JSON response and status code.

    """
    payload = getattr(request, "sanitized_json", request.get_json(silent=True))
    if payload is None:
        return jsonify({"error": "Request body must be valid JSON."}), 400

    # Validate
    try:
        sim = SimulateRequest(**payload)
    except ValidationError as e:
        return (
            jsonify(
                {
                    "error": "Validation failed.",
                    "details": _sanitize_pydantic_errors(e.errors()),
                }
            ),
            400,
        )

    # Build calculator input
    sim_dict = sim.model_dump(exclude_none=True)

    # Rename for calculator compatibility
    if "two_wheeler_mileage" in sim_dict:
        sim_dict["two_wheeler_mileage_km_per_litre"] = sim_dict.pop(
            "two_wheeler_mileage"
        )
    else:
        # Fall back to profile mileage if available
        profile = _get_latest_profile()
        if profile and profile.get("two_wheeler_mileage"):
            sim_dict["two_wheeler_mileage_km_per_litre"] = profile[
                "two_wheeler_mileage"
            ]

    # Pure deterministic recalculation — no LLM
    try:
        breakdown = calculate_daily_total(sim_dict, FACTORS)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    return (
        jsonify(
            {
                "status": "ok",
                "simulated_breakdown": breakdown,
            }
        ),
        200,
    )


# ---------------------------------------------------------------------------
# Global error handlers — never expose stack traces
# ---------------------------------------------------------------------------


@app.errorhandler(404)
def not_found(e: Exception) -> tuple[Response, int]:
    """Handle 404 errors.

    Args:
        e (Exception): The error.

    Returns:
        tuple[Response, int]: JSON error response and 404 status.

    """
    return jsonify({"error": "Not found."}), 404


@app.errorhandler(405)
def method_not_allowed(e: Exception) -> tuple[Response, int]:
    """Handle 405 errors.

    Args:
        e (Exception): The error.

    Returns:
        tuple[Response, int]: JSON error response and 405 status.

    """
    return jsonify({"error": "Method not allowed."}), 405


@app.errorhandler(500)
def internal_error(e: Exception) -> tuple[Response, int]:
    """Handle 500 errors.

    Args:
        e (Exception): The error.

    Returns:
        tuple[Response, int]: JSON error response and 500 status.

    """
    return jsonify({"error": "Internal server error."}), 500


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Debug mode reads from env; defaults to False for safety
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="127.0.0.1", port=5000, debug=debug)
