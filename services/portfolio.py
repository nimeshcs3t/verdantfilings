"""Holdings with value and gain/loss, and price alerts."""
from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, insert, select, update
from datetime import date as _date, timedelta as _td

from core.db import custom_symbols, get_engine, holdings, price_alerts, targets, transactions, utcnow, watchlist
from sources import get_source

from . import prices

log = logging.getLogger(__name__)
CURRENCY = {"KR": "KRW", "US": "USD", "AU": "AUD", "PL": "PLN", "JP": "JPY", "IL": "ILS", "HK": "HKD", "NO": "NOK",
            "TW": "TWD", "FR": "EUR", "UK": "GBP", "SE": "SEK", "DK": "DKK", "FI": "EUR",
            "IS": "ISK", "EE": "EUR", "LV": "EUR", "LT": "EUR", "NL": "EUR", "BE": "EUR", "PT": "EUR", "IE": "EUR",
            "IT": "EUR", "ES": "EUR", "DE": "EUR", "AT": "EUR", "CH": "CHF", "OT": "USD"}
KINDS = {"move": "Daily move of at least", "above": "Price rises above", "below": "Price falls below"}


OTHER = "X"          # market code for holdings added by Yahoo Finance symbol
SUFFIX_COUNTRY = {"NS": "India", "BO": "India", "L": "UK", "IL": "UK", "DE": "Germany", "F": "Germany", "PA": "France",
                  "AS": "Netherlands", "BR": "Belgium", "MI": "Italy", "MC": "Spain", "LS": "Portugal", "SW": "Switzerland",
                  "ST": "Sweden", "OL": "Norway", "CO": "Denmark", "HE": "Finland", "IR": "Ireland", "VI": "Austria",
                  "WA": "Poland", "PR": "Czechia", "AT": "Greece", "IS": "Turkey", "TO": "Canada", "V": "Canada",
                  "NE": "Canada", "HK": "Hong Kong", "SS": "China", "SZ": "China", "T": "Japan", "KS": "South Korea",
                  "KQ": "South Korea", "TW": "Taiwan", "TWO": "Taiwan", "SI": "Singapore", "KL": "Malaysia",
                  "BK": "Thailand", "JK": "Indonesia", "AX": "Australia", "NZ": "New Zealand", "SA": "Brazil",
                  "MX": "Mexico", "BA": "Argentina", "SN": "Chile", "JO": "South Africa", "TA": "Israel",
                  "SR": "Saudi Arabia", "QA": "Qatar", "AE": "UAE"}
MINOR_UNITS = {"GBp": ("GBP", 100.0), "GBX": ("GBP", 100.0), "ZAc": ("ZAR", 100.0), "ILA": ("ILS", 100.0)}


def add_symbol(symbol: str) -> tuple[dict | None, str | None]:
    """Look up a Yahoo Finance symbol from any market and remember its name, currency and country."""
    sym = (symbol or "").strip().upper()
    if not sym or len(sym) > 16:
        return None, "Enter a Yahoo Finance symbol, e.g. RELIANCE.NS, VOD.L or 0700.HK."
    with get_engine().connect() as conn:
        row = conn.execute(select(custom_symbols).where(custom_symbols.c.symbol == sym)).mappings().first()
    if row:
        return dict(row), None
    details = prices.symbol_details(sym)
    if not details:
        return None, f"Yahoo Finance doesn't recognise {sym}. Check the symbol on finance.yahoo.com."
    currency, scale = MINOR_UNITS.get(details["currency"], (details["currency"].upper(), 1.0))
    suffix = sym.rsplit(".", 1)[1] if "." in sym else ""
    country = SUFFIX_COUNTRY.get(suffix, "USA" if not suffix else details["exchange"] or "Other")
    row = {"symbol": sym, "name": details["name"], "currency": currency, "scale": scale, "country": country}
    with get_engine().begin() as conn:
        conn.execute(insert(custom_symbols).values(**row))
    return row, None


def symbol_info(symbol: str) -> dict | None:
    with get_engine().connect() as conn:
        row = conn.execute(select(custom_symbols).where(custom_symbols.c.symbol == symbol)).mappings().first()
    return dict(row) if row else None


def currency_for(market: str, ticker: str) -> str:
    if market == OTHER:
        info = symbol_info(ticker)
        return info["currency"] if info else "USD"
    return CURRENCY.get(market, "USD")


def price_history(market: str, ticker: str, years: int = 1) -> list:
    """Daily closes in the holding's currency (any-market symbols are converted from pence and similar)."""
    if market != OTHER:
        return prices.history(market, ticker, years)
    return prices.symbol_history(ticker, years)     # pence, agorot etc. are converted when prices are downloaded


def hide_amounts(user_id: int) -> bool:
    from core.usage import get_state
    return get_state(f"hide_amt:{user_id}", "0") == "1"


def set_hide_amounts(user_id: int, hidden: bool) -> None:
    from core.usage import set_state
    set_state(f"hide_amt:{user_id}", "1" if hidden else "0")


HOME_CURRENCIES = ["USD", "AUD", "KRW", "INR", "EUR", "GBP", "JPY", "PLN", "ILS", "SGD", "HKD", "CAD", "CHF", "CNY"]


# ---- transactions -----------------------------------------------------------------------
def list_transactions(user_id: int) -> list[dict]:
    migrate_holdings(user_id)
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(select(transactions).where(transactions.c.user_id == user_id)
                                              .order_by(transactions.c.tx_date.desc(), transactions.c.id.desc())).mappings()]


def add_transaction(user_id: int, market: str, ticker: str, kind: str, tx_date, shares: float, price: float,
                    fees: float = 0.0) -> str | None:
    if kind not in ("buy", "sell") or shares <= 0 or price < 0 or fees < 0:
        return "Enter a positive number of shares, and a price and fees of zero or more."
    if kind == "sell":
        from .portfolio_calc import positions
        held = positions(list_transactions(user_id), until=tx_date).get((market, ticker), {}).get("shares", 0)
        if shares > held + 1e-9:
            return f"You held {held:,.4g} shares on that date, so you can't sell {shares:,.4g}."
    with get_engine().begin() as conn:
        conn.execute(insert(transactions).values(user_id=user_id, market=market, ticker=ticker, kind=kind, tx_date=tx_date,
                                                 shares=shares, price=price, fees=fees, created_at=utcnow()))
    return None


def update_transaction(user_id: int, tx_id: int, kind: str, tx_date, shares: float, price: float,
                       fees: float = 0.0) -> str | None:
    """Change a transaction. Checks the edited history never sells more shares than were held."""
    if kind not in ("buy", "sell") or shares <= 0 or price < 0 or fees < 0:
        return "Enter a positive number of shares, and a price and fees of zero or more."
    from .portfolio_calc import positions
    txs = list_transactions(user_id)
    old = next((t for t in txs if t["id"] == tx_id), None)
    if not old:
        return "That transaction no longer exists."
    edited = [t if t["id"] != tx_id else {**t, "kind": kind, "tx_date": tx_date, "shares": shares, "price": price,
                                           "fees": fees} for t in txs]
    key = (old["market"], old["ticker"])
    running = 0.0
    for t in sorted((t for t in edited if (t["market"], t["ticker"]) == key), key=lambda t: (t["tx_date"], t["id"])):
        running += t["shares"] if t["kind"] == "buy" else -t["shares"]
        if running < -1e-9:
            return f"With this change you'd be selling more shares than you held on {t['tx_date']:%d %b %Y}."
    with get_engine().begin() as conn:
        conn.execute(update(transactions).where(transactions.c.id == tx_id, transactions.c.user_id == user_id)
                     .values(kind=kind, tx_date=tx_date, shares=shares, price=price, fees=fees))
    return None


def market_close(market: str, ticker: str, day) -> float | None:
    """The closing price on (or just before) a date, in the holding's currency."""
    hist = price_history(market, ticker, years=max(1, min(10, (_date.today() - day).days // 365 + 1)))
    before = [v for d, v in hist if d <= day]
    return before[-1] if before else (hist[0][1] if hist else None)


def check_price(market: str, ticker: str, day, price: float) -> tuple[float, str | None]:
    """Compare an entered price with the market close. Returns (price to use, note or warning).
    Israeli prices typed in agorot (about 100x) are converted to shekels automatically."""
    close = market_close(market, ticker, day)
    if not close or price <= 0:
        return price, None
    ratio = price / close
    if market == "IL" and 50 <= ratio <= 200:
        return price / 100, (f"Converted {price:,.4g} agorot to {price / 100:,.4g} shekels (TASE shows prices in agorot).")
    if ratio > 3 or ratio < 1 / 3:
        return price, (f"The market closed at about {close:,.4g} on that date, so {price:,.4g} looks off. "
                       f"Check the price is per share and in {currency_for(market, ticker)}.")
    return price, None


def update_transaction(user_id: int, tx_id: int, kind: str, tx_date, shares: float, price: float,
                       fees: float = 0.0) -> str | None:
    if kind not in ("buy", "sell") or shares <= 0 or price < 0 or fees < 0:
        return "Enter a positive number of shares, and a price and fees of zero or more."
    txs = list_transactions(user_id)
    current = next((t for t in txs if t["id"] == tx_id), None)
    if not current:
        return "That transaction no longer exists."
    from .portfolio_calc import positions
    trial = [t for t in txs if t["id"] != tx_id] + [{**current, "kind": kind, "tx_date": tx_date, "shares": shares,
                                                    "price": price, "fees": fees}]
    key = (current["market"], current["ticker"])
    for day in sorted({t["tx_date"] for t in trial if (t["market"], t["ticker"]) == key}):
        sells = sum(t["shares"] for t in trial if (t["market"], t["ticker"]) == key and t["kind"] == "sell" and t["tx_date"] == day)
        held_before = positions([t for t in trial if t["tx_date"] < day or (t["tx_date"] == day and t["kind"] == "buy")]).get(key, {}).get("shares", 0)
        if sells > held_before + 1e-9:
            return "That change would mean selling more shares than you held at the time."
    with get_engine().begin() as conn:
        conn.execute(update(transactions).where(transactions.c.id == tx_id, transactions.c.user_id == user_id)
                     .values(kind=kind, tx_date=tx_date, shares=shares, price=price, fees=fees))
    return None


def remove_transaction(user_id: int, tx_id: int) -> None:
    with get_engine().begin() as conn:
        conn.execute(delete(transactions).where(transactions.c.id == tx_id, transactions.c.user_id == user_id))


def migrate_holdings(user_id: int) -> None:
    """One-time: turn holdings saved before transactions existed into buys dated when they were added."""
    with get_engine().connect() as conn:
        old = [dict(r) for r in conn.execute(select(holdings).where(holdings.c.user_id == user_id)).mappings()]
    if not old:
        return
    with get_engine().begin() as conn:
        for h in old:
            day = (h["created_at"] or utcnow()).date()
            conn.execute(insert(transactions).values(user_id=user_id, market=h["market"], ticker=h["ticker"], kind="buy",
                                                     tx_date=day, shares=h["shares"], price=h["avg_price"], fees=0,
                                                     created_at=utcnow()))
        conn.execute(delete(holdings).where(holdings.c.user_id == user_id))


def current_holdings(user_id: int) -> list[dict]:
    """Holdings derived from transactions: shares and average price per company."""
    from .portfolio_calc import positions
    return [{"market": m, "ticker": t, "shares": p["shares"], "avg_price": p["avg"]}
            for (m, t), p in positions(list_transactions(user_id)).items() if p["shares"] > 1e-9]


# ---- targets and currency ---------------------------------------------------------------
def get_targets(user_id: int) -> dict[tuple[str, str], float]:
    with get_engine().connect() as conn:
        return {(r[0], r[1]): r[2] for r in conn.execute(select(targets.c.market, targets.c.ticker, targets.c.pct)
                                                          .where(targets.c.user_id == user_id))}


def save_targets(user_id: int, values: dict[tuple[str, str], float | None]) -> None:
    with get_engine().begin() as conn:
        conn.execute(delete(targets).where(targets.c.user_id == user_id))
        for (m, t), pct in values.items():
            if pct is not None and pct > 0:
                conn.execute(insert(targets).values(user_id=user_id, market=m, ticker=t, pct=float(pct)))


def home_currency(user_id: int) -> str:
    from core.usage import get_state
    return get_state(f"home_ccy:{user_id}", "USD") or "USD"


def set_home_currency(user_id: int, currency: str) -> None:
    from core.usage import set_state
    set_state(f"home_ccy:{user_id}", currency if currency in HOME_CURRENCIES else "USD")


# ---- holdings (kept for older data; new entries are transactions) -----------------------
def list_holdings(user_id: int) -> list[dict]:
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(select(holdings).where(holdings.c.user_id == user_id)
                                              .order_by(holdings.c.market, holdings.c.ticker)).mappings()]


def save_holding(user_id: int, market: str, ticker: str, shares: float, avg_price: float) -> str | None:
    if shares <= 0 or avg_price < 0:
        return "Enter a positive number of shares and a price of zero or more."
    with get_engine().begin() as conn:
        conn.execute(delete(holdings).where(holdings.c.user_id == user_id, holdings.c.market == market,
                                            holdings.c.ticker == ticker))
        conn.execute(insert(holdings).values(user_id=user_id, market=market, ticker=ticker, shares=shares,
                                             avg_price=avg_price, created_at=utcnow()))
    return None


def remove_holding(user_id: int, market: str, ticker: str) -> None:
    with get_engine().begin() as conn:
        conn.execute(delete(holdings).where(holdings.c.user_id == user_id, holdings.c.market == market,
                                            holdings.c.ticker == ticker))


def value(h: dict, hist: list) -> dict:
    cur = currency_for(h["market"], h["ticker"])
    last = hist[-1][1] if hist else None
    cost = h["shares"] * h["avg_price"]
    worth = h["shares"] * last if last is not None else None
    return {**h, "last": last, "cost": cost, "value": worth,
            "gain": (worth - cost) if worth is not None else None,
            "gain_pct": ((worth / cost - 1) if worth is not None and cost else None),
            "day": prices.last_move(hist) if hist else None, "currency": cur}


# ---- price alerts -----------------------------------------------------------------------
def list_alerts(user_id: int) -> list[dict]:
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(select(price_alerts).where(price_alerts.c.user_id == user_id)
                                              .order_by(price_alerts.c.id)).mappings()]


def add_alert(user_id: int, market: str, ticker: str, kind: str, value_: float) -> str | None:
    if kind not in KINDS or value_ <= 0:
        return "Enter a positive number."
    if len(list_alerts(user_id)) >= 50:
        return "You can have up to 50 price alerts."
    with get_engine().begin() as conn:
        conn.execute(insert(price_alerts).values(user_id=user_id, market=market, ticker=ticker, kind=kind,
                                                 value=value_, active=True, created_at=utcnow()))
    return None


def remove_alert(user_id: int, alert_id: int) -> None:
    with get_engine().begin() as conn:
        conn.execute(delete(price_alerts).where(price_alerts.c.id == alert_id, price_alerts.c.user_id == user_id))


def check_alerts() -> int:
    """Worker: send Telegram messages for price alerts that triggered."""
    from core.db import users
    from . import telegram
    if not telegram.enabled():
        return 0
    with get_engine().connect() as conn:
        alerts = [dict(r) for r in conn.execute(select(price_alerts).where(price_alerts.c.active == True)).mappings()]  # noqa: E712
        chats = dict(conn.execute(select(users.c.id, users.c.telegram_chat_id).where(
            users.c.telegram_chat_id.is_not(None), users.c.is_active == True)).all())  # noqa: E712
        wl = {}
        for a in alerts:
            if a["ticker"] == "*" and a["user_id"] not in wl:
                wl[a["user_id"]] = [tuple(r) for r in conn.execute(select(watchlist.c.market, watchlist.c.ticker)
                                                                   .where(watchlist.c.user_id == a["user_id"]))]
    cache: dict[tuple[str, str], list] = {}

    def hist(m: str, t: str) -> list:
        if (m, t) not in cache:
            try:
                cache[(m, t)] = prices.history(m, t)
            except Exception:
                cache[(m, t)] = []
        return cache[(m, t)]

    from core.usage import get_state, set_state
    from .pipeline import get_company
    sent = 0
    for a in alerts:
        chat = chats.get(a["user_id"])
        if not chat:
            continue
        watch_all = a["ticker"] == "*"
        targets = wl.get(a["user_id"], []) if watch_all else [(a["market"], a["ticker"])]
        fired = set()
        for m, t in targets:
            src = get_source(m)
            today = src.today().isoformat() if src else datetime.now(ZoneInfo("UTC")).date().isoformat()
            state_key = f"pa{a['id']}:{m}:{t}"[:40]
            if a["kind"] == "move" and (get_state(state_key) if watch_all else a["last_fired"]) == today:
                continue                      # a move alert fires at most once a day per stock
            h = hist(m, t)
            if len(h) < 2:
                continue
            last, move = h[-1][1], prices.last_move(h)
            text = None
            if a["kind"] == "move" and move is not None and abs(move) * 100 >= a["value"]:
                text = f"{'▲' if move > 0 else '▼'} {abs(move) * 100:.1f}% today, last {last:,.2f}"
            elif a["kind"] == "above" and last > a["value"]:
                text = f"Price {last:,.2f} is above your alert at {a['value']:,.2f}"
            elif a["kind"] == "below" and last < a["value"]:
                text = f"Price {last:,.2f} is below your alert at {a['value']:,.2f}"
            if not text:
                continue
            comp = get_company(m, t, resolve=False) or {"name_en": t}
            sent += telegram.send_message(chat, f"<b>Price alert</b>\n<b>{comp['name_en']}</b>  {t}\n{text}")
            fired.add(today)
            if watch_all:
                set_state(state_key, today)
        if fired and not watch_all:
            values = {"last_fired": max(fired)}
            if a["kind"] in ("above", "below"):
                values["active"] = False          # one-off alerts switch off after firing
            with get_engine().begin() as conn:
                conn.execute(update(price_alerts).where(price_alerts.c.id == a["id"]).values(**values))
    return sent


# ---- stop losses ------------------------------------------------------------------------
def get_stops(user_id: int) -> dict[tuple[str, str], dict]:
    """{(market, ticker): {"price": stop price, "trail": trailing % or None, "high": highest close since set}}"""
    from . import settings
    raw = settings.get(user_id).get("stops") or {}
    out = {}
    for k, v in raw.items():
        m, _, t = k.partition(":")
        out[(m, t)] = v if isinstance(v, dict) else {"price": v}
    return out


def set_stop(user_id: int, market: str, ticker: str, price: float | None, trail: float | None = None) -> None:
    from . import settings
    raw = dict(settings.get(user_id).get("stops") or {})
    key = f"{market}:{ticker}"
    if not price and not trail:
        raw.pop(key, None)
    else:
        raw[key] = {"price": float(price) if price else None, "trail": float(trail) if trail else None,
                    "high": None, "set": datetime.now(ZoneInfo("UTC")).date().isoformat()}
    settings.save(user_id, stops=raw)


def stop_level(stop: dict, hist: list) -> float | None:
    """The stop price now: fixed, or trailing (a % below the highest close since it was set), whichever is higher."""
    levels = []
    if stop.get("price"):
        levels.append(stop["price"])
    if stop.get("trail") and hist:
        since = stop.get("set") or ""
        highs = [v for d, v in hist if d.isoformat() >= since] or [hist[-1][1]]
        levels.append(max(highs) * (1 - stop["trail"] / 100))
    return max(levels) if levels else None


def check_stops() -> int:
    """Worker: Telegram (or email) alert when a holding closes at or below its stop. Fires once per breach; re-arms
    after the price recovers 2% above the stop."""
    from sqlalchemy import select as _sel
    from core.db import users
    from core.usage import get_state, set_state
    from . import deliver
    from .pipeline import get_company
    with get_engine().connect() as conn:
        uids = [r[0] for r in conn.execute(_sel(users.c.id).where(users.c.is_active == True))]  # noqa: E712
    sent = 0
    for uid in uids:
        stops = get_stops(uid)
        if not stops:
            continue
        held = {(h["market"], h["ticker"]): h for h in current_holdings(uid)}
        for (m, t), stop in stops.items():
            try:
                h = prices.history(m, t)
            except Exception:
                continue
            if not h:
                continue
            level, last = stop_level(stop, h), h[-1][1]
            if not level:
                continue
            key = f"stop:{uid}:{m}:{t}"
            hit = get_state(key) == "hit"
            if last <= level and not hit:
                comp = get_company(m, t, resolve=False) or {"name_en": t}
                pos = held.get((m, t))
                avg = pos["avg_price"] if pos else None
                text = (f"<b>Stop loss hit</b>\n<b>{comp['name_en']}</b>  {t}\nLast close {last:,.2f} is at or below "
                        f"your stop at {level:,.2f}" + (f" ({'trailing ' + format(stop['trail'], 'g') + '%' if stop.get('trail') else 'fixed'})")
                        + (f"\nYou hold {pos['shares']:,.0f} shares, average cost {avg:,.2f} "
                           f"({(last / avg - 1) * 100:+.1f}%)" if pos and avg else "")
                        + "\nNothing is sold automatically.")
                sent += deliver.send(uid, f"Stop loss hit: {comp['name_en']}", text, kind="alert")
                set_state(key, "hit")
            elif hit and last > level * 1.02:
                set_state(key, "")                 # recovered: alert again on the next breach
    return sent
