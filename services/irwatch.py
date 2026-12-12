"""Investor page watch: for companies whose exchange can't be read automatically (Tel Aviv, where MAYA blocks
automated access), the app checks the company's own investor relations page and treats each new report or press
release link as a filing: stored, translated if Hebrew, and alerted like any other.

Settings live in bot_state under "irwatch" as JSON: {"IL:SMSH": {"url", "seen": [link hashes], "checked", "links",
"error"}}. The first check only records what is already there, so old documents don't arrive as new."""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError

from core.db import companies, filings, get_engine, utcnow
from core.usage import get_state, set_state

log = logging.getLogger(__name__)
KEY = "irwatch"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/140.0.0.0 Safari/537.36", "Accept-Language": "en,he;q=0.8"}
# Words that mark a link as a report, results, presentation or release (English and Hebrew).
REPORTY = re.compile(r"report|result|financial|quarter|\bq[1-4]\b|annual|interim|presentation|press|release|announce|"
                     r"news|investor|shareholder|meeting|agm|dividend|prospectus|immediate|filing|webcast|earnings|"
                     r"\.pdf\b|דוח|דו\"ח|דיווח|תוצאות|רבעון|שנתי|הודעה|מצגת|אסיפה|דיבידנד|תשקיף|מיידי", re.I)
SKIP = re.compile(r"^(mailto|tel|javascript):|linkedin|facebook|twitter|x\.com|youtube|instagram|cookie|privacy|"
                  r"terms|accessibility|login|careers|contact", re.I)
MAX_NEW = 15                 # per check: a site redesign shouldn't flood the feed
MAX_SEEN = 800


_CACHE: dict = {}          # the watched-pages list, read once every 30 seconds instead of on every lookup


def _all() -> dict:
    import time
    hit = _CACHE.get(KEY)
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    try:
        data = json.loads(get_state(KEY) or "{}")
    except ValueError:
        data = {}
    _CACHE[KEY] = (time.time(), data)
    return data


def _save(data: dict) -> None:
    set_state(KEY, json.dumps(data))
    _CACHE.pop(KEY, None)


def watched() -> dict:
    return _all()


def _key(market: str, ticker: str, page: str = "ir") -> str:
    return f"{market}:{ticker}" + ("" if page == "ir" else f"#{page}")


def get(market: str, ticker: str, page: str = "ir") -> dict | None:
    return _all().get(_key(market, ticker, page))


def _h(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


TYPES = [("Results & reports", r"interim|quarter|\bq[1-4]\b|half[- ]year|annual report|year[- ]end|results|"
                               r"report|bokslut|delårs|kvartal|årsredovisning|osavuosi|tilinpäätös|분기|사업보고서|דוח"),
         ("Orders & contracts", r"order|contract|agreement|awarded|wins?\b|selected|deal|tender|procure|avtal|tilaus|수주|הזמנה"),
         ("Meetings & governance", r"general meeting|\bagm\b|\begm\b|stämma|yhtiökokous|board|nomination|election|appoint|"
                                   r"resign|ceo|cfo|chair|governance|주주총회|אסיפה"),
         ("Capital & shares", r"share issue|rights issue|directed issue|placement|warrant|option|dividend|buy-?back|"
                              r"loan|bond|financing|nyemission|osinko|배당|증자|הנפקה|דיבידנד"),
         ("Insider & holdings", r"managers'? transactions|insider|holding|flagging|major shareholder|ownership|"
                                r"johdon liiketoimet|insynshandel|지분|בעלי עניין"),
         ("Presentations & events", r"presentation|webcast|capital markets day|investor day|conference|event|seminar|"
                                    r"teleconference|kapitalmarknadsdag"),
         ("Products & partners", r"launch|partner|release of|certif|approval|new version|introduc")]


def kind_of(title: str) -> str:
    for name, rx in TYPES:
        if re.search(rx, title or "", re.I):
            return name
    return "Other news"


def _clean(text: str) -> str:
    text = re.sub(r"\{:(en|sv|fi|de|[a-z]{2})\}|\{:\}", " ", text or "")           # WordPress multi-language tags
    text = re.sub(r"<[^>]+>", " ", text).replace("&nbsp;", " ").replace("&amp;", "&").replace("&#8211;", "–") \
        .replace("&#8217;", "’").replace("&#8220;", "“").replace("&#8221;", "”").replace("&#038;", "&")
    return " ".join(text.split())


def _feeds(url: str, html: str) -> list[str]:
    """Feeds that list this page's news: ones the page announces, WordPress category feeds for the news categories
    it links to, and the page's own WordPress feed."""
    out = []
    for tag in re.findall(r"<link[^>]+>", html[:200000], re.I):
        if re.search(r"application/(rss|atom)\+xml", tag, re.I) and not re.search(r"comments", tag, re.I):
            m = re.search(r'href=["\']([^"\']+)', tag)
            if m:
                out.append(urljoin(url, m.group(1)))
    for m in re.finditer(r'href=["\']([^"\']*/category/([^/"\']+)/?)["\']', html, re.I):
        if re.search(r"news|press|investor|release|report|ir\b|nyheter|pressmeddelande|tiedotteet", m.group(2), re.I):
            out.insert(0, urljoin(url, m.group(1).rstrip("/") + "/feed/"))
    if "wp-content" in html:
        out.append(url.rstrip("/") + "/feed/")
    news_feeds = [f for f in out if re.search(r"category|news|press|investor", f, re.I)]
    return list(dict.fromkeys(news_feeds + out))[:5]


def entries(url: str) -> list[dict]:
    """News items for a page: {'link', 'title', 'date', 'summary', 'text', 'type'}, newest first. From a feed where
    the site has one, otherwise from the page itself with menus, headers and footers left out."""
    import feedparser
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    html = r.text[:1_500_000]
    best: list[dict] = []
    for feed_url in _feeds(r.url, html):
        try:
            fr = requests.get(feed_url, headers=HEADERS, timeout=20)
            if not fr.ok:
                continue
            feed = feedparser.parse(fr.content)
        except requests.RequestException:
            continue
        items = []
        for e in feed.entries[:60]:
            when = e.get("published_parsed") or e.get("updated_parsed")
            body = (e.get("content") or [{}])[0].get("value") if e.get("content") else ""
            title = _clean(e.get("title"))
            if not title or not e.get("link"):
                continue
            items.append({"link": e["link"], "title": title,
                          "date": f"{when[0]:04d}-{when[1]:02d}-{when[2]:02d}" if when else "",
                          "summary": _clean(e.get("summary"))[:400], "text": _clean(body)[:4000],
                          "type": kind_of(title)})
        if len(items) > len(best):
            best = items
        if len(best) >= 5:
            break
    if best:
        return best
    return _from_page(r.url, html)


DATE_RX = re.compile(r"\b(20\d\d-\d\d-\d\d|\d{1,2}[./]\d{1,2}[./]20\d\d|\d{1,2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
                     r"[a-z]* 20\d\d|(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2},? 20\d\d)\b", re.I)


def _from_page(url: str, html: str) -> list[dict]:
    body = re.sub(r"<(script|style|noscript|svg)\b.*?</\1>", " ", html, flags=re.S | re.I)
    body = re.sub(r"<(nav|header|footer|aside)\b.*?</\1>", " ", body, flags=re.S | re.I)
    body = re.sub(r'<(div|ul|section)\b[^>]*(class|id)=["\'][^"\']*(menu|navbar|nav-|footer|header|breadcrumb|cookie|'
                  r'sidebar|widget)[^"\']*["\'][^>]*>.*?</\1>', " ", body, flags=re.S | re.I)
    host = urlparse(url).netloc.split(":")[0].removeprefix("www.")
    out, seen = [], set()
    for m in re.finditer(r"<a\b[^>]*?href\s*=\s*[\"']([^\"'#][^\"']*)[\"'][^>]*>(.*?)</a>", body, re.S | re.I):
        href, inner = m.group(1).strip(), m.group(2)
        if SKIP.search(href):
            continue
        absu = urldefrag(urljoin(url, href))[0]
        text = _clean(inner)
        other = urlparse(absu).netloc.split(":")[0].removeprefix("www.")
        is_doc = bool(re.search(r"\.(pdf|docx?|xlsx?|pptx?)(\?|$)", absu, re.I))
        if not (other == host or other.endswith("." + host) or is_doc or "q4cdn" in other or "mfn" in other
                or "cision" in other):
            continue
        if absu in seen or absu.rstrip("/") == url.rstrip("/"):
            continue
        if not (is_doc or len(text) >= 22) or len(text) > 300 or re.fullmatch(r"(read|läs|lue) ?more.*", text, re.I):
            continue
        before = list(DATE_RX.finditer(_clean(body[max(0, m.start() - 160): m.start()])))
        d = before[-1] if before else DATE_RX.search(_clean(body[m.end(): m.end() + 200]))
        seen.add(absu)
        out.append({"link": absu, "title": text, "date": _iso(d.group(0)) if d else "", "summary": "", "text": "",
                    "type": "Reports & documents" if is_doc and not re.search(r"news|press", text, re.I) else kind_of(text)})
    return out


def _iso(s: str) -> str:
    from datetime import datetime as _d
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%B %d %Y"):
        try:
            return _d.strptime(s.replace("Sept", "Sep"), fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def links(url: str) -> list[tuple[str, str]]:
    """(link, title) for the page's news items, in page order (kept for callers that only need links)."""
    return [(e["link"], e["title"]) for e in entries(url)]


def add(market: str, ticker: str, url: str, page: str = "ir") -> tuple[int, str | None]:
    """Start watching a page: record what is on it now. Returns (report links found, error)."""
    url = url.strip()
    if not re.match(r"^https?://[^\s/]+\.[^\s]+", url):
        return 0, "Enter the full address, starting with https://"
    try:
        rich = entries(url)
    except requests.RequestException as exc:
        return 0, f"The page couldn't be opened ({exc.__class__.__name__})."
    found = [(e["link"], e["title"]) for e in rich]
    data = _all()
    data[_key(market, ticker, page)] = {"url": url, "seen": [_h(u) for u, _ in found][:MAX_SEEN],
                                        "items": rich[:40],
                                  "checked": datetime.now(timezone.utc).isoformat(), "links": len(found), "error": ""}
    _save(data)
    return len(found), None


def remove(market: str, ticker: str, page: str = "ir") -> None:
    data = _all()
    data.pop(_key(market, ticker, page), None)
    _save(data)


def check(market: str, ticker: str, page: str = "ir") -> int:
    """Store links that weren't on the page before as new filings. Returns how many."""
    data = _all()
    key = _key(market, ticker, page)
    entry = data.get(key)
    if not entry:
        return 0
    try:
        rich = entries(entry["url"])
        found = [(e["link"], e["title"]) for e in rich]
        entry["error"] = ""
    except requests.RequestException as exc:
        entry["error"] = f"{exc.__class__.__name__}"
        entry["checked"] = datetime.now(timezone.utc).isoformat()
        data[key] = entry
        _save(data)
        return 0
    seen = set(entry.get("seen") or [])
    fresh = [(u, t) for u, t in found if _h(u) not in seen][:MAX_NEW]
    dates = {e["link"]: e.get("date") for e in rich}
    stored = _store(market, ticker, fresh, "Company newsroom" if page == "news" else "Company website",
                    dates) if fresh else 0
    entry["seen"] = ([_h(u) for u, _ in fresh] + list(entry.get("seen") or []))[:MAX_SEEN]
    entry["links"] = len(found)
    entry["items"] = rich[:40]
    entry["checked"] = datetime.now(timezone.utc).isoformat()
    data[key] = entry
    _save(data)
    return stored


def _store(market: str, ticker: str, items: list[tuple[str, str]], filer: str = "Company website",
           dates: dict | None = None) -> int:
    from sources import get_source
    from .translate import looks_english, translate_lines
    src = get_source(market)
    lang = (src.source_lang if src and src.source_lang not in ("en", "auto") else "iw") if market == "IL" else \
        (src.source_lang if src else "en")
    with get_engine().connect() as conn:
        comp = conn.execute(select(companies.c.name_en, companies.c.name_local)
                            .where(companies.c.market == market, companies.c.ticker == ticker)).first()
    name_en = comp[0] if comp else ticker
    todo = [t for _, t in items if not looks_english(t)]
    english = dict(zip(todo, translate_lines(todo, lang))) if todo else {}
    today = src.today() if src else datetime.now(timezone.utc).date()
    n = 0
    from datetime import date as _date
    for url, text in items:
        try:
            day = _date.fromisoformat((dates or {}).get(url) or "")
        except ValueError:
            day = today
        row = dict(uid=f"{market}:WEB:{_h(url)}", market=market, ticker=ticker, company_name=name_en,
                   filed_date=min(day, today), title_local=text, title_en=english.get(text) or text,
                   filer=filer, url=url, notified=False, created_at=utcnow())
        try:
            with get_engine().begin() as conn:
                conn.execute(insert(filings).values(**row))
            n += 1
        except IntegrityError:
            pass
    return n


def refresh() -> int:
    """Worker step: check every watched investor page."""
    total = 0
    for key in list(_all()):
        base, _, page = key.partition("#")
        market, ticker = base.split(":", 1)
        try:
            total += check(market, ticker, page or "ir")
        except Exception as exc:
            log.warning("investor page check failed for %s: %s", key, exc)
    return total


# ---- finding investor pages ----------------------------------------------------------------------------------
IR_WORDS = re.compile(r"investor|\bir\b|shareholder|투자정보|투자자|משקיעים|sijoittaj|investerare|investorer|"
                      r"aktionär|azionisti|investisseurs|inversores|株主|投資家", re.I)
PATHS = ["/investors", "/investor-relations", "/en/investors", "/en/investor-relations", "/ir", "/en/ir", "/investor",
         "/investors/news", "/investors/press-releases", "/en/investors/releases", "/press-releases", "/news",
         "/media/press-releases", "/en/media/news"]


def wikidata_site(name: str) -> str | None:
    """A company's official website from Wikidata (property P856)."""
    try:
        r = requests.get("https://www.wikidata.org/w/api.php", params={
            "action": "wbsearchentities", "search": name, "language": "en", "type": "item", "limit": 5,
            "format": "json"}, headers={"User-Agent": "VerdantTerminal/1.0 (personal research tool)"}, timeout=15)
        ids = [h["id"] for h in r.json().get("search", [])]
        if not ids:
            return None
        r = requests.get("https://www.wikidata.org/w/api.php", params={
            "action": "wbgetentities", "ids": "|".join(ids), "props": "claims", "format": "json"},
            headers={"User-Agent": "VerdantTerminal/1.0 (personal research tool)"}, timeout=15)
        for qid in ids:
            claims = (r.json().get("entities", {}).get(qid, {}).get("claims") or {})
            for c in claims.get("P856", []):
                v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
                if isinstance(v, str) and v.startswith("http"):
                    return v
    except (requests.RequestException, ValueError, KeyError):
        return None
    return None


def find_page(site: str) -> tuple[str | None, int]:
    """The page on a company's site with the most report links: links the home page labels 'Investors' first,
    then the usual addresses."""
    site = site.rstrip("/")
    candidates = []
    try:
        r = requests.get(site, headers=HEADERS, timeout=20)
        for m in re.finditer(r"<a\b[^>]*?href\s*=\s*[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", r.text[:800000], re.S | re.I):
            text = " ".join(re.sub(r"<[^>]+>", " ", m.group(2)).split())
            if IR_WORDS.search(text) or IR_WORDS.search(m.group(1)):
                candidates.append(urljoin(r.url, m.group(1)))
    except requests.RequestException:
        pass
    candidates += [site + p for p in PATHS]
    best, best_n = None, 0
    for url in list(dict.fromkeys(candidates))[:12]:
        try:
            n = len(links(url))
        except requests.RequestException:
            continue
        if n > best_n:
            best, best_n = url, n
        if best_n >= 12:
            break
    return (best, best_n) if best_n >= 3 else (None, best_n)


NEWS_PATHS = ["/news", "/newsroom", "/en/news", "/media", "/press", "/en/media", "/press-releases", "/media/news",
              "/en/newsroom", "/company/news"]
NEWS_WORDS = re.compile(r"\bnews\b|newsroom|press|media|보도자료|뉴스|חדשות|uutiset|nyheter|presse|notizie|noticias", re.I)


def find_newsroom(site: str, not_this: str | None = None) -> str | None:
    site = site.rstrip("/")
    cands = []
    try:
        r = requests.get(site, headers=HEADERS, timeout=20)
        for m in re.finditer(r"<a\b[^>]*?href\s*=\s*[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", r.text[:800000], re.S | re.I):
            t = " ".join(re.sub(r"<[^>]+>", " ", m.group(2)).split())
            if NEWS_WORDS.search(t) and len(t) < 40:
                cands.append(urljoin(r.url, m.group(1)))
    except requests.RequestException:
        pass
    cands += [site + p for p in NEWS_PATHS]
    best, best_n = None, 0
    for url in list(dict.fromkeys(cands))[:10]:
        if not_this and url.rstrip("/") == not_this.rstrip("/"):
            continue
        try:
            n = len(links(url))
        except requests.RequestException:
            continue
        if n > best_n:
            best, best_n = url, n
    return best if best_n >= 3 else None


def linkedin_all() -> dict:
    import time
    hit = _CACHE.get("linkedin")
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    try:
        data = json.loads(get_state("linkedin") or "{}")
    except ValueError:
        data = {}
    _CACHE["linkedin"] = (time.time(), data)
    return data


def linkedin(market: str, ticker: str) -> str | None:
    return linkedin_all().get(f"{market}:{ticker}")


def set_linkedin(market: str, ticker: str, url: str | None) -> None:
    try:
        data = json.loads(get_state("linkedin") or "{}")
    except ValueError:
        data = {}
    if url:
        data[f"{market}:{ticker}"] = url.strip()
    else:
        data.pop(f"{market}:{ticker}", None)
    set_state("linkedin", json.dumps(data))
    _CACHE.pop("linkedin", None)


def wikidata_linkedin(name: str) -> str | None:
    """The company's LinkedIn page from Wikidata (property P4264, LinkedIn company ID)."""
    try:
        hdr = {"User-Agent": "VerdantTerminal/1.0 (personal research tool)"}
        r = requests.get("https://www.wikidata.org/w/api.php", params={"action": "wbsearchentities", "search": name,
                         "language": "en", "type": "item", "limit": 5, "format": "json"}, headers=hdr, timeout=15)
        ids = [h["id"] for h in r.json().get("search", [])]
        if not ids:
            return None
        r = requests.get("https://www.wikidata.org/w/api.php", params={"action": "wbgetentities", "ids": "|".join(ids),
                         "props": "claims", "format": "json"}, headers=hdr, timeout=15)
        for qid in ids:
            for c in (r.json().get("entities", {}).get(qid, {}).get("claims") or {}).get("P4264", []):
                v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
                if isinstance(v, str) and v:
                    return f"https://www.linkedin.com/company/{v}/"
    except (requests.RequestException, ValueError, KeyError):
        return None
    return None


def auto_all(market: str, ticker: str) -> dict:
    """Find the investor page, newsroom and LinkedIn page for one company. Returns what was found."""
    from .logos import website
    found = {"ir": None, "news": None, "linkedin": None}
    with get_engine().connect() as conn:
        name = conn.execute(select(companies.c.name_en).where(companies.c.market == market,
                                                              companies.c.ticker == ticker)).scalar()
    site = website(market, ticker)
    if not site and name:
        site = wikidata_site(name)
        if site:
            set_website(market, ticker, site)
    found["ir"] = auto_watch(market, ticker)
    if site and not get(market, ticker, "news"):
        page = find_newsroom(site, not_this=found["ir"])
        if page:
            n, err = add(market, ticker, page, "news")
            found["news"] = page if n and not err else None
    elif get(market, ticker, "news"):
        found["news"] = get(market, ticker, "news")["url"]
    if not linkedin(market, ticker) and name:
        li = wikidata_linkedin(name)
        if li:
            set_linkedin(market, ticker, li)
    found["linkedin"] = linkedin(market, ticker)
    return found


def auto_watch(market: str, ticker: str) -> str | None:
    """Find and start watching a company's investor page. Returns the page, or None."""
    from .logos import website
    if get(market, ticker):
        return get(market, ticker)["url"]
    with get_engine().connect() as conn:
        name = conn.execute(select(companies.c.name_en).where(companies.c.market == market,
                                                              companies.c.ticker == ticker)).scalar()
    site = website(market, ticker) or (wikidata_site(name) if name else None)
    if not site:
        return None
    page, _ = find_page(site)
    if not page:
        return None
    n, err = add(market, ticker, page)
    return page if n and not err else None



def set_website(market: str, ticker: str, url: str) -> None:
    """Save a company's website (used to find its investor page and newsroom, and to match IR emails)."""
    from sqlalchemy import delete
    from core.db import company_sites
    url = url if re.match(r"^https?://", url, re.I) else "https://" + url
    with get_engine().begin() as conn:
        conn.execute(delete(company_sites).where(company_sites.c.market == market, company_sites.c.ticker == ticker))
        conn.execute(insert(company_sites).values(market=market, ticker=ticker, url=url, checked_at=utcnow()))


def add_to_filings(market: str, ticker: str, page: str = "ir") -> int:
    """Put the items already on a watched page into the filings list (no alerts), with their own dates."""
    from sqlalchemy import update
    entry = get(market, ticker, page)
    if not entry:
        return 0
    items = [(i["link"], i["title"]) if isinstance(i, dict) else tuple(i) for i in entry.get("items") or []]
    dates = {i["link"]: i.get("date") for i in entry.get("items") or [] if isinstance(i, dict)}
    n = _store(market, ticker, items, "Company newsroom" if page == "news" else "Company website", dates)
    with get_engine().begin() as conn:            # older documents: no alerts for them
        conn.execute(update(filings).where(filings.c.uid.in_([f"{market}:WEB:{_h(u)}" for u, _ in items]))
                     .values(notified=True))
    return n
