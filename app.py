"""Entry point: streamlit run app.py"""
import streamlit as st

from core.config import app_name

st.set_page_config(page_title=app_name(), page_icon=":material/description:", layout="wide",
                   initial_sidebar_state="collapsed")

from core import nav  # noqa: E402
from core.auth import ensure_admin  # noqa: E402
from core.db import get_engine  # noqa: E402
from core.session import apply_cookie_changes, current_user  # noqa: E402
from core.ui import inject_css  # noqa: E402
from views import account, admin, calendar, company, compare, ipos, journal, portfolio, screener, search, signin, today, watchlist  # noqa: E402
from views import filings as filings_view, ideas as ideas_view, insiders_page as insiders_view  # noqa: E402
from views import banks_page as banks_view, ir_page as ir_view, news_page as news_view, substack_page as substack_view  # noqa: E402


@st.cache_resource(show_spinner=False)
def bootstrap() -> bool:
    get_engine()
    ensure_admin()
    return True


bootstrap()
inject_css()
from core import pwa  # noqa: E402
pwa.inject()
try:
    from core.ui import is_dark
    st.logo("assets/logo-dark.svg" if is_dark() else "assets/logo.svg", size="large")
except Exception:
    pass

# Password reset links from email work without signing in.
_reset = st.query_params.get("reset")
if _reset:
    signin.reset_page(_reset)
    st.stop()

# Read-only shared portfolio links work without signing in.
_share = st.query_params.get("share")
if _share:
    from services.share import owner
    _owner = owner(_share)
    if _owner:
        portfolio.share_page(_owner)
    else:
        st.error("This share link isn't valid any more.")
    st.stop()

user = current_user()
apply_cookie_changes()
if user is None:
    st.navigation([st.Page(signin.page, title="Sign in", url_path="signin", default=True)], position="hidden").run()
    st.stop()

st.session_state["user"] = user
from core.auth import admin_requires_2fa  # noqa: E402
_needs_2fa = user["role"] == "admin" and admin_requires_2fa() and not user.get("totp_secret")
_showing_codes = st.session_state.get("2fa-forced") and st.session_state.get("2fa-new-codes")   # finish showing backup codes
if _needs_2fa or _showing_codes:
    from views import security  # noqa: E402
    st.session_state["2fa-forced"] = True
    st.navigation([st.Page(security.required_page, title="Two-factor sign-in", url_path="secure", default=True)],
                  position="hidden").run()
    st.stop()
st.session_state.pop("2fa-forced", None)
pages = {
    "today": st.Page(today.page, title="Today", url_path="today", default=True),
    "company": st.Page(company.page, title="Companies", url_path="company"),
    "watchlist": st.Page(watchlist.page, title="Watchlist", url_path="watchlist"),
    "filings": st.Page(filings_view.page, title="All filings", url_path="filings"),
    "ideas": st.Page(ideas_view.page, title="Stock ideas", url_path="ideas"),
    "banks": st.Page(banks_view.page, title="Bank reports", url_path="banks"),
    "substack": st.Page(substack_view.page, title="Substack", url_path="substack"),
    "news": st.Page(news_view.page, title="News", url_path="news"),
    "ir": st.Page(ir_view.page, title="IR", url_path="ir"),
    "insiders": st.Page(insiders_view.page, title="Insider trades", url_path="insiders"),
    "portfolio": st.Page(portfolio.page, title="Portfolio", url_path="portfolio"),
    "calendar": st.Page(calendar.page, title="Calendar", url_path="calendar"),
    "screener": st.Page(screener.page, title="Screener", url_path="screener"),
    "ipos": st.Page(ipos.page, title="IPOs", url_path="ipos"),
    "compare": st.Page(compare.page, title="Compare", url_path="compare"),
    "journal": st.Page(journal.page, title="Journal", url_path="journal"),
    "search": st.Page(search.page, title="Search", url_path="search"),
    "account": st.Page(account.page, title="Account", url_path="account"),
}
if user["role"] == "admin":
    pages["admin"] = st.Page(admin.page, title="Admin", url_path="admin")
nav.PAGES.clear()
nav.PAGES.update(pages)
current = st.navigation(list(pages.values()), position="hidden")   # the terminal bar below is the menu
from core import terminal  # noqa: E402
terminal.bar(pages, current)

# Bottom menu for phones (hidden on wider screens by CSS); page links switch pages without reloading.
with st.container(key="bottomnav", horizontal=True, gap=None):
    for name, icon, label in (("today", ":material/today:", "Today"), ("company", ":material/domain:", "Companies"),
                              ("portfolio", ":material/donut_large:", "Portfolio"),
                              ("calendar", ":material/calendar_month:", "Calendar"), ("search", ":material/search:", "Search")):
        st.page_link(pages[name], label=label, icon=icon)

terminal.status_bar(user)
current.run()
