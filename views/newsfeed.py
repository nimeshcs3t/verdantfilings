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
         "My websites", "Substack"]
SMALL_USD = 2e9            # 'smaller companies': market value under $2bn
# Newswires companies publish their own releases through.
WIRES = re.compile(r"business ?wire|pr ?newswire|globe ?newswire|cision|accesswire|newsfile|\bmfn\b|notified|"
                   r"eqs|dgap|ritzau|newsweb|euronext|nasdaq omx|investegate|rns\b|marketwired|prweb|einpresswire|"
                   r"newswire|korea ?newswire|press release", re.I)
KIND_COLOUR = {"Company news": "var(--ink)", "Press releases": "#4DD0E1", "My websites": "#9CCC65", "Investor pages": "var(--pine)", "IR emails": "#FFD24D",
               "Local news": "var(--cyan)", "Defence": "#FF8A65", "Tel Aviv (TV10)": "#C792EA", "Substack": "#33D17A",
               "Company website": "#80CBC4", "Filings": "#FFB000"}


def hidden_sources(user_id: str) -> set:
    """Websites and outlets you chose never to see in News and Today's headlines."""
    from services import settings as settings_svc
    return set(settings_svc.get(user_id).get("news_hidden") or [])


def drop_hidden(items: list[dict], hidden: set) -> list[dict]:
    if not hidden:
        return items
    low = {h.lower() for h in hidden}
    return [i for i in items if (i.get("source") or "").lower() not in low]


def _now() -> datetime:
    return datetime.now(timezone.utc)


@st.cache_data(ttl=600, show_spinner=False, max_entries=300)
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


def stored_page_items(cos: dict, days: int = 120) -> list[dict]:
    """Dated entries already read from each company's investor page and newsroom (kept by the worker)."""
    from services import irwatch
    watched = irwatch.watched()
    since = (_now() - timedelta(days=days)).date().isoformat()
    out = []
    for (m, t), name in cos.items():
        for page, label in (("", "Investor page"), ("#news", "Newsroom")):
            e = watched.get(f"{m}:{t}{page}")
            for i in (e or {}).get("items") or []:
                if not isinstance(i, dict) or not i.get("date") or i["date"] < since or not i.get("link"):
                    continue
                try:
                    when = datetime.fromisoformat(i["date"])
                except ValueError:
                    continue
                out.append({"kind": "Investor pages", "company": t, "market": m, "title": i.get("title") or "",
                            "link": i["link"], "source": f"{name} {label.lower()}", "date_only": len(i["date"]) <= 10,
                            "published": when if when.tzinfo else when.replace(tzinfo=timezone.utc)})
    return out


@st.cache_data(ttl=3 * 3600, show_spinner=False, max_entries=300)
def company_site_items(urls: tuple, name: str, ticker: str, market: str) -> list[dict]:
    """News from the company's own website, investor page and newsroom: read live from each page, and from Google's
    index of the site (which also covers sites built with scripts that can't be read directly)."""
    from urllib.parse import urlparse
    from services.news import google_news
    out, domains = [], set()
    for label, url in urls:
        if not url:
            continue
        domains.add(urlparse(url if "//" in url else f"https://{url}").netloc.lower().removeprefix("www."))
        for i in site_items(url, f"{name} {label.lower()}", ""):
            out.append({**i, "kind": "Company website", "company": ticker, "market": market})
    for d in sorted(x for x in domains if x):
        for i in google_news(f"site:{d}", limit=40):
            out.append({**i, "kind": "Company website", "company": ticker, "market": market,
                        "source": i.get("source") or d})
    return out


def company_filings_items(market: str, ticker: str, days: int = 365) -> list[dict]:
    """The company's own filings (exchange releases) as stream items."""
    since = (_now() - timedelta(days=days)).date()
    with get_engine().connect() as conn:
        rows = conn.execute(select(filings.c.uid, filings.c.title_en, filings.c.title_local, filings.c.url,
                                   filings.c.filer, filings.c.filed_date, filings.c.created_at)
                            .where(filings.c.market == market, filings.c.ticker == ticker, filings.c.filed_date >= since,
                                   ~filings.c.uid.like("%:WEB:%"), ~filings.c.uid.like("%:MAIL:%"))
                            .order_by(filings.c.filed_date.desc()).limit(200)).mappings().all()
    out = []
    for r in rows:
        when = r["created_at"] if r["created_at"] and r["created_at"].date() == r["filed_date"] else None
        if when is not None and when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        out.append({"kind": "Filings", "company": ticker, "market": market,
                    "title": r["title_en"] or r["title_local"] or "",
                    "title_local": r["title_local"] if r["title_local"] != r["title_en"] else "",
                    "link": r["url"] or "", "source": r["filer"] or "Exchange filing", "date_only": when is None,
                    "published": when or datetime.combine(r["filed_date"], datetime.min.time(), timezone.utc)})
    return out


def _parallel(fn, jobs: list[tuple], workers: int = 12, timeout: float | None = None) -> tuple[list, bool]:
    """Run fn(*job) for every job at once; results in job order. Jobs still running after `timeout` seconds are left
    to finish in the background (their results land in the cache for the next page load) and skipped this time."""
    from concurrent.futures import ThreadPoolExecutor, wait
    if not jobs:
        return [], False
    pool = ThreadPoolExecutor(max_workers=min(workers, len(jobs)))
    futs = [pool.submit(fn, *j) for j in jobs]
    done, pending = wait(futs, timeout=timeout)
    pool.shutdown(wait=False)
    return [f.result() if f in done and not f.exception() else [] for f in futs], bool(pending)


_RESULTS: dict = {}            # finished streams, kept 5 minutes: moving between pages doesn't refetch everything
FRESH_SECONDS = 300


def collect(user: dict, kinds: list[str], cos: dict, per_company: int = 8) -> list[dict]:
    """cos: {(market, ticker): name}. Returns items tagged with kind and company."""
    import copy
    import time
    from services import settings as settings_svc
    prefs = settings_svc.get(user["id"])
    key = (user["id"], tuple(sorted(kinds)), tuple(sorted(cos.items())), per_company,
           repr(prefs.get("news_sites")), repr(prefs.get("substack_feeds")))
    hit = _RESULTS.get(key)
    if hit and time.time() - hit[0] < FRESH_SECONDS:
        return copy.deepcopy(hit[1])
    items, complete = _collect(user, kinds, cos, per_company)
    if complete:
        if len(_RESULTS) > 40:
            _RESULTS.clear()
        _RESULTS[key] = (time.time(), copy.deepcopy(items))
    return items


def _collect(user: dict, kinds: list[str], cos: dict, per_company: int) -> tuple[list[dict], bool]:
    complete = True
    from services.pipeline import get_company
    from .components import cached_defence_news, cached_english_news, cached_local_news, cached_tv10
    items = []
    if "Company news" in kinds or "Press releases" in kinds:
        from services.news import short_name
        n = max(per_company, 12) if "Press releases" in kinds else per_company
        pairs = list(cos.items())[:60]

        def _news(name, t, m):
            try:
                return cached_english_news(name, t, n, m)
            except Exception:
                return []
        got, late = _parallel(_news, [(name, t, m) for (m, t), name in pairs], timeout=15)
        complete &= not late
        for ((m, t), name), news_items in zip(pairs, got):
            short = short_name(name).lower()
            for i in news_items:
                src = (i.get("source") or "")
                own = bool(WIRES.search(src) or WIRES.search(i.get("link") or "") or (short and short in src.lower()))
                kind = "Press releases" if own else "Company news"
                if kind in kinds:
                    items.append({**i, "kind": kind, "company": t, "market": m})
    if "Local news" in kinds:
        jobs = []
        for (m, t), name in list(cos.items())[:30]:
            comp = get_company(m, t, resolve=False) or {}
            local = comp.get("name_local")
            if m not in ("US", "OT") and local and local != name:
                jobs.append((m, t, local))

        def _local(m, t, local):
            try:
                return [{**i, "kind": "Local news", "company": t, "market": m} for i in cached_local_news(m, local, 6)]
            except Exception:
                return []
        got, late = _parallel(_local, jobs, timeout=15)
        for g in got:
            items += g
        complete &= not late
    if "Investor pages" in kinds or "IR emails" in kinds:
        items += [i for i in ir_items(tuple(cos)) if i["kind"] in kinds]
        if "Investor pages" in kinds:            # what's on each watched page now, not only links added since
            items += stored_page_items(cos)
        if "IR emails" in kinds:
            from services import irmail
            items += [{**i, "kind": "IR emails", "company": ""} for i in irmail.unmatched()]
    if "Defence" in kinds:
        for i in cached_defence_news("All"):
            items.append({**i, "kind": "Defence", "company": "", "source": f'{i.get("region") or ""} · {i.get("source") or ""}'.strip(" ·")})
    if "Tel Aviv (TV10)" in kinds:
        for i in cached_tv10():
            items.append({**i, "kind": "Tel Aviv (TV10)", "company": ""})
    if "My websites" in kinds:
        from services import settings as settings_svc
        sites = settings_svc.get(user["id"]).get("news_sites") or []
        # all sites at once, each cached 30 minutes; a slow site shows up on the next load instead of holding this one
        got, late = _parallel(_site_safe, [(s_,) for s_ in sites], workers=16, timeout=10)
        for g in got:
            items += g
        complete &= not late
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
                              "kind": "Substack", "company": hit,
                              "market": next((m for (m, t) in cos if t == hit), "")})
    items = [i for i in items if not news.is_page(i)]          # quote and statistics pages aren't news
    items = mention(items, cos)
    return tag(items, user), complete


@st.cache_data(ttl=12 * 3600, show_spinner=False, max_entries=300)
def mcap_usd(market: str, ticker: str) -> float | None:
    """Market value in US dollars from shares outstanding and the last close, where both are known."""
    from sqlalchemy import select as _sel
    from core.db import company_meta
    from services import portfolio, prices
    with get_engine().connect() as conn:
        shares = conn.execute(_sel(company_meta.c.shares).where(company_meta.c.market == market,
                                                               company_meta.c.ticker == ticker)).scalar()
    if not shares:
        return None
    try:
        h = portfolio.price_history(market, ticker, years=0.05)
        if not h:
            return None
        cur = portfolio.CURRENCY.get(market, "USD")
        fx = 1.0 if cur == "USD" else (prices.fx_history(cur, 1) or [(None, None)])[-1][1]
        return shares * h[-1][1] * fx if fx else None
    except Exception:
        return None


def is_smaller(market: str, ticker: str) -> bool:
    """Non-US companies, and US companies worth under $2bn (when the value is known)."""
    if market and market not in ("US",):
        return True
    v = mcap_usd(market, ticker) if market and ticker else None
    return v is not None and v < SMALL_USD


def tag(items: list[dict], user: dict) -> list[dict]:
    """Add each item's sector (your own sectors from the Sectors & themes settings; Defence for defence news) and
    whether it's about a smaller or non-US company."""
    from services import groups
    try:
        sectors = groups.assignments(user["id"])
    except Exception:
        sectors = {}
    # look up each company's sector and size once, all at once (each is cached for hours)
    keys = sorted({(i.get("market") or "", i.get("company") or "") for i in items if i.get("company")})
    _parallel(lambda m, t: (_auto_sector(m, t), is_smaller(m, t)), keys, timeout=20)
    for i in items:
        if not i.get("sector"):
            key = (i.get("market") or "", i.get("company") or "")
            name = ((sectors.get(key) or {}).get("sector") or {}).get("name")
            if not name and key[1]:
                name = _auto_sector(*key)
            i["sector"] = name or {"Defence": "Defence", "Tel Aviv (TV10)": "Israel market",
                                   "Substack": "Newsletters"}.get(i["kind"], "Unassigned")
        i["smaller"] = is_smaller(i.get("market") or "", i.get("company") or "") if i.get("company") else \
            i["kind"] in ("Tel Aviv (TV10)",) or i.get("region") in ("Korea", "Israel", "Europe")
    return items


@st.cache_data(ttl=24 * 3600, show_spinner=False, max_entries=300)
def _auto_sector(market: str, ticker: str) -> str | None:
    from services.consensus import sector
    try:
        return sector(market, ticker)
    except Exception:
        return None


def _site_safe(site: dict) -> list[dict]:
    try:
        return site_items(site["url"], site.get("name") or site["url"], site.get("sector") or "")
    except Exception:
        return []


@st.cache_data(ttl=1800, show_spinner=False, max_entries=300)
def site_items(url: str, name: str, sector: str) -> list[dict]:
    """A news website the member added: its feed, or its news page read like an investor page."""
    from services import irwatch
    try:
        rows = irwatch.entries(url)
    except Exception:
        return []
    out = []
    for e in rows[:30]:
        when = None
        if e.get("date"):
            try:
                when = datetime.fromisoformat(e["date"])
                when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
            except ValueError:
                when = None
        out.append({"title": e["title"], "link": e["link"], "source": name, "published": when, "kind": "My websites",
                    "company": "", "sector": sector or "Unassigned", "summary": e.get("summary", ""),
                    "date_only": bool(e.get("date")) and len(str(e["date"])) <= 10})
    # Hebrew, Ukrainian or other non-English headlines (TV10, Militarnyi): translated, original kept underneath
    from services.translate import looks_english, translate_lines
    todo = [i for i in out if not looks_english(i["title"])]
    if todo:
        try:
            english = translate_lines([i["title"] for i in todo], "auto")
            for i, en in zip(todo, english):
                if en and en != i["title"]:
                    i["title_local"], i["title"] = i["title"], en
        except Exception:
            pass
    return out


def dedupe(items: list[dict]) -> list[dict]:
    seen, out = set(), []
    for i in sorted(items, key=lambda n: (n.get("published") or _now()).timestamp(), reverse=True):
        key = re.sub(r"[^a-z0-9]+", " ", (i.get("title") or "").lower()).strip()[:80]
        if key and key not in seen:
            seen.add(key)
            out.append(i)
    return out


def apply_filters(items: list[dict], days: int | None = None, major_only: bool = False, text: str = "",
                  companies: set | None = None, sectors: set | None = None, smaller: bool = False,
                  sites: set | None = None, mine_only: bool = False) -> list[dict]:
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
        if sectors and i.get("sector") not in sectors:
            continue
        if smaller and not i.get("smaller"):
            continue
        if sites is not None and i["kind"] == "My websites" and i.get("source") not in sites:
            continue
        if mine_only and not i.get("company"):
            continue
        out.append(i)
    return out


def when_html(i: dict) -> str:
    """'12 Dec 14:05 · 2 h ago' in your time zone; just the day when the site gives no time."""
    from zoneinfo import ZoneInfo
    from core.config import app_tz
    p = i.get("published")
    if not p:
        return '<span title="The site gives no date for this article">no date</span>'
    p = p if p.tzinfo else p.replace(tzinfo=timezone.utc)
    local = p.astimezone(ZoneInfo(app_tz()))
    year = "" if local.year == _now().year else f" {local.year}"
    if i.get("date_only"):
        return esc(f"{local:%a %d %b}{year}")
    return f'<b>{esc(f"{local:%a %d %b}{year} {local:%H:%M}")}</b> · {esc(relative_time(p))}'


def mention(items: list[dict], cos: dict) -> list[dict]:
    """Defence, TV10, Substack and website articles that name one of your companies get that company's tag."""
    from services.news import short_name
    tests = []
    for (m, t), name in cos.items():
        short = short_name(name or "")
        if len(short) < 4:
            continue
        words = [short] + ([short.split()[0]] if len(short.split()) > 1 and len(short.split()[0]) >= 6 else [])
        tests.append((m, t, re.compile(r"(?<![\w])(" + "|".join(re.escape(w) for w in words) + r")(?![\w])", re.I)))
    for i in items:
        if i.get("company"):
            continue
        text = f'{i.get("title") or ""} {i.get("title_local") or ""}'
        hit = next(((m, t) for m, t, rx in tests if rx.search(text)), None)
        if hit:
            i["market"], i["company"], i["mention"] = hit[0], hit[1], True
    return items


def render(items: list[dict], limit: int = 80) -> str:
    rows = []
    for i in items[:limit]:
        colour = KIND_COLOUR.get(i["kind"], "var(--muted)")
        co = (f'<a class="nf-co" href="/company?m={esc(i.get("market") or "")}&t={esc(i["company"])}" target="_self" '
              f'title="Open the company page">{esc(i["company"])}</a>') if i.get("company") else ""
        sec = (f'<span class="nf-sec">{esc(i["sector"])}</span>' if i.get("sector") and i["sector"] != "Unassigned"
               else "")
        orig = f'<div class="news-orig ko">{esc(i["title_local"])}</div>' if i.get("title_local") else ""
        link = esc(i.get("link") or "#")
        rows.append(f'<div class="nf"><div class="nf-top"><span class="nf-kind" style="color:{colour};border-color:{colour}">'
                    f'{esc(i["kind"])}</span>{co}{sec}<span class="nf-meta">{esc(i.get("source") or "")}</span>'
                    f'<span class="nf-when">{when_html(i)}</span></div>'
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
