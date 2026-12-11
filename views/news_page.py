"""News: every source in one stream (company news, investor pages, IR emails, local news, defence, Tel Aviv,
Substack), with filters for kind, company, period, outlet and words."""
from __future__ import annotations

import streamlit as st

from core.ui import html_block, page_header
from . import newsfeed

PERIODS = {"24 hours": 1, "3 days": 3, "7 days": 7, "30 days": 30}


def page() -> None:
    user = st.session_state["user"]
    page_header("News", "Every source in one stream: your companies, their investor pages and IR emails, defence, "
                        "Tel Aviv and your newsletters")
    from .filings import _pairs
    cos = _pairs(user["id"], ["watchlist", "portfolio", "ideas"])
    kinds = st.pills("Sources", newsfeed.KINDS, selection_mode="multi",
                     default=["Company news", "Press releases", "Investor pages", "IR emails", "Defence", "Tel Aviv (TV10)"],
                     key="nf-kinds") or newsfeed.KINDS
    c1, c2, c3, c4 = st.columns([2.2, 1, 1.6, 1.1], vertical_alignment="bottom")
    labels = {f"{name} ({t})": (m, t) for (m, t), name in sorted(cos.items(), key=lambda kv: (kv[1] or "").lower())}
    picked = c1.multiselect("Companies", list(labels), placeholder="All your companies", key="nf-cos")
    days = PERIODS[c2.selectbox("Period", list(PERIODS), index=2, key="nf-days")]
    text = c3.text_input("Search", placeholder="words in headline or source", key="nf-q")
    major = c4.toggle("Major outlets only", key="nf-major",
                      help="Company, local and defence news only from well-known outlets (Reuters, Bloomberg, Yonhap, "
                           "Globes, Handelsblatt and similar). Investor pages, emails, TV10 and Substack always show.")
    chosen = {labels[p]: cos[labels[p]] for p in picked} or cos
    with st.spinner("Collecting news"):
        items = newsfeed.collect(user, kinds, chosen)
    items = newsfeed.apply_filters(newsfeed.dedupe(items), days, major, text,
                                   {t for _, t in chosen} if picked else None)
    counts = {k: sum(1 for i in items if i["kind"] == k) for k in kinds}
    st.caption(f"{len(items)} items · " + " · ".join(f"{k} {n}" for k, n in counts.items() if n))
    html_block(newsfeed.render(items, 150))
    if "Investor pages" in kinds:
        now = newsfeed.on_pages_now(chosen, {t for _, t in chosen} if picked else None)
        if now:
            with st.expander("On your companies' investor pages and newsrooms now", icon=":material/list:"):
                html_block(now)
    with st.expander("Investor pages and the IR inbox", icon=":material/settings:"):
        ir_setup(user, cos)


def ir_setup(user: dict, cos: dict) -> None:
    """Find investor pages for every company at once, and show the IR inbox status."""
    from services import irmail, irwatch
    watched = irwatch.watched()
    missing = [(m, t, n) for (m, t), n in cos.items() if f"{m}:{t}" not in watched]
    st.markdown(f"**Investor pages:** watching {sum(1 for k in watched if tuple(k.split(':', 1)) in cos)} of "
                f"{len(cos)} companies. New report and press-release links on those pages show here as "
                "'Investor pages'.")
    if missing and st.button(f"Find investor pages for the other {len(missing)}", key="nf-find",
                             icon=":material/travel_explore:"):
        bar = st.progress(0.0, text="Looking for investor pages")
        found = 0
        for n, (m, t, name) in enumerate(missing):
            bar.progress((n + 1) / len(missing), text=f"{name}")
            try:
                found += bool(irwatch.auto_watch(m, t))
            except Exception:
                pass
        bar.empty()
        st.success(f"Found and started watching {found} investor pages. Others can be added on each company's page.")
        st.cache_data.clear()
    st.markdown("**IR inbox:** " + irmail.status_line())
    st.caption("Subscribe a dedicated Gmail address to companies' investor-relations email alerts. The app reads that "
               "inbox every hour and files each email under the company that sent it.")
