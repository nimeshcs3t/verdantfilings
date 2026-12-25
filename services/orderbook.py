"""Order book per company: each order the company announced, with its size, type, client and delivery date.

Kept in your settings ("orderbook": {"M:T": [rows]}), so it needs no new table. Rows can be typed in by hand or
found in the company's filings: size, client and delivery date are read from the title, and AI can read the rest
from the filing text when you ask it to."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from . import settings as settings_svc

COLUMNS = ["date", "size", "currency", "type", "client", "delivery_by", "note", "link", "uid"]
TYPES = ["Order", "Framework agreement", "Contract", "Extension / follow-on", "Letter of intent", "Option exercised",
         "Cancelled"]

ORDER_WORDS = re.compile(r"\b(orders?|ordered|contracts?|awarded|award|purchase order|framework agreement|call[- ]off|"
                         r"letter of intent|LOI|deal|procure\w*|delivery agreement|supply agreement)\b|"
                         r"beställ|avtal|tilaus|sopimus|kontrakt|zamówien|umow|수주|공급계약|受注|הזמנה", re.I)
NOT_ORDER = re.compile(r"\b(order of business|in order to|court order|ordinary|share(holder)? agreement|"
                       r"loan agreement|credit (facility|agreement)|underwriting|subscription)\b", re.I)

CUR = r"(SEK|EUR|USD|NOK|DKK|GBP|PLN|ILS|KRW|JPY|AUD|CAD|CHF|\$|€|£|kronor|euros?|dollars?)"
MULT = {"k": 0.001, "thousand": 0.001, "m": 1, "mn": 1, "million": 1, "millions": 1, "miljoner": 1, "mkr": 1,
        "bn": 1000, "billion": 1000, "b": 1000, "miljarder": 1000}
CUR_NAMES = {"$": "USD", "€": "EUR", "£": "GBP", "kronor": "SEK", "euro": "EUR", "euros": "EUR", "dollar": "USD",
             "dollars": "USD"}


def _num(s: str) -> float | None:
    s = s.replace(" ", "").replace("\u00a0", "").rstrip(".,")
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_size(text: str) -> tuple[float | None, str]:
    """(size in millions, currency) from a headline: 'MSEK 20', '20 MSEK', 'EUR 3.5 million', '$12m', '45억원'."""
    t = text or ""
    m = re.search(r"\b(M|B)(SEK|EUR|USD|NOK|DKK|GBP|PLN)\s?(\d[\d.,]*)", t) or \
        re.search(r"(\d[\d.,]*)\s?(M|B)(SEK|EUR|USD|NOK|DKK|GBP|PLN)\b", t)
    if m:
        g = m.groups()
        num, mult, cur = (g[2], g[0], g[1]) if g[0] in ("M", "B") else (g[0], g[1], g[2])
        v = _num(num)
        return (v * (1000 if mult == "B" else 1) if v is not None else None), cur
    m = re.search(r"(\d[\d.,]*)\s?(mkr|Mkr|MKR)\b", t)
    if m:
        return _num(m.group(1)), "SEK"
    m = re.search(CUR + r"\s?(\d[\d.,]*)\s?(k|thousand|m|mn|million|millions|bn|b|billion)?\b", t, re.I)
    if m:
        v = _num(m.group(2))
        cur = CUR_NAMES.get(m.group(1).lower(), m.group(1).upper())
        mult = MULT.get((m.group(3) or "").lower())
        if v is not None and (mult or v >= 100000):
            return (v * mult if mult else v / 1e6), cur
    m = re.search(r"(\d[\d.,]*)\s?(k|thousand|m|mn|million|millions|miljoner|bn|billion|miljarder)\s+" + CUR, t, re.I)
    if m:
        v = _num(m.group(1))
        return (v * MULT[m.group(2).lower()] if v is not None else None), \
            CUR_NAMES.get(m.group(3).lower(), m.group(3).upper())
    m = re.search(r"(\d[\d,]*)\s?억\s?원", t)
    if m:
        v = _num(m.group(1))
        return (v * 100 if v is not None else None), "KRW"          # 1억 = 100 million won
    return None, ""


def parse_type(text: str) -> str:
    t = (text or "").lower()
    for word, kind in (("cancel", "Cancelled"), ("framework", "Framework agreement"), ("letter of intent", "Letter of intent"),
                       ("loi", "Letter of intent"), ("option", "Option exercised"), ("follow-on", "Extension / follow-on"),
                       ("follow on", "Extension / follow-on"), ("extension", "Extension / follow-on"),
                       ("additional order", "Extension / follow-on"), ("repeat order", "Extension / follow-on"),
                       ("contract", "Contract"), ("agreement", "Contract")):
        if word in t:
            return kind
    return "Order"


def parse_client(text: str) -> str:
    m = re.search(r"\b(?:from|with|by|for)\s+(?:(?:a|an|the)\s+)?((?:[\w.\-]+\s+){0,4}?(?:customer|client|operator|"
                  r"manufacturer|company|navy|army|air force|ministry|authority|agency|utility|OEM|prime contractor))\b",
                  text or "", re.I)
    if m:
        return m.group(1)
    m = re.search(r"\b(?:from|with|by|for)\s+(?:a |an |the )?((?:[A-Z][\w&.\-']*|of|and|de|la)(?:\s+(?:[A-Z][\w&.\-']*|of|"
                  r"and|de|la)){0,5})", text or "")
    if not m:
        return ""
    who = re.sub(r"\s+(of|and|de|la)$", "", m.group(1)).strip()
    return "" if re.fullmatch(r"(Q[1-4]|H[12]|20\d\d|MSEK|SEK|EUR|USD|The|A)", who) else who


MONTHS = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"


def parse_delivery(text: str) -> str:
    m = re.search(r"deliver\w*[^.;]{0,40}?\b(?:in|by|during|until|through|starting|from|over)\s+((?:the\s+)?(?:(?:first|second|"
                  r"third|fourth)\s+(?:half|quarter)\s+of\s+)?(?:Q[1-4]\s*|H[12]\s*|" + MONTHS + r"\s+)?20\d\d"
                  r"(?:\s*[-–]\s*20\d\d)?)", text or "", re.I)
    if m:
        return re.sub(r"^the\s+", "", m.group(1), flags=re.I)
    m = re.search(r"\b(?:leverans|toimitu)\w*[^.;]{0,40}?\b(20\d\d)", text or "", re.I)
    return m.group(1) if m else ""


# ---- storage ------------------------------------------------------------------------------------------------

def get(user_id: str, market: str, ticker: str) -> list[dict]:
    book = settings_svc.get(user_id).get("orderbook") or {}
    return list(book.get(f"{market}:{ticker}") or [])


def save(user_id: str, market: str, ticker: str, rows: list[dict]) -> None:
    book = dict(settings_svc.get(user_id).get("orderbook") or {})
    clean = []
    for r in rows:
        r = {k: r.get(k) for k in COLUMNS}
        if not any(r.get(k) for k in ("size", "client", "type", "note", "link")):
            continue                                      # an empty row from the editor
        if isinstance(r.get("date"), date):
            r["date"] = r["date"].isoformat()
        if r.get("size") is not None:
            try:
                r["size"] = float(r["size"])
            except (TypeError, ValueError):
                r["size"] = None
        clean.append(r)
    clean.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
    key = f"{market}:{ticker}"
    # orders from filings that you deleted stay deleted: the automatic fill skips them
    removed = {r.get("uid") for r in book.get(key) or [] if r.get("uid")} - {r.get("uid") for r in clean}
    skip = dict(settings_svc.get(user_id).get("orderbook_skip") or {})
    if removed:
        skip[key] = sorted(set(skip.get(key) or []) | removed)
    book[key] = clean
    settings_svc.save(user_id, orderbook=book, orderbook_skip=skip)


def all_books(user_id: str) -> dict:
    return settings_svc.get(user_id).get("orderbook") or {}


# ---- finding orders in filings -----------------------------------------------------------------------------

def from_filings(user_id: str, market: str, ticker: str, days: int = 730) -> list[dict]:
    """Order announcements in this company's filings that aren't in your order book yet."""
    from sqlalchemy import select
    from core.db import filings, get_engine
    known = {r.get("uid") for r in get(user_id, market, ticker) if r.get("uid")}
    known |= set((settings_svc.get(user_id).get("orderbook_skip") or {}).get(f"{market}:{ticker}") or [])
    with get_engine().connect() as conn:
        rows = conn.execute(select(filings.c.uid, filings.c.filed_date, filings.c.title_en, filings.c.title_local,
                                   filings.c.url, filings.c.summary_en)
                            .where(filings.c.market == market, filings.c.ticker == ticker,
                                   filings.c.filed_date >= date.today() - timedelta(days=days))
                            .order_by(filings.c.filed_date.desc())).mappings().all()
    out = []
    for f in rows:
        title = f["title_en"] or f["title_local"] or ""
        both = f"{title} {f['title_local'] or ''}"
        if f["uid"] in known or not ORDER_WORDS.search(both) or NOT_ORDER.search(title):
            continue
        text = f"{title}. {f['summary_en'] or ''}"
        size, cur = parse_size(title)
        if size is None:
            size, cur = parse_size(f["summary_en"] or "")
        if size is None:
            size, cur = parse_size(f["title_local"] or "")
        out.append({"date": f["filed_date"].isoformat() if f["filed_date"] else "", "size": size, "currency": cur,
                    "type": parse_type(title), "client": parse_client(title) or parse_client(f["summary_en"] or ""),
                    "delivery_by": parse_delivery(text), "note": title[:200], "link": f["url"] or "", "uid": f["uid"]})
    return out


AI_PROMPT = """From this company announcement, give the order details as JSON with exactly these keys:
"size" (number, in millions of the currency, or null), "currency" (ISO code like SEK, EUR, USD, or ""),
"type" (one of: {types}), "client" (the customer's name, or "undisclosed customer" if the text says it is not named,
or "" if not stated), "delivery_by" (when delivery is due or ends, e.g. "Q3 2027", "2027-2028", or "" if not stated).
Use only what the text says. Answer with the JSON only.

Company: {company}
Title: {title}
Summary: {summary}
Text: {body}"""


def ai_details(row: dict, company: str) -> dict:
    """Ask AI to read the filing text for size, client and delivery date. Returns the row with gaps filled."""
    from .pipeline import filing_body
    from .summarize import providers
    from sqlalchemy import select
    from core.db import filings, get_engine
    if not row.get("uid"):
        return row
    with get_engine().connect() as conn:
        f = conn.execute(select(filings.c.title_en, filings.c.title_local, filings.c.summary_en)
                         .where(filings.c.uid == row["uid"])).mappings().first()
    if not f:
        return row
    prompt = AI_PROMPT.format(types=", ".join(TYPES), company=company, title=f["title_en"] or f["title_local"],
                              summary=f["summary_en"] or "", body=filing_body(row["uid"])[:8000])
    for provider in providers():
        try:
            text = provider(prompt) or ""
        except Exception:
            continue
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            continue
        try:
            got = json.loads(m.group(0))
        except ValueError:
            continue
        out = dict(row)
        for k in ("size", "currency", "type", "client", "delivery_by"):
            if got.get(k) not in (None, "") and not out.get(k):
                out[k] = got[k]
        return out
    return row


def add_found(user_id, market: str, ticker: str) -> int:
    """Put order announcements from filings into the book (headline details). Returns how many were added."""
    found = from_filings(user_id, market, ticker)
    if found:
        save(user_id, market, ticker, get(user_id, market, ticker) + found)
    return len(found)


def refresh() -> int:
    """Worker: keep every member's order books filled from new filings, for watchlist and portfolio companies."""
    from sqlalchemy import select
    from core.db import get_engine, transactions, watchlist
    with get_engine().connect() as conn:
        pairs = {tuple(r) for r in conn.execute(select(watchlist.c.user_id, watchlist.c.market, watchlist.c.ticker))}
        pairs |= {tuple(r) for r in conn.execute(select(transactions.c.user_id, transactions.c.market,
                                                        transactions.c.ticker).distinct())}
    added = 0
    for uid, m, t in sorted(pairs):
        try:
            added += add_found(uid, m, t)
        except Exception:
            continue
    return added
