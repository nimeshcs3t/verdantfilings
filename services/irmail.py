"""IR inbox: a dedicated Gmail address subscribed to companies' investor-relations email alerts. The worker reads it
over IMAP (with a Google app password), files each email under the company that sent it, and sends the usual
alerts. Emails that can't be matched to a followed company are kept in a short list on the News page.

Secrets: IR_EMAIL_ADDRESS, IR_EMAIL_APP_PASSWORD (Google account > Security > 2-Step Verification > App passwords).
Optional IR_EMAIL_HOST (default imap.gmail.com) for other providers."""
from __future__ import annotations

import email
import hashlib
import imaplib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from urllib.parse import quote, urlparse

from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError

from core.config import get_secret
from core.db import companies, company_sites, filings, get_engine, utcnow
from core.usage import get_state, set_state

log = logging.getLogger(__name__)
KEY = "irmail"
TWO_PART = {"co.kr", "co.il", "co.uk", "co.jp", "com.au", "com.tw", "com.hk", "or.kr", "ne.jp", "org.il", "ac.il"}
SKIP_LINK = re.compile(r"unsubscribe|optout|opt-out|preferences|manage|privacy|mailto:|facebook|linkedin|twitter|"
                       r"youtube|instagram|x\.com|\.(png|jpe?g|gif)(\?|$)", re.I)


def configured() -> bool:
    return bool(get_secret("IR_EMAIL_ADDRESS") and get_secret("IR_EMAIL_APP_PASSWORD"))


def _state() -> dict:
    try:
        return json.loads(get_state(KEY) or "{}")
    except ValueError:
        return {}


def _save(s: dict) -> None:
    set_state(KEY, json.dumps(s, default=str))


def status_line() -> str:
    if not configured():
        return ("not set up. Add IR_EMAIL_ADDRESS and IR_EMAIL_APP_PASSWORD to the app's secrets (see the install "
                "notes).")
    s = _state()
    when = (s.get("checked") or "")[:16].replace("T", " ")
    return (f"reading {get_secret('IR_EMAIL_ADDRESS')}. Last read {when or 'not yet'} UTC, {s.get('stored', 0)} emails "
            f"filed under companies so far" + (f". Last error: {s['error']}" if s.get("error") else "") + ".")


def unmatched() -> list[dict]:
    out = []
    for i in _state().get("unmatched", []):
        try:
            when = datetime.fromisoformat(i["published"]) if i.get("published") else None
        except ValueError:
            when = None
        out.append({**i, "published": when})
    return out


def _dec(value) -> str:
    try:
        return str(make_header(decode_header(value or "")))
    except Exception:
        return value or ""


def _base(domain: str) -> str:
    parts = (domain or "").lower().strip(".").split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in TWO_PART:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _body(msg) -> tuple[str, list[str]]:
    text, html = "", ""
    for part in msg.walk() if msg.is_multipart() else [msg]:
        ctype = part.get_content_type()
        if part.get("Content-Disposition", "").startswith("attachment"):
            continue
        try:
            payload = part.get_payload(decode=True) or b""
            chunk = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        if ctype == "text/plain" and not text:
            text = chunk
        elif ctype == "text/html" and not html:
            html = chunk
    urls = re.findall(r'href=["\'](https?://[^"\']+)', html) + re.findall(r"https?://[^\s<>\"')\]]+", text)
    plain = text or re.sub(r"<[^>]+>", " ", html)
    return " ".join(plain.split())[:4000], [u for u in dict.fromkeys(urls) if not SKIP_LINK.search(u)]


def _index() -> tuple[dict, list]:
    """Followed companies by website domain, and (name pattern, market, ticker, name) for matching by name."""
    from .insiders import tracked
    from .news import short_name
    with get_engine().connect() as conn:
        pairs = tracked(conn)
        names = {(r[0], r[1]): (r[2], r[3]) for r in conn.execute(
            select(companies.c.market, companies.c.ticker, companies.c.name_en, companies.c.name_local))}
        sites = {(r[0], r[1]): r[2] for r in conn.execute(select(company_sites.c.market, company_sites.c.ticker,
                                                                  company_sites.c.url)) if r[2]}
    from .irwatch import watched
    for key, entry in watched().items():
        m, t = key.split(":", 1)
        sites.setdefault((m, t), entry.get("url"))
    by_domain, by_name = {}, []
    for p in pairs:
        if p in sites:
            by_domain[_base(urlparse(sites[p]).netloc)] = p
        en, local = names.get(p, ("", ""))
        for n in {short_name(en), short_name(local or "")}:
            if n and len(n) >= 4:
                by_name.append((re.compile(rf"(?<![\w]){re.escape(n)}(?![\w])", re.I), p[0], p[1], en))
    return by_domain, by_name


def refresh(limit: int = 60) -> int:
    """Worker step: read new emails in the IR inbox."""
    if not configured():
        return 0
    state = _state()
    try:
        box = imaplib.IMAP4_SSL(get_secret("IR_EMAIL_HOST", "imap.gmail.com"), timeout=30)
        box.login(get_secret("IR_EMAIL_ADDRESS"), get_secret("IR_EMAIL_APP_PASSWORD").replace(" ", ""))
        box.select("INBOX", readonly=True)
        last = int(state.get("last_uid") or 0)
        if last:
            typ, data = box.uid("search", None, f"UID {last + 1}:*")
        else:
            since = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%d-%b-%Y")
            typ, data = box.uid("search", None, f"SINCE {since}")
        uids = [int(u) for u in (data[0] or b"").split() if int(u) > last][:limit]
        messages = []
        for uid in uids:
            typ, raw = box.uid("fetch", str(uid), "(BODY.PEEK[])")
            if raw and raw[0] and isinstance(raw[0], tuple):
                messages.append((uid, email.message_from_bytes(raw[0][1])))
        box.logout()
        state["error"] = ""
    except (imaplib.IMAP4.error, OSError) as exc:
        state["error"] = f"{exc.__class__.__name__}: {str(exc)[:120]}"
        state["checked"] = datetime.now(timezone.utc).isoformat()
        _save(state)
        log.warning("IR inbox read failed: %s", exc)
        return 0
    stored = _file(messages, state) if messages else 0
    if uids:
        state["last_uid"] = max(uids)
    state["checked"] = datetime.now(timezone.utc).isoformat()
    state["stored"] = int(state.get("stored") or 0) + stored
    _save(state)
    return stored


def _file(messages: list, state: dict) -> int:
    from .translate import looks_english, translate_lines
    by_domain, by_name = _index()
    address = get_secret("IR_EMAIL_ADDRESS")
    stored = 0
    unmatched = state.get("unmatched", [])
    for uid, msg in messages:
        subject = " ".join(_dec(msg.get("Subject")).split()) or "(no subject)"
        from_name, from_addr = parseaddr(_dec(msg.get("From")))
        msgid = (msg.get("Message-ID") or f"{uid}").strip()
        try:
            when = parsedate_to_datetime(msg.get("Date")).astimezone(timezone.utc)
        except (TypeError, ValueError):
            when = datetime.now(timezone.utc)
        text, urls = _body(msg)
        hit = by_domain.get(_base(from_addr.split("@")[-1]))
        if not hit:
            hay = f"{from_name} {subject}"
            hit = next(((m, t) for rx, m, t, _ in by_name if rx.search(hay)), None)
        if not hit:
            hit = next(((m, t) for rx, m, t, _ in by_name if rx.search(text[:1500])), None)
        gmail = f"https://mail.google.com/mail/u/?authuser={quote(address)}#search/rfc822msgid%3A{quote(msgid.strip('<>'))}"
        if not hit:
            unmatched.insert(0, {"title": subject, "link": gmail, "source": f"Email from {from_name or from_addr}",
                                 "published": when.isoformat()})
            continue
        market, ticker = hit
        site_dom = next((d for d, p in by_domain.items() if p == hit), "")
        link = next((u for u in urls if site_dom and site_dom in u), None) or \
            next((u for u in urls if re.search(r"\.pdf|press|release|news|report|result", u, re.I)), None) or gmail
        try:
            title_en = subject if looks_english(subject) else (translate_lines([subject], "auto") or [subject])[0]
        except Exception:
            title_en = subject
        with get_engine().connect() as conn:
            name = conn.execute(select(companies.c.name_en).where(companies.c.market == market,
                                                                  companies.c.ticker == ticker)).scalar() or ticker
        try:
            with get_engine().begin() as conn:
                conn.execute(insert(filings).values(
                    uid=f"{market}:MAIL:{hashlib.sha1(msgid.encode()).hexdigest()[:16]}", market=market, ticker=ticker,
                    company_name=name, filed_date=when.date(), title_local=subject, title_en=title_en,
                    filer=f"IR email · {from_name or from_addr}", url=link, notified=False, created_at=utcnow()))
            stored += 1
        except IntegrityError:
            pass
    state["unmatched"] = unmatched[:60]
    return stored
