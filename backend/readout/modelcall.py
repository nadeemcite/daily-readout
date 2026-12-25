"""One strict-JSON model call with validation: the retry feeds the last error back, cycling through the models."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, TypeVar

from pydantic import BaseModel, ValidationError

from . import llm
from .store import Store

T = TypeVar("T", bound=BaseModel)
BUSY_WAIT_S = 8


class GenerationError(RuntimeError):
    pass


# ---------------------------------------------------------------- JSON schema helpers
def inline_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Resolve $ref/$defs (Ollama's structured output does not follow references) and drop titles."""
    defs = schema.get("$defs", {})

    def walk(n: Any) -> Any:
        if isinstance(n, dict):
            if "$ref" in n:
                return walk(defs[n["$ref"].rsplit("/", 1)[-1]])
            return {k: walk(v) for k, v in n.items()
                    if k != "$defs" and not (k == "title" and isinstance(v, str))}
        if isinstance(n, list):
            return [walk(x) for x in n]
        return n

    return walk(schema)


def skeleton(schema: dict[str, Any]) -> Any:
    """A compact example object showing every key, so the model uses exactly these names."""
    if "anyOf" in schema:
        opts = [o for o in schema["anyOf"] if o.get("type") != "null"]
        return skeleton(opts[0]) if opts else None
    t = schema.get("type")
    if t == "object":
        return {k: skeleton(v) for k, v in schema.get("properties", {}).items()}
    if t == "array":
        return [skeleton(schema.get("items", {}))]
    if t == "integer":
        return 0
    if t == "number":
        return 0.0
    if t == "boolean":
        return False
    if "enum" in schema:
        return "|".join(map(str, schema["enum"]))
    return schema.get("description", "...")[:60] if schema.get("description") else "..."


# ---------------------------------------------------------------- model calls with one retry
@dataclass
class Attempts:
    log: list[str] = field(default_factory=list)


def ask(
    out: type[T], user: str, *, system: str, purpose: str, temperature: float, max_tokens: int, day: date,
    store: Store | None, models: list[str], check: Callable[[T], None], attempts: Attempts,
    transport: llm.Transport | None = None, prepare: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    tries: int = 2,
) -> tuple[T, str]:
    """Up to `tries` calls, cycling through the models, each retry with the last validation error fed back."""
    schema = inline_schema(out.model_json_schema())
    shape = json.dumps(skeleton(schema), ensure_ascii=False)
    user = (f"{user}\n\nReturn exactly this JSON shape (same keys, no others; replace the placeholder values; "
            f"arrays may have more items):\n{shape}")
    err = rejected = None
    for model in (models[i % len(models)] for i in range(tries if len(models) > 1 else 1)):
        prompt = user if rejected is None else f"{user}\n\nA previous attempt was rejected: {rejected}\nFix that."
        try:
            reply = llm.chat_json(model=model, system=system, user=prompt, schema=schema, temperature=temperature,
                                  max_tokens=max_tokens, purpose=purpose, edition_date=day, store=store,
                                  transport=transport)
        except llm.LLMError as e:
            err = str(e)[:300]
            attempts.log.append(f"{purpose}/{model}: {err}")
            if "HTTP 429" in err or "HTTP 5" in err:
                time.sleep(BUSY_WAIT_S)  # the provider is busy: asking again at once would only waste the try
            continue
        try:
            data = parse_json(reply.content)
            obj = out.model_validate(prepare(data) if prepare else data)
            check(obj)
            return obj, model
        except (ValidationError, ValueError) as e:
            llm.drop_cache(reply)
            err = rejected = _short_error(e)
            attempts.log.append(f"{purpose}/{model}: invalid output: {err}")
    raise GenerationError(f"{purpose}: no valid output after retry ({err})")


def parse_json(text: str) -> dict[str, Any]:
    """The JSON object in a reply (tolerates ```json fences or a short preamble)."""
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t)
    try:
        data = json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        if a < 0 or b <= a:
            raise ValueError(f"reply is not JSON (starts with {text[:40]!r})") from None
        try:
            data = json.loads(t[a : b + 1])
        except ValueError as e:
            raise ValueError(f"reply is not valid JSON: {e}") from None
    if not isinstance(data, dict):
        raise ValueError("reply must be a JSON object")
    return data


def _short_error(e: Exception) -> str:
    if isinstance(e, ValidationError):
        return "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:4])[:400]
    return str(e)[:400]
