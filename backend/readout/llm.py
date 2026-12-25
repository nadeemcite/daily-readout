"""Ollama Cloud chat client for strict-JSON content.

- Key: secret `ollama_api_key` (env READOUT_OLLAMA_API_KEY / .env, else Secret Manager). Never logged.
- think:false, capped output (num_predict), temperature per call, JSON-schema constrained `format`.
- Response cache in data/llm-cache/ (same model + messages + options -> no new call).
- Every call (cached or not) is logged with tokens + estimated cost to data/logs/llm.jsonl and,
  when a Store is given, to the llm_calls table. Prompts/outputs are never logged.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable

from . import ROOT
from .config import load_config

CACHE_DIR = ROOT / "data" / "llm-cache"
LOG_FILE = ROOT / "data" / "logs" / "llm.jsonl"

Transport = Callable[[dict[str, Any]], dict[str, Any]]


class LLMError(RuntimeError):
    pass


@dataclass
class Reply:
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    cached: bool
    duration_ms: int
    cache_key: str = ""


def settings() -> dict[str, Any]:
    return load_config().get("llm", {})


def price(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """USD, from config llm.prices (per 1M tokens). Unknown model -> 0."""
    p = (settings().get("prices") or {}).get(model) or {}
    return round(prompt_tokens * float(p.get("input", 0)) / 1e6 + completion_tokens * float(p.get("output", 0)) / 1e6, 6)


def _http_transport(body: dict[str, Any]) -> dict[str, Any]:
    from .secrets import get_secret

    key = get_secret("ollama_api_key")
    url = settings().get("base_url", "https://ollama.com").rstrip("/") + "/api/chat"
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=int(settings().get("timeout_s", 240))) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:  # body may echo the request, never the key; keep it short
        raise LLMError(f"Ollama HTTP {e.code}: {e.read()[:300].decode('utf-8', 'replace')}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise LLMError(f"Ollama unreachable: {e}") from None


def _log(entry: dict[str, Any], store: Any | None) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    if store is not None:
        store.run(
            "INSERT INTO llm_calls (edition_date, purpose, model, prompt_tokens, completion_tokens, cost_usd, "
            "cached, ok, error, duration_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (entry["edition_date"], entry["purpose"], entry["model"], entry["prompt_tokens"],
             entry["completion_tokens"], entry["cost_usd"], int(entry["cached"]), int(entry["ok"]),
             entry.get("error"), entry["duration_ms"]),
        )
        store.commit()


def chat_json(
    *,
    model: str,
    system: str,
    user: str,
    schema: dict[str, Any] | None = None,
    temperature: float = 0.0,
    max_tokens: int = 4000,
    purpose: str = "content",
    edition_date: date | None = None,
    store: Any | None = None,
    transport: Transport | None = None,
    use_cache: bool = True,
) -> Reply:
    body = {
        "model": model,
        "stream": False,
        "think": False,
        "format": schema or "json",
        "options": {"temperature": temperature, "num_predict": max_tokens, "seed": 7},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    key = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    cache = CACHE_DIR / f"{key}.json"
    entry: dict[str, Any] = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "edition_date": edition_date.isoformat() if edition_date else None,
        "purpose": purpose, "model": model, "prompt_tokens": 0, "completion_tokens": 0,
        "cost_usd": 0.0, "cached": False, "ok": True, "duration_ms": 0,
    }
    if use_cache and cache.is_file():
        data = json.loads(cache.read_text(encoding="utf-8"))
        entry["cached"] = True
        _log(entry, store)
        return Reply(data["content"], model, 0, 0, 0.0, True, 0, key)

    t0 = time.monotonic()
    try:
        r = (transport or _http_transport)(body)
    except LLMError as e:
        entry.update(ok=False, error=str(e)[:300], duration_ms=int(1000 * (time.monotonic() - t0)))
        _log(entry, store)
        raise
    pt, ct = int(r.get("prompt_eval_count") or 0), int(r.get("eval_count") or 0)
    content = (r.get("message") or {}).get("content") or ""
    entry.update(prompt_tokens=pt, completion_tokens=ct, cost_usd=price(model, pt, ct),
                 duration_ms=int(1000 * (time.monotonic() - t0)))
    if r.get("done_reason") == "length":
        entry.update(ok=False, error="output hit max_tokens")
        _log(entry, store)
        raise LLMError(f"{model}: output hit the {max_tokens}-token cap")
    _log(entry, store)
    if use_cache:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(f".{threading.get_ident()}.tmp")  # never let another thread read half a file
        tmp.write_text(json.dumps({"model": model, "content": content}), encoding="utf-8")
        tmp.replace(cache)
    return Reply(content, model, pt, ct, entry["cost_usd"], False, entry["duration_ms"], key)


def drop_cache(reply: Reply) -> None:
    """Forget a cached reply (used when its output failed validation, so a re-run asks again)."""
    if reply.cache_key:
        (CACHE_DIR / f"{reply.cache_key}.json").unlink(missing_ok=True)


def usage(store: Any, day: date) -> dict[str, Any]:
    rows = store.all(
        "SELECT model, prompt_tokens, completion_tokens, cost_usd, cached, ok FROM llm_calls WHERE edition_date = ?",
        (day.isoformat(),),
    )
    return {
        "calls": len(rows),
        "cached": sum(int(r["cached"]) for r in rows),
        "failed": sum(1 - int(r["ok"]) for r in rows),
        "prompt_tokens": sum(int(r["prompt_tokens"]) for r in rows),
        "completion_tokens": sum(int(r["completion_tokens"]) for r in rows),
        "cost_usd": round(sum(float(r["cost_usd"]) for r in rows), 6),
        "models": sorted({r["model"] for r in rows}),
    }

