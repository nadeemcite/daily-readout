"""Edition-link auth (P3).

The token lives in Secret Manager as `readout_edition_token` (env READOUT_EDITION_TOKEN overrides)
and is read at runtime. It is never logged, printed or stored; editions keep only its sha256.

Flow: Nadeem opens https://read.devnadeem.com/e/<date>/?t=<token> once (the Todoist task carries that
link). The server checks the token (constant time), sets an HttpOnly, Secure, SameSite=Lax cookie
holding an HMAC derived from the token (not the token itself), and 303-redirects to the clean URL,
so the token does not stay in the address bar or history. Rotating the secret invalidates every
cookie. Scripts may send the token in an `X-Readout-Token` header instead.
"""

from __future__ import annotations

import hashlib
import hmac
from functools import lru_cache
from typing import Any

from .config import load_config

COOKIE_CONTEXT = b"readout-cookie-v1"


@lru_cache(maxsize=1)
def edition_token() -> str | None:
    from .secrets import get_secret

    try:
        tok = get_secret("edition_token", required=False)
    except Exception:  # noqa: BLE001 - GSM unreachable: behave as "not configured" (fails closed)
        return None
    return str(tok) if tok else None


def settings() -> dict[str, Any]:
    return load_config().get("auth") or {}


def enforced() -> bool:
    return bool(settings().get("enforce", False))


def cookie_name() -> str:
    return str(settings().get("cookie_name", "readout_auth"))


def cookie_max_age() -> int:
    return int(settings().get("cookie_days", 180)) * 86400


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _eq(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode(), b.encode())


def check_token(given: str | None, expected: str | None = None) -> bool:
    return _eq(given, edition_token() if expected is None else expected)


def cookie_value(expected: str | None = None) -> str | None:
    tok = edition_token() if expected is None else expected
    return hmac.new(tok.encode(), COOKIE_CONTEXT, hashlib.sha256).hexdigest() if tok else None


def check_cookie(given: str | None, expected: str | None = None) -> bool:
    return _eq(given, cookie_value(expected))


def request_token(headers: Any, query: Any) -> str | None:
    """Token from `?t=` or the `X-Readout-Token` header."""
    return query.get("t") or headers.get("x-readout-token")


def authenticated(headers: Any, query: Any, cookies: Any) -> bool:
    """True if auth is off, or the request carries a valid token or auth cookie. Fails closed when the
    token is not configured."""
    if not enforced():
        return True
    return check_cookie(cookies.get(cookie_name())) or check_token(request_token(headers, query))


# Public paths (no personal content): health check, static CSS/JS/fonts.
PUBLIC_PREFIXES = ("/assets/",)
PUBLIC_PATHS = {"/healthz", "/favicon.ico", "/robots.txt"}


def is_public(path: str) -> bool:
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)
