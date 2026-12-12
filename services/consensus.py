"""What the market expects: analysts' consensus for the next results, from Yahoo Finance's free quote data
(earnings date, EPS and revenue estimates with the number of analysts, and last quarter's surprise). Coverage is
best for US and large non-US companies; small caps often have none."""
from __future__ import annotations

import logging
import threading
import time

import requests

log = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/140.0.0.0 Safari/537.36"}
_lock = threading.Lock()
_session: dict = {"s": None, "crumb": None, "at": 0.0}


def _crumb() -> tuple[requests.Session, str] | None:
    """Yahoo's quote data needs a cookie and a matching 'crumb'; both last for hours."""
    with _lock:
        if _session["s"] and time.time() - _session["at"] < 3 * 3600:
            return _session["s"], _session["crumb"]
        s = requests.Session()
        s.headers.update(UA)
        try:
            s.get("https://fc.yahoo.com", timeout=10, allow_redirects=True)
            r = s.get("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=10)
            crumb = r.text.strip()
            if not r.ok or not crumb or "<" in crumb:
                return None
        except requests.RequestException:
            return None
        _session.update(s=s, crumb=crumb, at=time.time())
        return s, crumb


def symbol(market: str, ticker: str) -> str | None:
    from .prices import SUFFIX
    if market == "US":
        return ticker.replace(".", "-")
    suffix = (SUFFIX.get(market) or [None])[0]
    return f"{ticker}{suffix}" if suffix else None


def _raw(v):
    return v.get("raw") if isinstance(v, dict) else v


def estimates(market: str, ticker: str) -> dict | None:
    """{'date', 'eps_avg', 'eps_low', 'eps_high', 'rev_avg', 'analysts', 'last_eps', 'last_est', 'surprise',
    'currency'} or None when Yahoo has nothing."""
    sym = symbol(market, ticker)
    got = _crumb()
    if not sym or not got:
        return None
    s, crumb = got
    try:
        r = s.get(f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{sym}",
                  params={"modules": "calendarEvents,earningsTrend,earningsHistory,price", "crumb": crumb}, timeout=15)
        if r.status_code == 401:
            _session["at"] = 0
            return None
        res = (r.json().get("quoteSummary", {}).get("result") or [None])[0]
    except (requests.RequestException, ValueError):
        return None
    if not res:
        return None
    from datetime import datetime, timezone
    cal = (res.get("calendarEvents") or {}).get("earnings") or {}
    dates = [_raw(d) for d in cal.get("earningsDate") or [] if _raw(d)]
    trend = next((t for t in (res.get("earningsTrend") or {}).get("trend", []) if t.get("period") == "0q"), {})
    eps = trend.get("earningsEstimate") or {}
    rev = trend.get("revenueEstimate") or {}
    hist = ((res.get("earningsHistory") or {}).get("history") or [])
    last = hist[-1] if hist else {}
    out = {"date": datetime.fromtimestamp(dates[0], timezone.utc).date() if dates else None,
           "eps_avg": _raw(cal.get("earningsAverage")) or _raw(eps.get("avg")),
           "eps_low": _raw(cal.get("earningsLow")) or _raw(eps.get("low")),
           "eps_high": _raw(cal.get("earningsHigh")) or _raw(eps.get("high")),
           "rev_avg": _raw(cal.get("revenueAverage")) or _raw(rev.get("avg")),
           "analysts": _raw(eps.get("numberOfAnalysts")),
           "last_eps": _raw(last.get("epsActual")), "last_est": _raw(last.get("epsEstimate")),
           "surprise": _raw(last.get("surprisePercent")),
           "currency": ((res.get("price") or {}).get("currency") or "")}
    return out if any(v not in (None, "") for k, v in out.items() if k != "currency") else None


def calendar(pairs: list[tuple[str, str]], days: int = 60) -> list[dict]:
    """Results dates for the next `days`: the app's own dates (announced, or estimated from the company's rhythm),
    with Yahoo's date where the app has none, and consensus figures where available."""
    from datetime import date, timedelta
    from concurrent.futures import ThreadPoolExecutor
    from .events import expected_results
    today = date.today()
    own = {(e["market"], e["ticker"]): e for e in expected_results(pairs, today, today + timedelta(days=days))}
    from sqlalchemy import select
    from core.db import companies, get_engine
    with get_engine().connect() as conn:
        names = {(r[0], r[1]): r[2] for r in conn.execute(select(companies.c.market, companies.c.ticker, companies.c.name_en))}
    with ThreadPoolExecutor(max_workers=6) as pool:
        est = dict(zip(pairs, pool.map(lambda p: estimates(*p), pairs)))
    out = []
    for p in pairs:
        e, c = own.get(p), est.get(p) or {}
        when = e["event_date"] if e else c.get("date")
        source = ("Announced" if e and not e.get("estimate") else "Estimated" if e else "Yahoo") if when else ""
        if e and e.get("estimate") and c.get("date") and abs((c["date"] - e["event_date"]).days) <= 30:
            when, source = c["date"], "Yahoo"          # Yahoo's date beats the app's guess
        if not when or not today <= when <= today + timedelta(days=days):
            continue
        out.append({"market": p[0], "ticker": p[1], "company": (e or {}).get("company_name") or names.get(p) or p[1], "date": when,
                    "source": source, **{k: c.get(k) for k in ("eps_avg", "eps_low", "eps_high", "rev_avg", "analysts",
                                                                 "last_eps", "last_est", "surprise", "currency")}})
    return sorted(out, key=lambda r: r["date"])


def sector(market: str, ticker: str) -> str | None:
    """Yahoo Finance's sector for a company (e.g. 'Technology', 'Industrials'), cached for 30 days."""
    import json
    from datetime import datetime, timezone
    from core.usage import get_state, set_state
    key = f"ysector:{market}:{ticker}"
    try:
        hit = json.loads(get_state(key) or "null")
        if hit and (datetime.now(timezone.utc) - datetime.fromisoformat(hit["at"])).days < 30:
            return hit["sector"] or None
    except (ValueError, KeyError):
        pass
    sym, got = symbol(market, ticker), _crumb()
    if not sym or not got:
        return None
    s, crumb = got
    try:
        r = s.get(f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{sym}",
                  params={"modules": "assetProfile", "crumb": crumb}, timeout=15)
        prof = ((r.json().get("quoteSummary", {}).get("result") or [{}])[0] or {}).get("assetProfile") or {}
    except (requests.RequestException, ValueError):
        return None
    value = prof.get("sector") or ""
    set_state(key, json.dumps({"sector": value, "at": datetime.now(timezone.utc).isoformat()}))
    return value or None
