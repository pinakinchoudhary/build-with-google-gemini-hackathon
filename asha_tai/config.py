"""Runtime settings, all from environment variables (see .env.example)."""
from __future__ import annotations

import os


def _env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


# ASHA_PROJECT_ID wins: Agent Runtime sets GOOGLE_CLOUD_PROJECT itself (to the project number).
PROJECT = _env("ASHA_PROJECT_ID") or _env("GOOGLE_CLOUD_PROJECT", "")
LOCATION = _env("GOOGLE_CLOUD_LOCATION", "asia-south1")
BQ_DATASET = _env("BQ_DATASET", "asha_tai")
BQ_LOCATION = _env("BQ_LOCATION", "asia-south1")
BQ_MAX_BYTES_BILLED = int(_env("BQ_MAX_BYTES_BILLED", str(50 * 1024 * 1024)))  # 50 MB per query
BQ_MIRROR = _env("BQ_MIRROR", "1") == "1"

LIVE_MODEL = _env("LIVE_MODEL", "gemini-3.8-live")
TEXT_MODEL = _env("TEXT_MODEL", "gemini-3.5-flash")
EMBED_MODEL = _env("EMBED_MODEL", "gemini-embedding-001")
VOICE_NAME = _env("VOICE_NAME", "Kore")

ACCESS_CODE = _env("ACCESS_CODE", "")
SPEND_CAP_USD = float(_env("SPEND_CAP_USD", "40"))
MAX_SESSION_SECONDS = int(_env("MAX_SESSION_SECONDS", "240"))
SILENCE_TIMEOUT_SECONDS = int(_env("SILENCE_TIMEOUT_SECONDS", "30"))
AWAITING_APPROVAL_SILENCE_SECONDS = int(_env("AWAITING_APPROVAL_SILENCE_SECONDS", "120"))
MAX_CONCURRENT_SESSIONS = int(_env("MAX_CONCURRENT_SESSIONS", "2"))
MAX_SESSIONS_PER_DAY = int(_env("MAX_SESSIONS_PER_DAY", "60"))
# Separate concurrency/daily counters per environment (dev/eval must not use up the public demo's quota).
LIMITS_DOC = _env("LIMITS_DOC", "limits")

# USD per 1M tokens (brief section 7; matches the Gemini 3.8 Live price list).
RATES = {
    "audio_in": 3.00,
    "audio_out": 12.00,
    "text_in": 0.75,
    "text_out": 4.50,
}

TZ = _env("APP_TZ", "Asia/Kolkata")

DISCLAIMER = (
    "Prototype for demonstration with synthetic data. "
    "Decision support for trained health workers; not a diagnostic device."
)
