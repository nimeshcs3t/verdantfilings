"""IR: everything companies publish themselves, in one place: IR emails, new links on their investor pages and
newsrooms, and a link to each company's LinkedIn page. Plus the list of which pages are watched for each company."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core.ui import ticker_column, ticker_links, esc, html_block, page_header
from services import irmail, irwatch
from . import newsfeed

PERIODS = {"7 days": 7, "30 days": 30, "90 days": 90}


def page() -> None:
    user = st.session_state["user"]
    page_header("IR", "What your companies publish themselves: IR emails, investor pages, newsrooms and LinkedIn")
    from .filings import _pairs
    cos = _pairs(user["id"], ["watchlist", "portfolio", "ideas"])
    tab_feed, tab_cos = st.tabs(["Latest from companies", f"Pages per company ({len(cos)})"])
    with tab_feed:
        c1, c2, c3 = st.columns([2.2, 1, 1.6])
        labels = {f"{n} ({t})": (m, t) for (m, t), n in sorted(cos.items(), key=lambda kv: (kv[1] or "").lower())}
        picked = c1.multiselect("Companies", list(labels), placeholder="All your companies", key="ir-cos")
        days = PERIODS[c2.selectbox("Period", list(PERIODS), index=1, key="ir-days")]
        all_k = ["Press releases", "Investor pages", "IR emails"]
        kinds = c3.pills("Show", all_k, selection_mode="multi", default=all_k, key="ir-kinds") or all_k
        chosen = {labels[p]: cos[labels[p]] for p in picked} or cos
        items = newsfeed.collect(user, kinds, chosen)
        items = newsfeed.apply_filters(newsfeed.dedupe(items), days, False, "",
                                       {t for _, t in chosen} if picked else None)
        st.caption(f"{len(items)} items. IR inbox: {irmail.status_line()}")
        watched = irwatch.watched()
        n_pages = sum(1 for k in watched if tuple(k.split("#")[0].split(":", 1)) in cos)
        if not items:
            st.info("Nothing yet. Press releases come from newswires (Business Wire, GlobeNewswire, Cision and others). "
                    "For investor pages and newsrooms, open **Pages per company** and click **Find missing pages**: "
                    f"{n_pages} pages are watched now. New links show here from the next hourly check. For IR emails, "
                    "set up the IR inbox (see the install notes).")
        html_block(newsfeed.render(items, 200))
        now = newsfeed.on_pages_now(chosen, {t for _, t in chosen} if picked else None)
        with st.expander("On each company's pages now", icon=":material/list:", expanded=not items):
            if now:
                html_block(now)
            else:
                st.caption("No pages watched yet, or not checked since this update. Open Pages per company and click "
                           "Find missing pages, or use Check now on a company's page.")
        links = []
        for (m, t) in (chosen if picked else {}):
            li = irwatch.linkedin(m, t)
            if li:
                links.append(f'<a href="{esc(li.rstrip("/") + "/posts/")}" target="_blank" rel="noopener noreferrer">'
                             f'{esc(t)} on LinkedIn ↗</a>')
        if links:
            html_block('<div class="co-links">' + "".join(links) + "</div>")
    with tab_cos:
        companies_tab(cos)


def companies_tab(cos: dict) -> None:
    watched = irwatch.watched()
    from services.logos import websites
    sites, lis = websites(cos), irwatch.linkedin_all()           # one lookup each for every company
    rows = []
    for (m, t), name in sorted(cos.items(), key=lambda kv: (kv[1] or "").lower()):
        ir, news = watched.get(f"{m}:{t}"), watched.get(f"{m}:{t}#news")
        li = lis.get(f"{m}:{t}")
        rows.append({"Company": name, "Ticker": t, "Market": m, "Website": sites.get((m, t)),
                     "Investor page": (ir or {}).get("url"),
                     "Newsroom": (news or {}).get("url"), "LinkedIn": li.rstrip("/") + "/posts/" if li else None,
                     "Last checked": ((ir or news or {}).get("checked") or "")[:16].replace("T", " ")})
    df = pd.DataFrame(rows)
    st.dataframe(ticker_links(df), hide_index=True, width="stretch", column_config={
        "Ticker": ticker_column(),
        "Website": st.column_config.LinkColumn(display_text=r"https?://(?:www\.)?([^/]+).*"),
        "Investor page": st.column_config.LinkColumn(display_text="Open"),
        "Newsroom": st.column_config.LinkColumn(display_text="Open"),
        "LinkedIn": st.column_config.LinkColumn(display_text="Posts ↗")})
    missing = [(m, t) for (m, t) in cos if not watched.get(f"{m}:{t}") or not watched.get(f"{m}:{t}#news")
               or not lis.get(f"{m}:{t}")]
    if missing and st.button(f"Find missing pages for {len(missing)} companies", key="ir-find", type="primary",
                             icon=":material/travel_explore:"):
        bar = st.progress(0.0, text="Searching")
        got = {"ir": 0, "news": 0, "linkedin": 0}
        for n, (m, t) in enumerate(missing):
            bar.progress((n + 1) / len(missing), text=f"{cos[(m, t)]}")
            try:
                f = irwatch.auto_all(m, t)
                for k in got:
                    got[k] += bool(f.get(k))
            except Exception:
                pass
        bar.empty()
        st.success(f"Investor pages {got['ir']}, newsrooms {got['news']}, LinkedIn pages {got['linkedin']} now set.")
        st.rerun()
    st.caption("Investor pages and newsrooms are checked every hour; new links appear in the feed and as filings with "
               "alerts. LinkedIn doesn't let apps read company posts, so the LinkedIn column links to the company's posts "
               "page for you to open.")
    with st.expander("Set or change pages for one company", icon=":material/edit:"):
        labels = {f"{n} ({t})": (m, t) for (m, t), n in cos.items()}
        if not labels:
            return
        m, t = labels[st.selectbox("Company", list(labels), key="ir-edit-co")]
        ir, news = irwatch.get(m, t), irwatch.get(m, t, "news")
        with st.form(f"ir-edit-{m}-{t}", border=False):
            u_ir = st.text_input("Investor page", value=(ir or {}).get("url", ""), placeholder="https://company.com/investors")
            u_news = st.text_input("Newsroom / press releases", value=(news or {}).get("url", ""),
                                   placeholder="https://company.com/news")
            from services.logos import website
            u_web = st.text_input("Website", value=website(m, t) or "", placeholder="https://company.com")
            u_li = st.text_input("LinkedIn company page", value=irwatch.linkedin(m, t) or "",
                                 placeholder="https://www.linkedin.com/company/name/")
            if st.form_submit_button("Save pages"):
                msgs = []
                for kind, url, cur in (("ir", u_ir, ir), ("news", u_news, news)):
                    url = url.strip()
                    if not url and cur:
                        irwatch.remove(m, t, kind)
                    elif url and (not cur or cur["url"] != url):
                        n, err = irwatch.add(m, t, url, kind)
                        msgs.append(err or f"{'Investor page' if kind == 'ir' else 'Newsroom'}: {n} report links found.")
                irwatch.set_linkedin(m, t, u_li.strip() or None)
                if u_web.strip() and u_web.strip() != (website(m, t) or ""):
                    irwatch.set_website(m, t, u_web.strip())
                st.success(" ".join(msgs) or "Saved.")
