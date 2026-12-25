"""Users: anyone with a verified Google account gets their own space.

- Everyone reads the same shared content; their help language, categories, answers, streak, score and revision list
  are theirs.
- The **owner** (env READOUT_OWNER_EMAIL, default auth.DEFAULT_ALLOWED) has no usage caps. Rows from before
  multi-user (user_id NULL) belong to the owner: `ensure_owner` moves them, right after migrating.
- Usage caps (everyone else): recordings, model-graded answers and on-demand audio per day.
"""

from __future__ import annotations

import os
import re
from datetime import date
from typing import Any

from .store import Store

USERNAME = re.compile(r"^[a-z0-9_]{3,20}$")
NAME_MAX = 40
RESERVED = {"admin", "owner", "root", "api", "auth", "login", "logout", "me", "profile", "settings", "readout",
            "media", "system", "support", "help", "null", "undefined"}
DEFAULT_CAPS = {"read": 3, "grade": 10, "speak": 50}
OWNED_TABLES = ("responses", "streaks", "words", "word_reviews", "wishes")


class UserError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.msg, self.status = msg, status


def owner_email() -> str:
    from .auth import DEFAULT_ALLOWED

    return (os.environ.get("READOUT_OWNER_EMAIL") or DEFAULT_ALLOWED).strip().lower()


def caps() -> dict[str, int]:
    from .config import load_config

    c = {**DEFAULT_CAPS, **((load_config().get("users") or {}).get("daily_caps") or {})}
    return {k: int(v) for k, v in c.items()}


def _public(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    return {"id": int(row["id"]), "email": row["email"], "name": row.get("name"), "username": row.get("username"),
            "avatar": row.get("avatar"), "is_owner": bool(int(row.get("is_owner") or 0)), "help_lang": row.get("help_lang")}


def by_email(st: Store, email: str) -> dict[str, Any] | None:
    return _public(st.one("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)))


def by_id(st: Store, uid: int) -> dict[str, Any] | None:
    return _public(st.one("SELECT * FROM users WHERE id = ?", (uid,)))


def _suggest_username(st: Store, email: str, name: str | None) -> str:
    base = re.sub(r"[^a-z0-9_]", "", (email.split("@")[0] or "").lower().replace(".", "_").replace("-", "_"))
    base = (base or re.sub(r"[^a-z0-9_]", "", (name or "").lower().replace(" ", "_")) or "reader")[:16]
    if len(base) < 3:
        base = (base + "reader")[:16]
    cand, n = base, 1
    while cand in RESERVED or st.one("SELECT 1 AS x FROM users WHERE username = ?", (cand,)):
        n += 1
        cand = f"{base[:16]}{n}"
    return cand


def upsert_login(st: Store, email: str, name: str | None = None, avatar: str | None = None) -> dict[str, Any]:
    """Create the user on first sign-in, refresh avatar + last_seen after. Name/username are theirs to edit:
    set from Google only once."""
    email = email.strip().lower()
    is_owner = 1 if email == owner_email() else 0
    row = st.one("SELECT * FROM users WHERE email = ?", (email,))
    avatar = avatar if isinstance(avatar, str) and avatar.startswith("https://") and len(avatar) <= 500 else None
    if row is None:
        nm = (name or "").strip()[:NAME_MAX] or None
        st.run("INSERT INTO users (email, name, username, avatar, is_owner, last_seen) "
               "VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)", (email, nm, _suggest_username(st, email, nm), avatar, is_owner))
    else:
        st.run("UPDATE users SET avatar = COALESCE(?, avatar), is_owner = ?, last_seen = CURRENT_TIMESTAMP "
               "WHERE id = ?", (avatar, is_owner, row["id"]))
    st.commit()
    if is_owner:
        ensure_owner(st)
    return by_email(st, email)  # type: ignore[return-value]


def ensure_owner(st: Store) -> int:
    """The owner's user id (created if missing); moves every pre-multi-user row (user_id NULL) to the owner."""
    email = owner_email()
    row = st.one("SELECT id FROM users WHERE email = ?", (email,))
    if row is None:
        uid = st.insert("INSERT INTO users (email, username, is_owner) VALUES (?, ?, 1)",
                        (email, _suggest_username(st, email, None)))
    else:
        uid = int(row["id"])
        st.run("UPDATE users SET is_owner = 1 WHERE id = ?", (uid,))
    st.run("UPDATE users SET is_owner = 0 WHERE is_owner = 1 AND id <> ?", (uid,))
    for t in OWNED_TABLES:
        st.run(f"UPDATE {t} SET user_id = ? WHERE user_id IS NULL", (uid,))  # noqa: S608 - fixed table names
    st.commit()
    return uid


def owner_id(st: Store) -> int:
    row = st.one("SELECT id FROM users WHERE is_owner = 1")
    return int(row["id"]) if row else ensure_owner(st)


def update_profile(st: Store, uid: int, data: dict[str, Any]) -> dict[str, Any]:
    """Editable: display name, @username, help language, categories. Email and avatar come from Google."""
    from .categories import LANGS

    if set(data) - {"name", "username", "help_lang", "categories"}:
        raise UserError("only name, username, help language and categories can be changed")
    sets, params = [], []
    if "name" in data:
        nm = " ".join(str(data["name"] or "").split())
        if not 1 <= len(nm) <= NAME_MAX:
            raise UserError(f"name must be 1-{NAME_MAX} characters")
        sets.append("name = ?")
        params.append(nm)
    if "username" in data:
        un = str(data["username"] or "").strip().lstrip("@").lower()
        if not USERNAME.match(un):
            raise UserError("username: 3-20 characters, a-z, 0-9 and _ only")
        if un in RESERVED:
            raise UserError("that username is reserved")
        taken = st.one("SELECT id FROM users WHERE username = ? AND id <> ?", (un, uid))
        if taken:
            raise UserError("that username is taken", 409)
        sets.append("username = ?")
        params.append(un)
    if "help_lang" in data:
        if data["help_lang"] not in ("none", *LANGS):
            raise UserError("unknown help language")
        sets.append("help_lang = ?")
        params.append(data["help_lang"])
    if "categories" in data:
        _set_categories(st, uid, data["categories"])
    if sets:
        st.run(f"UPDATE users SET {', '.join(sets)} WHERE id = ?", (*params, uid))  # noqa: S608
    st.commit()
    return by_id(st, uid)  # type: ignore[return-value]


def _set_categories(st: Store, uid: int, keys: Any) -> None:
    """One scoring category must stay on. The default set is stored as no rows. Doesn't commit."""
    from .categories import CATEGORIES, DEFAULTS

    if not isinstance(keys, list) or any(k not in CATEGORIES for k in keys):
        raise UserError("unknown category")
    if not any(CATEGORIES[k].scored for k in keys):
        raise UserError("keep at least one category that gives a score")
    st.run("DELETE FROM user_categories WHERE user_id = ?", (uid,))
    for k in () if set(keys) == set(DEFAULTS) else dict.fromkeys(keys):
        st.run("INSERT INTO user_categories (user_id, category) VALUES (?, ?)", (uid, k))


# ---------------------------------------------------------------- usage caps
def take(st: Store, user: dict[str, Any], kind: str, day: date | None = None) -> None:
    """Count one use of `kind` today; raises UserError(429) once a non-owner is over the cap."""
    if user.get("is_owner"):
        return
    limit = caps().get(kind)
    if limit is None:
        return
    d = (day or date.today()).isoformat()
    n = int(st.val("SELECT n FROM user_usage WHERE user_id = ? AND day = ? AND kind = ?", (user["id"], d, kind)) or 0)
    if n >= limit:
        what = {"read": "recordings", "grade": "graded answers", "speak": "audio clips"}.get(kind, kind)
        raise UserError(f"daily limit reached: {limit} {what} per day. Come back tomorrow!", 429)
    if n:
        st.run("UPDATE user_usage SET n = n + 1 WHERE user_id = ? AND day = ? AND kind = ?", (user["id"], d, kind))
    else:
        st.run("INSERT INTO user_usage (user_id, day, kind, n) VALUES (?, ?, ?, 1)", (user["id"], d, kind))
    st.commit()


def usage_today(st: Store, uid: int, day: date | None = None) -> dict[str, int]:
    d = (day or date.today()).isoformat()
    return {r["kind"]: int(r["n"]) for r in st.all("SELECT kind, n FROM user_usage WHERE user_id = ? AND day = ?",
                                                    (uid, d))}


# ---------------------------------------------------------------- global spend alarm
def check_spend(st: Store, today: date | None = None) -> float:
    """Today's model spend (UTC day). Raises one alert per day for Bob once it passes users.spend_alert_usd."""
    from . import alerts
    from .config import load_config

    d = (today or date.today()).isoformat()
    spent = float(st.val("SELECT COALESCE(SUM(cost_usd), 0) FROM llm_calls WHERE called_at >= ?", (d,)) or 0)
    limit = float((load_config().get("users") or {}).get("spend_alert_usd", 2.0))
    if spent > limit and alerts.read_status().get("spend_alert_day") != d:
        alerts.alert("spend", f"model spend today is ${spent:.2f}, over the ${limit:.2f} alarm", level="warn", day=d)
        alerts.update_status({"spend_alert_day": d})
    return spent
