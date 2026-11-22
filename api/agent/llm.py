"""The one function that talks to the LLM, so the provider can be swapped in .env without touching the agent.

Groq and Gemini both offer an OpenAI-compatible chat API with tool calling, so one client serves both.
If the main provider fails (e.g. its free tier's per-minute limit), the same request goes to the fallback provider
(LLM_FALLBACK_PROVIDER), if one is configured with a key.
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
    # gemini-2.5-flash is closed to new accounts (checked 28 Oct 2026); 3.5 Flash-Lite is on the free tier.
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.5-flash-lite"),
}
# Retries on rate limits (429) and server errors (5xx). The API keeps waits short so a request never hangs;
# batch scripts (e.g. models/linker/llm_label.py) raise both to ride out per-minute token limits.
RETRIES = 3
MAX_WAIT_S = 10


class LLMError(Exception):
    """The LLM could not be reached or returned something unusable."""


def model_name() -> str:
    return config.LLM_MODEL or PROVIDERS[config.LLM_PROVIDER][1]


def api_key(provider: str) -> str:
    return config.PROVIDER_KEYS.get(provider) or (config.LLM_API_KEY if provider == config.LLM_PROVIDER else "")


def targets() -> list[tuple[str, str]]:
    """(provider, model) to try in order: the main one, then the fallback if it has a key."""
    if config.LLM_PROVIDER not in PROVIDERS:
        raise LLMError(f"Unknown LLM_PROVIDER {config.LLM_PROVIDER!r}, expected one of {sorted(PROVIDERS)}")
    if not api_key(config.LLM_PROVIDER):
        raise LLMError("LLM_API_KEY is not set (see .env.example)")
    found = [(config.LLM_PROVIDER, model_name())]
    backup = config.LLM_FALLBACK_PROVIDER
    if backup in PROVIDERS and backup != config.LLM_PROVIDER and api_key(backup):
        found.append((backup, config.LLM_FALLBACK_MODEL or PROVIDERS[backup][1]))
    return found


def chat(messages: list[dict], tools: list[dict] | None = None) -> dict:
    """Send the conversation, return the assistant message: {"content", "tool_calls", "model"}."""
    errors = []
    for provider, model in targets():
        body = {"model": model, "messages": messages, "temperature": 0}
        if tools:
            body["tools"] = tools
        cached = _cache_file(provider, body)
        if cached and cached.exists():
            return json.loads(cached.read_text(encoding="utf-8"))
        try:
            message = _post(provider, body)
        except LLMError as e:
            errors.append(f"{provider}: {e}")
            continue
        # Keep only what we send back to the API later (some models add extra fields, e.g. reasoning).
        message = {"content": message.get("content"), "tool_calls": message.get("tool_calls") or [], "model": model}
        if cached:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(message), encoding="utf-8")
        return message
    raise LLMError(" | ".join(errors))


def _post(provider: str, body: dict) -> dict:
    url = f"{PROVIDERS[provider][0]}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key(provider)}"}
    for attempt in range(RETRIES + 1):
        response = None
        try:
            response = httpx.post(url, json=body, headers=headers, timeout=60)
        except httpx.HTTPError as e:
            error = f"cannot reach the LLM: {e}"
        else:
            if response.status_code == 200:
                return response.json()["choices"][0]["message"]
            error = f"LLM returned HTTP {response.status_code}: {response.text[:300]}"
            # A bad request won't succeed on retry, except Groq's "tool_use_failed": the model wrote a malformed tool
            # call (e.g. "search_products<|channel|>commentary"); sampling again usually works (QA2-5).
            glitch = response.status_code == 400 and "tool_use_failed" in response.text
            if response.status_code != 429 and response.status_code < 500 and not glitch:
                break
        if attempt < RETRIES:
            time.sleep(_wait(response, attempt))
    raise LLMError(error)


def _wait(response, attempt: int) -> float:
    """Seconds before the next try: the provider's Retry-After if it sends one, else 1, 2, 4... (capped)."""
    try:
        wait = float(response.headers["retry-after"])
    except (AttributeError, KeyError, ValueError):  # no response (network error) or no usable header
        wait = 2 ** attempt
    return min(wait + 0.5, MAX_WAIT_S)


def _cache_file(provider: str, body: dict) -> Path | None:
    if not config.LLM_CACHE_DIR:
        return None
    key = hashlib.sha256(json.dumps([provider, body], sort_keys=True).encode()).hexdigest()
    return Path(config.LLM_CACHE_DIR) / f"{key}.json"
