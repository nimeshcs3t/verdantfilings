"""One news stream from every source the app reads, used by the News page and Today's Headlines.

Kinds: Company news (Google News + Yahoo Finance, only headlines that name the company), Local news (translated),
Investor pages (new links on watched IR pages), IR emails (the IR inbox), Defence, Tel Aviv (TV10), Substack."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import streamlit as st
from sqlalchemy import or_, select

from core.db import filings, get_engine
from core.ui import esc, relative_time
from services import news

KINDS = ["Company news", "Press releases", "Investor pages", "IR emails", "Local news", "Defence", "Tel Aviv (TV10)",
         "Substack"]
# Newswires companies publish their own releases through.
WIRES = re.compile(r"business ?wire|pr ?newswire|globe ?newswire|cision|accesswire|newsfile|\bmfn\b|notified|"
                   r"eqs|dgap|ritzau|newsweb|euronext|nasdaq omx|investegate|rns\b|marketwired|prweb|einpresswire|"
                   r"newswire|korea ?newswire|press release", re.I)
KIND_COLOUR = {"Company news": "var(--ink)", "Press releases": "#4DD0E1", "Investor pages": "var(--pine)", "IR emails": "#FFD24D",
               "Local news": "var(--cyan)", "Defence": "#FF8A65", "Tel Aviv (TV10)": "#C792EA", "Substack": "#33D17A"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


@st.cache_data(ttl=600, show_spinner=False)
def ir_items(pairs: tuple, days: int = 60) -> list[dict]:
    """New investor-page links and IR emails stored as filings for these companies."""
    since = (_now() - timedelta(days=days)).date()
    keys = {f"{m}:{t}" for m, t in pairs}
    with get_engine().connect() as conn:
        rows = conn.execute(select(filings.c.uid, filings.c.market, filings.c.ticker, filings.c.company_name,
                                   filings.c.title_en, filings.c.title_local, filings.c.url, filings.c.filer,
                                   filings.c.filed_date, filings.c.created_at)
                            .where(or_(filings.c.uid.like("%:WEB:%"), filings.c.uid.like("%:MAIL:%")),
                                   filings.c.filed_date >= since)
                            .order_by(filings.c.filed_date.desc()).limit(600)).mappings().all()
    out = []
    for r in rows:
        if f'{r["market"]}:{r["ticker"]}' not in keys:
            continue
        when = r["created_at"]
        if when is not None and when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        out.append({"kind": "IR emails" if ":MAIL:" in r["uid"] else "Investor pages", "company": r["ticker"],
                    "market": r["market"], "title": r["title_en"] or r["title_local"] or "",
                    "title_local": r["title_local"] if r["title_local"] != r["title_en"] else "",
                    "link": r["url"] or "", "source": r["filer"] or r["company_name"],
                    "published": when or datetime.combine(r["filed_date"], datetime.min.time(), timezone.utc)})
    return out


def collect(user: dict, kinds: list[str], cos: dict, per_company: int = 8) -> list[dict]:
    """cos: {(market, ticker): name}. Returns items tagged with kind and company."""
    from services.pipeline import get_company
    from .components import cached_defence_news, cached_english_news, cached_local_news, cached_tv10
    items = []
    if "Company news" in kinds or "Press releases" in kinds:
        from services.news import short_name
        for (m, t), name in list(cos.items())[:30]:
            short = short_name(name).lower()
            for i in cached_english_news(name, t, max(per_company, 12) if "Press releases" in kinds else per_company, m):
                src = (i.get("source") or "")
                own = bool(WIRES.search(src) or WIRES.search(i.get("link") or "") or (short and short in src.lower()))
                kind = "Press releases" if own else "Company news"
                if kind in kinds:
                    items.append({**i, "kind": kind, "company": t, "market": m})
    if "Local news" in kinds:
        for (m, t), name in list(cos.items())[:12]:
            comp = get_company(m, t, resolve=False) or {}
            local = comp.get("name_local")
            if m in ("US", "OT") or not local or local == name:
                continue
            for i in cached_local_news(m, local, 6):
                items.append({**i, "kind": "Local news", "company": t, "market": m})
    if "Investor pages" in kinds or "IR emails" in kinds:
        items += [i for i in ir_items(tuple(cos)) if i["kind"] in kinds]
        if "IR emails" in kinds:
            from services import irmail
            items += [{**i, "kind": "IR emails", "company": ""} for i in irmail.unmatched()]
    if "Defence" in kinds:
        for i in cached_defence_news("All"):
            items.append({**i, "kind": "Defence", "company": "", "source": f'{i.get("region") or ""} · {i.get("source") or ""}'.strip(" ·")})
    if "Tel Aviv (TV10)" in kinds:
        for i in cached_tv10():
            items.append({**i, "kind": "Tel Aviv (TV10)", "company": ""})
    if "Substack" in kinds:
        from services import settings as settings_svc
        from services import substack
        from .substack_page import _posts
        follows = tuple(settings_svc.get(user["id"]).get("substack_feeds") or [])
        if follows:
            tests = [(t, substack.matcher(name, t)) for (m, t), name in cos.items()]
            for p in _posts(follows, 14):
                text = f'{p["title"]} {p["summary"]} {p["body"][:6000]}'
                hit = next((t for t, test in tests if test(text)), "")
                items.append({"title": p["title"], "link": p["link"], "source": p["source"], "published": p["published"],
                              "kind": "Substack", "company": hit})
    return items


def dedupe(items: list[dict]) -> list[dict]:
    seen, out = set(), []
    for i in sorted(items, key=lambda n: (n.get("published") or _now()).timestamp(), reverse=True):
        key = re.sub(r"[^a-z0-9]+", " ", (i.get("title") or "").lower()).strip()[:80]
        if key and key not in seen:
            seen.add(key)
            out.append(i)
    return out


def apply_filters(items: list[dict], days: int | None = None, major_only: bool = False, text: str = "",
                  companies: set | None = None) -> list[dict]:
    out = []
    since = _now() - timedelta(days=days) if days else None
    word = text.strip().lower()
    for i in items:
        if since and i.get("published") and i["published"] < since:
            continue
        if major_only and i["kind"] in ("Company news", "Local news", "Defence") and not news.is_major(i):
            continue
        if word and word not in f'{i.get("title", "")} {i.get("source", "")}'.lower():
            continue
        if companies and i.get("company") not in companies:
            continue
        out.append(i)
    return out


def render(items: list[dict], limit: int = 80) -> str:
    rows = []
    for i in items[:limit]:
        colour = KIND_COLOUR.get(i["kind"], "var(--muted)")
        co = (f'<a class="nf-co" href="/company?m={esc(i.get("market") or "")}&t={esc(i["company"])}" target="_blank" '
              f'rel="noopener" title="Open the company page">{esc(i["company"])}</a>') if i.get("company") else ""
        orig = f'<div class="news-orig ko">{esc(i["title_local"])}</div>' if i.get("title_local") else ""
        link = esc(i.get("link") or "#")
        rows.append(f'<div class="nf"><div class="nf-top"><span class="nf-kind" style="color:{colour};border-color:{colour}">'
                    f'{esc(i["kind"])}</span>{co}<span class="nf-meta">{esc(i.get("source") or "")}'
                    f'{" · " + esc(relative_time(i["published"])) if i.get("published") else ""}</span></div>'
                    f'<a href="{link}" target="_blank" rel="noopener noreferrer">{esc(i.get("title") or "")}</a>{orig}</div>')
    return "".join(rows) or '<div class="empty">Nothing matches these filters.</div>'


def page_items_html(items: list, limit: int = 40) -> str:
    """A watched page's items grouped by type, newest first: date, title, summary and the full text where the site
    gives it."""
    norm = []
    for i in items[:limit]:
        if isinstance(i, dict):
            norm.append(i)
        else:                                              # older stored format: [link, title]
            from services.irwatch import kind_of
            norm.append({"link": i[0], "title": i[1], "date": "", "summary": "", "text": "", "type": kind_of(i[1])})
    groups: dict = {}
    for i in sorted(norm, key=lambda x: x.get("date") or "", reverse=True):
        groups.setdefault(i.get("type") or "Other news", []).append(i)
    order = [t for t, _ in __import__("services.irwatch", fromlist=["TYPES"]).TYPES] + ["Reports & documents", "Other news"]
    out = []
    for t in sorted(groups, key=lambda g: order.index(g) if g in order else 99):
        rows = []
        for i in groups[t]:
            text = i.get("text") or ""
            more = (f'<details class="pi-more"><summary>Full text</summary><div>{esc(text)}</div></details>'
                    if len(text) > len(i.get("summary") or "") + 40 else "")
            rows.append(f'<div class="pi"><span class="pi-d">{esc(i.get("date") or "")}</span><div>'
                        f'<a href="{esc(i["link"])}" target="_blank" rel="noopener noreferrer">{esc(i["title"])}</a>'
                        + (f'<div class="pi-s">{esc(i["summary"][:300])}</div>' if i.get("summary") else "")
                        + more + "</div></div>")
        out.append(f'<div class="pi-type">{esc(t)} <span>{len(groups[t])}</span></div>' + "".join(rows))
    return "".join(out)


def on_pages_now(cos: dict, picked: set | None = None) -> str:
    """What's on each watched investor page and newsroom right now, grouped by company (links have no dates)."""
    from services import irwatch
    watched = irwatch.watched()
    blocks = []
    for (m, t), name in sorted(cos.items(), key=lambda kv: (kv[1] or "").lower()):
        if picked and t not in picked:
            continue
        for page, label in (("", "Investor page"), ("#news", "Newsroom")):
            e = watched.get(f"{m}:{t}{page}")
            if not e or not e.get("items"):
                continue
            rows = page_items_html(e["items"])
            blocks.append(f'<div class="pane-h" style="margin-top:10px">{esc(name)} ({esc(t)}) · {label}'
                          f'<span><a href="{esc(e["url"])}" target="_blank" rel="noopener noreferrer">open page ↗</a></span></div>{rows}')
    return "".join(blocks)
