"""Settings read from environment variables (.env locally).

Storage paths are config values so the project can move to S3 later.
"""

import json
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
# On AWS the keys live in Secrets Manager (never in the Lambda's environment): a JSON secret such as
# {"GROQ_API_KEY": "...", "GEMINI_API_KEY": "..."}, named by LLM_SECRET_NAME.
LLM_SECRET_NAME = os.getenv("LLM_SECRET_NAME", "")


def keys_from_secret(secret_string: str) -> dict[str, str]:
    """{"GROQ_API_KEY": ...} → {"groq": ...}; unknown entries are ignored."""
    values = json.loads(secret_string)
    return {p: values[f"{p.upper()}_API_KEY"] for p in PROVIDER_KEYS if values.get(f"{p.upper()}_API_KEY")}


if LLM_SECRET_NAME:
    import boto3  # only on AWS (in the API image); not needed locally

    secret = boto3.client("secretsmanager").get_secret_value(SecretId=LLM_SECRET_NAME)["SecretString"]
    PROVIDER_KEYS.update(keys_from_secret(secret))
# Identical requests are answered from disk, so reruns (evaluation, demos) cost nothing.
# Empty = no cache. On Lambda only /tmp is writable.
LLM_CACHE_DIR = os.getenv("LLM_CACHE_DIR", ".cache/llm")
