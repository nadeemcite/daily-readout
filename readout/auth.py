"""Edition-link token plumbing (P2). Enforcement is switched on in P3 (config auth.enforce).

The token lives in Secret Manager as `readout_edition_token` (env READOUT_EDITION_TOKEN overrides).
It is never logged or printed; only its sha256 is stored with each edition (link_token_hash).
"""

from __future__ import annotations

import hashlib
import hmac
from functools import lru_cache

from .config import load_config


@lru_cache(maxsize=1)
def edition_token() -> str | None:
    from .secrets import get_secret

    try:
        tok = get_secret("edition_token", required=False)
    except Exception:  # noqa: BLE001 - GSM unreachable: behave as "not configured"
        return None
    return str(tok) if tok else None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def check_token(given: str | None, expected: str | None = None) -> bool:
    expected = edition_token() if expected is None else expected
    if not expected or not given:
        return False
    return hmac.compare_digest(given.encode(), expected.encode())


def enforced() -> bool:
    return bool((load_config().get("auth") or {}).get("enforce", False))


def request_token(headers: dict[str, str] | object, query: dict[str, str] | object) -> str | None:
    """Token from `?t=`, the `X-Readout-Token` header, or the `readout_t` cookie value (caller passes it)."""
    q = getattr(query, "get", lambda *_: None)("t")
    h = getattr(headers, "get", lambda *_: None)("x-readout-token")
    return q or h


def allowed(token: str | None) -> bool:
    """P2: always True unless auth.enforce is on (P3)."""
    return True if not enforced() else check_token(token)
