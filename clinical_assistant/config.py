"""Runtime configuration (env-driven so the same code runs locally and on Agent Runtime)."""

from __future__ import annotations

import os

from dotenv import load_dotenv

# Load clinical_assistant/.env if present (adk web / adk run also do this).
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

MODEL_NAME = os.getenv("CLINICAL_AGENT_MODEL", "gemini-3.7-flash")
# gemini-3.7-flash is served on the "global" Vertex location; the Agent Runtime region
# (GOOGLE_CLOUD_LOCATION) can be regional (e.g. us-central1) at the same time.
MODEL_LOCATION = os.getenv("CLINICAL_AGENT_MODEL_LOCATION", "global")
PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT")
USE_VERTEX = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "TRUE").lower() in ("1", "true", "yes")
TEMPERATURE = float(os.getenv("CLINICAL_AGENT_TEMPERATURE", "0.0"))
_seed_raw = os.getenv("CLINICAL_AGENT_SEED", "42").strip().lower()
# Set CLINICAL_AGENT_SEED=none to disable seeding (useful to measure worst-case run-to-run variance).
SEED = None if _seed_raw in ("", "none", "null", "off") else int(_seed_raw)
# Gemini 3 thinking level: "low" keeps latency and variance down; "high" for harder reasoning.
THINKING_LEVEL = os.getenv("CLINICAL_AGENT_THINKING_LEVEL", "low")
APP_NAME = "clinical_assistant"
