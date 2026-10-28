"""The one function that talks to the LLM, so the provider can be swapped in .env without touching the agent.

Groq and Gemini both offer an OpenAI-compatible chat API with tool calling, so one client serves both.
Responses are cached on disk (config.LLM_CACHE_DIR): rerunning the evaluation or a demo question is free.
"""

import hashlib
import json
import time
from pathlib import Path

import httpx

from api import config

# provider -> (OpenAI-compatible base URL, default model). Override the model with LLM_MODEL.
PROVIDERS = {
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"),
}
RETRIES = 3  # on rate limits (429) and server errors (5xx)


class LLMError(Exception):
    """The LLM could not be reached or returned something unusable."""


def model_name() -> str:
    return config.LLM_MODEL or PROVIDERS[config.LLM_PROVIDER][1]


def chat(messages: list[dict], tools: list[dict] | None = None) -> dict:
    """Send the conversation, return the assistant message: {"content": str | None, "tool_calls": [...]}."""
    if config.LLM_PROVIDER not in PROVIDERS:
        raise LLMError(f"Unknown LLM_PROVIDER {config.LLM_PROVIDER!r}, expected one of {sorted(PROVIDERS)}")
    if not config.LLM_API_KEY:
        raise LLMError("LLM_API_KEY is not set (see .env.example)")

    body = {"model": model_name(), "messages": messages, "temperature": 0}
    if tools:
        body["tools"] = tools

    cached = _cache_file(body)
    if cached and cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))

    message = _post(body)
    # Keep only what we send back to the API later (some models add extra fields, e.g. reasoning).
    message = {"content": message.get("content"), "tool_calls": message.get("tool_calls") or []}
    if cached:
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps(message), encoding="utf-8")
    return message


def _post(body: dict) -> dict:
    url = f"{PROVIDERS[config.LLM_PROVIDER][0]}/chat/completions"
    headers = {"Authorization": f"Bearer {config.LLM_API_KEY}"}
    for attempt in range(RETRIES + 1):
        try:
            response = httpx.post(url, json=body, headers=headers, timeout=60)
        except httpx.HTTPError as e:
            error = f"cannot reach the LLM: {e}"
        else:
            if response.status_code == 200:
                return response.json()["choices"][0]["message"]
            error = f"LLM returned HTTP {response.status_code}: {response.text[:300]}"
            if response.status_code != 429 and response.status_code < 500:
                break  # a bad request will not succeed on retry
        if attempt < RETRIES:
            time.sleep(2 ** attempt)  # 1, 2, 4 s
    raise LLMError(error)


def _cache_file(body: dict) -> Path | None:
    if not config.LLM_CACHE_DIR:
        return None
    key = hashlib.sha256(json.dumps([config.LLM_PROVIDER, body], sort_keys=True).encode()).hexdigest()
    return Path(config.LLM_CACHE_DIR) / f"{key}.json"
