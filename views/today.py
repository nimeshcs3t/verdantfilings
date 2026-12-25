import re
from datetime import date, datetime, timedelta, timezone

import streamlit as st

from core.config import direct_fetch
from core.db import as_utc
from core.ui import chip_html, co_link, esc, html_block, logo_html, long_date, page_header, relative_time
from services import events as events_svc, personal, portfolio as portfolio_svc, watch
from services.classify import ORDER, categorize, label
from services.pipeline import filings_for, sync_company
from sources import get_source

from .components import (add_company_form, cached_defence_news, cached_english_news, cached_tv10, histories,
                         render_filing, render_news)

PERIODS = {"Last 3 days": 2, "Today": 0, "Last 7 days": 6, "Last 30 days": 29}   # days before today


def page() -> None:
    user = st.session_state["user"]
    wl = watch.get_watchlist(user["id"])
    markets = sorted({w["market"] for w in wl}) or ["KR"]
    today = date.today()          # the app's day (US Eastern unless APP_TIMEZONE says otherwise)

    if not wl:
        page_header(long_date(today), "Add the companies you follow and their filings will show up here each day.")
        add_company_form(user, key="today-empty")
        return

    errors, waiting = [], [w["name_en"] for w in wl if not w.get("last_synced")]
    if direct_fetch():
        with st.spinner("Checking regulators for new filings"):
            for w in wl:
                try:
                    sync_company(w["market"], w["ticker"])
                except Exception:
                    errors.append(w["name_en"])
    synced = [as_utc(w["last_synced"]) for w in wl if w.get("last_synced")]

    all_wl = wl
    choice = st.session_state.get("today-market") or "All"
    if len(markets) > 1 and choice != "All":
        wl = [w for w in wl if get_source(w["market"]).country == choice] or all_wl

    period = st.session_state.get("today-period") or "Last 3 days"
    if period not in PERIODS:
        period = "Last 3 days"
    since = today - timedelta(days=PERIODS[period])
    rows = filings_for([(w["market"], w["ticker"]) for w in wl], since)
    rows.sort(key=lambda r: (r["filed_date"], r["uid"]), reverse=True)
    for r in rows:
        r["category"] = categorize(r["title_en"], r["title_local"], r.get("price_sensitive"))
    from services.personal import get_prefs
    if get_prefs(user["id"]).get("skip_insider"):          # compiled on the Insider trades page instead
        rows = [r for r in rows if r["category"] != "insider"]

    n = len(wl)
    yours = "your company" if n == 1 else f"your {n} companies"
    companies_with = len({(r["market"], r["ticker"]) for r in rows})
    source_txt = yours if n == 1 else f"{companies_with} of {yours}"
    if period == "Today":
        noun = "filing" if len(rows) == 1 else "filings"
        subtitle = (f"{len(rows)} {noun} from {source_txt} today." if rows else
                    ("Your company hasn't filed yet today." if n == 1 else f"None of {yours} has filed yet today."))
    else:
        subtitle = f"{len(rows)} filings from {source_txt}, {period.lower()}."
    head, pf = st.columns([2.2, 1], gap="medium", vertical_alignment="top")
    with head:
        page_header(long_date(today), subtitle)
        from services.quotes import for_day
        q_text, q_who, q_where = for_day(today)
        html_block(f'<div class="quote"><div class="q">{esc(q_text)}</div>'
                   f'<div class="by">{esc(q_who)}{(", " + esc(q_where)) if q_where else ""}</div></div>')
    with pf.container(key="today-pf"):
        dashboard(user, all_wl)

    left, main, side = st.columns([1.2, 1.8, 0.9], gap="small")
    with left.container(key="today-left"):
        monitor(user, all_wl, rows, period)
    with main.container(key="today-mid"):
        html_block(f'<div class="pane-h">Filings<span>{len(rows)} · {esc(period.lower())} · newest first</span></div>')
        cols = st.container(key="today-filters").columns(4)
        cols[0].selectbox("Period", list(PERIODS), key="today-period",
                          help="Days start at midnight US Eastern time.")
        cols[1].selectbox("View", ["By time", "By company"], key="today-view")
        cols[2].selectbox("Sort", ["Newest first", "Most important first"], key="today-sort")
        if len(markets) > 1:
            cols[3].selectbox("Country", ["All"] + [get_source(m).country for m in markets], key="today-market")

        if st.session_state.get("today-sort") == "Most important first":
            from services.importance import score as importance_score
            rows.sort(key=lambda r: (-importance_score(r), r["filed_date"]), reverse=False)
        present = [k for k in ORDER if any(r["category"] == k for r in rows)]
        counts = {k: sum(r["category"] == k for r in rows) for k in present}
        if present:
            html_block(category_css(present))
            picked = st.pills("Categories", present, selection_mode="multi", key="today-cats",
                              format_func=lambda k: f"{label(k)} {counts.get(k, 0)}", label_visibility="collapsed") or []
            if picked:
                rows = [r for r in rows if r["category"] in picked]

        if errors:
            st.caption("Couldn't reach the regulator for: " + ", ".join(errors) + ". Showing saved filings.")
        notes = []
        if synced:
            notes.append(f"Last checked {relative_time(min(synced))}")
        if waiting:
            notes.append("loading filings for " + ", ".join(waiting))
        if notes:
            text = ". ".join(notes)
            st.caption(text[:1].upper() + text[1:] + ".")
        if not rows:
            html_block('<div class="empty">Nothing filed in this period. Filings usually arrive during '
                       'local business hours. Try a longer period above.</div>')

        stars = personal.flags(user["id"])
        hist = histories([(r["market"], r["ticker"]) for r in rows])
        label_country = len(markets) > 1 and choice == "All"
        if (st.session_state.get("today-view") or "By time") == "By company":
            groups: dict[tuple[str, str], list[dict]] = {}
            for r in rows:
                groups.setdefault((r["market"], r["ticker"]), []).append(r)
            for (m, t), items in groups.items():
                name = items[0]["company_name"]
                country = f'<span class="fl-tk">{esc(get_source(m).country)}</span>' if label_country else ""
                html_block(f'<div class="group-head">{logo_html(name, t, market=m)}{esc(name)}<span class="fl-tk">{esc(t)}</span>'
                           f'{country}<span class="count">{len(items)} filing{"s" if len(items) != 1 else ""}</span></div>')
                for r in items:
                    render_filing(r, key="today", show_company=False, hist=hist.get((m, t)), stars=stars)
        else:
            from core.ui import day_heading
            by_day: dict = {}
            for r in rows:
                by_day.setdefault(r["filed_date"], []).append(r)
            for d, items in by_day.items():
                day_heading(d, len(items))
                for r in items:
                    render_filing(r, key="today", country=get_source(r["market"]).country if label_country else "",
                                  hist=hist.get((r["market"], r["ticker"])), stars=stars, show_date=False)
        for credit in sorted({get_source(r["market"]).attribution for r in rows} - {""}):
            st.caption(credit)

    with side.container(key="today-right"):
        coming = events_svc.upcoming([(w["market"], w["ticker"]) for w in all_wl], days=30)
        if coming:
            html_block('<div class="section" style="margin-top:.2rem">Coming up</div>' + "".join(
                f'<div class="ev-row"><b>{e["event_date"]:%d %b}</b>'
                + (f'<a href="{esc(e["url"])}" target="_blank" rel="noopener noreferrer" title="Open the filing this date '
                   f'comes from">{esc(e["label"])}</a>' if e.get("url") else esc(e["label"]))
                + f' {co_link(e["market"], e["ticker"], e["company_name"] or e["ticker"], "co-link ev-co")}</div>'
                for e in coming[:10]))
        html_block('<div class="section" style="margin-top:.2rem">Headlines</div>')
        from .filings import _pairs
        pairs = _pairs(user["id"], ["watchlist", "portfolio", "ideas"])
        options = {"All companies": None, **{f"{name} ({t})": (m, t, name) for (m, t), name in
                                             sorted(pairs.items(), key=lambda kv: (kv[1] or "").lower())}}
        chosen = options[st.selectbox("Company", list(options), key="today-news-co", label_visibility="collapsed",
                                      help="Pick a company to see every article and link about it")]
        if chosen:
            company_headlines(user, *chosen)
            return
        from . import newsfeed
        views = {"All": ["Company news", "Investor pages", "IR emails", "Defence", "Tel Aviv (TV10)", "My websites"],
                 "My companies": ["Company news"], "Smaller & non-US": ["Company news", "Press releases",
                                                                       "Investor pages", "IR emails", "Defence",
                                                                       "Tel Aviv (TV10)"],
                 "IR": ["Investor pages", "IR emails"], "Defence": ["Defence", "My websites"], "Israel": ["Tel Aviv (TV10)"]}
        feed = st.segmented_control("Headlines", list(views), default="All", key="today-news-kind",
                                    label_visibility="collapsed") or "All"
        with st.spinner("Loading headlines"):
            items = newsfeed.collect(user, views[feed], pairs, per_company=6)
        items = newsfeed.drop_hidden(newsfeed.dedupe(items), newsfeed.hidden_sources(user["id"]))
        if feed == "Smaller & non-US":
            items = [i for i in items if i.get("smaller")]
        if feed == "Defence":                     # your defence sites, not your tech or IPO ones
            items = [i for i in items if i["kind"] == "Defence" or i.get("sector") in
                     ("Defence", "Drones & unmanned", "Aerospace", "Space")]
        if feed == "All":                      # keep the mix: no single source takes the top of the list
            caps = {"Company news": 30, "Investor pages": 12, "IR emails": 12, "Defence": 15, "Tel Aviv (TV10)": 8,
                    "My websites": 25}
            used, mixed = {}, []
            for i in items:
                if used.get(i["kind"], 0) < caps.get(i["kind"], 10):
                    used[i["kind"]] = used.get(i["kind"], 0) + 1
                    mixed.append(i)
            items = mixed
        shown = st.session_state.get("today-news-n", 40)
        html_block(newsfeed.render(items, shown))
        if len(items) > shown:
            if st.button(f"Show more ({len(items) - shown} left)", key="today-news-more", type="tertiary",
                         icon=":material/expand_more:"):
                st.session_state["today-news-n"] = shown + 40
                st.rerun()
        st.caption("IR = new links on your companies' investor pages and emails from the IR inbox. Pick a company above "
                   "for everything about it, or open the News page for filters.")


def _dedupe(items: list[dict]) -> list[dict]:
    from services.news import is_page
    items = [i for i in items if not is_page(i)]          # quote and statistics pages aren't news
    seen, merged = set(), []
    undated = datetime.now(timezone.utc)          # TV10's section page gives no dates: treat as fresh
    for i in sorted(items, key=lambda n: (n.get("published") or undated).timestamp(), reverse=True):
        key = re.sub(r"[^a-z0-9]+", " ", (i.get("title") or "").lower()).strip()[:80]
        if key and key not in seen:
            seen.add(key)
            merged.append(i)
    return merged


def company_headlines(user: dict, market: str, ticker: str, name: str) -> None:
    """Everything about one company: its links, then every article found (English and local news, Yahoo Finance,
    TV10 for Tel Aviv, Substack posts that mention it), newest first."""
    from urllib.parse import quote_plus
    from services import irwatch
    from services import settings as settings_svc
    from services.logos import website
    from services.pipeline import get_company
    from services.prices import SUFFIX
    from sources.base import Company
    from .components import cached_local_news, cached_substack
    comp = get_company(market, ticker, resolve=False) or {"name_en": name, "name_local": name, "source_id": ticker}
    name_en = comp.get("name_en") or name or ticker
    src = get_source(market)
    links = []
    if src:
        try:
            links += src.external_links(Company(market, ticker, comp.get("source_id") or ticker,
                                                comp.get("name_local") or name_en, name_en))
        except Exception:
            pass
    site = website(market, ticker)
    if site:
        links.append(("Website", site))
    watch_entry = irwatch.get(market, ticker)
    if watch_entry:
        links.append(("Investor page", watch_entry["url"]))
    ysym = ticker if market == "US" else f"{ticker}{(SUFFIX.get(market) or [''])[0]}"
    if market in SUFFIX:
        links.append(("Yahoo Finance", f"https://finance.yahoo.com/quote/{quote_plus(ysym)}/news/"))
    links.append(("Google News", f"https://news.google.com/search?q={quote_plus(chr(34) + name_en + chr(34))}"))
    html_block('<div class="co-links">' + "".join(
        f'<a href="{esc(u)}" target="_blank" rel="noopener noreferrer">{esc(label)} ↗</a>' for label, u in links) + "</div>")
    if st.button(f"Open {name_en} in the app", key="today-news-open", icon=":material/arrow_outward:"):
        from core import nav
        nav.open_company(market, ticker)

    items = []
    with st.spinner(f"Collecting articles about {name_en}"):
        for i in cached_english_news(name_en, ticker, 40, market):
            items.append(i)
        if comp.get("name_local") and comp.get("name_local") != name_en:
            for i in cached_local_news(market, comp["name_local"], 20):
                items.append({**i, "source": f'{i.get("source") or ""} · translated'.strip(" ·")})
        first = next(iter(re.findall(r"[A-Za-z]{4,}", name_en)), "")     # TV10: Tel Aviv names, also dual listings
        for i in cached_tv10() if first else []:
            if re.search(rf"\b{re.escape(first)}\b", i["title"], re.I):
                items.append({**i, "source": "TV10"})
        follows = tuple(settings_svc.get(user["id"]).get("substack_feeds") or [])
        try:
            ss = cached_substack(name_en, ticker, follows)
            for p in (ss["posts"] if isinstance(ss, dict) else ss)[:10]:
                items.append({"title": p["title"], "link": p["link"], "published": p.get("published"),
                              "source": f'Substack · {p.get("source") or ""}'.strip(" ·")})
        except Exception:
            pass
    from . import newsfeed
    for i in newsfeed.ir_items(((market, ticker),)):
        items.append({**i, "source": f'{i["kind"]} · {i.get("source") or ""}'})
    merged = _dedupe(items)
    st.caption(f"{len(merged)} articles about {name_en}, newest first.")
    render_news(merged[:60])


def monitor(user: dict, wl: list[dict], rows: list[dict], period: str) -> None:
    """Left pane: watchlist prices with new-filing counts, then recent insider trades. Tickers open the company."""
    from core.terminal import open_link, panel
    from services import prices
    hist = histories([(w["market"], w["ticker"]) for w in wl])
    new = {}
    for r in rows:
        new[(r["market"], r["ticker"])] = new.get((r["market"], r["ticker"]), 0) + 1
    body = ""
    for w in wl:
        pair = (w["market"], w["ticker"])
        h = hist.get(pair) or []
        last = (f"{h[-1][1]:,.0f}" if h[-1][1] >= 10000 else f"{h[-1][1]:,.2f}") if h else "–"
        mv = prices.last_move(h) if h else None
        move = "" if mv is None else f'<span class="{"up" if mv > 0 else "down" if mv < 0 else "dim"}">{mv * 100:+.2f}%</span>'
        n = new.get(pair, 0)
        body += (f'<tr title="{esc(w["name_en"])}"><td class="l tk">{open_link(w["market"], w["ticker"], w["ticker"])}'
                 f' <span class="dim" style="color:var(--muted)">{esc(w["market"])}</span></td>'
                 f'<td class="l"><span class="nm">{esc(w["name_en"])}</span></td>'
                 f'<td>{last}</td><td>{move}</td><td class="opt">{prices.sparkline_svg(h, width=46, height=14) if h else ""}</td>'
                 f'<td>{f"<span style=color:var(--pine)>{n}</span>" if n else "<span class=dim>·</span>"}</td></tr>')
    markup = (f'<div class="pane-h">Watchlist<span>{len(wl)} names · new = filings, {esc(period.lower())}</span></div>'
              '<div class="mon-wrap"><table class="mon"><tr><th class="l">Ticker</th><th class="l">Name</th><th>Last</th>'
              f'<th>1D</th><th class="opt">30D</th><th>New</th></tr>{body}</table></div>')
    from .insiders_page import _trades
    since = date.today() - timedelta(days=30)
    try:
        tr = _trades({(w["market"], w["ticker"]): w["name_en"] for w in wl}, since)
    except Exception:
        tr = None
    if tr is not None and not tr.empty:
        buys = int((tr["Type"].isin(["Buy", "Increase"])).sum())
        sells = int((tr["Type"].isin(["Sell", "Decrease"])).sum())
        trs = ""
        for _, t in tr.head(14).iterrows():
            kind = t["Type"]
            cls = "buy" if kind in ("Buy", "Increase") else "sell" if kind in ("Sell", "Decrease") else "dim"
            what = t["What happened"]
            trs += (f'<tr title="{esc(what)}"><td class="l dim">{t["Date"]:%d %b}</td>'
                    f'<td class="l tk">{open_link(t["Market"], t["Ticker"], t["Ticker"])}</td>'
                    f'<td class="l {cls}" style="white-space:normal">{esc(what)}</td></tr>')
        markup += (f'<div class="pane-h" style="margin-top:14px">Insider trades<span>30 days · {buys} buys / {sells} sells</span></div>'
                   '<div class="mon-wrap"><table class="mon"><tr><th class="l">Date</th><th class="l">Ticker</th>'
                   f'<th class="l">What happened</th></tr>{trs}</table></div>')
    else:
        markup += ('<div class="pane-h" style="margin-top:14px">Insider trades<span>30 days</span></div>'
                   '<div class="dim" style="font-size:.78rem;color:var(--muted)">No parsed insider trades in the last 30 days. '
                   'The Insider trades page (F5) lists insider filings from every market.</div>')
    panel(markup, key="today-monitor")


def dashboard(user: dict, wl: list[dict]) -> None:
    """Top right of Today: the portfolio tile and the Hide amounts switch."""
    from .portfolio import MASK, quick_summary
    txs = portfolio_svc.list_transactions(user["id"])
    if not txs:
        return
    uid = user["id"]
    base = portfolio_svc.home_currency(uid) if st.session_state.get("pf-mode") == "Home currency" else "USD"
    signature = f"{len(txs)}:{max(t['id'] for t in txs)}:{max(str(t['tx_date']) for t in txs)}"
    s = quick_summary(uid, base, signature)
    if s:
        hidden = portfolio_svc.hide_amounts(uid)
        value = f"{MASK} {base}" if hidden else f"{s['value']:,.0f} {base}"
        pct = s["today_pct"]
        move = "" if pct is None else f'<span class="mv {"up" if pct > 0 else "down" if pct < 0 else "flat"}">{pct * 100:+.2f}%</span>'
        amount = "" if hidden or s["today"] is None else f" ({s['today']:+,.0f})"
        week = s.get("week_pct")
        wk = "" if week is None else f' · 1W <span class="mv {"up" if week > 0 else "down" if week < 0 else "flat"}">{week * 100:+.2f}%</span>'
        html_block(f'<div class="dash" style="grid-template-columns:1fr;margin:.35rem 0 .4rem">'
                   f'<a class="stat" href="/portfolio" target="_self" style="text-decoration:none">'
                   f'<div class="k">Portfolio</div><div class="v">{esc(value)}</div>'
                   f'<div class="sub">1D {move}{esc(amount)}{wk}</div></a></div>')
    st.session_state["pf-hide"] = portfolio_svc.hide_amounts(uid)
    st.toggle("Hide amounts", key="pf-hide", help="Hides portfolio amounts here and on the Portfolio page.",
              on_change=lambda: portfolio_svc.set_hide_amounts(uid, st.session_state["pf-hide"]))


def category_css(keys: list[str]) -> str:
    """Colour each category pill like its tag (pill order follows `keys`)."""
    from core.ui import CHIP, is_dark
    dark = is_dark()
    rules = []
    for i, k in enumerate(keys, 1):
        kk = k if k in CHIP else "other"
        bg, fg = f"var(--cb-{kk})", f"var(--cf-{kk})"      # follow the page's real theme (see core.ui.css)
        sel = f".st-key-today-cats button:nth-of-type({i})"
        rules.append(f"{sel}{{background:none !important;color:{fg} !important;}}"
                     f"{sel}[kind$='Active'],{sel}[aria-pressed='true'],{sel}[aria-checked='true']"
                     f"{{background:{bg} !important;border-color:{fg} !important;font-weight:600 !important;}}"
                     f"{sel} p{{color:{fg} !important;}}")
    return "<style>" + "".join(rules) + "</style>"
