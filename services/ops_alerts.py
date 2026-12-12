"""Tell the admin on Telegram (or email) when the background job hits problems: a step or market failing, a source
paused, or the job crashing. Each distinct problem is sent at most once every 12 hours, so a market that stays down
doesn't repeat every hour; a short 'recovered' note follows when it stops failing."""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from core.db import get_engine, users
from core.usage import get_state, set_state

log = logging.getLogger(__name__)
KEY = "ops_alerts"
QUIET = timedelta(hours=12)
SERIOUS = re.compile(r"failed|error|exception|traceback|paused|refused|blocked|stopped answering|timed? ?out|crash", re.I)
NOISE = re.compile(r"no filings|not found for|skipped|translation|logo|optional", re.I)


def _norm(msg: str) -> str:
    """Same problem, different numbers or ids: one alert."""
    return re.sub(r"\d+", "#", re.sub(r"https?://\S+", "URL", msg))[:160]


def _admins() -> list[int]:
    with get_engine().connect() as conn:
        return [r[0] for r in conn.execute(select(users.c.id).where(users.c.role == "admin",
                                                                     users.c.is_active == True))]  # noqa: E712


def notify(messages: list[str], crashed: str | None = None) -> int:
    """Called at the end of every worker run with its warning lines."""
    from . import deliver
    try:
        state = json.loads(get_state(KEY) or "{}")
    except ValueError:
        state = {}
    now = datetime.now(timezone.utc)
    problems = {}
    for m in ([f"Background job crashed: {crashed}"] if crashed else []) + list(messages):
        if SERIOUS.search(m) and not NOISE.search(m):
            problems.setdefault(hashlib.sha1(_norm(m).encode()).hexdigest()[:12], m)
    fresh = []
    for k, m in problems.items():
        last = state.get(k, {}).get("sent")
        if not last or now - datetime.fromisoformat(last) > QUIET:
            fresh.append(m)
            state[k] = {"sent": now.isoformat(), "msg": m[:200]}
        else:
            state[k]["seen"] = now.isoformat()
    recovered = [v["msg"] for k, v in state.items() if k not in problems and not v.get("recovered")
                 and datetime.fromisoformat(v["sent"]) > now - timedelta(days=3)]
    for k in [k for k in state if k not in problems]:
        state[k]["recovered"] = True
    state = {k: v for k, v in state.items() if datetime.fromisoformat(v["sent"]) > now - timedelta(days=7)}
    set_state(KEY, json.dumps(state))
    if not fresh and not recovered:
        return 0
    lines = []
    if fresh:
        lines += ["<b>Verdant Terminal: problems in the background job</b>"] + [f"• {_esc(m[:300])}" for m in fresh[:12]]
        if len(fresh) > 12:
            lines.append(f"… and {len(fresh) - 12} more. See Admin.")
    if recovered:
        lines += (["", "<b>Working again</b>"] if lines else ["<b>Verdant Terminal: working again</b>"]) + [f"• {_esc(m[:160])}" for m in recovered[:8]]
    lines += ["", "Details and fixes: Admin page, 'Needs a look'."]
    sent = 0
    for uid in _admins():
        try:
            sent += deliver.send(uid, "Verdant Terminal: background job problems", "\n".join(lines), kind="security")
        except Exception as exc:
            log.warning("ops alert not sent: %s", exc)
    return sent


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
