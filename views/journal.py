from datetime import date, timedelta

import streamlit as st

from core.ui import co_link, esc, html_block, logo_html, page_header
from services import journal, portfolio, watch
from services.pipeline import get_company

KIND_CHIP = {"thesis": "earnings", "buy": "buyback", "sell": "mna", "update": "periodic", "review": "meeting", "lesson": "ownership",
             "filing": "contract", "notes": "dividend", "results": "earnings", "order": "contract", "guidance": "periodic",
             "management": "meeting", "capital": "dividend"}
KIND_DOT = {"results": "#33D17A", "order": "#59C3E8", "guidance": "#FFD24D", "management": "#C792EA", "capital": "#4DD0E1",
            "thesis": "#FFAE1A", "buy": "#33D17A", "sell": "#FF5A4E", "update": "#7C878C", "review": "#FF8A65",
            "lesson": "#C792EA", "filing": "#59C3E8", "notes": "#4DD0E1"}


def _day_label(d: date) -> str:
    today = date.today()
    if d == today:
        return "Today"
    if d == today - timedelta(days=1):
        return "Yesterday"
    if (today - d).days < 7:
        return f"{d:%A}"
    return f"{d:%a %d %b %Y}"


def _companies(uid: int) -> dict[str, tuple[str | None, str | None]]:
    out = {"General (no company)": (None, None)}
    for w in watch.get_watchlist(uid):
        out[f"{w['name_en']} ({w['ticker']})"] = (w["market"], w["ticker"])
    for h in portfolio.current_holdings(uid):
        if (h["market"], h["ticker"]) not in out.values():
            name = (get_company(h["market"], h["ticker"], resolve=False) or {}).get("name_en", h["ticker"])
            out[f"{name} ({h['ticker']})"] = (h["market"], h["ticker"])
    return out


def entry_form(uid: int, preset: tuple[str, str] | None = None, key: str = "j") -> None:
    companies = _companies(uid)
    labels = list(companies)
    index = next((i for i, k in enumerate(labels) if companies[k] == preset), 0) if preset else 0
    with st.form(f"{key}-add", clear_on_submit=True, border=True):
        c1, c2, c3 = st.columns([2, 1, 1])
        company = c1.selectbox("Company", labels, index=index, disabled=bool(preset))
        kind = c2.selectbox("Entry", list(journal.KINDS), format_func=lambda k: journal.KINDS[k])
        day = c3.date_input("Date", value=date.today(), max_value=date.today())
        title = st.text_input("Title", placeholder="e.g. Why I'm buying: margin recovery and buybacks")
        body = st.text_area("Notes", height=150, placeholder="Your reasoning, what would prove you wrong, price levels, "
                                                             "what to watch in the next results...")
        c4, c5, c6, c7 = st.columns([1.2, 1.2, 1, 1.1])
        conviction = c4.slider("Conviction", 1, 5, 3)
        tags = c5.text_input("Tags", placeholder="e.g. dividend, turnaround")
        target = c6.number_input("Price target", min_value=0.0, value=0.0, step=1.0,
                                 help="Optional, in the share's trading currency. Drawn on the company's price chart.")
        review = c7.date_input("Review on (optional)", value=None, min_value=date.today())
        if st.form_submit_button("Save entry", type="primary"):
            market, ticker = companies[company]
            err = journal.add(uid, market, ticker, day, kind, title, body, conviction, tags, review, target or None)
            st.warning(err) if err else (st.toast("Saved to your journal"), st.rerun())


def entry_card(e: dict, show_company: bool = True, key: str = "j") -> None:
    uid = st.session_state["user"]["id"]
    name = ""
    if show_company and e["ticker"]:
        comp = get_company(e["market"], e["ticker"], resolve=False) or {}
        name = (f'<div class="fl-co">{logo_html(comp.get("name_en", e["ticker"]), e["ticker"], market=e["market"])}'
                f'{co_link(e["market"], e["ticker"], comp.get("name_en", e["ticker"]))}'
                f'<span class="fl-tk">{co_link(e["market"], e["ticker"], e["ticker"], "co-link tk")}</span></div>')
    stars = "●" * (e["conviction"] or 0) + "○" * (5 - (e["conviction"] or 0)) if e["conviction"] else ""
    if e.get("target_price"):
        stars += f"  Target {e['target_price']:,.2f}"
    tags = "".join(f'<span class="chip c-other">{esc(t.strip())}</span>' for t in (e["tags"] or "").split(",") if t.strip())
    review = ""
    if e["review_on"]:
        due = e["review_on"] <= date.today()
        review = f'<span class="fl-flag">{"Review due" if due else "Review"} {e["review_on"]:%d %b %Y}</span>'
    on_filing = ""
    if e.get("filing_uid"):
        if e.get("filing_title"):
            on_filing = (f'<div class="jn-filing">On filing: {e["filing_date"]:%d %b %Y} · {esc(e["filing_title"])}'
                         + (f' · <a href="{esc(e["filing_url"])}" target="_blank" rel="noopener noreferrer">Original</a>'
                            if e.get("filing_url") else "") + "</div>")
        else:
            on_filing = '<div class="jn-filing">On a filing that has since been removed</div>'
    html_block(f'<div class="fl-row" style="grid-template-columns:86px 1fr"><div class="fl-date">{e["entry_date"]:%d %b %Y}</div>'
               f'<div>{name}<div class="fl-title"><span class="chip c-{KIND_CHIP.get(e["kind"], "other")}" style="margin:0 8px 0 0">'
               f'{esc(journal.KINDS.get(e["kind"], e["kind"]))}</span>{esc(e["title"] or "")}{review}</div>'
               f'{on_filing}<div class="fl-orig">{esc(stars)} {tags}</div></div></div>')
    if e["body"]:
        with st.expander("Notes"):
            st.markdown(e["body"])
    c1, c2, c3, _ = st.columns([1, 1, 1, 4])
    if e["review_on"] and c1.button("Done reviewing", key=f"{key}-done-{e['id']}", type="tertiary"):
        journal.edit(uid, e["id"], review_on=None)
        st.rerun()
    if c2.button("Review in 3 months", key=f"{key}-later-{e['id']}", type="tertiary"):
        journal.edit(uid, e["id"], review_on=date.today() + timedelta(days=91))
        st.rerun()
    if c3.button("Delete", key=f"{key}-del-{e['id']}", type="tertiary"):
        journal.remove(uid, e["id"])
        st.rerun()


def page() -> None:
    user = st.session_state["user"]
    page_header("Journal", "Your reasons, decisions and lessons, company by company.")
    rows = journal.entries(user["id"])
    s = journal.stats(rows)
    stats = [("Entries", s["entries"]), ("Companies", s["companies"]),
             ("Average conviction", f"{s['avg_conviction']:.1f} / 5" if s["avg_conviction"] else "–"), ("Reviews due", s["reviews_due"])]
    html_block('<div class="stat-grid">' + "".join(f'<div class="stat"><div class="k">{k}</div><div class="v">{esc(v)}</div></div>'
                                                   for k, v in stats) + "</div>")
    with st.expander("New entry", icon=":material/edit_note:", expanded=not rows):
        entry_form(user["id"])
    from_filing = st.session_state.get("doc_notes_filing")
    with st.expander("Notes from a document: highlight a PDF, AI writes the notes", icon=":material/auto_awesome:",
                     expanded=bool(from_filing)):
        from .doc_notes import doc_notes
        if from_filing:
            c1, c2 = st.columns([4, 1], vertical_alignment="center")
            c1.caption(f"For the filing: {from_filing.get('title_en') or from_filing.get('title_local')} "
                       f"({from_filing['filed_date']:%d %b %Y})")
            if c2.button("Clear", key="dn-clear", type="tertiary"):
                st.session_state.pop("doc_notes_filing", None)
                st.rerun()
        doc_notes(user, key="journal", filing=from_filing)
    due = [r for r in rows if r["review_on"] and r["review_on"] <= date.today()]
    if due:
        html_block('<div class="section">Reviews due</div>')
        for e in due:
            entry_card(e, key="due")
    c1, c2, c3 = st.columns([1.4, 1, 1.4])
    companies = sorted({(r["market"], r["ticker"]) for r in rows if r["ticker"]})
    names = {"All companies": None, **{f"{(get_company(m, t, resolve=False) or {}).get('name_en', t)} ({t})": (m, t) for m, t in companies}}
    pick = c1.selectbox("Company", list(names), key="j-company")
    kinds = c2.multiselect("Type", list(journal.KINDS), format_func=lambda k: journal.KINDS[k], key="j-kinds")
    text = c3.text_input("Search", placeholder="words or tags", key="j-text")
    shown = [r for r in rows if (names[pick] is None or (r["market"], r["ticker"]) == names[pick])
             and (not kinds or r["kind"] in kinds)
             and (not text.strip() or text.lower() in f"{r['title']} {r['body']} {r['tags']}".lower())]
    html_block(f'<div class="section">Timeline ({len(shown)}) · latest first</div>')
    if not shown:
        html_block('<div class="empty">No entries yet. Start with your thesis for a company you hold: why you own it, '
                   'what would make you sell, and when to review it.</div>')
        return
    trend(shown)
    n = st.session_state.get("j-show", 40)
    with st.container(height=720, key="j-timeline"):
        last_day = None
        for e in shown[:n]:
            if e["entry_date"] != last_day:
                last_day = e["entry_date"]
                html_block(f'<div class="tl-day">{esc(_day_label(last_day))}</div>')
            with st.container(key=f"tl-item-{e['id']}"):
                html_block(f'<i class="tl-dot" style="background:{KIND_DOT.get(e["kind"], "#7C878C")}"></i>')
                entry_card(e, key="tl")
        if len(shown) > n and st.button(f"Show {min(40, len(shown) - n)} more", key="j-more"):
            st.session_state["j-show"] = n + 40
            st.rerun()


def trend(rows: list[dict]) -> None:
    """One line per company: its story so far, newest step first (e.g. Order win ← Results takeaway ← Thesis)."""
    by: dict = {}
    for e in rows:
        if e["ticker"]:
            by.setdefault((e["market"], e["ticker"]), []).append(e)
    if not by:
        return
    lines = []
    for (m, t), es in sorted(by.items(), key=lambda kv: kv[1][0]["entry_date"], reverse=True)[:12]:
        steps = " ← ".join(f'<span style="color:{KIND_DOT.get(e["kind"], "#7C878C")}">'
                           f'{esc(journal.KINDS.get(e["kind"], e["kind"]))}</span> <span class="dim">{e["entry_date"]:%d %b}</span>'
                           for e in es[:6])
        lines.append(f'<div class="tl-trend"><b>{esc(t)}</b> {steps}{" ← …" if len(es) > 6 else ""}</div>')
    with st.expander("Story by company (newest step first)", icon=":material/timeline:", expanded=True):
        html_block("".join(lines))
