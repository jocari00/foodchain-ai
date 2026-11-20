"""Where the watchlist login lives: the Cognito user pool, app client and hosted-login domain (#100, course session 04).

On AWS, infra/stacks/app_stack.py writes them to the Secrets Manager secret named by AUTH_CONFIG_SECRET, as JSON
{"userPoolId", "clientId", "domain", "region"}. They aren't secret, but environment variables can't be used: the app
client's callback URL needs the web's URL, the web needs the API's URL, and the API would then need the client id,
which is a CloudFormation dependency cycle. Locally, set COGNITO_USER_POOL_ID / COGNITO_APP_CLIENT_ID / COGNITO_DOMAIN
instead. With neither, get() is None and the watchlist answers 503.
"""

import json
import os
import threading

_lock = threading.Lock()
_cache: dict | None = None
_loaded = False


def _from_env() -> dict | None:
    pool, client = os.getenv("COGNITO_USER_POOL_ID"), os.getenv("COGNITO_APP_CLIENT_ID")
    if not (pool and client):
        return None
    return {"userPoolId": pool, "clientId": client, "domain": os.getenv("COGNITO_DOMAIN", ""),
            "region": os.getenv("COGNITO_REGION", "us-east-1")}


def _from_secret(name: str) -> dict | None:
    import boto3  # in the API image; only needed on AWS

    values = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=name)["SecretString"])
    return {"userPoolId": values["userPoolId"], "clientId": values["clientId"], "domain": values.get("domain", ""),
            "region": values.get("region", "us-east-1")}


def get() -> dict | None:
    """{"userPoolId", "clientId", "domain", "region", "issuer"} or None when login is not configured. Read once."""
    global _cache, _loaded
    with _lock:
        if not _loaded:
            name = os.getenv("AUTH_CONFIG_SECRET")
            try:
                config = _from_env() or (_from_secret(name) if name else None)
            except Exception as e:  # noqa: BLE001 (missing/denied secret: hide the login instead of failing pages)
                print(f"auth config unavailable, login disabled: {e}", flush=True)
                config = None
            if config:
                config["issuer"] = f"https://cognito-idp.{config['region']}.amazonaws.com/{config['userPoolId']}"
            _cache, _loaded = config, True
        return _cache


def public() -> dict:
    """What the web needs to send people to the hosted login page (no secrets)."""
    config = get()
    if not config:
        return {"enabled": False}
    return {"enabled": True, "domain": config["domain"], "clientId": config["clientId"], "region": config["region"]}


def reset():
    """Tests: forget the cached configuration."""
    global _cache, _loaded
    with _lock:
        _cache, _loaded = None, False
