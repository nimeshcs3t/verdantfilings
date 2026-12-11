"""Results card: a one-screen summary of a company's latest results, like an analyst's tear sheet. The AI reads the
latest results release or report and fills a fixed layout (quarter vs a year earlier, balance sheet, outlook,
quarter by quarter, year to date, one-offs). Company figures only, from the document.

Stored in bot_state as "card:{market}:{ticker}". Rebuilt when a newer results filing arrives, or once a month."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone

from core.config import get_secret
from core.usage import get_state, set_state

log = logging.getLogger(__name__)
MAX_AGE = timedelta(days=30)

PROMPT = """You are preparing a one-page results summary card for investors, from the company document below.
Use ONLY figures stated in the document (no estimates, no outside knowledge). If a figure isn't there, leave it out.
Answer with JSON only, no other text, in exactly this shape (all text in English, figures as short display strings
with units, e.g. "$52.5M", "17.3%", "-$3.5M", "₩1.2T"):

{{
 "headline": "one line, plain, what matters most (e.g. 'Back to a profit, and net cash instead of net debt')",
 "period": "e.g. 'Q2 FY2027 (Aug-Oct 2026)'",
 "reported": "date the results were published, e.g. 'Dec 9, 2026'",
 "about": "one sentence: what the company does and where",
 "quarter": {{"title": "e.g. 'Second quarter (Aug-Oct 2026)'", "cur_label": "e.g. 'Q2 FY2027'", "prior_label": "e.g. 'Q2 FY2026'",
   "rows": [{{"label": "Net sales", "cur": "$52.5M", "prior": "$53.2M", "change": "-1.3%", "good": true/false/null,
              "indent": false}}]}},
 "quarter_note": "one sentence on anything that distorts the comparison, or empty",
 "balance": {{"title": "e.g. 'Balance sheet, Nov 1, 2026'", "big": "e.g. '+$1.2M net cash' or '-$10.9M net debt'",
   "big_good": true/false, "big_sub": "e.g. 'cash $14.7M, debt $13.5M'",
   "rows": [{{"label": "Total liquidity", "value": "$34.2M", "good": null}}], "note": "one sentence or empty"}},
 "outlook": {{"title": "e.g. 'Company outlook, Nov-Apr'", "bullets": [{{"topic": "Sales", "text": "..."}}],
   "note": "2-3 sentences of management's comments, with their caveats"}},
 "history": {{"title": "Quarter by quarter", "columns": ["Quarter ended", "Revenue", "Operating income", "Net income"],
   "rows": [["Q3 FY26 · Feb 1", "...", "...", "..."]], "note": "one sentence or empty"}},
 "ytd": {{"title": "e.g. 'First six months (May-Oct 2026)'", "rows": [{{"label": "Net sales", "cur": "$106.5M",
   "change": "+2.5%", "compare": "vs $103.9M", "good": true/false/null}}]}},
 "one_offs": "one or two sentences on one-off items in these figures, or empty",
 "source": "which document and date the figures come from"
}}

Use 5 to 9 rows in "quarter" (revenue, segments if given (indent true), margins, operating income, net income and
EPS, adjusted EBITDA or the company's own key measure). Use 3 to 6 bullets in outlook (empty list if no outlook
given). History: as many recent quarters as the document gives (up to 5), else an empty list. "good" is true when the
figure improved for shareholders, false when it worsened, null when neutral.

Company: {company} ({ticker}, {market})
Document ({title}, filed {date}):
{text}"""


def _key(market: str, ticker: str) -> str:
    return f"card:{market}:{ticker}"


def get(market: str, ticker: str) -> dict | None:
    try:
        return json.loads(get_state(_key(market, ticker)) or "null")
    except ValueError:
        return None


def available() -> bool:
    return bool(get_secret("GEMINI_API_KEY") or get_secret("ANTHROPIC_API_KEY"))


def latest_results(market: str, ticker: str) -> dict | None:
    from .compare import reports
    rows = reports(market, ticker, limit=6)
    return rows[0] if rows else None


def stale(market: str, ticker: str) -> bool:
    """True when there's no card, a newer results filing, or the card is more than a month old."""
    card = get(market, ticker)
    latest = latest_results(market, ticker)
    if not latest:
        return False
    if not card:
        return True
    if card.get("uid") != latest["uid"]:
        return True
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(card["updated"]) > MAX_AGE
    except (KeyError, ValueError):
        return True


def build(market: str, ticker: str, name: str) -> tuple[dict | None, str | None]:
    """Read the latest results document and store a fresh card. Returns (card, error)."""
    if not available():
        return None, "The results card needs an AI key (GEMINI_API_KEY or ANTHROPIC_API_KEY in secrets)."
    latest = latest_results(market, ticker)
    if not latest:
        return None, "No results or periodic report from this company is stored yet."
    from .compare import text
    body = text(latest["uid"])
    if not body or len(body) < 800:
        return None, ("The exchange didn't return the text of the latest results document, so the card can't be made "
                      "from it. Open the original filing instead.")
    body = _focus(body)
    from .summarize import providers
    prompt = PROMPT.format(company=name, ticker=ticker, market=market,
                           title=latest["title_en"] or latest["title_local"] or "results",
                           date=f'{latest["filed_date"]:%b %d, %Y}', text=body)
    raw, err = None, None
    for p in providers():
        try:
            raw = p(prompt)
            if raw:
                break
        except Exception as exc:
            err = f"{exc.__class__.__name__}"
    if not raw:
        return None, f"The AI didn't answer{f' ({err})' if err else ''}. Try again later."
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        card = json.loads(m.group(0)) if m else None
    except ValueError:
        card = None
    if not isinstance(card, dict) or not card.get("quarter"):
        return None, "The AI's answer couldn't be read. Try again."
    stored = {"uid": latest["uid"], "url": latest.get("url"), "filed": latest["filed_date"].isoformat(),
              "updated": datetime.now(timezone.utc).isoformat(), "card": card}
    set_state(_key(market, ticker), json.dumps(stored))
    return stored, None


def _focus(body: str, limit: int = 60_000) -> str:
    """Keep the part of a long report with the figures: the start (release or summary) and the financial tables."""
    body = re.sub(r"[ \t]+", " ", body)
    if len(body) <= limit:
        return body
    head = body[: limit // 2]
    idx = [m.start() for m in re.finditer(r"(balance sheet|statement of (operations|income)|cash flows?|재무상태표|손익계산서)",
                                         body, re.I)]
    tail = body[idx[0]: idx[0] + limit // 2] if idx else body[-limit // 2:]
    return head + "\n...\n" + tail


def refresh(limit: int = 3) -> int:
    """Worker step: rebuild a few stale cards for followed companies (new results, or monthly)."""
    if not available():
        return 0
    from sqlalchemy import select
    from core.db import companies, get_engine
    from .insiders import tracked
    with get_engine().connect() as conn:
        pairs = sorted(tracked(conn))
        names = {(r[0], r[1]): r[2] for r in conn.execute(select(companies.c.market, companies.c.ticker, companies.c.name_en))}
    done = 0
    for m, t in pairs:
        if done >= limit:
            break
        try:
            if stale(m, t):
                card, _ = build(m, t, names.get((m, t), t))
                done += bool(card)
        except Exception as exc:
            log.warning("results card failed for %s:%s: %s", m, t, exc)
    return done
