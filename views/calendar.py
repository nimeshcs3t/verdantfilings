import calendar as cal
from datetime import date, timedelta

import streamlit as st

from core.ui import ticker_column, ticker_links, esc, html_block, logo_html, page_header
from services import events as events_svc, portfolio, watch

KINDS = {"results": "Results", "meeting": "Meetings", "dividend": "Dividends and record dates", "other": "Other dates"}


def page() -> None:
    user = st.session_state["user"]
    today = date.today()
    if "cal-month" not in st.session_state:
        st.session_state["cal-month"] = (today.year, today.month)
    year, month = st.session_state["cal-month"]
    page_header("Calendar", "Results releases, meetings and dividend dates announced in your companies' filings.")
    view = st.segmented_control("View", ["Earnings ahead", "Month"], default="Earnings ahead", key="cal-view",
                                label_visibility="collapsed") or "Earnings ahead"
    if view == "Earnings ahead":
        earnings_view(user)
        return

    c1, c2, c3, c4 = st.columns([0.6, 1.6, 0.6, 0.9], vertical_alignment="center")
    if c1.button("◀", key="cal-prev", help="Previous month", width="stretch"):
        st.session_state["cal-month"] = (year - 1, 12) if month == 1 else (year, month - 1)
        st.rerun()
    c2.markdown(f'<div class="cal-title">{cal.month_name[month]} {year}</div>', unsafe_allow_html=True)
    if c3.button("▶", key="cal-next", help="Next month", width="stretch"):
        st.session_state["cal-month"] = (year + 1, 1) if month == 12 else (year, month + 1)
        st.rerun()
    if c4.button("This month", width="stretch"):
        st.session_state["cal-month"] = (today.year, today.month)
        st.rerun()

    pairs = [(w["market"], w["ticker"]) for w in watch.get_watchlist(user["id"])]
    pairs += [(h["market"], h["ticker"]) for h in portfolio.current_holdings(user["id"]) if (h["market"], h["ticker"]) not in pairs]
    picked = st.pills("Show", list(KINDS.values()), selection_mode="multi", default=list(KINDS.values()),
                      key="cal-kinds", label_visibility="collapsed")
    first = date(year, month, 1)
    last = date(year, month, cal.monthrange(year, month)[1])
    items = [e for e in events_svc.between(pairs, first - timedelta(days=7), last + timedelta(days=7))
             if KINDS[events_svc.kind(e["label"])] in (picked or [])]
    if "Results" in (picked or []):
        items += [e for e in events_svc.expected_results(pairs, first - timedelta(days=7), last + timedelta(days=7)) if e.get("estimate")]
    by_day: dict[date, list[dict]] = {}
    for e in items:
        by_day.setdefault(e["event_date"], []).append(e)

    weeks = cal.Calendar(firstweekday=0).monthdatescalendar(year, month)
    head = "".join(f"<div class='cal-dow'>{d}</div>" for d in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))
    cells = []
    for week in weeks:
        for d in week:
            classes = "cal-day" + (" out" if d.month != month else "") + (" today" if d == today else "")
            chips = "".join(
                f'<a class="cal-ev k-{events_svc.kind(e["label"])}{" est" if e.get("estimate") else ""}" href="{esc(e["url"])}" '
                f'target="_blank" rel="noopener noreferrer" title="{esc(e["company_name"])}: {esc(e["label"])}'
                f'{" (estimated from past reporting dates)" if e.get("estimate") else ""}">'
                f'<b>{esc(e["ticker"])}</b> {"est. results" if e.get("estimate") else esc(e["label"])}</a>' for e in by_day.get(d, [])[:4])
            more = f'<div class="cal-more">+{len(by_day[d]) - 4} more</div>' if len(by_day.get(d, [])) > 4 else ""
            cells.append(f'<div class="{classes}"><div class="cal-num">{d.day}</div>{chips}{more}</div>')
    html_block(f'<div class="cal-grid">{head}{"".join(cells)}</div>')

    month_items = [e for e in items if first <= e["event_date"] <= last]
    agenda = "".join(
        f'<div class="ev-row"><b>{e["event_date"]:%a %d %b}</b><span class="cal-dot k-{events_svc.kind(e["label"])}"></span>'
        f'{logo_html(e["company_name"], e["ticker"], market=e["market"])}{esc(e["company_name"])}: {esc(e["label"])} '
        f'<a href="{esc(e["url"])}" target="_blank" rel="noopener noreferrer">filing</a></div>' for e in month_items)
    html_block(f'<div class="cal-agenda">{agenda or "<div class=empty>No dates announced for this month yet.</div>"}</div>')
    st.caption("Dates come from filings that announce them (meeting notices, dividend decisions, results-date notices), "
               "for your watchlist and holdings. Dashed 'est. results' dates are estimates from each company's past "
               "reporting rhythm, replaced by the real date once announced.")

    html_block('<div class="section">Upcoming results</div>')
    soon = events_svc.expected_results(pairs, today, today + timedelta(days=120))
    if not soon:
        st.caption("No results dates known or estimated yet. They appear once companies have reported at least once here.")
    html_block("".join(
        f'<div class="ev-row"><b>{e["event_date"]:%a %d %b}</b>{logo_html(e["company_name"], e["ticker"], market=e["market"])}'
        f'{esc(e["company_name"])} <span>{"estimate" if e.get("estimate") else "announced"}</span></div>' for e in soon[:40]))


@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=300)
def _earnings(pairs: tuple, days: int) -> list[dict]:
    from services import consensus
    return consensus.calendar(list(pairs), days)


def earnings_view(user: dict) -> None:
    """Upcoming results for every company you follow, with what analysts expect where it's available."""
    import pandas as pd
    from .filings import _pairs
    names = _pairs(user["id"], ["watchlist", "portfolio", "ideas"])
    c1, c2 = st.columns([1, 3])
    days = c1.selectbox("Next", [14, 30, 60, 90], index=2, format_func=lambda d: f"{d} days", key="earn-days")
    with st.spinner("Collecting results dates and estimates"):
        rows = _earnings(tuple(sorted(names)), days)
    if not rows:
        st.caption("No results dates in this window yet. Dates come from your companies' filings (announced), their "
                   "usual reporting rhythm (estimated) and Yahoo Finance.")
        return
    today = date.today()

    def fmt_rev(v):
        return None if v is None else v
    data = [{"Date": r["date"], "In": (r["date"] - today).days, "Company": names.get((r["market"], r["ticker"])) or r["company"],
             "Ticker": r["ticker"], "Market": r["market"], "Date is": r["source"],
             "EPS est.": r["eps_avg"], "EPS range": (f'{r["eps_low"]:.2f} to {r["eps_high"]:.2f}'
                                                     if r["eps_low"] is not None and r["eps_high"] is not None else ""),
             "Revenue est.": fmt_rev(r["rev_avg"]), "Analysts": r["analysts"], "Ccy": r["currency"] or "",
             "Last EPS": r["last_eps"], "Last surprise": (r["surprise"] * 100) if r["surprise"] is not None else None}
            for r in rows]
    df = pd.DataFrame(data)
    for col in ("EPS est.", "Revenue est.", "Analysts", "Last EPS", "Last surprise"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    tomorrow = [d for d in data if d["In"] == 1]
    if tomorrow:
        st.warning("Reporting tomorrow: " + ", ".join(f'{d["Company"]} ({d["Ticker"]})' for d in tomorrow))
    st.dataframe(ticker_links(df), hide_index=True, width="stretch", column_config={
        "Ticker": ticker_column(),
        "Date": st.column_config.DateColumn(format="ddd DD MMM"),
        "In": st.column_config.NumberColumn("In (days)", format="%d"),
        "Date is": st.column_config.TextColumn(help="Announced in a filing, estimated from the company's reporting "
                                                    "rhythm, or Yahoo Finance's date"),
        "EPS est.": st.column_config.NumberColumn(format="%.2f", help="Analysts' average earnings-per-share estimate"),
        "Revenue est.": st.column_config.NumberColumn(format="compact", help="Analysts' average revenue estimate"),
        "Analysts": st.column_config.NumberColumn(format="%d"),
        "Last EPS": st.column_config.NumberColumn(format="%.2f", help="Last quarter's reported EPS"),
        "Last surprise": st.column_config.NumberColumn(format="%+.1f%%", help="Last quarter: reported EPS against the "
                                                                              "estimate")})
    st.caption("Estimates are Yahoo Finance's consensus and are free only where analysts cover the company; many small "
               "caps have none. You get a reminder the day before each date by Telegram or email (Account settings).")
