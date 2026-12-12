"""Company news from Google News RSS (free, no key)."""
from __future__ import annotations

import re

from datetime import datetime, timezone
from urllib.parse import quote_plus

import feedparser
import requests

from .translate import translate_lines

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; FilingsDesk/1.0)"}


def google_news(query: str, hl: str = "en-US", gl: str = "US", ceid: str = "US:en", limit: int = 10) -> list[dict]:
    url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl={hl}&gl={gl}&ceid={ceid}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
    except requests.RequestException:
        return []
    items = []
    for e in feedparser.parse(r.content).entries:
        source = (e.get("source") or {}).get("title", "")
        title = e.get("title", "")
        if source and title.endswith(f" - {source}"):
            title = title[: -(len(source) + 3)]
        published = datetime(*e.published_parsed[:6], tzinfo=timezone.utc) if e.get("published_parsed") else None
        items.append({"title": title, "link": e.get("link", ""), "source": source, "published": published})
    # Google returns its "most relevant" order; show the newest first so a fresh release isn't cut off
    items.sort(key=lambda i: i["published"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return items[:limit]


LEGAL_WORDS = {"oyj", "oy", "abp", "ab", "publ", "asa", "as", "a/s", "plc", "ag", "se", "sa", "nv", "spa", "srl", "ltd",
               "limited", "inc", "corp", "corporation", "co", "company", "holding", "holdings", "group", "gmbh", "kgaa",
               "bhd", "tbk", "pcl", "kk"}


def short_name(name: str) -> str:
    """'Sensofusion Oyj' -> 'Sensofusion', 'Samsung Electronics Co., Ltd.' -> 'Samsung Electronics': headlines rarely
    carry the legal form. Only trailing legal words are removed, and at least one word is always kept."""
    words = re.sub(r"\(.*?\)", " ", name or "").split()
    while len(words) > 1 and re.sub(r"[.,]", "", words[-1]).lower() in LEGAL_WORDS:
        words.pop()
    return " ".join(words).strip(" ,") or (name or "").strip()


# Sites that mostly republish machine-written stock blurbs: noise, not news.
JUNK = re.compile(r"marketbeat|tickerreport|defenseworld\.net|etfdailynews|americanbankingnews|lincolnianonline|"
                  r"themarketsdaily|wkrb13|modernreaders|zolmax|dailypolitical|cerbatgem|enterpriseleader|com-unik|"
                  r"financial-market-news|weekherald|stocktradersdaily|stock traders daily|kalkine|ainvest|ad hoc news|"
                  r"marketscreener.*\bsponsored|gurufocus.*insider|stocktitan.*sec filing|investing\.com.*insider|"
                  r"thecerbatgem|transcriptdaily|sportsperspectives|registrarjournal|baseballnewssource|thestockobserver|"
                  r"tickerreport|equities\.com|newsheater|marketsdaily|themarketsdaily|nasdaq\.com.*rss", re.I)
# Outlets for the "major outlets only" filter.
MAJOR = re.compile(r"reuters|bloomberg|financial times|\bft\b|wall street journal|\bwsj\b|cnbc|barron|marketwatch|"
                   r"yahoo finance|nikkei|yonhap|korea herald|korea times|korea economic daily|koreajoongang|maeil|"
                   r"chosun|hankyung|globes|calcalist|themarker|haaretz|times of israel|jerusalem post|ynet|tv10|"
                   r"handelsblatt|les echos|il sole|kauppalehti|helsingin sanomat|dagens industri|\bdi\b|e24|"
                   r"defense news|breaking defense|janes|defense one|the defense post|seeking alpha|investing\.com|"
                   r"business wire|pr newswire|globenewswire|cision|accesswire|economist|forbes|fortune|axios|"
                   r"associated press|\bap\b|afp|the information|techcrunch|the verge|electrek|digitimes|trendforce|"
                   r"simply wall st|zacks|motley fool|morningstar|benzinga|tipranks|investor's business daily|"
                   r"frankfurter|faz|boersen-zeitung|milano finanza|expansion|cinco d[ií]as|affarsvarlden|"
                   r"finanzen|euronext|mint|economic times|scmp|caixin|asahi|nhk|the australian|afr", re.I)


# Not news: stock quote, statistics and "latest headlines" pages that Google News and Yahoo list like articles,
# e.g. "Varjo Technologies Oyj (VARJO.HE) Valuation Measures & Financial Statistics - Yahoo Finance".
PAGE = re.compile(
    r"latest stock news|news (&|and) headlines|stock news (&|and)|valuation measures|financial statistics|"
    r"key statistics|statistics (&|and) (ratios|valuation)|stock price,? news|news,? quote|quote (&|and) history|"
    r"stock quote|share quote|live (stock|share) price|real-?time (stock )?(quote|price)|stock price today|"
    r"share price today|(stock|share) price (&|and) (news|chart|data)|historical (stock )?(prices|data|quotes)|"
    r"price history|company profile|profile (&|and) executives|income statement|balance sheet|cash flow statement|"
    r"annual (financials|income)|financial (statements|summary) for|analyst (ratings|estimates|recommendations)|"
    r"price targets? (&|and) analyst|stock forecast|price prediction|share price forecast|options chain|"
    r"major holders|insider roster|insider transactions\s*(-|$)|dividend history|stock chart|interactive chart|"
    r"stock overview|market cap(italization)? (&|and|history)|(stock|share)s? (fundamentals|financials)\s*(-|$)|"
    r"\bstock (price|quote)s?\s*[-|:]\s*\w|^\S.{0,80}\([A-Z0-9]{1,8}(\.[A-Z]{1,3})?\)\s*(stock|share)s?\s*(price|quote)",
    re.I)
PAGE_END = re.compile(r"\([A-Z0-9]{1,8}(\.[A-Z]{1,3})?\)\s*(stock|share)?\s*(price|quote|news|chart|overview|"
                      r"summary|profile|financials|statistics|holders|analysis|forecast)?\s*(-\s*[\w!. ]{2,40})?$")


def is_page(item: dict) -> bool:
    """A quote or statistics page listed as if it were an article."""
    title = (item.get("title") or "").strip()
    link = item.get("link") or ""
    if PAGE.search(title):
        return True
    if PAGE_END.search(title) and len(re.sub(r"\(.*?\)|-.*$", "", title).split()) <= 6:
        return True                     # just "Company Oyj (VARJO.HE)" plus a page word
    return bool(re.search(r"finance\.yahoo\.com/quote/[^/]+/?(key-statistics|profile|financials|holders|history|"
                          r"analysis|options|chart|news)?/?(\?|$)", link))


def is_junk(item: dict) -> bool:
    return bool(JUNK.search(f'{item.get("source") or ""} {item.get("link") or ""}')) or is_page(item)


def is_major(item: dict) -> bool:
    return bool(MAJOR.search(item.get("source") or ""))


def about(item: dict, name_en: str, ticker: str = "", name_local: str = "") -> bool:
    """Does the headline actually name the company? Google matches the name anywhere in the article, which brings in
    pieces that only mention it in passing or are about something else with the same word."""
    title = f'{item.get("title") or ""} {item.get("title_local") or ""}'
    short = short_name(name_en)
    if short and re.search(rf"(?<![\w]){re.escape(short)}(?![\w])", title, re.I):
        return True
    first = short.split()[0] if short else ""
    if len(short.split()) > 1 and len(first) >= 5 and re.search(rf"(?<![\w]){re.escape(first)}(?![\w])", title, re.I):
        return True                                   # 'Samsung' for Samsung Electronics, 'Hanwha' for Hanwha Aerospace
    if ticker and re.fullmatch(r"[A-Z]{2,6}", ticker) and re.search(rf"(?<![\w$]){re.escape(ticker)}(?![\w])", title):
        return True
    local = short_name(name_local) if name_local else ""
    return bool(local and local != short and local in title)


def clean(items: list[dict], name_en: str, ticker: str = "", name_local: str = "") -> list[dict]:
    return [i for i in items if not is_junk(i) and about(i, name_en, ticker, name_local)]


def english_news(name_en: str, ticker: str, limit: int = 10) -> list[dict]:
    short = short_name(name_en)
    context = f" OR {ticker}" if re.fullmatch(r"[A-Z]{2,6}", ticker or "") else ""
    # Bias Google towards business coverage, so 'Apple' or 'Avio' doesn't bring in fruit or aviation stories.
    items = google_news(f'"{short}" (shares OR stock OR results OR earnings OR investors OR CEO OR order OR contract{context}) '
                        f'when:30d', limit=limit * 2)
    return clean(items, name_en, ticker)[:limit]


def local_news(name_local: str, params: dict, src_lang: str, limit: int = 10) -> list[dict]:
    items = [i for i in google_news(f'"{short_name(name_local)}" when:14d', limit=limit * 2, **params)
             if not is_junk(i) and short_name(name_local) in (i.get("title") or "")][:limit]
    if items and src_lang != "en":
        english = translate_lines([i["title"] for i in items], src_lang)
        for item, en in zip(items, english):
            item["title_local"], item["title"] = item["title"], en
    return items


# ---- more sources --------------------------------------------------------------------------------------------
def _norm(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()[:90]


def merge(*lists: list[dict], limit: int = 20) -> list[dict]:
    """Several feeds into one list, newest first, with the same story from two sources shown once."""
    seen, out = set(), []
    for item in sorted((i for lst in lists for i in lst),
                       key=lambda i: i.get("published") or datetime.min.replace(tzinfo=timezone.utc), reverse=True):
        key = _norm(item.get("title"))
        if not key or key in seen or is_page(item):
            continue
        seen.add(key)
        out.append(item)
    return out[:limit]


def rss(url: str, source: str = "", limit: int = 20) -> list[dict]:
    """Any RSS or Atom feed as news items."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
    except requests.RequestException:
        return []
    feed = feedparser.parse(r.content)
    name = source or (feed.feed or {}).get("title", "")
    items = []
    for e in feed.entries[:limit]:
        when = e.get("published_parsed") or e.get("updated_parsed")
        items.append({"title": " ".join((e.get("title") or "").split()), "link": e.get("link", ""), "source": name,
                      "published": datetime(*when[:6], tzinfo=timezone.utc) if when else None})
    return items


def yahoo_news(market: str, ticker: str, limit: int = 15) -> list[dict]:
    """Yahoo Finance's headline feed for one share (wire stories, press releases, analysis)."""
    from .prices import SUFFIX
    sym = ticker if market == "US" else f"{ticker}{(SUFFIX.get(market) or [''])[0]}"
    if market not in SUFFIX or not re.fullmatch(r"[A-Za-z0-9.\-]{1,15}", sym):
        return []
    items = rss(f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={quote_plus(sym)}&region=US&lang=en-US",
                "Yahoo Finance", limit)
    for i in items:
        i["source"] = "Yahoo Finance"
    return items


def company_news(name_en: str, ticker: str, market: str = "", limit: int = 15) -> list[dict]:
    """Google News plus Yahoo Finance for one company, merged, keeping only headlines that name the company."""
    yahoo = clean(yahoo_news(market, ticker), name_en, ticker) if market else []
    return merge(english_news(name_en, ticker, limit), yahoo, limit=limit)


# Defence industry news by region. Queries name the region's listed defence companies plus the trade press, so
# Korean, Israeli and European names show up, not only US primes.
DEFENCE = {
    "US": ['(Lockheed OR Northrop OR "General Dynamics" OR RTX OR "L3Harris" OR Anduril OR Palantir OR Kratos OR '
           '"AeroVironment") (Pentagon OR contract OR defense) when:7d'],
    "Europe": ['(Rheinmetall OR Hensoldt OR Renk OR Saab OR Leonardo OR Thales OR "BAE Systems" OR Kongsberg OR KNDS OR '
               'Safran OR "Dassault Aviation" OR Indra OR Nammo OR Patria OR CSG OR "Theon International") '
               '(defence OR defense OR order OR contract) when:7d',
               '(NATO OR "European defence" OR "ReArm Europe" OR "European Defence Fund") (order OR procurement OR spending) when:7d'],
    "Israel": ['("Elbit Systems" OR Rafael OR "Israel Aerospace" OR IAI OR "Smart Shooter" OR NextVision OR Aryt OR '
               '"TAT Technologies" OR "Bet Shemesh Engines" OR "Arbe Robotics" OR "Israel defense exports") when:7d'],
    "Korea": ['("Hanwha Aerospace" OR "LIG Nex1" OR "Korea Aerospace Industries" OR "Hyundai Rotem" OR "Hanwha Ocean" OR '
              '"Poongsan" OR "K2 tank" OR "K9 howitzer" OR "KF-21" OR "Korean defense") when:7d'],
}
DEFENCE_LOCAL = {"Korea": ('방산 수주 OR 한화에어로스페이스 OR LIG넥스원 OR 현대로템 when:3d', {"hl": "ko", "gl": "KR", "ceid": "KR:ko"}, "ko"),
                 "Israel": ('אלביט OR רפאל OR "התעשייה האווירית" OR "סמארט שוטר" when:3d', {"hl": "he", "gl": "IL", "ceid": "IL:he"}, "iw")}
DEFENCE_PRESS = ["https://www.defensenews.com/arc/outboundfeeds/rss/?outputType=xml", "https://breakingdefense.com/feed/",
                 "https://www.thedefensepost.com/feed/", "https://www.defense-aerospace.com/feed/"]


def defence_news(region: str = "All", limit: int = 40) -> list[dict]:
    regions = list(DEFENCE) if region == "All" else [region]
    lists = []
    for reg in regions:
        for q in DEFENCE.get(reg, []):
            items = google_news(q, limit=25)
            for i in items:
                i["region"] = reg
            lists.append(items)
        if reg in DEFENCE_LOCAL:
            q, params, lang = DEFENCE_LOCAL[reg]
            local = google_news(q, limit=12, **params)
            if local:
                english = translate_lines([i["title"] for i in local], lang)
                for i, en in zip(local, english):
                    i["title_local"], i["title"], i["region"] = i["title"], en or i["title"], reg
            lists.append(local)
    if region in ("All", "US"):
        for url in DEFENCE_PRESS:
            press = rss(url, limit=15)
            for i in press:
                i["region"] = "Press"
            lists.append(press)
    return merge(*lists, limit=limit)


MARKETS = {"US": "(stocks OR \"Wall Street\" OR \"S&P 500\" OR Nasdaq) when:1d",
           "Europe": "(\"European shares\" OR STOXX OR DAX OR FTSE) when:1d",
           "Korea": "(KOSPI OR KOSDAQ OR \"Korean stocks\") when:1d",
           "Israel": "(\"Tel Aviv Stock Exchange\" OR TA-35 OR \"Israeli stocks\" OR shekel) when:2d",
           "Japan": "(Nikkei OR Topix OR \"Japanese stocks\") when:1d",
           "Australia": "(ASX OR \"Australian shares\") when:1d"}


def market_news(region: str = "All", limit: int = 40) -> list[dict]:
    regions = list(MARKETS) if region == "All" else [region]
    lists = []
    for reg in regions:
        items = google_news(MARKETS[reg], limit=15)
        for i in items:
            i["region"] = reg
        lists.append(items)
    return merge(*lists, limit=limit)


# TV10 Global (tv10.news): English news on Tel Aviv-listed companies, from its "TASE Stocks" section.
TV10_SECTION = "https://tv10.news/news/capital-market/tase-stocks/"
TV10_FEED = "https://tv10.news/feed"


def tv10_tase(limit: int = 30) -> list[dict]:
    """The site's RSS feed, kept to the TASE stocks section; if the feed is empty, the section page itself."""
    items = [i for i in rss(TV10_FEED, "TV10", limit=60) if "/tase-stocks/" in (i.get("link") or "")]
    if not items:
        try:
            r = requests.get(TV10_SECTION, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                             "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"}, timeout=15)
            r.raise_for_status()
            seen = set()
            for m in re.finditer(r'<a[^>]+href="((?:https://tv10\.news)?/news/capital-market/tase-stocks/(\d+)/[^"]+)"[^>]*>(.*?)</a>',
                                 r.text, re.S):
                url, art_id, inner = m.groups()
                title = " ".join(re.sub(r"<[^>]+>", " ", inner).split())
                if art_id in seen or len(title) < 12:
                    continue
                seen.add(art_id)
                items.append({"title": title.replace("&amp;", "&").replace("&#x27;", "'"),
                              "link": url if url.startswith("http") else "https://tv10.news" + url,
                              "source": "TV10", "published": None, "_order": -int(art_id)})
        except requests.RequestException:
            return []
        items.sort(key=lambda i: i["_order"])          # newer articles have higher numbers
    for i in items:
        i["source"], i["region"] = "TV10", "Israel"
    return items[:limit]
