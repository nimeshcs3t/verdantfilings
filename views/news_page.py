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
    seed_sites(user)
    cos = _pairs(user["id"], ["watchlist", "portfolio", "ideas"])
    top_l, top_r = st.columns([5, 1], vertical_alignment="bottom")
    with top_r.popover("Add a website", icon=":material/add_link:", width="stretch"):
        add_site_form(user, "site-add-top")
        st.caption("Change sectors or remove sites under My news websites at the bottom of this page.")
    kinds = top_l.pills("Sources", newsfeed.KINDS, selection_mode="multi",
                     default=["Company news", "Press releases", "Investor pages", "IR emails", "Defence", "Tel Aviv (TV10)",
                              "My websites"],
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
        items = newsfeed.dedupe(newsfeed.collect(user, kinds, chosen))
    c5, c6 = st.columns([3, 1.2], vertical_alignment="bottom")
    all_sectors = sorted({i.get("sector") or "Unassigned" for i in items}, key=lambda x: (x == "Unassigned", x))
    secs = c5.pills("Sector", all_sectors, selection_mode="multi", key="nf-sectors",
                    help="Your own sectors (Account > Sectors & themes) where set, otherwise Yahoo Finance's sector.")
    mine = c6.toggle("My companies only", key="nf-mine",
                     help="Only articles about your watchlist, portfolio and ideas companies, including defence, "
                          "TV10 and website articles that name one of them.")
    smaller = c6.toggle("Smaller & non-US companies", key="nf-small",
                        help="Only news about companies outside the US, or US companies worth under $2bn, plus "
                             "Korean, Israeli and European defence news. Leaves out the big US names that fill most "
                             "feeds.")
    site_pick = None
    w1, w2 = st.columns(2)
    if "My websites" in kinds:
        from services import settings as settings_svc
        names = [s_.get("name") or s_["url"] for s_ in settings_svc.get(user["id"]).get("news_sites") or []]
        site_pick = w1.multiselect("My websites", names, placeholder="All my websites", key="nf-sites",
                                   help="Pick the websites to read now. Leave empty for all of them.")
    items = newsfeed.apply_filters(items, days, major, text, {t for _, t in chosen} if picked else None,
                                   set(secs) if secs else None, smaller, set(site_pick) if site_pick else None, mine)
    from services import settings as settings_svc
    saved = sorted(newsfeed.hidden_sources(user["id"]))
    present = sorted({i.get("source") or "" for i in items if i.get("source")} | set(saved), key=str.lower)
    hide = w2.multiselect("Hide these websites", present, default=saved, key="nf-hide",
                          placeholder="Pick websites or outlets to hide",
                          help="Hidden here and in Today's headlines, and remembered. Remove a name to see it again.")
    if sorted(hide) != saved:
        settings_svc.save(user["id"], news_hidden=sorted(hide))
    items = newsfeed.drop_hidden(items, set(hide))
    counts = {k: sum(1 for i in items if i["kind"] == k) for k in kinds}
    st.caption(f"{len(items)} items · " + " · ".join(f"{k} {n}" for k, n in counts.items() if n))
    html_block(newsfeed.render(items, 150))
    if "Investor pages" in kinds:
        now = newsfeed.on_pages_now(chosen, {t for _, t in chosen} if picked else None)
        if now:
            with st.expander("On your companies' investor pages and newsrooms now", icon=":material/list:"):
                html_block(now)
    with st.expander("My news websites", icon=":material/add_link:"):
        sites_setup(user)
    with st.expander("Investor pages and the IR inbox", icon=":material/settings:"):
        ir_setup(user, cos)


SECTOR_CHOICES = ["Defence", "Drones & unmanned", "Aerospace", "Space", "Technology", "Semiconductors", "Industrials",
                  "Energy", "Financials", "Healthcare", "Consumer", "Materials", "Real estate", "Telecom", "Utilities",
                  "Israel market", "Asia business", "IPOs & deals", "Macro & markets", "Other"]

# The member's own reading list, added once to their News sites (they can remove any).
PRESET_SITES = [
    ("https://insideunmannedsystems.com/", "Inside Unmanned Systems", "Drones & unmanned"),
    ("https://www.calcalistech.com/ctechnews/category/44795", "Calcalist Tech", "Israel market"),
    ("https://www.asianmilitaryreview.com/", "Asian Military Review", "Defence"),
    ("https://breakingdefense.com/", "Breaking Defense", "Defence"),
    ("https://www.defenseadvancement.com/news/", "Defense Advancement", "Defence"),
    ("https://nextgendefense.com/", "NextGen Defense", "Defence"),
    ("https://www.edrmagazine.eu/", "EDR Magazine", "Defence"),
    ("https://aviationspaceindia.com/news", "Aviation & Space India", "Aerospace"),
    ("https://defense-and-tech.jpost.com/", "JPost Defense & Tech", "Defence"),
    ("https://www.ua1.vc/blank", "UA1 VC", "Technology"),
    ("https://bharatspacemap.com/", "Bharat Space Map", "Space"),
    ("https://capedge.com/ipo/registrations", "CapEdge IPO registrations", "IPOs & deals"),
    ("https://www.europesays.com/defence/", "Europe Says: Defence", "Defence"),
    ("https://www.hartpunkt.de/", "hartpunkt", "Defence"),
    ("https://www.israeldefense.co.il/en", "Israel Defense", "Defence"),
    ("https://www.dealstreetasia.com/", "DealStreetAsia", "Asia business"),
    ("https://militarnyi.com/en/news/", "Militarnyi", "Defence"),
    ("https://tv10.co.il/", "TV10 (Hebrew)", "Israel market"),
    ("https://militaryembedded.com/", "Military Embedded Systems", "Defence"),
    ("https://thedefensepost.com/", "The Defense Post", "Defence"),
    ("https://www.airforce-technology.com/news/", "Airforce Technology", "Aerospace"),
    ("https://www.unmannedairspace.info/", "Unmanned Airspace", "Drones & unmanned"),
    ("https://defense-update.com/", "Defense Update", "Defence"),
    ("https://www.airandspaceforces.com/", "Air & Space Forces", "Aerospace"),
    ("https://www.armyrecognition.com/index.php", "Army Recognition", "Defence"),
    ("https://www.aerospace-and-defence.com/", "Aerospace & Defence", "Aerospace"),
    ("https://defensescoop.com/", "DefenseScoop", "Defence"),
]


def seed_sites(user: dict) -> None:
    """Add the preset reading list once (sites the member removes stay removed)."""
    from services import settings as settings_svc
    prefs = settings_svc.get(user["id"])
    if prefs.get("news_sites_seeded"):
        return
    have = {s_["url"] for s_ in prefs.get("news_sites") or []}
    sites = list(prefs.get("news_sites") or []) + [{"url": u, "name": n, "sector": sec} for u, n, sec in PRESET_SITES
                                                   if u not in have]
    settings_svc.save(user["id"], news_sites=sites[:80], news_sites_seeded=True)


def sites_setup(user: dict) -> None:
    """Add any news website: its feed is found automatically, or its news page is read like an investor page."""
    from services import settings as settings_svc
    sites = list(settings_svc.get(user["id"]).get("news_sites") or [])
    st.caption("Add news sites you read, for example a trade magazine or a country's business news. Paste the page "
               "that lists the articles (or its RSS feed). Their articles appear above as 'My websites', with the "
               "sector you choose.")
    add_site_form(user, "site-add")
    sites = list(settings_svc.get(user["id"]).get("news_sites") or [])
    for n, site in enumerate(sites):
        c1, c2, c3 = st.columns([4, 1.4, 0.8], vertical_alignment="center")
        c1.markdown(f"[{site.get('name') or site['url']}]({site['url']})")
        c2.caption(site.get("sector") or "")
        if c3.button("Remove", key=f"site-rm-{n}"):
            settings_svc.save(user["id"], news_sites=[s_ for s_ in sites if s_["url"] != site["url"]])
            st.rerun()


def add_site_form(user: dict, key: str) -> None:
    """Paste a news site or feed; it's checked for articles, then added to My websites."""
    from services import irwatch
    from services import settings as settings_svc
    sites = list(settings_svc.get(user["id"]).get("news_sites") or [])
    with st.form(key, border=False, clear_on_submit=True):
        c1, c2, c3, c4 = st.columns([2.6, 1.4, 1.2, 0.8], vertical_alignment="bottom")
        url = c1.text_input("Website or feed", placeholder="https://www.defensenews.com/")
        name = c2.text_input("Name", placeholder="Defense News")
        sector = c3.selectbox("Sector", SECTOR_CHOICES)
        if c4.form_submit_button("Add", type="primary") and url.strip():
            u = url.strip() if url.strip().startswith("http") else "https://" + url.strip()
            with st.spinner("Reading the site"):
                try:
                    found = irwatch.entries(u)
                except Exception as exc:
                    found, err = [], exc.__class__.__name__
                else:
                    err = None
            if not found:
                st.warning("No articles could be read from that page" + (f" ({err})" if err else "") +
                           ". Try the site's news section or its RSS feed address.")
            else:
                from urllib.parse import urlparse
                sites.append({"url": u, "name": name.strip() or urlparse(u).netloc.removeprefix("www."),
                              "sector": sector})
                settings_svc.save(user["id"], news_sites=sites[:80])
                st.toast(f"Added {sites[-1]['name']}: {len(found)} articles found.")
                st.rerun()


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
