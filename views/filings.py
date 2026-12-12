"""All filings: one table of every filing from the companies you follow, hold or have as ideas, over a chosen period,
with filters and a CSV download. (Today shows the latest days as a reading list; this is for looking back and scanning.)"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from core.ui import ticker_column, ticker_links, html_block, page_header
from services import personal, portfolio, watch
from services.classify import categorize, label
from services.pipeline import filings_for

import re

# Which way a stake change went, from its title, where no parsed trade says it (English, Korean, Japanese, Nordic, Polish)
UP = re.compile(r"increas|acquir|bought|purchas|crossed above|exceed|above \d|rais(ed|es) (its )?(stake|holding)|"
                r"build[s ]|new (substantial|major) holder|becoming a substantial|증가|취득|매수|신규|増加|取得|"
                r"ökning|ökat|förvärv|lisä|kasv|zwiększ|nabyc", re.I)
DOWN = re.compile(r"decreas|dispos|sold|sale of|reduc|fell below|below \d|cut (its )?(stake|holding)|ceas(ed|ing) to be|"
                  r"no longer|감소|처분|매도|減少|売却|minsk|avyttr|myyn|vähen|zmniejsz|zbyc", re.I)
TRADES = ["Holder buys", "Holder sells", "Insider buys", "Insider sells"]


def trade_side(cat: str, title: str, codes: set) -> str:
    """'Holder buys' etc. for stake changes (funds and big shareholders, not insiders) and insider trades."""
    who = "Holder" if cat == "ownership" else "Insider" if cat == "insider" else ""
    if not who:
        return ""
    if codes & {"P", "+"} and not codes & {"S", "-"}:
        return f"{who} buys"
    if codes & {"S", "-"} and not codes & {"P", "+"}:
        return f"{who} sells"
    up, down = bool(UP.search(title)), bool(DOWN.search(title))
    return f"{who} buys" if up and not down else f"{who} sells" if down and not up else ""


def _codes(uids: list[str]) -> dict[str, set]:
    """Parsed trade codes (P buy, S sell, + increase, - decrease) for these filings."""
    if not uids:
        return {}
    from sqlalchemy import select
    from core.db import get_engine, insider_tx
    out: dict[str, set] = {}
    with get_engine().connect() as conn:
        for i in range(0, len(uids), 500):
            for uid, code in conn.execute(select(insider_tx.c.uid, insider_tx.c.code)
                                          .where(insider_tx.c.uid.in_(uids[i:i + 500]))):
                out.setdefault(uid, set()).add(code or "")
    return out


PERIODS = {"Last 7 days": 7, "Last 30 days": 30, "Last 90 days": 90, "Last 6 months": 182, "Last 12 months": 365}
SCOPES = {"watchlist": "Watchlist", "portfolio": "Portfolio", "ideas": "Stock ideas"}


def _pairs(uid: int, scopes: list[str]) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    if "watchlist" in scopes:
        for w in watch.get_watchlist(uid):
            out[(w["market"], w["ticker"])] = w["name_en"]
    if "portfolio" in scopes:
        for h in portfolio.current_holdings(uid):
            out.setdefault((h["market"], h["ticker"]), h.get("name") or h["ticker"])
    if "ideas" in scopes:
        from services import ideas
        for i in ideas.list_ideas(uid):
            out.setdefault((i["market"], i["ticker"]), i.get("name") or i["ticker"])
    return {k: v for k, v in out.items() if k[0] != portfolio.OTHER}     # any-market symbols have no filings source


def page() -> None:
    user = st.session_state["user"]
    uid = user["id"]
    page_header("All filings", "Every filing from your companies in one table")
    c1, c2, c3 = st.columns([1.6, 1, 1.4])
    scopes = c1.pills("Companies from", list(SCOPES), selection_mode="multi", default=["watchlist", "portfolio"],
                      format_func=SCOPES.get, key="af-scope")
    period = c2.selectbox("Period", list(PERIODS), index=1, key="af-period")
    q = c3.text_input("Search titles", placeholder="e.g. dividend, buyback, contract", key="af-q")
    pairs = _pairs(uid, scopes or ["watchlist"])
    if not pairs:
        html_block('<div class="empty">No companies yet. Add some to your watchlist, portfolio or stock ideas.</div>')
        return
    rows = filings_for(list(pairs), date.today() - timedelta(days=PERIODS[period]), limit=3000)
    marks = dict(personal.flags(uid))
    cats = {r["uid"]: categorize(r.get("title_en") or "", r.get("title_local")) for r in rows}
    codes = _codes([u for u, c in cats.items() if c in ("insider", "ownership")])
    data = []
    for r in rows:
        title_en = r.get("title_en") or ""
        cat = cats[r["uid"]]
        data.append({"Date": r["filed_date"], "Company": pairs.get((r["market"], r["ticker"])) or r.get("company_name") or r["ticker"],
                     "Ticker": r["ticker"], "Market": r["market"], "Type": label(cat),
                     "Title": title_en or r.get("title_local") or "", "Original title": r.get("title_local") or "",
                     "Flag": {"important": "Important", "keep": "Keep", "read_once": "Read once"}.get(marks.get(r["uid"]), ""),
                     "Trade": trade_side(cat, f'{title_en} {r.get("title_local") or ""}', codes.get(r["uid"], set())),
                     "Link": r.get("url") or None})
    df = pd.DataFrame(data)
    if df.empty:
        st.caption(f"No filings in the {period.lower()} for these companies.")
        return
    c4, c5, c6 = st.columns([1.4, 1.4, 1.2])
    types = c4.multiselect("Types", sorted(df["Type"].unique()), placeholder="All types", key="af-types")
    companies = c5.multiselect("Companies", sorted(df["Company"].unique()), placeholder="All companies", key="af-cos")
    flags = c6.pills("Show only flagged", ["Important", "Keep", "Read once"], selection_mode="multi", key="af-flags",
                     help="Pick one or more to see only filings you marked that way.")
    n_tr = df["Trade"].value_counts().to_dict()
    trades = st.pills("Buys & sells", TRADES, selection_mode="multi", key="af-trades",
                      format_func=lambda k: f"{k} {n_tr.get(k, 0)}",
                      help="Holder = funds and big shareholders crossing or changing a reported stake (5% filings, "
                           "13D/13G, 대량보유, major holdings notices), not company insiders. Insider = directors and "
                           "officers. Buy or sell comes from the parsed trade where there is one, otherwise from the title; "
                           "filings whose title doesn't say which way stay out of these filters.")
    hide_insider = st.toggle("Hide insider trades", key="af-noins",
                             help="Leaves out Form 4s, director dealings and other insider filings. They're all on the "
                                  "Insiders page.")
    if types:
        df = df[df["Type"].isin(types)]
    if companies:
        df = df[df["Company"].isin(companies)]
    if flags:
        df = df[df["Flag"].isin(flags)]
    if trades:
        df = df[df["Trade"].isin(trades)]
    elif hide_insider:
        df = df[df["Type"] != label("insider")]
    if q.strip():
        t = q.strip().lower()
        df = df[df["Title"].str.lower().str.contains(t, regex=False) | df["Original title"].str.lower().str.contains(t, regex=False)]
    st.caption(f"{len(df)} filing{'s' if len(df) != 1 else ''} from {df['Company'].nunique()} compan"
               f"{'y' if df['Company'].nunique() == 1 else 'ies'}. Click a column name to sort.")
    st.dataframe(ticker_links(df), hide_index=True, width="stretch", height=min(35 * (len(df) + 1) + 3, 760),
                 column_order=["Date", "Company", "Ticker", "Market", "Type", "Trade", "Title", "Flag", "Link"],
                 column_config={"Date": st.column_config.DateColumn(format="D MMM YYYY", width="small"),
                                "Ticker": ticker_column(),
                                "Market": st.column_config.TextColumn(width="small"),
                                "Title": st.column_config.TextColumn(width="large"),
                                "Flag": st.column_config.TextColumn(width=90),
                                "Trade": st.column_config.TextColumn(width=100),
                                "Link": st.column_config.LinkColumn(display_text="Open", width="small")})
    st.download_button("Download as CSV", df.to_csv(index=False).encode(), file_name=f"filings-{date.today()}.csv",
                       mime="text/csv", icon=":material/download:")
