from api import config


def test_keys_from_secret_maps_known_providers_only():
    secret = '{"GROQ_API_KEY": "g", "GEMINI_API_KEY": "m", "OTHER": "x"}'
    assert config.keys_from_secret(secret) == {"groq": "g", "gemini": "m"}


def test_keys_from_secret_skips_empty_values():
    assert config.keys_from_secret('{"GROQ_API_KEY": "g", "GEMINI_API_KEY": ""}') == {"groq": "g"}
