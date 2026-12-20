"""Sweden, Denmark and Finland: company announcements from Nasdaq Nordic's news service (the one its website uses).
Companies are found by ticker (Yahoo Finance). Unofficial, for personal use. Switch on with ENABLE_NORDIC = "true"."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from core.config import get_secret

from .base import Company, Filing, FilingSource
from .doctext import html_text
from .webhttp import PoliteClient
import logging
log = logging.getLogger(__name__)

NEWS = "https://api.news.eu.nasdaq.com/news/query.action"
BASE_PARAMS = {"type": "json", "showAttachments": "true", "showCnsSpecific": "true", "showCompany": "true",
               "countResults": "false", "market": "", "cnscategory": "", "globalGroup": "exchangeNotice",
               "globalName": "NordicAllMarkets", "displayLanguage": "en", "language": "", "timeZone": "CET",
               "dateMask": "yyyy-MM-dd HH:mm:ss", "start": 0, "dir": "DESC"}


# Companies on Spotlight Stock Market and NGM (Stockholm). Yahoo's Stockholm list and the Nasdaq news feed only cover
# Nasdaq Stockholm and First North, so these are kept here, plus any you add yourself (bot_state "extra_listings").
SMALL_VENUES = ("Spotlight", "NGM")
BUILT_IN = {"SE:HEAD-B": {"name": "HEAD Engineering AB", "venue": "Spotlight", "website": "https://www.head-engineering.se"}}
WIRE_SITES = "site:news.cision.com OR site:mb.cision.com OR site:mfn.se OR site:spotlightstockmarket.com OR site:ngm.se"


def extra_listings(market: str | None = None) -> dict:
    """{"SE:HEAD-B": {"name", "venue", "website"}}: Spotlight and NGM companies, built in and added by you."""
    import json
    from core.usage import get_state
    try:
        mine = json.loads(get_state("extra_listings") or "{}")
    except ValueError:
        mine = {}
    allx = {**BUILT_IN, **mine}
    return {k: v for k, v in allx.items() if market is None or k.split(":", 1)[0] == market}


def add_listing(market: str, ticker: str, name: str, venue: str, website: str = "") -> str:
    import json
    from core.usage import get_state, set_state
    t = re.sub(r"[^A-Z0-9\-]", "", ticker.strip().upper().replace(" ", "-"))
    if not t or not name.strip():
        raise ValueError("Give both the ticker and the company name.")
    try:
        mine = json.loads(get_state("extra_listings") or "{}")
    except ValueError:
        mine = {}
    mine[f"{market}:{t}"] = {"name": name.strip(), "venue": venue, "website": website.strip()}
    set_state("extra_listings", json.dumps(mine))
    return t


def _core(name: str) -> str:
    n = re.sub(r"\(.*?\)", "", name or "")
    return " ".join(n.replace("publ.", "").replace("publ", "").split())


class NordicSource(FilingSource):
    regulator = "Nasdaq Nordic"
    attribution = "Source: Nasdaq Nordic company news (personal use)"
    backfill_days = 180
    incremental_days = 3
    resolve_in_app = True
    _http = None

    def __init__(self, market: str, country: str, city: str, suffix: str, exchange: str, lang: str, tz: str,
                 news: dict, group: str = "NordicAllMarkets", flag: str = "ENABLE_NORDIC"):
        self.market, self.country, self.city, self.suffix, self.exchange = market, country, city, suffix, exchange
        self.source_lang, self.timezone, self.news_local = lang, tz, news
        self.group, self.flag = group, flag
        if group != "NordicAllMarkets":
            self.regulator = "Nasdaq Baltic"
            self.attribution = "Source: Nasdaq Baltic company news (personal use)"
        self.ticker_hint = f"{city} ticker, e.g. " + {"SE": "VOLV-B", "DK": "NOVO-B", "FI": "NOKIA", "IS": "MAREL",
                                                      "EE": "LHV1T", "LV": "GRD1R", "LT": "TEL1L"}[market]

    @property
    def http(self) -> PoliteClient:
        if NordicSource._http is None:     # one client (and one pause) shared by the three countries
            NordicSource._http = PoliteClient("nasdaq_nordic", pause=0.5, headers={"Origin": "https://www.nasdaq.com",
                                                                                  "Referer": "https://www.nasdaq.com/"})
        return NordicSource._http

    def is_configured(self) -> bool:
        return str(get_secret(self.flag, "false")).lower() in {"1", "true", "yes"}

    def all_listed(self) -> list[Company]:
        return []

    def normalize_ticker(self, raw: str) -> str | None:
        t = re.sub(re.escape(self.suffix) + "$", "", (raw or "").strip().upper()).replace(" ", "-")
        return t if re.fullmatch(r"[A-Z0-9][A-Z0-9\-]{0,11}", t) else None

    def resolve(self, ticker: str) -> Company | None:
        from services.prices import symbol_details
        t = self.normalize_ticker(ticker)
        extra = extra_listings(self.market).get(f"{self.market}:{t}") if t else None
        if extra:                                    # Spotlight or NGM: not on Yahoo's Stockholm list
            name = _core(extra["name"])
            return Company(self.market, t, name, extra["name"], name)
        details = symbol_details(f"{t}{self.suffix}") if t else None
        if not details:
            return None
        name = _core(details["name"])
        return Company(self.market, t, name, details["name"], name)

    def search(self, query: str, limit: int = 8) -> list[Company]:
        from services.prices import yahoo_search
        q = query.strip().lower()
        out = []
        for key, e in extra_listings(self.market).items():      # Spotlight and NGM companies first when they match
            t = key.split(":", 1)[1]
            if q in e["name"].lower() or q.replace(" ", "-") in t.lower():
                name = _core(e["name"])
                out.append(Company(self.market, t, name, e["name"], f'{name} ({e["venue"]})'))
        for hit in yahoo_search(query, (self.exchange,), limit):
            t = hit["symbol"].removesuffix(self.suffix)
            name = _core(hit.get("longname") or hit.get("shortname") or t)
            out.append(Company(self.market, t, name, name, name))
        return out

    def external_links(self, company: Company) -> list[tuple[str, str]]:
        return [("Nasdaq Nordic news", "https://www.nasdaq.com/european-market-activity/news/company-news")]

    def _query(self, **params) -> list[dict]:
        """Stock exchange releases and press releases: Nasdaq lists them separately (globalGroup), so both are asked
        for and merged. A partner's press release naming the company is often only in the second list."""
        out, seen = [], set()
        for group in ("exchangeNotice", ""):
            try:
                items = self._query_group(group, **params)
            except Exception:
                if group:
                    raise
                items = []                     # the press-release list is a bonus: never fail the company for it
            for i in items:
                if i.get("disclosureId") not in seen:
                    seen.add(i.get("disclosureId"))
                    out.append(i)
        return out

    def _query_group(self, global_group: str, **params) -> list[dict]:
        base = {**BASE_PARAMS, "globalGroup": global_group, "limit": 100, "freeText": "", "company": "", "fromDate": "",
                "toDate": ""}
        groups = [self.group] if self.group == "NordicAllMarkets" else \
            [g for g in (getattr(NordicSource, "_baltic_group", None), self.group, "NordicAllMarkets") if g]
        for group in dict.fromkeys(groups):     # the Baltic group name isn't documented: use the first that answers
            r = self.http.get(NEWS, params={**base, "globalName": group, **params})
            items = ((r.json().get("results") or {}).get("item")) or []
            if items or group == groups[-1]:
                if items and self.group != "NordicAllMarkets":
                    NordicSource._baltic_group = group
                return items
        return []

    def _items(self, company: Company, start: date, end: date) -> list[dict]:
        """By company name as Nasdaq writes it, trying the name the app knows, the exchange's current listing name, and
        the short name with the usual legal endings (companies get renamed: 'Clavister Holding AB' is now 'Clavister
        AB'), then a text search kept to that company's releases. The name that works is remembered."""
        dates = {"fromDate": f"{start}", "toDate": f"{end}"}
        tried = set()
        names = self._names(company)
        from core.usage import get_state, set_state
        from datetime import datetime as _dt, timezone as _tz
        key = f"nordic_names:{company.market}:{company.ticker}"
        last = get_state(key)
        if last and (_dt.now(_tz.utc) - _dt.fromisoformat(last)).total_seconds() < 86400:
            names = names[:2]               # quiet company, alternatives tried today already: just the known names
        else:
            set_state(key, _dt.now(_tz.utc).isoformat())
        for name in names:
            if name.lower() in tried:
                continue
            tried.add(name.lower())
            items = self._query(company=name, **dates)
            if items:
                if name != company.source_id:
                    self._remember(company, name)
                return items
        core = _core(company.source_id or company.name_local).split(" ")[0].lower()
        hits = [i for i in self._query(freeText=core, **dates) if (i.get("company") or "").lower().startswith(core)]
        if hits:
            real = hits[0].get("company")
            if real and real != company.source_id:
                self._remember(company, real)
        return hits

    LEGAL = ["AB", "AB (publ)", "Oyj", "Oyj Abp", "ASA", "A/S", "hf.", "AS", "Holding AB", "Group AB"]

    def _names(self, company: Company) -> list[str]:
        names = [company.source_id, company.name_local]
        try:
            from sqlalchemy import select
            from core.db import get_engine, listed_companies
            with get_engine().connect() as conn:
                listed = conn.execute(select(listed_companies.c.name_local, listed_companies.c.source_id).where(
                    listed_companies.c.market == self.market, listed_companies.c.ticker == company.ticker)).first()
            if listed:
                names += [listed[1], listed[0]]
        except Exception:
            pass
        names += [_core(n) for n in list(names) if n]
        base = _core(company.source_id or company.name_local)
        short = re.sub(r"\b(holding|group|holdings)\b.*$", "", base, flags=re.I).strip()
        stem = re.sub(r"\s+(ab|oyj|asa|a/s|abp|as|hf\.?)$", "", short, flags=re.I).strip()
        names += [f"{stem} {end}" for end in self.LEGAL] + [stem]
        return [n for n in dict.fromkeys(n.strip() for n in names if n and n.strip()) if len(n) >= 3]

    def _remember(self, company: Company, name: str) -> None:
        """Store the name Nasdaq knows, so the next check finds the company first time."""
        try:
            from sqlalchemy import update
            from core.db import companies, get_engine
            with get_engine().begin() as conn:
                conn.execute(update(companies).where(companies.c.market == company.market,
                                                     companies.c.ticker == company.ticker).values(source_id=name))
        except Exception as exc:
            log.info("couldn't store Nasdaq name for %s: %s", company.ticker, exc)

    def _filing(self, i: dict, company: Company) -> Filing | None:
        try:
            when = datetime.strptime(str(i.get("published") or i.get("releaseTime"))[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
        title = " ".join((i.get("headline") or "").split())
        english = title if i.get("language") == "en" else ""
        return Filing(uid=f"{self.market}:{i.get('disclosureId')}", market=self.market, ticker=company.ticker,
                      company_name=company.name_en, filed_date=when, title_local=title,
                      filer=i.get("cnsCategory") or "", url=i.get("messageUrl") or "", title_en=english)

    def _venue(self, company: Company) -> str | None:
        e = extra_listings(self.market).get(f"{self.market}:{company.ticker}")
        return e["venue"] if e else None

    def _wire_filings(self, company: Company, start: date, end: date) -> list[Filing]:
        """Spotlight and NGM companies publish through Cision or MFN, not Nasdaq: their releases, found with Google
        News on those wire sites (titles and links; the text is on the linked page)."""
        import hashlib
        from datetime import timedelta
        from services.news import google_news
        core = _core(company.name_local or company.name_en)
        first = core.split()[0].lower()
        q = f'"{core}" ({WIRE_SITES}) after:{start - timedelta(days=1)} before:{end + timedelta(days=1)}'
        items = google_news(q, hl="sv", gl="SE", ceid="SE:sv", limit=100) + google_news(q, limit=100)
        out, seen = [], set()
        for i in items:
            title = re.sub(r"\s+-\s+(Cision|MFN|Spotlight|Placera|NGM)[^-]*$", "", i.get("title") or "", flags=re.I).strip()
            when = i["published"].date() if i.get("published") else None
            if not title or first not in title.lower() or not when or not start <= when <= end:
                continue
            key = re.sub(r"\W+", " ", title.lower()).strip()
            if key in seen:
                continue
            seen.add(key)
            uid = f"{self.market}:w{hashlib.sha1(f'{company.ticker}|{key}'.encode()).hexdigest()[:16]}"
            out.append(Filing(uid=uid, market=self.market, ticker=company.ticker, company_name=company.name_en,
                              filed_date=when, title_local=title, filer=f"{self._venue(company)} press release",
                              url=i.get("link") or ""))
        return out

    def list_filings(self, company: Company, start: date, end: date) -> list[Filing]:
        if self._venue(company):
            return self._wire_filings(company, start, end)
        items = self._items(company, start, end)
        # the same release often comes in English and the local language at the same minute: keep the English one,
        # but only when that English version is actually here (a Finnish-only release must not be dropped)
        english_at = {str(i.get("published") or i.get("releaseTime"))[:16] for i in items if i.get("language") == "en"}
        out = []
        for i in items:
            if i.get("language") != "en" and str(i.get("published") or i.get("releaseTime"))[:16] in english_at:
                continue
            f = self._filing(i, company)
            if f and start <= f.filed_date <= end:
                out.append(f)
        out += self._named_by_others(company, start, end, {i.get("disclosureId") for i in items})
        return out

    def _named_by_others(self, company: Company, start: date, end: date, seen: set) -> list[Filing]:
        """Releases by other companies that name this one in the headline (e.g. a partner announcing a joint
        venture: 'Elisa Oyj: Elisa and Sensofusion establish a joint venture'). Shown with who published them."""
        core = (company.source_id or company.name_local or "").split(" ")[0]
        if len(core) < 4:
            return []                         # too short to search safely
        try:
            items = self._query(freeText=core, fromDate=f"{start}", toDate=f"{end}")
        except Exception:
            return []
        pattern = re.compile(rf"\b{re.escape(core)}\b", re.I)
        own = core.lower()
        english_at = {str(i.get("published"))[:16] + (i.get("company") or "") for i in items if i.get("language") == "en"}
        out = []
        for i in items:
            publisher = i.get("company") or ""
            if publisher.lower().startswith(own) or i.get("disclosureId") in seen:
                continue                      # the company's own release: already listed
            if not pattern.search(i.get("headline") or ""):
                continue                      # named in the body only: too loose
            if i.get("language") != "en" and str(i.get("published"))[:16] + publisher in english_at:
                continue
            f = self._filing(i, company)
            if f and start <= f.filed_date <= end:
                f.uid = f"{self.market}:{i.get('disclosureId')}:{company.ticker}"[:64]   # separate from the publisher's copy
                f.filer = f"Release by {publisher}" if publisher else "Release by another company"
                out.append(f)
        return out

    def market_feed(self) -> list[dict]:
        out = []
        for i in self._query(fromDate=f"{self.today() - timedelta(days=1)}", toDate=f"{self.today()}"):
            if self.city.lower() not in (i.get("market") or "").lower() and self.country.lower() not in (i.get("market") or "").lower():
                continue
            name = i.get("company") or ""
            f = self._filing(i, Company(self.market, "", name, name, name))
            if f:
                out.append({"uid": f.uid, "ticker": "", "company": name, "title_local": f.title_local,
                            "title_en": f.title_en, "url": f.url, "date": f.filed_date})
        return out

    def fetch_document_text(self, uid: str) -> str:
        from core.db import filings, get_engine
        from sqlalchemy import select
        with get_engine().connect() as conn:
            url = conn.execute(select(filings.c.url).where(filings.c.uid == uid)).scalar()
        if not url:
            return ""
        if ":w" in uid:                       # a Spotlight / NGM release on Cision or MFN
            import requests
            try:
                r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"}, allow_redirects=True)
            except Exception:
                return ""
            text = html_text(r.text)
            return text if len(text) > 400 and "news.google" not in r.url else ""
        return html_text(self.http.get(url).text)


def nordic_sources() -> list[NordicSource]:
    return [NordicSource("SE", "Sweden", "Stockholm", ".ST", "STO", "sv", "Europe/Stockholm", {"hl": "sv", "gl": "SE", "ceid": "SE:sv"}),
            NordicSource("DK", "Denmark", "Copenhagen", ".CO", "CPH", "da", "Europe/Copenhagen", {"hl": "da", "gl": "DK", "ceid": "DK:da"}),
            NordicSource("FI", "Finland", "Helsinki", ".HE", "HEL", "fi", "Europe/Helsinki", {"hl": "fi", "gl": "FI", "ceid": "FI:fi"}),
            NordicSource("IS", "Iceland", "Iceland", ".IC", "ICE", "is", "Atlantic/Reykjavik", {"hl": "is", "gl": "IS", "ceid": "IS:is"}),
            NordicSource("EE", "Estonia", "Tallinn", ".TL", "TAL", "et", "Europe/Tallinn", {"hl": "et", "gl": "EE", "ceid": "EE:et"},
                         "BalticAllMarkets", "ENABLE_BALTIC"),
            NordicSource("LV", "Latvia", "Riga", ".RG", "RIS", "lv", "Europe/Riga", {"hl": "lv", "gl": "LV", "ceid": "LV:lv"},
                         "BalticAllMarkets", "ENABLE_BALTIC"),
            NordicSource("LT", "Lithuania", "Vilnius", ".VS", "LIT", "lt", "Europe/Vilnius", {"hl": "lt", "gl": "LT", "ceid": "LT:lt"},
                         "BalticAllMarkets", "ENABLE_BALTIC")]
