"""What changed in a report: compare a company's newest annual or quarterly report with its previous one.

Works on the documents' text: sentences that are new or gone (figures ignored, so updated numbers don't count as
new wording), the auditor in each report, and flags for topics investors watch (new risks, going concern, material
weakness, restatement, impairment, segment changes, guidance, litigation, capital moves). Sentences are translated for
non-English reports. An AI summary is added when an AI key is set."""
from __future__ import annotations

import logging
import re
from datetime import timedelta

from sqlalchemy import insert, select

from core.db import filing_texts, filings, get_engine
from sources import get_source

from .classify import categorize

log = logging.getLogger(__name__)
MAX_CHARS = 400_000

AUDITORS = ["PricewaterhouseCoopers", "PwC", "Deloitte", "KPMG", "Ernst & Young", "EY", "BDO", "Grant Thornton",
            "RSM", "Mazars", "Forvis", "Crowe", "Baker Tilly", "Moore", "Marcum", "Samil", "Samjong", "Anjin", "Hanyoung",
            "삼일", "삼정", "안진", "한영", "Kesselman", "Somekh Chaikin", "Kost Forer", "Brightman Almagor", "BDO Ziv Haft",
            "Öhrlings", "KPMG AB", "Reconta", "Pricewaterhouse"]
TOPICS = {
    "New or changed risks": r"\brisk|uncertaint|위험|리스크|סיכון",
    "Going concern": r"going concern|계속기업|עסק חי",
    "Material weakness / controls": r"material weakness|internal control|내부회계|בקרה פנימית",
    "Restatement": r"restat|재작성|הצגה מחדש",
    "Impairment / write-down": r"impair|write-?down|write-?off|손상|ירידת ערך",
    "Segments": r"\bsegment|부문|מגזר",
    "Guidance / outlook": r"guidance|outlook|expect(s|ed)? (to|revenue|growth)|전망|תחזית",
    "Litigation": r"litigation|lawsuit|legal proceeding|소송|תביעה",
    "Capital: dividend, buyback, issuance": r"dividend|buy-?back|repurchase|issuance|offering|배당|자사주|유상증자|דיבידנד|הנפקה",
    "Customers / concentration": r"customer|concentration|고객|לקוח",
    "M&A": r"acquisition|merger|divest|인수|합병|מיזוג|רכישה",
}


def _kind(title: str) -> str:
    t = title.lower()
    if re.search(r"annual|10-k|20-f|40-f|사업보고서|year[- ]end|full[- ]year|שנתי|vuosikertomus|årsredovisning", t):
        return "annual"
    if re.search(r"half|semi|반기|interim|h1|6-month", t):
        return "half"
    return "quarter"


def reports(market: str, ticker: str, limit: int = 12) -> list[dict]:
    """The company's results and periodic reports, newest first."""
    with get_engine().connect() as conn:
        rows = conn.execute(select(filings.c.uid, filings.c.filed_date, filings.c.title_en, filings.c.title_local,
                                   filings.c.url).where(filings.c.market == market, filings.c.ticker == ticker)
                            .order_by(filings.c.filed_date.desc()).limit(400)).mappings().all()
    out = [dict(r) for r in rows if categorize(r["title_en"], r["title_local"]) in ("earnings", "periodic")
           and ":WEB:" not in r["uid"] and ":MAIL:" not in r["uid"]]
    return out[:limit]


def previous(rows: list[dict], uid: str) -> dict | None:
    """The report before this one: the same kind (annual against annual) if there is one, else the one before."""
    idx = next((i for i, r in enumerate(rows) if r["uid"] == uid), None)
    if idx is None:
        return None
    cur = rows[idx]
    older = [r for r in rows[idx + 1:] if (cur["filed_date"] - r["filed_date"]) > timedelta(days=20)]
    k = _kind(f'{cur["title_en"]} {cur["title_local"]}')
    same = [r for r in older if _kind(f'{r["title_en"]} {r["title_local"]}') == k]
    return (same or older or [None])[0]


def text(uid: str) -> str:
    with get_engine().connect() as conn:
        body = conn.execute(select(filing_texts.c.body).where(filing_texts.c.uid == uid)).scalar()
    if body:
        return body
    market = uid.split(":", 1)[0]
    src = get_source(market)
    if not src:
        return ""
    try:
        body = (src.fetch_document_text(uid) or "")[:MAX_CHARS]
    except Exception as exc:
        log.warning("report text fetch failed for %s: %s", uid, exc)
        return ""
    if body:
        try:
            with get_engine().begin() as conn:
                conn.execute(insert(filing_texts).values(uid=uid, body=body))
        except Exception:
            pass
    return body


def _sentences(body: str) -> list[str]:
    body = re.sub(r"\s+", " ", body)
    parts = re.split(r"(?<=[.!?。])\s+|(?<=다\.)\s*|\s{2,}", body)
    return [p.strip() for p in parts if 40 <= len(p.strip()) <= 600 and len(re.findall(r"[^\W\d_]", p)) > 25]


def _norm(s: str) -> str:
    return re.sub(r"[\d.,%()$€₩₪£¥\-–]+", "#", s.lower())


def auditor(body: str) -> str | None:
    head = body[:MAX_CHARS]
    counts = {a: len(re.findall(rf"(?<![\w]){re.escape(a)}(?![\w])", head)) for a in AUDITORS}
    best = max(counts.items(), key=lambda kv: kv[1])
    return best[0] if best[1] else None


def compare(new_uid: str, old_uid: str, lang: str = "en") -> dict:
    new, old = text(new_uid), text(old_uid)
    if not new or not old:
        return {"error": "The exchange didn't return the text of " + ("both reports" if not new and not old else
                                                                     "the newer report" if not new else "the older report")
                + ". Open the originals instead."}
    ns, os_ = _sentences(new), _sentences(old)
    old_set, new_set = {_norm(s) for s in os_}, {_norm(s) for s in ns}
    added = [s for s in ns if _norm(s) not in old_set]
    removed = [s for s in os_ if _norm(s) not in new_set]
    flags = {}
    for topic, rx in TOPICS.items():
        a = [s for s in added if re.search(rx, s, re.I)]
        r = [s for s in removed if re.search(rx, s, re.I)]
        if a or r:
            flags[topic] = {"added": a, "removed": r}
    aud_new, aud_old = auditor(new), auditor(old)
    out = {"added": added, "removed": removed, "flags": flags, "auditor_new": aud_new, "auditor_old": aud_old,
           "auditor_changed": bool(aud_new and aud_old and aud_new.lower()[:4] != aud_old.lower()[:4]),
           "size_new": len(new), "size_old": len(old), "sentences_new": len(ns), "sentences_old": len(os_)}
    if lang not in ("en", "auto"):
        from .translate import translate_lines
        pick = [s for f in flags.values() for s in (f["added"][:3] + f["removed"][:2])][:30]
        try:
            out["english"] = dict(zip(pick, translate_lines([p[:400] for p in pick], lang)))
        except Exception:
            out["english"] = {}
    out["ai"] = _ai_summary(out)
    return out


def _ai_summary(res: dict) -> str | None:
    from core.config import get_secret
    if not (get_secret("GEMINI_API_KEY") or get_secret("ANTHROPIC_API_KEY")):
        return None
    from .summarize import providers
    sample_a = "\n".join(f"+ {s[:300]}" for s in res["added"][:60])
    sample_r = "\n".join(f"- {s[:300]}" for s in res["removed"][:40])
    prompt = ("Below are sentences that are new (+) or gone (-) in a listed company's latest report compared with its "
              "previous one. In 4 to 6 short bullet points, say what an investor should notice: new risks, changes in "
              "business, segments, customers, guidance, auditor, accounting or capital. Ignore wording-only edits. "
              "Plain English, no advice.\n\n" + sample_a + "\n" + sample_r)
    for p in providers():
        try:
            out = p(prompt)
            if out:
                return out.strip()
        except Exception:
            continue
    return None
