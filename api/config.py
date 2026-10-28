"""Settings read from environment variables (.env locally).

Storage paths are config values so the project can move to S3 later.
"""

import os

from dotenv import load_dotenv

load_dotenv()

DATA_DIR = os.getenv("DATA_DIR", "./data")
MODELS_DIR = os.getenv("MODELS_DIR", "./models")

# Comma-separated list of front-end origins allowed to call the API.
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")

# LLM for the agent (C10): an OpenAI-compatible chat API. `groq` or `gemini` (free tiers).
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")  # empty = the provider's default (api/agent/llm.py)
# Optional backup provider, used only when the main one fails (rate limit, outage). E.g. gemini.
LLM_FALLBACK_PROVIDER = os.getenv("LLM_FALLBACK_PROVIDER", "")
LLM_FALLBACK_MODEL = os.getenv("LLM_FALLBACK_MODEL", "")
# One key per provider. LLM_API_KEY still works as the main provider's key.
PROVIDER_KEYS = {"groq": os.getenv("GROQ_API_KEY", ""), "gemini": os.getenv("GEMINI_API_KEY", "")}
# Identical requests are answered from disk, so reruns (evaluation, demos) cost nothing.
# Empty = no cache. On Lambda only /tmp is writable.
LLM_CACHE_DIR = os.getenv("LLM_CACHE_DIR", ".cache/llm")
