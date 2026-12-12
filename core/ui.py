"""Styling and small HTML helpers. All user or remote text passes through esc()."""
from __future__ import annotations

import hashlib
import html
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import streamlit as st

from .db import as_utc, utcnow

# Terminal palette: one look for every visitor (black panels, amber accent, cyan headers, green/red moves).
TERM = {"ink": "#D9DEE0", "muted": "#7C878C", "rule": "#22282B", "pine": "#FFAE1A", "pine-soft": "#1A1405",
        "amber": "#FFD24D", "up": "#33D17A", "down": "#FF5A4E", "card": "#07090A", "body-en": "#C4CACD",
        "surface": "#0B0F11", "rule-strong": "#384045", "cyan": "#59C3E8"}
LIGHT = TERM
DARK = TERM
# Category chip colours: (light background, light text, dark background, dark text)
CHIP = {
    "earnings": ("#E3F4EA", "#17613A", "#173726", "#8FD8AE"), "dividend": ("#E0F2F1", "#11625C", "#12332F", "#86D4CC"),
    "buyback": ("#E6EEFB", "#24508F", "#18263D", "#9EBCEB"), "insider": ("#EEF0F2", "#4A5563", "#262B31", "#B7C0CB"),
    "ownership": ("#EFE9FA", "#5A3E93", "#2A2140", "#C7B4EE"), "capital": ("#FBF0DF", "#8A5310", "#3A2A14", "#EDC08A"),
    "mna": ("#FBE7E4", "#9A3324", "#3D1F1B", "#F0A99D"), "contract": ("#E2F3F8", "#1B6178", "#15313B", "#8DCDE2"),
    "periodic": ("#ECEFF3", "#3C4A5C", "#232A33", "#AEBBCB"), "meeting": ("#EEF1F7", "#44527A", "#232838", "#AFBBE0"),
    "board": ("#F4EEE8", "#6B4E33", "#30271F", "#D6BC9F"), "legal": ("#FCE8E8", "#9C2B2B", "#3D1C1C", "#F2A3A3"),
    "other": ("#F1F3F2", "#5F6B7A", "#242A28", "#A9B3AE"),
}
LOGO_COLOURS = ["#1F6B4F", "#2E5E8C", "#8A5A2B", "#6A4C93", "#9C3D54", "#2F7A7A", "#5B6B2E", "#7A4B2F"]


def groups_html(assigned: dict | None) -> str:
    """A company's sector and structural themes as small tags (sector filled, themes dashed)."""
    if not assigned:
        return ""
    tags = []
    if assigned.get("sector"):
        tags.append(f'<span class="grp sector" title="Sector">{esc(assigned["sector"]["name"])}</span>')
    tags += [f'<span class="grp theme" title="Structural theme">{esc(t["name"])}</span>' for t in assigned.get("themes", [])]
    return "".join(tags)


def is_dark() -> bool:
    return True                                     # the app has one (dark, terminal) theme
    try:
        return (st.context.theme.type or "light") == "dark"
    except Exception:
        return False


def _theme_vars(dark: bool) -> str:
    dark = True                                     # terminal look everywhere
    v = TERM
    out = "".join(f"--{k}:{val};" for k, val in v.items())
    for k, c in CHIP.items():                       # category colours: --cf-<k> text, --cb-<k> soft background
        out += f"--cf-{k}:{c[3] if dark else c[1]};--cb-{k}:{c[2] if dark else c[0]};"
    out += ("--k-results:#173726;--k-meeting:#232838;--k-dividend:#12332F;--k-other:#242A28;" if dark else
            "--k-results:initial;--k-meeting:initial;--k-dividend:initial;--k-other:initial;")
    return out


def css() -> str:
    """Both palettes are sent. The server's guess sets the start; a small script then checks the page's real
    background and sets <html data-vf="light|dark">, so text never ends up light-on-light or dark-on-dark."""
    dark = is_dark()
    guess, light_vars, dark_vars = _theme_vars(dark), _theme_vars(False), _theme_vars(True)
    tokens = guess + " } html[data-vf='light'] { " + light_vars + " } html[data-vf='dark'] { " + dark_vars
    chips = "".join(f".chip.c-{k}{{color:var(--cf-{k});}}.fl-row.c-{k}{{box-shadow:inset 3px 0 0 var(--cf-{k});}}"
                    for k in CHIP)
    chips += ("html[data-vf='dark'] .k-results, html[data-vf='dark'] .k-meeting, html[data-vf='dark'] .k-dividend, "
              "html[data-vf='dark'] .k-other" if not dark else ".k-results, .k-meeting, .k-dividend, .k-other") + "{}"
    for k in ("results", "meeting", "dividend", "other"):
        sel = f".k-{k}" if dark else f"html[data-vf='dark'] .k-{k}"
        chips += f"{sel}{{background:var(--k-{k}) !important}}"
    # the logo image is chosen on the server; flip its colours if the page turns out to be the other theme
    chips += (f"html[data-vf='{'light' if dark else 'dark'}'] img[data-testid*='Logo']"
              "{filter:invert(1) hue-rotate(180deg);}")
    return f"""
<style>
/* IBM Plex (SIL Open Font License), served with the app: no third-party font requests */
@font-face {{ font-family:'IBM Plex Sans'; font-style:normal; font-weight:400; font-display:swap; src:url('app/static/fonts/ibm-plex-sans-latin-400-normal.woff2') format('woff2'); unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD; }}
@font-face {{ font-family:'IBM Plex Sans'; font-style:normal; font-weight:400; font-display:swap; src:url('app/static/fonts/ibm-plex-sans-latin-ext-400-normal.woff2') format('woff2'); unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF; }}
@font-face {{ font-family:'IBM Plex Sans'; font-style:normal; font-weight:500; font-display:swap; src:url('app/static/fonts/ibm-plex-sans-latin-500-normal.woff2') format('woff2'); unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD; }}
@font-face {{ font-family:'IBM Plex Sans'; font-style:normal; font-weight:500; font-display:swap; src:url('app/static/fonts/ibm-plex-sans-latin-ext-500-normal.woff2') format('woff2'); unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF; }}
@font-face {{ font-family:'IBM Plex Sans'; font-style:normal; font-weight:600; font-display:swap; src:url('app/static/fonts/ibm-plex-sans-latin-600-normal.woff2') format('woff2'); unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD; }}
@font-face {{ font-family:'IBM Plex Sans'; font-style:normal; font-weight:600; font-display:swap; src:url('app/static/fonts/ibm-plex-sans-latin-ext-600-normal.woff2') format('woff2'); unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF; }}
@font-face {{ font-family:'IBM Plex Sans Condensed'; font-style:normal; font-weight:500; font-display:swap; src:url('app/static/fonts/ibm-plex-sans-condensed-latin-500-normal.woff2') format('woff2'); }}
@font-face {{ font-family:'IBM Plex Sans Condensed'; font-style:normal; font-weight:600; font-display:swap; src:url('app/static/fonts/ibm-plex-sans-condensed-latin-600-normal.woff2') format('woff2'); }}
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500&family=Noto+Sans+JP:wght@400;500&display=swap');
:root {{ {tokens} }}
.stApp, .stApp p, .stApp li, .stApp input, .stApp textarea, .stApp label, .stApp button,
.stApp h1, .stApp h2, .stApp h3, .stApp td, .stApp th {{ font-family:'IBM Plex Sans', system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif; }}
[data-testid="stMainBlockContainer"], .block-container {{ max-width:1120px; padding-top:2rem; }}
.stAppDeployButton, [data-testid="stDecoration"], footer {{ display:none !important; }}
.ko {{ font-family:'Noto Sans KR', 'Noto Sans JP', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif; }}

.page-title {{ font-size:2rem; font-weight:700; letter-spacing:-0.015em; color:var(--ink); margin:0 0 .15rem; line-height:1.15; }}
.page-sub {{ color:var(--muted); margin:0 0 1rem; font-size:1rem; }}
.section {{ font-size:1.05rem; font-weight:600; color:var(--ink); margin:1.5rem 0 .4rem; }}

.brief {{ display:flex; flex-wrap:wrap; gap:6px; margin:0 0 14px; }}
.brief .chip {{ margin-left:0; font-size:.78rem; padding:3px 9px; }}
.chip {{ display:inline-block; font-size:.72rem; font-weight:600; padding:1px 8px; border-radius:10px; margin-left:8px;
        vertical-align:2px; white-space:nowrap; }}
{chips}
.fl-flag.imp {{ color:var(--pine); border-color:var(--pine); }}
.fl-mark {{ display:inline-block; font-size:.7rem; font-weight:600; border-radius:999px; padding:0 7px; margin-left:6px; vertical-align:1px; }}
.fl-mark.keep {{ background:var(--pine); color:var(--card); }} .fl-mark.note {{ border:1px solid var(--pine); color:var(--pine); }}
.jn-prev {{ font-size:.84rem; border-left:2px solid var(--rule); padding:2px 0 2px 8px; margin:0 0 8px; }}
.jn-prev div {{ color:var(--body-en); margin-top:2px; white-space:pre-wrap; }}
.jn-filing {{ font-size:.8rem; color:var(--muted); margin-top:2px; }} .jn-filing a {{ color:var(--pine); }} .fl-mark.once {{ border:1px dashed var(--muted); color:var(--muted); }}
div[class*="st-key-flag-"] button {{ font-size:.74rem !important; min-height:0 !important; padding:1px 9px !important; }}
div[class*="st-key-flag-"] {{ margin:-6px 0 2px; }}
.cal-ev.est {{ background:transparent !important; border:1px dashed var(--muted); color:var(--muted); }}
.heat {{ border:1px solid var(--rule); border-radius:8px; padding:4px; margin:4px 0 14px; }}
.heat svg {{ width:100%; height:340px; display:block; }}
.goal-hit {{ fill:var(--amber); }}
.fl-flag {{ display:inline-block; font-size:.72rem; font-weight:600; color:var(--amber); border:1px solid var(--amber);
           border-radius:10px; padding:0 7px; margin-left:8px; vertical-align:2px; }}
.logo {{ display:inline-flex; width:24px; height:24px; border-radius:6px; align-items:center; justify-content:center;
        font-size:.66rem; font-weight:700; color:#fff; margin-right:9px; vertical-align:-6px; letter-spacing:.02em;
        flex-shrink:0; }}
.logo {{ position:relative; overflow:hidden; }}
.logo img {{ position:absolute; inset:0; width:100%; height:100%; object-fit:contain; background:#fff; padding:2px;
            box-sizing:border-box; border-radius:inherit; }}
.logo.lg {{ width:44px; height:44px; font-size:1rem; border-radius:10px; margin-right:14px; vertical-align:-10px; }}

.fl-row {{ display:grid; grid-template-columns:58px 1fr auto; gap:16px; padding:14px 0 6px; border-top:1px solid var(--rule); }}
.fl-date {{ color:var(--muted); font-size:.85rem; padding-top:3px; font-variant-numeric:tabular-nums; }}
.fl-co {{ font-weight:600; color:var(--ink); font-size:.93rem; display:flex; align-items:center; flex-wrap:wrap; }}
.fl-tk {{ color:var(--muted); font-weight:400; margin-left:6px; font-size:.85rem; font-variant-numeric:tabular-nums; }}
.fl-tk + .fl-tk {{ margin-left:10px; }}
.fl-title {{ font-size:1.03rem; color:var(--ink); margin-top:3px; line-height:1.4; }}
.fl-orig {{ color:var(--muted); font-size:.85rem; margin-top:2px; }}
.fl-side {{ text-align:right; display:flex; flex-direction:column; align-items:flex-end; gap:4px; }}
.fl-link a {{ color:var(--pine); text-decoration:none; font-size:.86rem; font-weight:500; white-space:nowrap; }}
.fl-link a:hover, .fl-link a:focus-visible {{ text-decoration:underline; }}
.fl-new {{ display:inline-block; width:7px; height:7px; border-radius:50%; background:var(--amber); margin-right:7px; vertical-align:2px; }}
.fl-star {{ color:var(--amber); margin-right:6px; }}
.mv {{ font-size:.8rem; font-weight:600; white-space:nowrap; font-variant-numeric:tabular-nums; }}
.mv.up {{ color:var(--up); }} .mv.down {{ color:var(--down); }} .mv.flat {{ color:var(--muted); }}
.spark polyline {{ stroke:var(--muted); }} .spark.up polyline {{ stroke:var(--up); }} .spark.down polyline {{ stroke:var(--down); }}

.chart {{ border:1px solid var(--rule); border-radius:8px; padding:10px 12px 8px; margin:6px 0 14px; }}
.chart svg {{ width:100%; height:170px; display:block; }}
.chart .line {{ stroke:var(--pine); stroke-width:1.8; vector-effect:non-scaling-stroke; }}
.chart .area {{ fill:var(--pine-soft); }}
.chart .dots circle {{ fill:var(--amber); stroke:var(--card); stroke-width:1.5; vector-effect:non-scaling-stroke; }}
.chart-head {{ display:flex; gap:14px; align-items:baseline; font-size:.85rem; color:var(--muted); margin-bottom:4px; flex-wrap:wrap; }}
.chart-last {{ margin-left:auto; }}
.chart-foot {{ font-size:.75rem; color:var(--muted); margin-top:4px; }}

.summary {{ background:var(--pine-soft); border-left:3px solid var(--pine); padding:10px 14px; margin:2px 0 10px; color:var(--ink); }}
.summary ul {{ margin:0; padding-left:1.1rem; }} .summary li {{ margin:3px 0; line-height:1.45; }}
.answer {{ border-left:3px solid var(--amber); padding:8px 12px; margin:6px 0 10px; color:var(--ink); line-height:1.5; }}
.body-en {{ max-height:320px; overflow:auto; white-space:pre-wrap; font-size:.9rem; line-height:1.55; color:var(--body-en);
           border:1px solid var(--rule); padding:10px 12px; }}

.group-head {{ display:flex; align-items:center; margin:22px 0 2px; font-weight:600; color:var(--ink); }}
.group-head .fl-tk {{ margin-left:8px; }}
.group-head .count {{ color:var(--muted); font-weight:400; font-size:.85rem; margin-left:10px; }}

.news {{ padding:10px 0; border-top:1px solid var(--rule); }}
.news a {{ color:var(--ink); text-decoration:none; font-weight:500; line-height:1.38; }}
.news a:hover, .news a:focus-visible {{ color:var(--pine); text-decoration:underline; }}
.news-meta {{ color:var(--muted); font-size:.8rem; margin-top:3px; }}
.news-meta span + span {{ margin-left:10px; }}
.news-orig {{ color:var(--muted); font-size:.82rem; margin-top:2px; }}

.co-head {{ display:flex; align-items:center; }}
.co-name {{ font-size:2rem; font-weight:700; letter-spacing:-0.015em; color:var(--ink); margin:0; line-height:1.15; }}
.co-meta {{ color:var(--muted); margin:.35rem 0 1rem; }}
.co-meta span + span {{ margin-left:14px; }}

.wl-row {{ display:flex; align-items:center; gap:10px; }}
.wl-price {{ display:flex; align-items:center; gap:8px; justify-content:flex-end; }}

.msg {{ padding:10px 0; border-top:1px solid var(--rule); }}
.msg-who {{ font-weight:600; font-size:.88rem; color:var(--ink); }}
.msg-when {{ color:var(--muted); font-size:.8rem; margin-left:8px; font-weight:400; }}
.msg-body {{ margin-top:3px; white-space:pre-wrap; overflow-wrap:anywhere; line-height:1.5; color:var(--ink); }}

.brief-box {{ border:1px solid var(--rule); border-left:3px solid var(--pine); border-radius:6px; padding:12px 14px;
              margin:4px 0 12px; color:var(--ink); line-height:1.55; }}
.brief-box .meta {{ color:var(--muted); font-size:.78rem; margin-top:6px; }}
.events {{ display:flex; flex-wrap:wrap; gap:8px; margin:0 0 12px; }}
.event {{ border:1px solid var(--rule); border-radius:6px; padding:6px 10px; font-size:.85rem; color:var(--ink); }}
.event b {{ color:var(--pine); margin-right:6px; font-variant-numeric:tabular-nums; }}
.ev-row {{ padding:8px 0; border-top:1px solid var(--rule); font-size:.9rem; color:var(--ink); }}
.ev-row b {{ color:var(--pine); margin-right:8px; font-variant-numeric:tabular-nums; }}
.ev-row span {{ color:var(--muted); }}
.ev-row a {{ color:var(--ink); text-decoration:none; }}
.ev-row a:hover {{ text-decoration:underline; }}
.ev-row a.ev-co {{ color:var(--muted); }}
.fin-grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(230px, 1fr)); gap:12px; margin:6px 0 10px; }}
.fin {{ border:1px solid var(--rule); border-radius:8px; padding:10px 12px 6px; }}
.fin-head {{ display:flex; justify-content:space-between; font-size:.85rem; color:var(--muted); margin-bottom:4px; }}
.fin-head b {{ color:var(--ink); }}
.fin svg {{ width:100%; height:120px; display:block; }}
.fin rect.pos {{ fill:var(--pine); }} .fin rect.neg {{ fill:var(--down); }}
.fin .axis {{ stroke:var(--rule); }}
.fin text {{ font-size:9px; fill:var(--muted); }}
.tbl {{ width:100%; border-collapse:collapse; font-size:.9rem; color:var(--ink); }}
.tbl th {{ text-align:left; color:var(--muted); font-weight:500; font-size:.8rem; padding:6px 8px; border-bottom:1px solid var(--rule); }}
.tbl td {{ padding:8px; border-bottom:1px solid var(--rule); vertical-align:middle; font-variant-numeric:tabular-nums; }}
.tbl td.num, .tbl th.num {{ text-align:right; }}
.tbl-wrap {{ overflow-x:auto; }}
.stat-grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(150px, 1fr)); gap:10px; margin:6px 0 12px; }}
.stat {{ border:1px solid var(--rule); border-radius:8px; padding:10px 12px; }}
.stat .k {{ color:var(--muted); font-size:.78rem; }} .stat .v {{ font-size:1.25rem; font-weight:600; color:var(--ink); }}
.ret-grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(96px, 1fr)); gap:8px; margin:4px 0 14px; }}
.ret {{ border:1px solid var(--rule); border-radius:8px; padding:8px 10px; }}
.ret .lbl {{ color:var(--muted); font-size:.78rem; font-weight:600; }}
.ret .p {{ font-size:1.08rem; font-weight:600; margin-top:2px; font-variant-numeric:tabular-nums; }}
.ret .b {{ color:var(--muted); font-size:.75rem; margin-top:2px; font-variant-numeric:tabular-nums; }}
.ret .p.up, .ret .b .up {{ color:var(--up); }} .ret .p.down, .ret .b .down {{ color:var(--down); }}
.ret .note {{ color:var(--muted); font-size:.68rem; }}
.perf {{ border:1px solid var(--rule); border-radius:8px; padding:10px 12px 8px; margin:4px 0 14px; }}
.perf svg {{ width:100%; height:220px; display:block; }}
.perf .port {{ stroke:var(--pine); stroke-width:2.2; vector-effect:non-scaling-stroke; }}
.perf .bench {{ stroke:var(--muted); stroke-width:1.6; stroke-dasharray:5 4; vector-effect:non-scaling-stroke; }}
.perf .grid {{ stroke:var(--rule); vector-effect:non-scaling-stroke; }}
.perf .zero {{ stroke:var(--muted); stroke-width:1; opacity:.5; vector-effect:non-scaling-stroke; }}
.perf text {{ font-size:10px; fill:var(--muted); }}
.perf-legend {{ display:flex; gap:16px; flex-wrap:wrap; font-size:.85rem; color:var(--ink); margin-bottom:6px; align-items:center; }}
.perf-range {{ margin-left:auto; color:var(--muted); font-size:.78rem; }}
.sw {{ display:inline-block; width:12px; height:12px; border-radius:3px; margin-right:6px; vertical-align:-1px; }}
.sw.port {{ background:var(--pine); }} .sw.bench {{ background:var(--muted); }}
.alloc-grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(280px, 1fr)); gap:12px; margin:4px 0 14px; }}
.alloc {{ border:1px solid var(--rule); border-radius:8px; padding:10px 12px; }}
.alloc-title {{ font-weight:600; color:var(--ink); font-size:.92rem; margin-bottom:6px; }}
.alloc-body {{ display:flex; gap:14px; align-items:center; }}
.alloc-legend {{ flex:1; font-size:.84rem; color:var(--ink); min-width:0; }}
.alloc-legend div {{ display:flex; align-items:center; padding:2px 0; }}
.alloc-legend .nm {{ flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; margin-right:8px; }}
.alloc-legend b {{ font-weight:600; font-variant-numeric:tabular-nums; }}
.tbl td.buy {{ color:var(--up); font-weight:600; }} .tbl td.sell {{ color:var(--down); font-weight:600; }}
.cal-title {{ text-align:center; font-size:1.25rem; font-weight:700; color:var(--ink); }}
.cal-grid {{ display:grid; grid-template-columns:repeat(7, minmax(0, 1fr)); border-top:1px solid var(--rule);
            border-left:1px solid var(--rule); margin:8px 0 14px; }}
.cal-dow {{ font-size:.75rem; color:var(--muted); font-weight:600; padding:6px; border-right:1px solid var(--rule);
           border-bottom:1px solid var(--rule); }}
.cal-day {{ min-height:96px; padding:4px 5px; border-right:1px solid var(--rule); border-bottom:1px solid var(--rule); }}
.cal-day.out {{ opacity:.45; }} .cal-day.today {{ background:var(--pine-soft); }}
.cal-num {{ font-size:.8rem; color:var(--muted); font-weight:600; margin-bottom:2px; }}
.cal-ev {{ display:block; font-size:.72rem; line-height:1.25; padding:2px 4px; margin:2px 0; border-radius:4px;
          text-decoration:none; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; color:var(--ink); }}
.cal-ev:hover {{ text-decoration:underline; }}
.cal-more {{ font-size:.7rem; color:var(--muted); }}
.k-results {{ background:#E3F4EA; }} .k-meeting {{ background:#EEF1F7; }} .k-dividend {{ background:#E0F2F1; }} .k-other {{ background:#F1F3F2; }}
.cal-dot {{ display:inline-block; width:9px; height:9px; border-radius:50%; margin:0 8px 0 2px; }}
.cal-agenda {{ display:block; }}
.dash {{ display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:10px; margin:2px 0 14px; }}
.dash .stat .sub {{ color:var(--muted); font-size:.78rem; margin-top:2px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
.ipo {{ border-top:1px solid var(--rule); padding:14px 0 10px; }}
.ipo .fl-co {{ font-size:1rem; }}
.ipo-facts {{ display:flex; flex-wrap:wrap; gap:6px 18px; margin:6px 0 4px; font-size:.86rem; color:var(--ink); }}
.ipo-facts b {{ color:var(--muted); font-weight:500; margin-right:4px; }}
.ipo-ov {{ font-size:.9rem; line-height:1.5; color:var(--body-en); margin:4px 0; }}
.ss-post {{ border-top:1px solid var(--rule); padding:10px 0; }}
.ss-post a {{ font-weight:600; color:var(--ink); text-decoration:none; }} .ss-post a:hover {{ color:var(--pine); text-decoration:underline; }}
.ss-sum {{ font-size:.88rem; color:var(--body-en); margin:3px 0; line-height:1.45; }}
.ss-meta {{ font-size:.78rem; color:var(--muted); }}
.ss-tag {{ font-size:.68rem; font-weight:600; border:1px solid var(--rule); border-radius:999px; padding:1px 7px; margin-left:8px; vertical-align:2px; color:var(--muted); }}
.ss-tag.mine {{ color:var(--pine); border-color:var(--pine); }} .ss-tag.paid {{ color:var(--amber); border-color:var(--amber); }}
.ipo-brief {{ font-size:.92rem; line-height:1.5; color:var(--body-en); margin:6px 0 4px; max-width:860px; }}
.ipo-brief.none {{ color:var(--muted); font-size:.82rem; font-style:italic; }}
.ipo-src {{ color:var(--muted); font-size:.74rem; }}
.fl-flag.open {{ background:var(--up); color:var(--card); border-color:var(--up); }}
.ipo-srcs {{ display:flex; flex-wrap:wrap; gap:6px 8px; }}
.ipo-srcs span {{ border:1px solid var(--rule); border-radius:999px; padding:2px 10px; font-size:.82rem; }}
.ipo-srcs span::before {{ content:"●"; margin-right:6px; }}
.ipo-srcs .s-ok::before {{ color:var(--up); }} .ipo-srcs .s-warning::before, .ipo-srcs .s-paused::before {{ color:var(--amber); }}
.ipo-srcs .s-problem::before {{ color:var(--down); }} .ipo-srcs .s-idle::before {{ color:var(--muted); }}
.ipo-meta {{ font-size:.82rem; color:var(--muted); }}
.ipo-meta a {{ color:var(--pine); text-decoration:none; font-weight:500; }}
.ipo .mv {{ margin-left:8px; }}
.chart .lvl {{ stroke-width:1.4; stroke-dasharray:6 4; vector-effect:non-scaling-stroke; }}
.chart .lvl.target {{ stroke:var(--up); }} .chart .lvl.fair {{ stroke:var(--amber); }}
.lvl-key {{ display:inline-block; margin-right:12px; font-weight:600; }}
.lvl-key.target {{ color:var(--up); }} .lvl-key.fair {{ color:var(--amber); }}
.qv {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(118px, 1fr)); gap:8px; margin:4px 0 12px; }}
.qv .stat .v {{ font-size:1.02rem; }}
.qr svg {{ width:190px; height:auto; border-radius:8px; display:block; }}
.empty {{ border:1px dashed var(--rule); padding:18px 20px; color:var(--muted); margin:8px 0 16px; border-radius:6px; }}
.brand {{ font-size:2.2rem; font-weight:700; letter-spacing:-0.02em; color:var(--ink); margin:3rem 0 .3rem; }}
.st-key-bottomnav {{ display:none !important; }}
@media (max-width:640px) {{
  .st-key-bottomnav {{ display:flex !important; position:fixed; left:0; right:0; bottom:0; z-index:1000; margin:0 !important;
                      background:var(--card); border-top:1px solid var(--rule); justify-content:space-around;
                      padding:2px 2px calc(4px + env(safe-area-inset-bottom)); box-shadow:0 -2px 10px rgba(0,0,0,.06); }}
  .st-key-bottomnav > div {{ flex:1 1 0; min-width:0; }}
  .st-key-bottomnav a {{ flex-direction:column !important; gap:0 !important; padding:4px 2px !important; justify-content:center; }}
  .st-key-bottomnav a p {{ font-size:.66rem !important; }}
  [data-testid="stMainBlockContainer"], .block-container {{ padding-bottom:84px !important; }}
  .tbl {{ font-size:.8rem; }} .tbl td, .tbl th {{ padding:6px 4px; }}
  .tbl .opt {{ display:none; }}
  .stat-grid {{ grid-template-columns:repeat(2, 1fr); gap:6px; }} .stat {{ padding:8px 10px; }} .stat .v {{ font-size:1.05rem; }}
  .ret-grid {{ grid-template-columns:repeat(3, 1fr); gap:6px; }} .ret {{ padding:6px 8px; }} .ret .p {{ font-size:.95rem; }}
  .alloc-body svg {{ width:110px; height:110px; }}
  .fl-row {{ padding:10px 0 4px; }} .chip {{ font-size:.68rem; padding:1px 6px; }}
  .cal-grid {{ display:none; }} .cal-agenda {{ display:block; }}
  .dash {{ grid-template-columns:repeat(2, minmax(0, 1fr)); gap:6px; }}
}}
@media (max-width:640px) {{
  [data-testid="stMainBlockContainer"], .block-container {{ padding-left:1rem; padding-right:1rem; padding-top:1rem; }}
  .page-title, .co-name {{ font-size:1.55rem; }}
  .fl-row {{ grid-template-columns:1fr auto; gap:8px; }}
  .fl-date {{ grid-column:1 / -1; padding-top:0; }}
  .fl-title {{ font-size:.98rem; }}
}}

/* ---- v22 design layer: a quiet register; category shown as a thin coloured spine ---- */
.tech-read {{ font-size:.82rem; color:var(--muted); margin:-.2rem 0 .8rem; }}
.quote {{ margin:.2rem 0 1.4rem; max-width:62ch; }}
.quote .q {{ font-size:1.05rem; line-height:1.5; color:var(--ink); }}
.quote .q::before {{ content:"\\201C"; color:var(--pine); font-weight:600; margin-right:.12em; }}
.quote .q::after {{ content:"\\201D"; color:var(--pine); font-weight:600; margin-left:.05em; }}
.quote .by {{ margin-top:.3rem; font-size:.8rem; color:var(--muted); }}
.grp {{ display:inline-block; font-size:.72rem; line-height:1.5; padding:0 7px; border-radius:999px; margin:2px 4px 0 0;
        border:1px solid var(--rule-strong); color:var(--ink); white-space:nowrap; }}
.grp.sector {{ background:var(--surface); border-color:var(--surface); }}
.grp.theme {{ border-style:dashed; border-color:var(--pine); color:var(--pine); }}
.grp-line {{ margin:2px 0 0 33px; }}
.grp-cloud {{ display:flex; flex-wrap:wrap; gap:6px; margin:.2rem 0 .8rem; }}
.grp-cloud .grp {{ font-size:.82rem; padding:2px 10px; margin:0; }}
.grp-cloud .grp b {{ font-weight:600; margin-left:7px; color:var(--muted); font-variant-numeric:tabular-nums; }}
.grp-head {{ font-weight:600; color:var(--ink); }} .grp-note {{ color:var(--muted); font-size:.82rem; }}
.expo {{ display:grid; grid-template-columns:minmax(120px, 40%) 1fr 52px; gap:6px 10px; align-items:center; font-size:.85rem; }}
.expo .bar {{ height:8px; border-radius:4px; background:var(--pine); }}
.expo .bar-bg {{ background:var(--surface); border-radius:4px; }}
.expo .pct {{ text-align:right; font-variant-numeric:tabular-nums; color:var(--muted); }}
.imp-help {{ font-size:.85rem; color:var(--muted); line-height:1.5; margin-bottom:.6rem; }}
.imp-help b {{ color:var(--ink); font-weight:500; }}
.imp-help ul {{ margin:.25rem 0 .5rem 1.1rem; padding:0; }}

@media (max-width: 640px) {{
  .st-key-today-filters [data-testid="stHorizontalBlock"] {{ flex-wrap:wrap !important; gap:.5rem .75rem !important; }}
  .st-key-today-filters [data-testid="stColumn"] {{ min-width:calc(50% - .4rem) !important; flex:1 1 calc(50% - .4rem) !important; width:calc(50% - .4rem) !important; }}
  .st-key-today-filters [data-testid="stColumn"]:empty, .st-key-today-filters [data-testid="stColumn"]:not(:has(*)) {{ display:none; }}
}}
.stApp {{ color:var(--ink); }}
.page-title, .co-name, .brand {{ font-family:'IBM Plex Sans Condensed', 'IBM Plex Sans', sans-serif; font-weight:600;
  letter-spacing:-0.005em; }}
.page-title, .stApp h1.page-title {{ font-size:1.9rem !important; line-height:1.15 !important; margin:0 0 .25rem !important;
  padding:0 !important; font-family:'IBM Plex Sans Condensed', 'IBM Plex Sans', sans-serif !important; font-weight:600 !important; }}
.page-sub {{ max-width:68ch; font-size:.98rem; line-height:1.5; }}
.co-name {{ font-size:1.9rem; }}
.stApp h2, .stApp h3 {{ font-weight:600; letter-spacing:-0.005em; }}
.stApp [data-testid="stHeading"] h3 {{ font-size:1.12rem; }}

/* filings */
.fl-row {{ grid-template-columns:52px 1fr auto; gap:14px; padding:12px 0 2px 14px; border-top:1px solid var(--rule); }}
.fl-row.nodate {{ grid-template-columns:1fr auto; }}
.fl-date {{ font-size:.8rem; }}
.fl-co {{ font-size:.9rem; font-weight:600; }}
.fl-co .logo {{ width:20px; height:20px; font-size:.58rem; border-radius:5px; margin-right:8px; vertical-align:-5px; }}
.fl-title {{ font-size:1rem; line-height:1.42; margin-top:2px; }}
.chip {{ background:none !important; padding:0; border-radius:0; font-size:.76rem; font-weight:600; margin-left:10px; vertical-align:0; }}
.fl-flag {{ border:none; padding:0; border-radius:0; font-size:.76rem; margin-left:10px; vertical-align:0; }}
.fl-flag.imp {{ color:var(--pine); }}
.fl-mark {{ border:none !important; background:none !important; padding:0; margin-left:10px; font-size:.76rem; vertical-align:0; }}
.fl-mark.keep {{ color:var(--pine); }} .fl-mark.once {{ color:var(--muted); font-style:italic; }} .fl-mark.note {{ color:var(--pine); }}
.fl-link a {{ font-size:.82rem; }}
.day-head {{ display:flex; align-items:baseline; gap:10px; margin:26px 0 0; padding-bottom:2px; }}
.day-head b {{ font-family:'IBM Plex Sans Condensed', 'IBM Plex Sans', sans-serif; font-weight:600; font-size:1.02rem; color:var(--ink); }}
.day-head span {{ color:var(--muted); font-size:.8rem; }}
.day-head + div .fl-row, .day-head + .fl-row {{ border-top:none; }}

/* the quiet action line under each filing */
div[class*="st-key-fil-"] {{ gap:.1rem !important; }}
div[class*="st-key-fil-"] [data-testid="stMarkdownContainer"], div[class*="st-key-fil-"] [data-testid="stMarkdown"] {{ margin-bottom:0 !important; }}
div[class*="st-key-fil-"] .fl-row {{ padding-bottom:6px; }}
div[class*="st-key-fil-"] [data-testid="stElementContainer"] {{ margin:0 !important; }}
div[class*="st-key-frow-"] {{ padding-left:14px; gap:2px !important; margin:0 0 2px; }}
div[class*="st-key-flag-"] {{ margin:0 !important; }}
div[class*="st-key-flag-"] [data-testid="stButtonGroup"] > div {{ gap:6px !important; }}
div[class*="st-key-flag-"] button {{ border:1px solid var(--rule-strong) !important; background:var(--card, transparent) !important;
  color:var(--ink) !important; border-radius:999px !important; padding:0 10px !important; min-height:26px !important;
  height:26px !important; box-shadow:none !important; transition:background .12s, border-color .12s, color .12s; }}
div[class*="st-key-flag-"] button p {{ font-size:.78rem !important; font-weight:500 !important; }}
div[class*="st-key-flag-"] button:hover {{ border-color:var(--ink) !important; }}
/* chosen flag: filled, each in its own colour (Important amber, Keep green, Read once grey) */
div[class*="st-key-flag-"] button[aria-checked="true"], div[class*="st-key-flag-"] button[aria-checked="true"] p {{ color:var(--card) !important; }}
div[class*="st-key-flag-"] button[aria-checked="true"] p {{ font-weight:600 !important; }}
div[class*="st-key-flag-"] button:nth-of-type(1)[aria-checked="true"] {{ background:var(--amber) !important; border-color:var(--amber) !important; }}
div[class*="st-key-flag-"] button:nth-of-type(2)[aria-checked="true"] {{ background:var(--pine) !important; border-color:var(--pine) !important; }}
div[class*="st-key-flag-"] button:nth-of-type(3)[aria-checked="true"] {{ background:var(--muted) !important; border-color:var(--muted) !important; }}
div[class*="st-key-frow-"] [data-testid="stPopover"] button {{ border:none !important; background:none !important;
  color:var(--muted) !important; font-size:.78rem !important; min-height:26px !important; padding:0 6px !important; box-shadow:none !important; }}
div[class*="st-key-frow-"] [data-testid="stPopover"] button p {{ font-size:.78rem !important; }}
div[class*="st-key-frow-"] {{ flex-wrap:wrap !important; }}
div[class*="st-key-fil-"] [data-testid="stExpander"] {{ margin-left:0; width:auto !important; }}
div[class*="st-key-frow-"] > div:has([data-testid="stExpander"]) {{ width:auto !important; flex:0 1 auto !important; }}
div[class*="st-key-frow-"] > div:has(details[open]) {{ flex-basis:100% !important; width:100% !important; }}
div[class*="st-key-fil-"] [data-testid="stExpander"] summary {{ padding:4px 6px !important; }}
div[class*="st-key-fil-"] [data-testid="stExpander"] details {{ border:none !important; background:none !important; }}
div[class*="st-key-fil-"] [data-testid="stExpander"] summary {{ font-size:.8rem; color:var(--muted); min-height:0; }}
div[class*="st-key-fil-"] [data-testid="stExpander"] summary p {{ font-size:.8rem !important; }}
div[class*="st-key-fil-"] [data-testid="stExpander"] summary:hover {{ color:var(--pine); }}
div[class*="st-key-fil-"] [data-testid="stExpanderDetails"] {{ padding:0 0 10px !important; }}

/* figures: a plain strip, not boxed cards */
.stat-grid, .dash, .qv {{ display:flex; flex-wrap:wrap; gap:0; border-top:1px solid var(--rule); border-bottom:1px solid var(--rule);
  margin:6px 0 16px; padding:10px 0; }}
.stat-grid .stat, .dash .stat, .qv .stat {{ border:none; border-radius:0; padding:2px 22px 2px 0; margin:0 22px 0 0;
  border-right:1px solid var(--rule); min-width:0; }}
.stat-grid .stat:last-child, .dash .stat:last-child, .qv .stat:last-child {{ border-right:none; margin-right:0; }}
.stat .k {{ font-size:.78rem; }}
.stat .v {{ font-size:1.18rem; font-weight:600; font-variant-numeric:tabular-nums; margin-top:1px; }}
.dash .stat {{ flex:1 1 0; }}
.dash .stat .sub {{ max-width:260px; }}
.ret, .alloc, .perf, .chart, .fin, .heat {{ border-radius:6px; }}
.empty {{ background:var(--surface); border:none; border-radius:6px; color:var(--muted); }}

/* category filter on Today: outlined, coloured text */
.st-key-today-cats button {{ background:none !important; border:1px solid var(--rule) !important; }}

/* inputs and tabs a touch calmer */
.stApp [data-baseweb="tab-list"] {{ gap:18px; }}
.stApp [data-baseweb="tab"] p {{ font-size:.92rem; }}
@media (max-width:640px) {{
  .fl-row, .fl-row.nodate {{ grid-template-columns:1fr auto; padding-left:12px; }}
  .stat-grid .stat, .dash .stat, .qv .stat {{ flex:1 1 40%; border-right:none; margin:0 0 8px; padding-right:8px; }}
  .page-title, .co-name {{ font-size:1.5rem; }}
}}
{TERMINAL_CSS}
</style>
"""


TERMINAL_CSS = """/* ===================== terminal layer: applies to every page ===================== */
.stApp, .stApp p, .stApp li, .stApp input, .stApp textarea, .stApp label, .stApp button, .stApp span,
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp td, .stApp th, .stApp div, .stApp summary,
.page-title, .co-name, .brand, .day-head b, .stApp h1.page-title {
  font-family:'Plex Mono', ui-monospace, Menlo, Consolas, 'Noto Sans KR', 'Noto Sans JP', 'Apple SD Gothic Neo', monospace !important; }
.stApp [data-testid="stIconMaterial"], .stApp span[class*="material"], .stApp span[translate="no"][aria-hidden="true"],
.stApp [data-testid$="Icon"][translate="no"] { font-family:'Material Symbols Rounded' !important; }
.stApp { background:#000; font-variant-numeric:tabular-nums; }
.ko { font-family:'Plex Mono', 'Noto Sans KR', 'Noto Sans JP', 'Apple SD Gothic Neo', 'Malgun Gothic', monospace !important; }
header[data-testid="stHeader"] { display:none !important; }
[data-testid="stMainBlockContainer"], .block-container { max-width:none !important; padding:.4rem 1.1rem 3.2rem !important; }
/* elements that only carry styles or scripts take no room */
.stApp [data-testid="stElementContainer"]:has(> [data-testid="stHtml"]),
.stApp [data-testid="stElementContainer"]:has([data-testid="stMarkdownContainer"] > style:only-child),
.stApp [data-testid="stLayoutWrapper"]:has(> .st-key-bottomnav) { position:absolute !important; width:0 !important; height:0 !important;
  overflow:visible; margin:0 !important; }
.st-key-vt-bar { position:sticky; top:0; z-index:999; background:#000; margin:0 -1.1rem .6rem; padding:0 1.1rem; }
.st-key-vt-bar [data-testid="stElementContainer"] { margin:0 !important; }

/* status bar along the bottom */
.vt-status { position:fixed; left:0; right:0; bottom:0; z-index:998; height:24px; display:flex; gap:22px; align-items:center;
  padding:0 14px; background:#050607; border-top:1px solid var(--rule); color:var(--muted); font-size:.74rem; white-space:nowrap;
  overflow:hidden; }
.vt-status .up { color:var(--up); } .vt-status .dn { color:var(--down); } .vt-status .r { margin-left:auto; }
.vt-status .dim { color:var(--muted); }

/* headings: amber, small capitals, ruled underneath */
.page-title, .stApp h1.page-title { font-size:1.05rem !important; font-weight:600 !important; color:var(--pine) !important;
  text-transform:uppercase; letter-spacing:.05em; margin:.2rem 0 .1rem !important; }
.page-sub { color:var(--muted); font-size:.82rem; margin-bottom:.7rem; max-width:none; }
.co-name { font-size:1.35rem !important; font-weight:600; color:#fff; letter-spacing:0; }
.co-meta { font-size:.82rem; }
.section, .group-head, .alloc-title, .cal-title { color:var(--pine) !important; font-weight:600; font-size:.82rem !important;
  text-transform:uppercase; letter-spacing:.05em; border-bottom:1px solid var(--rule); padding-bottom:4px; }
.stApp h2, .stApp h3, .stApp [data-testid="stHeading"] h3, .stApp [data-testid="stHeading"] h2 {
  color:var(--pine) !important; font-size:.9rem !important; font-weight:600 !important; text-transform:uppercase;
  letter-spacing:.05em; }
.day-head { border-bottom:1px solid var(--rule); margin-top:14px; }
.day-head b { color:var(--cyan) !important; font-size:.82rem !important; text-transform:uppercase; letter-spacing:.04em; }
.stApp hr { border-color:var(--rule) !important; }
.stApp a { color:var(--pine); }

/* quote of the day: one dim line */
.quote { margin:.1rem 0 .7rem; max-width:none; }
.quote .q { font-size:.82rem; color:var(--muted); }
.quote .q::before, .quote .q::after { color:var(--pine); }
.quote .by { font-size:.72rem; }

/* filings: dense rows, category as a boxed tag */
.fl-row { padding:7px 0 1px 12px !important; gap:12px !important; grid-template-columns:52px 1fr auto; }
.fl-row:hover { background:#0B0F11; }
.fl-date { font-size:.76rem; color:var(--muted); }
.fl-co { font-size:.82rem !important; color:var(--pine); }
.fl-tk { color:var(--muted); }
.fl-title { font-size:.88rem !important; line-height:1.38 !important; color:var(--ink); }
.fl-orig { font-size:.76rem; }
.chip { border:1px solid currentColor !important; padding:0 5px !important; font-size:.64rem !important; font-weight:500 !important;
  text-transform:uppercase; letter-spacing:.03em; line-height:15px; display:inline-block; }
.fl-flag, .fl-mark { font-size:.7rem !important; text-transform:uppercase; }
.fl-co .logo, .logo { border-radius:0 !important; }
div[class*="st-key-flag-"] button { border-radius:0 !important; min-height:22px !important; height:22px !important; }
div[class*="st-key-flag-"] button p { font-size:.7rem !important; }
.news { padding:6px 0; } .news a { font-size:.85rem; font-weight:400; color:var(--ink); }
.news-meta { color:var(--cyan); font-size:.72rem; }

/* figures: a strip of boxes joined by hairlines */
.stat-grid, .dash, .qv { display:grid !important; grid-template-columns:repeat(auto-fit, minmax(140px, 1fr)); gap:1px !important;
  background:var(--rule); border:1px solid var(--rule) !important; padding:0 !important; margin:4px 0 12px !important; }
.stat-grid .stat, .dash .stat, .qv .stat { background:var(--card); border:none !important; margin:0 !important;
  padding:6px 10px !important; }
.stat .k, .ret .lbl { color:var(--muted); font-size:.7rem !important; text-transform:uppercase; letter-spacing:.03em; font-weight:400; }
.stat .v { font-size:1.02rem !important; color:#fff; font-weight:500 !important; }
.ret { border-radius:0 !important; background:var(--card); }
.mv.up, .up { color:var(--up); } .mv.down, .down { color:var(--down); }

/* panels */
.ret, .alloc, .perf, .chart, .fin, .heat, .brief-box, .event, .empty, .body-en {
  border-radius:0 !important; border-color:var(--rule) !important; background:var(--card); }
.summary, .answer { background:var(--card); border-left-color:var(--pine); }
.stApp [data-testid="stVerticalBlockBorderWrapper"], .stApp div[data-testid="stVerticalBlock"][class*="st-key-"][style*="border"] {
  border-radius:0 !important; }
.stApp [data-testid="stExpander"] details { border-radius:0 !important; border-color:var(--rule) !important; background:var(--card); }
.stApp [data-testid="stExpander"] summary p { font-size:.84rem; }
.tbl { font-size:.82rem; }
.tbl th { color:var(--cyan) !important; font-weight:500; font-size:.76rem; padding:4px 8px; }
.tbl td { padding:4px 8px; border-bottom-color:#111517; }
.tbl tr:hover td { background:#0B0F11; }
.grp { border-radius:0 !important; font-size:.66rem; }
.grp.theme { color:var(--cyan); border-color:var(--cyan); }
.expo .bar { border-radius:0; background:var(--cyan); } .expo .bar-bg { border-radius:0; }
.cal-ev { border-radius:0; } .cal-day.today { background:#1A1405; }
.spark polyline { stroke-width:1.2; }

/* widgets */
.stApp button[kind], .stApp [data-testid="stBaseButton-secondary"], .stApp [data-testid="stBaseButton-primary"],
.stApp [data-testid="stDownloadButton"] button, .stApp [data-testid="stFormSubmitButton"] button { border-radius:0 !important; }
.stApp [data-testid="stBaseButton-secondary"], .stApp [data-testid="stDownloadButton"] button {
  background:transparent !important; border:1px solid var(--rule-strong) !important; color:var(--ink) !important; }
.stApp [data-testid="stBaseButton-secondary"]:hover, .stApp [data-testid="stDownloadButton"] button:hover {
  border-color:var(--pine) !important; color:var(--pine) !important; }
.stApp [data-testid="stBaseButton-primary"], .stApp [data-testid="stFormSubmitButton"] button[kind="primary"] {
  background:var(--pine) !important; border-color:var(--pine) !important; color:#000 !important; }
.stApp [data-testid="stBaseButton-primary"] p { color:#000 !important; font-weight:600; }
.stApp [data-testid="stBaseButton-secondary"] p, .stApp button p { font-size:.82rem; }
.stApp [data-baseweb="input"], .stApp [data-baseweb="select"] > div, .stApp [data-baseweb="textarea"],
.stApp [data-testid="stNumberInputContainer"] { border-radius:0 !important; background:var(--card) !important; }
.stApp [data-baseweb="input"]:focus-within, .stApp [data-baseweb="select"] > div:focus-within { border-color:var(--pine) !important; }
.stApp label p, .stApp [data-testid="stWidgetLabel"] p { color:var(--muted) !important; font-size:.74rem !important;
  text-transform:uppercase; letter-spacing:.03em; }
.stApp [data-testid="stCaptionContainer"], .stApp [data-testid="stCaptionContainer"] p { color:var(--muted) !important; font-size:.74rem !important; }
.stApp [data-testid="stButtonGroup"] button, .stApp [data-testid="stPills"] button { border-radius:0 !important; }
.stApp [data-testid="stButtonGroup"] button[aria-checked="true"], .stApp [data-testid="stButtonGroup"] button[kind$="Active"] {
  background:var(--pine) !important; border-color:var(--pine) !important; color:#000 !important; }
.stApp [data-testid="stButtonGroup"] button[aria-checked="true"] p, .stApp [data-testid="stButtonGroup"] button[kind$="Active"] p {
  color:#000 !important; }
.stApp [data-baseweb="tab-list"] { gap:0 !important; border-bottom:1px solid var(--rule); }
.stApp [data-baseweb="tab"] { padding:4px 14px !important; border-right:1px solid var(--rule); }
.stApp [data-baseweb="tab"] p { font-size:.8rem !important; text-transform:uppercase; letter-spacing:.03em; color:var(--muted); }
.stApp [data-baseweb="tab"][aria-selected="true"] { background:#1A1405; }
.stApp [data-baseweb="tab"][aria-selected="true"] p { color:var(--pine) !important; }
.stApp [data-baseweb="tab-highlight"] { background:var(--pine) !important; }
.stApp [data-testid="stMetric"] { background:var(--card); border:1px solid var(--rule); padding:6px 10px; }
.stApp [data-testid="stMetricLabel"] p { color:var(--muted) !important; font-size:.7rem !important; text-transform:uppercase; }
.stApp [data-testid="stMetricValue"] { color:#fff; font-size:1.15rem !important; }
.stApp [data-testid="stAlert"] { border-radius:0 !important; }
.stApp [data-testid="stPopoverBody"], .stApp [data-baseweb="popover"] > div { border-radius:0 !important; background:#07090A !important;
  border:1px solid var(--rule-strong) !important; }
.stApp [data-testid="stToast"] { border-radius:0 !important; border:1px solid var(--pine); }
.stApp [data-testid="stDataFrame"], .stApp [data-testid="stTable"] { font-size:.8rem; }
.st-key-bottomnav a { border-radius:0 !important; }
*::-webkit-scrollbar { width:9px; height:9px; } *::-webkit-scrollbar-track { background:#000; }
*::-webkit-scrollbar-thumb { background:#22282B; } *::-webkit-scrollbar-thumb:hover { background:#384045; }

/* Today: three panes (watchlist + insiders | filings | events + headlines) */
.mon { width:100%; border-collapse:collapse; font-size:.8rem; }
.mon th { color:var(--cyan); font-weight:500; text-align:right; padding:2px 5px; border-bottom:1px solid var(--rule);
  white-space:nowrap; font-size:.74rem; }
.mon td { padding:3px 5px; text-align:right; white-space:nowrap; border-bottom:1px solid #111517; }
.mon th.l, .mon td.l { text-align:left; } .mon tr:hover td { background:#0B0F11; }
.mon td.tk { color:var(--pine); } .mon td.dim { color:var(--muted); }
.mon-wrap { overflow-x:auto; }
/* links you've opened before turn a muted violet */
.nf a:visited, .news a:visited, .pi a:visited, .bk-item a:visited, .ss-row a:visited, .fl-title a:visited,
.stApp .stMarkdown a:not(.co-link):not(.nf-co):visited { color:#A99BD8 !important; }
.co-link { color:inherit; text-decoration:none; } .co-link:hover { color:var(--pine); text-decoration:underline; }
.co-link.tk { color:var(--muted); } .co-link.tk:hover { color:var(--pine); }
.nf-sec { font-size:.66rem; color:var(--muted); border:1px dashed var(--rule-strong); padding:0 4px; }
/* watched page items */
.pi-type { color:var(--cyan); font-size:.74rem; text-transform:uppercase; letter-spacing:.05em; margin:12px 0 2px;
  border-bottom:1px solid var(--rule); padding-bottom:3px; } .pi-type span { color:var(--muted); }
.pi { display:grid; grid-template-columns:86px 1fr; gap:10px; padding:5px 0; border-bottom:1px solid #111517; }
.pi-d { color:var(--muted); font-size:.74rem; padding-top:2px; }
.pi a { color:var(--ink); font-size:.86rem; text-decoration:none; } .pi a:hover { color:var(--pine); }
.pi-s { color:var(--muted); font-size:.78rem; margin-top:2px; line-height:1.45; }
.pi-more summary { color:var(--cyan); font-size:.72rem; cursor:pointer; margin-top:3px; }
.pi-more div { font-size:.8rem; line-height:1.5; color:var(--body-en); margin-top:4px; max-height:320px; overflow:auto;
  white-space:pre-wrap; }
/* results card */
.rc { border:1px solid var(--rule); background:var(--card); padding:12px 14px; }
.rc-top { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:6px; }
.rc-pill { font-size:.72rem; border:1px solid var(--rule-strong); padding:1px 8px; color:var(--muted); }
.rc-pill.a { border-color:var(--pine); color:var(--pine); }
.rc-h { font-size:1.15rem; color:#fff; font-weight:600; margin:2px 0; }
.rc-sub { color:var(--muted); font-size:.8rem; margin-bottom:8px; }
.rc-grid3 { display:grid; grid-template-columns:1.25fr 1fr 1fr; gap:8px; }
.rc-grid2 { display:grid; grid-template-columns:1.2fr 1fr; gap:8px; margin-top:8px; }
.rc-grid2:empty { display:none; }
.rc-box { border:1px solid var(--rule); padding:8px 10px; background:#050708; min-width:0; }
.rc-t { color:var(--pine); font-size:.78rem; font-weight:600; text-transform:uppercase; letter-spacing:.04em;
  border-bottom:1px solid var(--rule); padding-bottom:4px; margin-bottom:4px; }
.rc table { width:100%; border-collapse:collapse; font-size:.8rem; }
.rc th { color:var(--cyan); font-weight:500; text-align:right; padding:3px 5px; font-size:.72rem; }
.rc td { text-align:right; padding:3px 5px; border-bottom:1px solid #111517; white-space:nowrap; }
.rc th.l, .rc td.l { text-align:left; white-space:normal; } .rc td.ind { padding-left:16px; color:var(--body-en); }
.rc td.dim { color:var(--muted); } .rc .up { color:var(--up); } .rc .down { color:var(--down); }
.rc .chg { font-size:.72rem; }
.rc-big { font-size:1.6rem; font-weight:600; margin:4px 0 0; } .rc-big.up { color:var(--up); } .rc-big.down { color:var(--down); }
.rc-n { color:var(--muted); font-size:.76rem; margin-top:6px; line-height:1.45; }
.rc ul { margin:2px 0 0 16px; padding:0; font-size:.8rem; } .rc li { margin:3px 0; line-height:1.4; } .rc li b { color:var(--ink); }
.rc-warn { margin-top:8px; border:1px solid #5a4a12; background:#1A1405; padding:6px 8px; font-size:.76rem; color:#FFD24D; }
.rc-foot { color:var(--muted); font-size:.7rem; margin-top:8px; } .rc-foot a { color:var(--cyan); }
@media (max-width:1000px) { .rc-grid3, .rc-grid2 { grid-template-columns:1fr; } }
/* journal timeline */
.st-key-j-timeline { border-left:2px solid var(--rule-strong); padding-left:14px !important; }
.tl-day { color:var(--cyan); font-size:.78rem; text-transform:uppercase; letter-spacing:.05em; margin:10px 0 2px -2px; }
div[class*="st-key-tl-item-"] { position:relative; }
.tl-dot { position:absolute; left:-21px; top:12px; width:10px; height:10px; border-radius:50%; border:2px solid #000; }
.tl-trend { font-size:.8rem; padding:4px 0; border-bottom:1px solid #111517; }
.tl-trend b { color:var(--pine); margin-right:8px; } .tl-trend .dim { color:var(--muted); font-size:.72rem; }
/* news stream */
.nf { padding:7px 0; border-bottom:1px solid #111517; }
.nf-top { display:flex; flex-wrap:wrap; align-items:center; gap:6px; margin-bottom:2px; }
.nf-kind { font-size:.62rem; border:1px solid; padding:0 4px; text-transform:uppercase; letter-spacing:.03em; line-height:14px; }
.nf-co { color:var(--pine) !important; font-size:.74rem; text-decoration:none; } .nf-co:hover { text-decoration:underline; }
.nf-meta { color:var(--muted); font-size:.72rem; }
.nf-when { color:var(--muted); font-size:.72rem; margin-left:auto; white-space:nowrap; } .nf-when b { color:var(--ink); font-weight:500; }
.nf a { color:var(--ink); font-size:.86rem; text-decoration:none; line-height:1.4; } .nf a:hover { color:var(--pine); }
/* company links in Today's headlines */
.co-links { display:flex; flex-wrap:wrap; gap:6px; margin:4px 0 8px; }
.co-links a { font-size:.74rem; color:var(--cyan) !important; text-decoration:none; border:1px solid var(--rule-strong);
  padding:2px 7px; } .co-links a:hover { border-color:var(--pine); color:var(--pine) !important; }
/* bank reports */
.bk { background:var(--card); border:1px solid var(--rule); padding:8px 10px; margin-bottom:8px; min-height:210px;
  display:flex; flex-direction:column; }
.bk-h { display:flex; justify-content:space-between; border-bottom:1px solid var(--rule); padding-bottom:4px; margin-bottom:6px; }
.bk-h b { color:var(--pine); font-weight:600; } .bk-h span { color:var(--muted); font-size:.7rem; }
.bk-item { display:flex; gap:10px; justify-content:space-between; padding:3px 0; border-bottom:1px solid #111517; font-size:.8rem; }
.bk-item a { color:var(--ink); text-decoration:none; } .bk-item a:hover { color:var(--pine); }
.bk-item span { color:var(--muted); white-space:nowrap; font-size:.72rem; }
.bk-none { color:var(--muted); font-size:.78rem; flex:1; }
.bk-open { margin-top:auto; padding-top:6px; font-size:.76rem; color:var(--cyan) !important; text-decoration:none; }
/* substack */
.ss-row { display:grid; grid-template-columns:62px 1fr; gap:12px; padding:7px 0; border-bottom:1px solid #111517; }
.ss-row .d { color:var(--muted); font-size:.76rem; }
.ss-row a { color:var(--ink); font-size:.9rem; text-decoration:none; } .ss-row a:hover { color:var(--pine); }
.ss-row .pub { color:var(--cyan); font-size:.74rem; margin-top:2px; }
.ss-row .sum { color:var(--muted); font-size:.78rem; margin-top:2px; }
.ss-row .about { color:var(--pine); font-size:.7rem; border:1px solid var(--pine); padding:0 4px; margin-left:6px; }
/* portfolio chart: point at a date to read the returns */
.perf-plot { position:relative; }
.perf .hov { position:absolute; inset:0; }
.perf .hs { position:absolute; top:0; bottom:0; }
.perf .hs > * { display:none; }
.perf .hs:hover > * { display:block; }
.perf .hl { position:absolute; top:0; bottom:0; width:1px; background:var(--rule-strong); pointer-events:none; }
.perf .pd { position:absolute; width:7px; height:7px; margin:-3.5px 0 0 -3.5px; background:var(--pine); border-radius:50%; pointer-events:none; }
.perf .tip { position:absolute; top:2px; z-index:5; white-space:nowrap; pointer-events:none; background:#07090A;
  border:1px solid var(--rule-strong); padding:4px 8px; font-size:.74rem; line-height:1.45; }
.perf .tip.l { margin-left:10px; } .perf .tip.r { transform:translateX(-100%); margin-left:-10px; }
.perf .tip span { display:block; } .perf .tip .d { color:var(--muted); } .perf .tip .b { color:var(--muted); }
.perf .tip .p { color:var(--ink); } .perf .tip .p.up { color:var(--up); } .perf .tip .p.down { color:var(--down); }
.mon .nm { max-width:110px; overflow:hidden; text-overflow:ellipsis; display:inline-block; vertical-align:bottom; }
.mon a.op { color:var(--pine); text-decoration:none; cursor:pointer; } .mon a.op:hover { text-decoration:underline; }
.mon .buy { color:var(--up); } .mon .sell { color:var(--down); }
.pane-h { display:flex; justify-content:space-between; color:var(--pine); font-weight:600; font-size:.8rem;
  text-transform:uppercase; letter-spacing:.05em; border-bottom:1px solid var(--rule); padding:2px 0 4px; margin:2px 0 4px; }
.pane-h span { color:var(--muted); font-weight:400; text-transform:none; letter-spacing:0; }
.st-key-today-left, .st-key-today-mid, .st-key-today-right { background:var(--card); border:1px solid var(--rule); padding:6px 10px; }

@media (max-width:640px) {
  [data-testid="stMainBlockContainer"], .block-container { padding:.3rem .6rem 6.5rem !important; }
  .st-key-vt-bar { margin:0 -.6rem .5rem; padding:0 .6rem; }
  .vt-status { bottom:calc(56px + env(safe-area-inset-bottom)); font-size:.66rem; gap:12px; }
  .vt-status .r { display:none; }
  .st-key-bottomnav { background:#050607 !important; border-top:1px solid var(--rule) !important; }
}
"""

_THEME_JS = """<script>
(function () {
  if (window.__vfTheme) { window.__vfTheme(); return; }
  function lum(c) { var m = (c || "").match(/\\d+(\\.\\d+)?/g); if (!m || m.length < 3) return null;
    if (m.length > 3 && parseFloat(m[3]) === 0) return null;
    return 0.299 * m[0] + 0.587 * m[1] + 0.114 * m[2]; }
  function check() {
    var app = document.querySelector(".stApp") || document.body; if (!app) return;
    var l = lum(getComputedStyle(app).backgroundColor); if (l === null) return;
    var mode = l < 128 ? "dark" : "light";
    if (document.documentElement.getAttribute("data-vf") !== mode) document.documentElement.setAttribute("data-vf", mode);
  }
  window.__vfTheme = check; check(); setInterval(check, 800);
})();
</script>"""


def inject_css() -> None:
    st.markdown(css(), unsafe_allow_html=True)
    if st.session_state.get("_vf_theme_js"):      # the script keeps running in the page once added
        return
    try:
        st.html(_THEME_JS, unsafe_allow_javascript=True)
        st.session_state["_vf_theme_js"] = True
    except Exception:
        pass


def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def html_block(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def page_header(title: str, subtitle: str = "") -> None:
    sub = f'<p class="page-sub">{esc(subtitle)}</p>' if subtitle else ""
    html_block(f'<h1 class="page-title">{esc(title)}</h1>{sub}')


def short_date(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"


def long_date(d: date) -> str:
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B %Y')}"


def relative_time(dt: datetime | None) -> str:
    if dt is None:
        return ""
    delta = utcnow() - as_utc(dt)
    if delta < timedelta(minutes=1):
        return "just now"
    if delta < timedelta(hours=1):
        return f"{int(delta.total_seconds() // 60)} min ago"
    if delta < timedelta(days=1):
        return f"{int(delta.total_seconds() // 3600)} h ago"
    return short_date(as_utc(dt).astimezone(ZoneInfo("Asia/Seoul")).date())


@st.cache_data(ttl=900, show_spinner=False, max_entries=300)
def _logo_urls() -> dict:
    try:
        from services.logos import all_logos
        found = all_logos()
    except Exception:
        return {}
    by_ticker = {}
    for (m, t), url in found.items():
        by_ticker.setdefault(t, url)
    return {"pair": found, "ticker": by_ticker}


def logo_html(name: str, ticker: str, large: bool = False, market: str | None = None) -> str:
    """Company logo where one is known, over a letter tile (initials on a colour picked from the ticker).
    If the image fails to load, the letter tile underneath shows instead."""
    words = [w for w in (name or ticker or "?").replace("-", " ").split() if w[:1].isalnum()]
    initials = "".join(w[0] for w in words[:2]).upper() or (ticker or "?")[:2].upper()
    colour = LOGO_COLOURS[int(hashlib.md5((ticker or name or "").encode()).hexdigest(), 16) % len(LOGO_COLOURS)]
    urls = _logo_urls()
    url = (urls.get("pair", {}).get((market, ticker)) if market else None) or urls.get("ticker", {}).get(ticker)
    img = f'<img src="{esc(url)}" alt="" loading="lazy" referrerpolicy="no-referrer">' if url else ""
    return (f'<span class="logo{" lg" if large else ""}{" has-img" if url else ""}" style="background:{colour}" '
            f'aria-hidden="true">{esc(initials)}{img}</span>')


def chip_html(key: str) -> str:
    from services.classify import label
    return f'<span class="chip c-{esc(key)}">{esc(label(key))}</span>'


def summary_html(text: str) -> str:
    items = [ln.strip().lstrip("-*• ").strip() for ln in (text or "").splitlines() if ln.strip()]
    items = [i.replace("**", "") for i in items if i]
    return '<div class="summary"><ul>' + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul></div>"


def co_href(market: str, ticker: str) -> str:
    """Address of a company's page in this app (opens it directly, also from a new tab)."""
    from urllib.parse import quote
    return f"/company?m={quote(market or '')}&t={quote(ticker or '')}"


def co_link(market: str, ticker: str, text: str, cls: str = "co-link") -> str:
    """Company name or ticker as a link to its page."""
    return (f'<a class="{cls}" href="{co_href(market, ticker)}" target="_self" title="Open the company page">'
            f'{esc(text)}</a>')


def ticker_links(df, market_col: str = "Market", ticker_col: str = "Ticker"):
    """Turn a table's ticker column into links to the company pages (show with ticker_column())."""
    if df is None or df.empty or ticker_col not in df or market_col not in df:
        return df
    df = df.copy()
    df[ticker_col] = [co_href(m, t) for m, t in zip(df[market_col], df[ticker_col])]
    return df


def ticker_column(label: str = "Ticker"):
    import streamlit as st
    return st.column_config.LinkColumn(label, display_text=r"t=([^&]+)$", help="Opens the company page")


def filing_row_html(f: dict, show_company: bool = True, is_new: bool = False, country: str = "",
                    category: str = "other", move: str = "", starred: bool = False, important: bool = False,
                    mark: str | None = None, notes: int = 0, show_date: bool = True) -> str:
    dot = '<span class="fl-new" title="Added in the last 2 hours"></span>' if is_new else ""
    star = '<span class="fl-star" title="You marked this Important">★</span>' if starred else ""
    where = f'<span class="fl-tk">{esc(country)}</span>' if country else ""
    company = (f'<div class="fl-co">{dot}{star}{logo_html(f["company_name"], f["ticker"], market=f.get("market"))}'
               f'{co_link(f.get("market"), f["ticker"], f["company_name"])}'
               f'<span class="fl-tk">{co_link(f.get("market"), f["ticker"], f["ticker"], "co-link tk")}</span>{where}</div>'
               if show_company else "")
    lead = "" if show_company else dot + star
    flag = '<span class="fl-flag">Price sensitive</span>' if f.get("price_sensitive") else ""
    if important:
        flag += '<span class="fl-flag imp" title="Likely to matter, by type and size of the filing">High impact</span>'
    if mark == "keep":
        flag += '<span class="fl-mark keep" title="Kept: never deleted">Keep</span>'
    elif mark == "read_once":
        flag += '<span class="fl-mark once" title="Deleted when an admin frees up space">Read once</span>'
    if notes:
        flag += f'<span class="fl-mark note" title="Your journal notes on this filing">✎ {notes}</span>'
    orig = ""
    if f.get("title_local") and f["title_local"] != f.get("title_en"):
        orig = f'<div class="fl-orig ko">{esc(f["title_local"])}</div>'
    date_cell = f'<div class="fl-date">{short_date(f["filed_date"])}</div>' if show_date else ""
    return (f'<div class="fl-row c-{esc(category)}{"" if show_date else " nodate"}">{date_cell}'
            f'<div>{company}<div class="fl-title">{lead}{esc(f["title_en"])}{chip_html(category)}{flag}</div>{orig}</div>'
            f'<div class="fl-side"><span class="fl-link"><a href="{esc(f["url"])}" target="_blank" '
            f'rel="noopener noreferrer">Original</a></span>{move}</div></div>')


def news_html(items: list[dict]) -> str:
    out = []
    for n in items:
        orig = f'<div class="news-orig ko">{esc(n["title_local"])}</div>' if n.get("title_local") else ""
        meta = "".join(f"<span>{esc(x)}</span>" for x in (n.get("source"), relative_time(n.get("published"))) if x)
        out.append(f'<div class="news"><a href="{esc(n["link"])}" target="_blank" rel="noopener noreferrer">'
                   f'{esc(n["title"])}</a>{orig}<div class="news-meta">{meta}</div></div>')
    return "".join(out)


def day_heading(d: date, count: int) -> None:
    """A day in a list of filings: 'Friday 30 October' and how many filings."""
    today = date.today()
    name = "Today" if d == today else "Yesterday" if d == today - timedelta(days=1) else f"{d:%A} {d.day} {d:%B}"
    html_block(f'<div class="day-head"><b>{esc(name)}</b><span>{count} filing{"s" if count != 1 else ""}</span></div>')
