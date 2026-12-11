from datetime import timedelta

import pandas as pd
import streamlit as st
from sqlalchemy import func, select

from core.auth import create_user, update_user
from core.db import companies, filings, get_engine, messages, users, watchlist
from core.db import as_utc, utcnow
from core.ui import esc, html_block, page_header, relative_time
from core.config import direct_fetch
from services import github
from services.pipeline import run_once


def page() -> None:
    me = st.session_state["user"]
    if me["role"] != "admin":
        st.error("Admins only.")
        return
    page_header("Admin", "Health, sources, members, plans and data.")
    health_panel()
    sources_panel()
    links_panel(me)
    all_markets_check_panel()
    company_check_panel()

    with get_engine().connect() as conn:
        counts = {name: conn.execute(select(func.count()).select_from(t)).scalar_one()
                  for name, t in [("Members", users), ("Companies tracked", companies),
                                  ("Filings stored", filings), ("Messages", messages)]}
        rows = conn.execute(select(users.c.id, users.c.username, users.c.email, users.c.role, users.c.plan,
                                   users.c.is_active, users.c.telegram_chat_id, (users.c.totp_secret.isnot(None)).label("two_factor"),
                                   users.c.created_at)
                            .order_by(users.c.id)).mappings().all()
        wl_counts = dict(conn.execute(select(watchlist.c.user_id, func.count()).group_by(watchlist.c.user_id)).all())
    for col, (label, value) in zip(st.columns(4), counts.items()):
        col.metric(label, f"{value:,}")

    st.subheader("Members", divider=False)
    df = pd.DataFrame([{**dict(r), "telegram": bool(r["telegram_chat_id"]),
                        "companies": wl_counts.get(r["id"], 0)} for r in rows]).drop(columns=["telegram_chat_id"])
    edited = st.data_editor(
        df, hide_index=True, width="stretch", key="users-editor",
        disabled=["id", "username", "email", "created_at", "telegram", "companies", "two_factor"],
        column_config={"role": st.column_config.SelectboxColumn(options=["user", "admin"], required=True),
                       "plan": st.column_config.SelectboxColumn(options=["free", "pro"], required=True),
                       "is_active": st.column_config.CheckboxColumn("active"),
                       "two_factor": st.column_config.CheckboxColumn("2FA")})
    if st.button("Save member changes", type="primary"):
        changed = 0
        for before, after in zip(df.to_dict("records"), edited.to_dict("records")):
            diff = {k: after[k] for k in ("role", "plan", "is_active") if before[k] != after[k]}
            if diff:
                if after["id"] == me["id"] and (diff.get("role") == "user" or diff.get("is_active") is False):
                    st.warning("You can't remove your own admin access.")
                    continue
                update_user(int(after["id"]), **{k: (bool(v) if k == "is_active" else v) for k, v in diff.items()})
                from core.security import record
                record("admin_change", int(after["id"]), after["username"],
                       f"by {me['username']}: " + ", ".join(f"{k} {before[k]} → {v}" for k, v in diff.items()))
                if diff.get("is_active") is False:
                    from services.personal import end_all_sessions
                    end_all_sessions(int(after["id"]))
                changed += 1
        st.success(f"Saved {changed} change{'s' if changed != 1 else ''}.")

    st.subheader("Add a member", divider=False)
    with st.form("add-user", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        username = c1.text_input("Username")
        password = c2.text_input("Temporary password", type="password")
        plan = c3.selectbox("Plan", ["free", "pro"])
        if st.form_submit_button("Add member"):
            _, err = create_user(username, password, plan=plan)
            st.error(err) if err else st.success(f"Added {username.lower()}.")

    member_tools(me, rows)
    mentions_tools()
    substack_check(me)
    security_panel()
    storage_panel()

    st.subheader("Sync", divider=False)
    st.caption("The GitHub job checks every company every 10 minutes during Korean market hours and hourly "
               "otherwise, writes overviews and sends Telegram alerts.")
    if direct_fetch():
        if st.button("Sync all companies now"):
            with st.spinner("Syncing"):
                stats = run_once()
            st.success(f"Checked {stats['companies']} companies, found {stats['new']} new filings, "
                       f"sent {stats['alerts']} alerts. {stats['errors']} errors.")
    elif github.configured():
        if st.button("Run the sync job now"):
            ok = github.trigger_sync()
            (st.success if ok else st.error)("Started. Results appear in a minute or two." if ok else
                                             "GitHub didn't accept the request. Check GH_TOKEN and GH_REPO.")
    else:
        st.caption("To run it now, open your GitHub repo, then Actions, Poll filings, Run workflow. "
                   "Add GH_TOKEN and GH_REPO to the app secrets to get a button here instead.")


USAGE_NAMES = {"gemini": "Gemini requests", "gem-limit": "Gemini limit hits", "mymemory": "MyMemory translations",
               "google": "Google translations", "g-refuse": "Google refusals"}


def health_panel() -> None:
    from services import housekeeping
    h = housekeeping.health()
    runs = h["runs"]
    st.subheader("Health", divider=False)
    if not runs:
        st.caption("No background runs recorded yet. They appear after the next GitHub job run.")
    else:
        last = runs[0]
        day = [r for r in runs if utcnow() - as_utc(r["started_at"]) < timedelta(hours=24)]
        avg = sum(r["seconds"] or 0 for r in day) / len(day) if day else 0
        with_warnings = sum(1 for r in day if r["warnings"])
        stats = [("Last run", relative_time(last["started_at"])), ("Runs in 24 h", len(day)),
                 ("Average run", f"{avg:.0f} s"), ("Runs with warnings", with_warnings),
                 ("New filings, last run", last["stats"].get("new", 0)), ("Alerts, last run", last["stats"].get("alerts", 0))]
        html_block('<div class="stat-grid">' + "".join(f'<div class="stat"><div class="k">{k}</div><div class="v">{esc(v)}</div></div>'
                                                       for k, v in stats) + "</div>")
        gap = utcnow() - as_utc(last["started_at"])
        now = utcnow()
        busy = now.weekday() in (6, 0, 1, 2, 3, 4) and (now.hour >= 23 or now.hour <= 10)   # cron "*/10 23,0-10 * * 0-5" (UTC)
        allowed = timedelta(hours=1) if busy else timedelta(hours=3)    # every 10 min in busy hours, else hourly
        if gap > allowed:
            hours = gap.total_seconds() / 3600
            st.warning(f"No background run for {hours:.1f} hours (expected {'every 10 minutes' if busy else 'about hourly'}). "
                       "On GitHub open Actions → Poll filings: if the latest run is red, open it and copy the error; "
                       "if there are no recent runs, press Run workflow. Billing → Usage shows whether the monthly "
                       "Actions minutes ran out.")
        warn_runs = [r for r in runs if r["warnings"]][:5]
        if warn_runs:
            with st.expander(f"Recent warnings ({len(warn_runs)} runs)"):
                for r in warn_runs:
                    st.caption(f"{relative_time(r['started_at'])}")
                    st.code(r["warnings"][:1500], language=None)
    try:
        from sources import get_source
        il = get_source("IL")
        if il is not None and getattr(il, "admin_only", False) and il.is_configured():
            until = il.blocked_until()
            if until:
                st.warning(f"Israel (MAYA) is paused until {until:%d %b %H:%M} UTC after MAYA refused a request. "
                           "It resumes by itself.")
            else:
                st.caption("Israel (MAYA): active.")
    except Exception:
        pass
    usage = h["usage"]
    shown = {USAGE_NAMES.get(k, k): v for k, v in usage.items() if k in USAGE_NAMES}
    c1, c2 = st.columns(2)
    with c1:
        st.caption("Today's usage (UTC)")
        if shown:
            html_block('<table class="tbl">' + "".join(f"<tr><td>{esc(k)}</td><td class='num'>{v:,}</td></tr>"
                                                       for k, v in shown.items()) + "</table>")
        else:
            st.caption("No translator or Gemini use recorded today.")
    with c2:
        st.caption("Stored rows")
        sizes = {k: v for k, v in h["sizes"].items() if v}
        top = sorted(sizes.items(), key=lambda kv: -kv[1])[:8]
        html_block('<table class="tbl">' + "".join(f"<tr><td>{esc(k)}</td><td class='num'>{v:,}</td></tr>" for k, v in top) + "</table>")
    c1, c2 = st.columns([3, 1], vertical_alignment="center")
    c1.caption(f"Automatic clean-up runs daily (last: {h['last_cleanup'] or 'not yet'}). It removes filings older than "
               "2 years (except starred), trims stored text after 180 days, and clears expired sign-ins and old logs.")
    if c2.button("Clean up now", width="stretch"):
        removed = housekeeping.cleanup(force=True)
        st.success("Removed: " + (", ".join(f"{k} {v}" for k, v in removed.items()) if removed else "nothing to remove"))



STATE = {"ok": ("●", "var(--up)", "Working"), "warning": ("●", "var(--amber)", "Recent error"),
         "problem": ("●", "var(--down)", "Not updating"), "paused": ("●", "var(--amber)", "Paused"), "idle": ("○", "var(--muted)", "No companies"),
         "off": ("○", "var(--muted)", "Switched off")}


def links_panel(me: dict) -> None:
    """US / OTC symbols that should show a home-market listing's filings (e.g. AVVSY -> AVIO in Milan)."""
    from services import home_listing
    with st.expander("Linked listings (US / OTC line to home market)", icon=":material/link:"):
        st.caption("Following or opening the US symbol shows the home listing's filings instead. Foreign OTC lines "
                   "are matched automatically when the names agree; add a link here when they don't.")
        with st.form("link-add", clear_on_submit=True, border=False):
            c1, c2, c3 = st.columns([1, 1.4, 0.7], vertical_alignment="bottom")
            sym = c1.text_input("US / OTC symbol", placeholder="AVVSY")
            target = c2.text_input("Home listing", placeholder="AVIO.MI or IT:AVIO")
            if c3.form_submit_button("Link", width="stretch") and sym.strip():
                with st.spinner("Checking the home listing"):
                    err = home_listing.set_link(sym, target, me["id"])
                st.warning(err) if err else st.success(f"Linked {sym.strip().upper()}.")
        for link in home_listing.links():
            c1, c2 = st.columns([4, 1], vertical_alignment="center")
            c1.markdown(f'**{esc(link["symbol"])}** to {esc(link["ticker"])} '
                        f'<span class="fl-tk">{esc(link["market"])}</span>'
                        + (' <span class="fl-tk">built in</span>' if link.get("built_in") else ""), unsafe_allow_html=True)
            if not link.get("built_in") and c2.button("Remove", key=f"unlink-{link['symbol']}", type="tertiary"):
                home_listing.remove_link(link["symbol"])
                st.rerun()


def all_markets_check_panel() -> None:
    """Full run: ask every market's source, for every followed company, what it shows for the last 30 days, and
    compare with what the app has stored. Shows which countries are fetching and which aren't."""
    from services.pipeline import check_company, markets_off, sync_company, tracked_pairs
    with st.expander("Test every market now (full run)", icon=":material/fact_check:"):
        pairs = sorted(tracked_pairs())
        st.caption(f"Checks all {len(pairs)} followed companies against their exchange, last 30 days. Takes about "
                   "2 seconds per company. Markets switched off are tested too, so you can see if they've recovered.")
        if st.button("Run the full test", key="full-run", type="primary", icon=":material/play_arrow:"):
            bar = st.progress(0.0, text="Starting")
            results = []
            for n, (m, t) in enumerate(pairs):
                bar.progress((n + 1) / max(len(pairs), 1), text=f"{m} · {t}")
                try:
                    r = check_company(m, t, 30)
                except Exception as exc:
                    r = {"company": None, "stored": [], "source": [], "error": f"{exc.__class__.__name__}: {exc}"}
                stored = {x["uid"] for x in r["stored"]}
                missing = [x for x in r["source"] if x["uid"] not in stored]
                results.append({"market": m, "ticker": t, "name": (r["company"] or {}).get("name_en", t),
                                "source": len(r["source"]), "stored": len(r["stored"]), "missing": len(missing),
                                "error": r["error"] or ""})
            bar.empty()
            st.session_state["full-run-results"] = results
    results = st.session_state.get("full-run-results")
    if not results:
        return
    html_block('<div class="section">Full run: which markets are fetching</div>')
    off = markets_off()
    by = {}
    for r in results:
        by.setdefault(r["market"], []).append(r)
    summary = []
    for m, rs in sorted(by.items()):
        failing = [r for r in rs if r["error"]]
        missing = sum(r["missing"] for r in rs)
        verdict = ("Switched off · " if m in off else "") + (
            "Not fetching" if len(failing) == len(rs) else "Partly failing" if failing else
            "Fetching, filings missing" if missing else "Fetching")
        summary.append({"Market": m, "Verdict": verdict, "Companies": len(rs), "Failing": len(failing),
                        "On exchange (30d)": sum(r["source"] for r in rs),
                        "In app (30d)": sum(r["stored"] for r in rs), "Missing": missing,
                        "First error": failing[0]["error"][:160] if failing else ""})
    df = pd.DataFrame(summary)

    def colour(v):
        return ("color: #33D17A" if v == "Fetching" else "color: #FF5A4E" if "Not fetching" in v
                else "color: #FFD24D")
    st.dataframe(df.style.map(colour, subset=["Verdict"]), hide_index=True, width="stretch")
    with st.expander("Every company"):
        st.dataframe(pd.DataFrame(results).rename(columns={
            "market": "Market", "ticker": "Ticker", "name": "Company", "source": "On exchange", "stored": "In app",
            "missing": "Missing", "error": "Error"}), hide_index=True, width="stretch")
    todo = [r for r in results if r["missing"] and not r["error"]]
    if todo and st.button(f"Save the missing filings for {len(todo)} companies now", key="full-run-fix"):
        saved = 0
        with st.spinner("Saving"):
            for r in todo:
                try:
                    saved += sync_company(r["market"], r["ticker"], force=True, from_admin=True, days=30)
                except Exception:
                    pass
        st.success(f"Saved {saved} filings.")
        st.session_state.pop("full-run-results", None)


def company_check_panel() -> None:
    """Why isn't a company's filing showing? Compare what's stored with what its source shows right now."""
    from services.pipeline import check_company, sync_company, tracked_pairs
    with st.expander("Check one company's filings", icon=":material/troubleshoot:"):
        pairs = sorted(tracked_pairs())
        if not pairs:
            st.caption("No companies yet.")
            return
        c1, c2 = st.columns([2, 1])
        pick = c1.selectbox("Company", pairs, format_func=lambda p: f"{p[1]} ({p[0]})", key="cc-pick")
        days = c2.selectbox("Look back", [7, 30, 90], index=1, format_func=lambda d: f"{d} days", key="cc-days")
        if st.button("Check now", key="cc-go", icon=":material/search:"):
            with st.spinner("Asking the source"):
                st.session_state["cc-result"] = (pick, days, check_company(pick[0], pick[1], days))
        res = st.session_state.get("cc-result")
        if not res or res[0] != pick:
            return
        _, days, r = res
        comp = r["company"]
        if comp:
            st.markdown(f"**{esc(comp['name_en'])}** ({esc(comp['name_local'])}). Source id: `{esc(comp['source_id'])}`. "
                        f"Last checked by the background job: "
                        f"{relative_time(comp['last_synced']) if comp.get('last_synced') else 'never'}.")
        if r["error"]:
            st.error(f"The source answered with an error: {r['error']}")
        stored = {x["uid"] for x in r["stored"]}
        missing = [x for x in r["source"] if x["uid"] not in stored]
        st.markdown(f"Source shows **{len(r['source'])}** filings in the last {days} days; the app has **{len(r['stored'])}**; "
                    f"**{len(missing)}** missing.")
        if missing:
            html_block('<div class="tbl-wrap"><table class="tbl"><tr><th>Date</th><th>Missing filing</th></tr>' + "".join(
                f'<tr><td>{x["filed_date"]:%d %b}</td><td>{esc(x["title"])}</td></tr>' for x in missing[:30]) + "</table></div>")
            if st.button(f"Save the {len(missing)} missing filings now", key="cc-save", type="primary"):
                with st.spinner("Saving"):
                    n = sync_company(pick[0], pick[1], force=True, from_admin=True, days=days)
                st.success(f"Saved {n} filings. They appear on Today and the company page now.")
                st.session_state.pop("cc-result", None)
        elif r["source"] and not r["error"]:
            st.caption("Everything the source shows is already in the app.")
        elif not r["error"]:
            st.caption("The source shows no filings for this company in that period. If you can see filings on the "
                       "exchange's own website, the company may be matched to the wrong entry there: send this result.")


def sources_panel() -> None:
    from services import status
    st.subheader("Sources", divider=False)
    rows = status.markets()
    lines = []
    for r in rows:
        dot, colour, label = STATE[r["state"]]
        note = (f"paused until {r['paused']:%d %b %H:%M} UTC" if r["paused"] else (r["error"] or ""))
        lines.append(f'<tr><td><span style="color:{colour}">{dot}</span> {esc(r["country"])} <span class="fl-tk">{esc(r["source"])}</span></td>'
                     f'<td>{esc(label)}</td><td class="num">{esc(relative_time(r["last_ok"])) if r["last_ok"] else "–"}</td>'
                     f'<td class="num">{esc(relative_time(r["newest"])) if r["newest"] else "–"}</td>'
                     f'<td class="num">{r["week"]}</td><td class="num opt">{r["followed"]}</td><td class="num opt">{r["listed"] or "–"}</td>'
                     f'<td class="opt" style="font-size:.78rem;color:var(--muted)">{esc(note)[:140]}</td></tr>')
    html_block('<div class="tbl-wrap"><table class="tbl"><tr><th>Market</th><th>Status</th><th class="num">Last checked</th>'
               '<th class="num">Newest filing</th><th class="num">Filings 7d</th><th class="num opt">Companies</th>'
               f'<th class="num opt">Listed</th><th class="opt">Note</th></tr>{"".join(lines)}</table></div>')
    problems = [r for r in rows if r["state"] in ("problem", "paused")]
    if problems:
        reasons = "\n".join(f"- **{r['country']}** ({r['source']}): "
                             + (f"paused until {r['paused']:%d %b %H:%M} UTC" if r["paused"] else "not updated "
                                + (relative_time(r["last_ok"]) if r["last_ok"] else "yet"))
                             + (f". Last error: `{r['error'][:150]}`" if r.get("error") else "") for r in problems)
        st.warning("Needs a look:\n" + reasons + "\n\nPaused sources resume by themselves. A market that keeps failing "
                   "usually means its website changed or blocks the app: send this box to get it fixed, or switch the "
                   "market off below until then.")
    from services.pipeline import markets_off, set_market_off
    with st.expander("Switch markets off", icon=":material/power_settings_new:"):
        st.caption("A market that's switched off isn't fetched and isn't flagged here. Its companies stay on your lists, "
                   "with news, prices and investor page watch still working. Use it for Tel Aviv while MAYA blocks "
                   "the app.")
        off = markets_off()
        cols = st.columns(4)
        for n, r in enumerate(rows):
            val = cols[n % 4].toggle(f"{r['country']} off", value=r["market"] in off, key=f"mkt-off-{r['market']}")
            if val != (r["market"] in off):
                set_market_off(r["market"], val)
                st.rerun()
    ipo_rows = status.ipo_sources()
    with st.expander("IPO sources (job runs twice a day)"):
        html_block('<div class="tbl-wrap"><table class="tbl"><tr><th>Source</th><th>Covers</th><th>State</th>'
                   '<th class="num">IPOs read</th><th>Last success</th><th>Last error</th></tr>' + "".join(
                       f'<tr><td>{esc(r["source"])}</td><td>{esc(r["country"])}</td>'
                       f'<td><span style="color:{STATE[r["state"]][1]}">{STATE[r["state"]][0]}</span> {STATE[r["state"]][2]}</td>'
                       f'<td class="num">{r["count"]}</td><td>{relative_time(r["last_ok"]) if r["last_ok"] else "not yet"}</td>'
                       f'<td>{esc(r["error"][:90])}</td></tr>' for r in ipo_rows) + "</table></div>")
        st.caption("To skip a website, add its name to the IPO_SKIP_SITES secret (comma-separated) on GitHub.")


def member_tools(me: dict, rows) -> None:
    """Help a member who is locked out: temporary password, two-factor reset, sign out everywhere."""
    from core.auth import disable_second_factor, hash_password, password_problem
    from core.security import record
    from services.personal import end_all_sessions
    st.subheader("Help a member", divider=False)
    others = {r["username"]: r["id"] for r in rows}
    c1, c2 = st.columns([1, 2])
    who = c1.selectbox("Member", list(others), key="help-who")
    uid = others[who]
    with c2:
        t1, t2, t3 = st.tabs(["Temporary password", "Reset two-factor", "Sign out everywhere"])
        with t1:
            with st.form("help-pw", border=False, clear_on_submit=True):
                pw = st.text_input("New temporary password", type="password", autocomplete="new-password")
                if st.form_submit_button("Set password"):
                    err = password_problem(pw)
                    if err:
                        st.error(err)
                    else:
                        from sqlalchemy import update as _update
                        with get_engine().begin() as conn:
                            conn.execute(_update(users).where(users.c.id == uid).values(pw_hash=hash_password(pw)))
                        end_all_sessions(uid)
                        record("admin_change", uid, who, f"by {me['username']}: temporary password set")
                        st.success(f"Password set for {who}, and all their devices signed out. Ask them to change it.")
        with t2:
            st.caption("For a member who lost their phone and backup codes. Confirm who they are first.")
            if st.button("Turn off their two-factor sign-in", key="help-2fa"):
                disable_second_factor(uid, None, by_admin=me)
                end_all_sessions(uid)
                st.success(f"Two-factor sign-in turned off for {who}.")
        with t3:
            if st.button("Sign them out on all devices", key="help-out"):
                n = end_all_sessions(uid)
                record("admin_change", uid, who, f"by {me['username']}: signed out of {n} sessions")
                st.success(f"Ended {n} session{'s' if n != 1 else ''}.")


def security_panel() -> None:
    from core.db import as_utc
    from core.security import LABELS, events, failed_by_username
    st.subheader("Security", divider=False)
    failed = failed_by_username(24)
    recent = events(limit=60)
    alerts = events(kinds=["login_locked", "new_device", "admin_2fa_reset", "2fa_off", "password_reset", "account_deleted"],
                    since_hours=72, limit=20)
    total_failed = sum(n for _, n in failed)
    stats = [("Failed sign-ins, 24 h", total_failed), ("Accounts targeted, 24 h", len(failed)),
             ("Notable events, 3 days", len(alerts))]
    html_block('<div class="stat-grid">' + "".join(f'<div class="stat"><div class="k">{k}</div><div class="v">{v}</div></div>'
                                                   for k, v in stats) + "</div>")
    if total_failed >= 20:
        st.warning("Many failed sign-ins in the last day. Someone may be guessing passwords; accounts lock for 15 "
                   "minutes after 5 wrong tries. Consider SIGNUP_MODE=invite and asking members to turn on two-factor.")
    if failed:
        st.caption("Failed sign-ins by username (24 h): " + ", ".join(f"{esc(u or '?')} {n}" for u, n in failed[:10]))
    with st.expander(f"Security log (latest {len(recent)})"):
        html_block('<div class="tbl-wrap"><table class="tbl"><tr><th>When (UTC)</th><th>Member</th><th>What</th>'
                   '<th>Device</th><th>IP</th></tr>' + "".join(
                       f'<tr><td>{as_utc(r["ts"]):%d %b %H:%M}</td><td>{esc(r.get("username") or "")}</td>'
                       f'<td>{esc(LABELS.get(r["kind"], r["kind"]))}{(" · " + esc(r["detail"])) if r.get("detail") else ""}</td>'
                       f'<td>{esc(r.get("device") or "")}</td><td>{esc(r.get("ip") or "")}</td></tr>' for r in recent)
                   + "</table></div>")


def substack_check(me: dict) -> None:
    """Shows what Substack returns for a company, from this server, and what the matching keeps."""
    from services import settings as settings_svc, substack
    with st.expander("Substack check"):
        st.caption("Runs the same lookup as a company's News tab (Substack) from this server, with the details.")
        c1, c2, c3 = st.columns([2, 1, 1], vertical_alignment="bottom")
        name = c1.text_input("Company name", value="NVIDIA Corporation", key="ss-name")
        ticker = c2.text_input("Ticker", value="NVDA", key="ss-ticker")
        if not c3.button("Run check", key="ss-run", width="stretch"):
            return
        with st.spinner("Asking Substack"):
            d = substack.diagnose(name, ticker.strip().upper(), settings_svc.get(me["id"]).get("substack_feeds") or [])
        st.write(f"Searching for **{esc(d['short_name'])}**" + (f" and **${esc(ticker.upper())}**" if d["ticker_used"] else
                 " (ticker not used: too short or numeric)"))
        for e in d["search"]:
            if e.get("status") != 200:
                st.error(f"Search '{e['query']}': Substack didn't answer normally ({e.get('error') or e.get('status')}). "
                         "It may be blocking this server; followed newsletters still work.")
                continue
            st.success(f"Search '{e['query']}': Substack returned {e['returned']} posts; kept {e['kept']} about this company, "
                       f"{e['too_old']} older than 3 months, {len(e['off_topic'])} not about it.")
            if e["off_topic"]:
                st.caption("Not about it: " + " · ".join(t[:70] for t in e["off_topic"][:5]))
        if not d["feeds"]:
            st.caption("You follow no newsletters yet (Account, then Substack).")
        for f in d["feeds"]:
            line = f"{f['newsletter']}: {f['status']}"
            if f.get("posts"):
                line += f", {f['posts']} recent posts read, {f['matching']} mention this company"
            (st.caption if f.get("posts") else st.warning)(line)


def storage_panel() -> None:
    """Database size, the biggest tables, and deleting filings marked Read once."""
    from services import storage
    st.subheader("Storage", divider=False)
    info = storage.sizes()
    if info["total_mb"] is not None:
        used = info["total_mb"]
        st.progress(min(used / storage.FREE_PLAN_MB, 1.0),
                    text=f"Database: {used:,.0f} MB of {storage.FREE_PLAN_MB} MB (Supabase free plan)")
        if used > storage.FREE_PLAN_MB * 0.8:
            st.warning("Over 80% full. Delete Read-once filings below, or run Clean up now (Health).")
    top = info["tables"][:10]
    if top:
        html_block('<div class="tbl-wrap"><table class="tbl"><tr><th>Table</th><th class="num">Size</th><th class="num">Rows</th></tr>'
                   + "".join(f'<tr><td>{esc(n)}</td><td class="num">{"" if mb is None else f"{mb:,.1f} MB"}</td>'
                             f'<td class="num">{rows:,}</td></tr>' for n, mb, rows in top) + "</table></div>")
    n = storage.read_once_count()
    c1, c2 = st.columns([3, 1.2], vertical_alignment="center")
    c1.markdown(f"**{n:,} filing{'s' if n != 1 else ''} marked Read once** can be deleted. Filings anyone marked "
                "Important or Keep are never deleted; deleted filings aren't downloaded again.")
    with c2.popover("Delete read-once filings", disabled=not n, width="stretch"):
        st.write(f"Delete {n:,} filings with their overviews and notes? This can't be undone.")
        if st.button("Yes, delete them", type="primary", key="del-read-once"):
            done = storage.delete_read_once()
            st.success(f"Deleted {done:,} filings.")


def mentions_tools() -> None:
    """Re-scan every stored filing for the names of followed companies (contracts, supply deals, takeovers)."""
    from core.usage import get_state
    from services import connections
    with st.expander("Company connections"):
        full = get_state("mentions_full_scan")
        st.caption("Every 30 minutes new filings are checked for the names of companies you follow, look up or "
                   "added as peers; market-wide announcement titles too. "
                   + (f"Last full scan of all stored filings: {full[:10]}." if full else "A full scan of all stored "
                      "filings runs once by itself at the next background run."))
        if st.button("Scan all stored filings now", key="mentions-full"):
            with st.spinner("Scanning stored filings"):
                n = connections.scan_mentions(None)
            st.success(f"Found {n} new link{'s' if n != 1 else ''} between companies.")
