"""Who is calling: the Cognito ID token from the watchlist login (#100, course session 04: OAuth2 + JWT).

The web sends `Authorization: Bearer <ID token>` (RS256 JWT from the hosted login, Jordi's #102). We accept it only if:
- its signature matches one of the user pool's public keys (JWKS, fetched once and cached; refetched once if the
  token names a key we don't have, e.g. after Cognito rotates its keys, at most once a minute);
- `iss` is the pool, `aud` is our app client, `token_use` is "id", it has not expired, and `email_verified` is true.
The caller is the token's `email` (lower case). Anything else answers 401 with `WWW-Authenticate: Bearer`.
If the login is not configured (auth_config.get() is None, e.g. locally), the protected endpoints answer 503.
"""

import json
import threading
import time
import urllib.request

import jwt
from fastapi import Header, HTTPException

from api import auth_config

_lock = threading.Lock()
_keys: dict[str, object] = {}  # kid -> public key, per issuer
_keys_issuer: str | None = None
_last_fetch: float | None = None
REFETCH_EVERY_S = 60  # tokens with an unknown kid can't make us call Cognito more than once a minute
_now = time.monotonic  # tests replace this


def fetch_jwks(url: str) -> dict:
    """The pool's public keys. Tests replace this with a fake."""
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.loads(response.read())


def _key(issuer: str, kid: str | None):
    global _keys_issuer, _last_fetch
    with _lock:
        if _keys_issuer != issuer:
            _keys.clear()
            _keys_issuer, _last_fetch = issuer, None
        # First call, or a kid we don't know (Cognito rotated its keys): refetch, but at most once a minute, so
        # requests with made-up kids can't turn our API into a stream of calls to Cognito (review on #105).
        if kid not in _keys and (_last_fetch is None or _now() - _last_fetch >= REFETCH_EVERY_S):
            _last_fetch = _now()
            for jwk in fetch_jwks(f"{issuer}/.well-known/jwks.json").get("keys", []):
                _keys[jwk["kid"]] = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(jwk))
        return _keys.get(kid)


def reset():
    """Tests: forget the cached keys."""
    global _keys_issuer, _last_fetch
    with _lock:
        _keys.clear()
        _keys_issuer, _last_fetch = None, None


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail,
                         headers={"WWW-Authenticate": 'Bearer realm="foodchain", error="invalid_token"'})


def verify(token: str, config: dict) -> str:
    """The verified e-mail in a Cognito ID token, or a 401."""
    try:
        kid = jwt.get_unverified_header(token).get("kid")
    except jwt.PyJWTError:
        raise _unauthorized("Malformed token")
    key = _key(config["issuer"], kid)
    if key is None:
        raise _unauthorized("Token signed with an unknown key")
    try:
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=config["clientId"], issuer=config["issuer"],
                            options={"require": ["exp", "iss", "aud", "token_use"]})
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Token expired: log in again")
    except jwt.PyJWTError as e:
        raise _unauthorized(f"Invalid token: {e}")
    if claims.get("token_use") != "id":
        raise _unauthorized("An ID token is required (not an access token)")
    if str(claims.get("email_verified")).lower() != "true" or not claims.get("email"):
        raise _unauthorized("The account's e-mail is not verified")
    return str(claims["email"]).strip().lower()


def current_email(authorization: str | None = Header(default=None)) -> str:
    """FastAPI dependency: the signed-in user's e-mail."""
    config = auth_config.get()
    if not config:
        raise HTTPException(status_code=503, detail="Login is not configured on this server")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Log in to manage your price alerts",
                            headers={"WWW-Authenticate": 'Bearer realm="foodchain"'})
    return verify(authorization.split(" ", 1)[1].strip(), config)
