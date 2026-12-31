"""One Root brand look, shared by every page.

Source: OneRoot Brand Style Guide. Call apply() once per page, right
after st.set_page_config. Colours and fonts Streamlit can set itself
live in .streamlit/config.toml; this file holds only what it cannot.

  Colours  Sunset #FF7F00, Deccan Black #212721, White. Text on Sunset
           is Deccan Black: white on Sunset is too faint to read at
           button size (2.5:1 against 6:1).
  Fonts    Gelica, IvyPresto Display and Neue Haas Grotesk are paid
           fonts we have no web files for. They are named first, so
           they win wherever installed; Fraunces, Playfair Display and
           Inter are the free stand-ins.
  Frame    The notched corner is the guide's: a square cut from each
           corner, refilled with two squares a third its size. The
           guide asks for few frames, so each page has at most one.

Map layers, crop legends and red/amber/green status keep their own
colours: they carry meaning.
"""

import base64
from functools import lru_cache

import streamlit as st

from config import FAVICON_PATH, LEAF_SVG_PATH, LOGO_SVG_PATH

SUNSET = "#FF7F00"
DECCAN_BLACK = "#212721"
WHITE = "#FFFFFF"


def _notched_frame(u="var(--notch)"):
    """clip-path polygon of the brand frame; u is a third of the
    corner square."""
    def near(n):
        return f"calc({n}*{u})" if n else "0px"

    def far(n):
        return f"calc(100% - {n}*{u})" if n else "100%"

    corner = [(0, 3), (2, 3), (2, 2), (1, 2), (1, 1), (2, 1), (2, 2),
              (3, 2), (3, 0)]
    back = corner[::-1]
    pts = ([(near(x), near(y)) for x, y in corner]
           + [(far(x), near(y)) for x, y in back]
           + [(far(x), far(y)) for x, y in corner]
           + [(near(x), far(y)) for x, y in back])
    return "polygon(" + ",".join(f"{x} {y}" for x, y in pts) + ")"


@lru_cache(maxsize=1)
def _leaf_uri():
    svg = LEAF_SVG_PATH.read_text(encoding="utf-8")
    return ("data:image/svg+xml;base64,"
            + base64.b64encode(svg.encode()).decode())


_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Playfair+Display:ital@1&display=swap');

:root{
  --sunset:#FF7F00; --ink:#212721; --muted:#5C635C;
  --surface:#FFFFFF; --soft:#F2F2F2; --cream:#FFFBE8; --line:#DEDFDC;
  --notch:8px;
  --head:'Gelica','Fraunces',Georgia,serif;
  --accent:'IvyPresto Display','Playfair Display',Georgia,serif;
}

h1,h2,h3,h4{ font-family:var(--head) !important; color:var(--ink);
  font-weight:500 !important; letter-spacing:-.01em; }
header[data-testid="stHeader"]{ background:transparent; }

/* ---------- Framed header: one per page ---------- */
.or-frame{ position:relative; overflow:hidden; color:#fff;
  background:var(--ink); clip-path:FRAME;
  padding:30px 40px; margin:2px 0 10px; }
.or-frame::after{ content:""; position:absolute; right:6%; top:12%;
  width:150px; height:76%; opacity:.14; filter:brightness(0) invert(1);
  background:url("LEAF") center/contain no-repeat; }
.or-frame > *{ position:relative; z-index:1; }
.or-title{ font-family:var(--head); font-size:2.7rem; font-weight:400;
  line-height:1.05; letter-spacing:-.02em; }
.or-title em{ font-family:var(--accent); font-style:italic;
  color:var(--sunset); }
.or-sub{ margin-top:10px; font-size:.95rem; line-height:1.4; }

.or-note{ font-size:.85rem; line-height:1.45; color:var(--ink);
  background:var(--cream); border-left:3px solid var(--sunset);
  padding:10px 14px; margin:8px 0 4px; }

/* ---------- Metric cards ---------- */
div[data-testid="stMetric"]{ background:var(--surface);
  border:1px solid var(--line); border-top:3px solid var(--sunset);
  padding:12px 16px; }
div[data-testid="stMetricLabel"] p{ color:var(--muted); font-weight:500;
  font-size:.82rem; }
div[data-testid="stMetricValue"]{ color:var(--ink);
  font-family:var(--head); font-weight:500; }

/* ---------- Tabs ---------- */
button[data-baseweb="tab"], button[data-testid="stTab"]{
  color:var(--muted); font-weight:500; }
button[data-baseweb="tab"][aria-selected="true"],
button[data-testid="stTab"][aria-selected="true"]{ color:var(--ink); }

/* ---------- Buttons: Deccan Black on Sunset ---------- */
button[data-testid^="stBaseButton-primary"]{
  background:var(--sunset); border-color:var(--sunset); }
button[data-testid^="stBaseButton-primary"],
button[data-testid^="stBaseButton-primary"] p{
  color:var(--ink) !important; font-weight:600; }
button[data-testid^="stBaseButton-primary"]:hover{
  background:#FF9429; border-color:#FF9429; }
button[data-testid^="stBaseButton-secondary"]:hover{
  border-color:var(--sunset); color:var(--ink); }

/* ---------- Sidebar ---------- */
section[data-testid="stSidebar"]{ border-right:1px solid var(--line); }
section[data-testid="stSidebar"] h1,section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3{ font-size:1.1rem; padding:0 0 0 9px;
  margin:.3rem 0 .5rem;
  border-left:3px solid var(--sunset); }

/* Keep the sidebar open/close arrows visible while scrolling
   (especially on phones, where the header otherwise scrolls away). */
div[data-testid="stSidebarCollapsedControl"],
div[data-testid="collapsedControl"]{
  position:fixed !important; top:10px; left:10px; z-index:9990;
  background:rgba(255,255,255,.95); padding:2px 4px;
  box-shadow:0 2px 10px rgba(33,39,33,.25);
}
section[data-testid="stSidebar"] div[data-testid="stSidebarHeader"]{
  position:sticky; top:0; z-index:999; background:var(--soft);
}

hr{ border-color:var(--line); }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p{
  color:var(--muted); opacity:1; }

@media (max-width:640px){
  :root{ --notch:5px; }
  .or-frame{ padding:22px 24px; }
  .or-frame::after{ width:90px; right:7%; }
  .or-title{ font-size:2rem; }
  .or-sub{ font-size:.85rem; }
  div[data-testid="stMetricValue"]{ font-size:1.35rem; }
}
</style>
"""


def apply():
    """Fonts, colours and wordmark for the page being drawn."""
    st.markdown(_CSS.replace("FRAME", _notched_frame())
                .replace("LEAF", _leaf_uri()), unsafe_allow_html=True)
    # The leaf shows only while the sidebar is shut; the guide does not
    # allow it next to the wordmark.
    st.logo(str(LOGO_SVG_PATH), size="large", icon_image=str(FAVICON_PATH))


def pin():
    """Map pin in Sunset. Drawn here because the default Leaflet pin
    loads from a wrong address under streamlit-folium and shows as a
    broken image. One per marker: folium icons cannot be shared."""
    import folium
    return folium.DivIcon(
        icon_size=(28, 38), icon_anchor=(14, 37), class_name="or-pin",
        html=f"<svg width='28' height='38' viewBox='0 0 28 38'>"
             f"<path d='M14 1C6.8 1 1 6.8 1 14c0 9.5 13 23 13 23s13-13.5 "
             f"13-23C27 6.8 21.2 1 14 1z' fill='{SUNSET}' "
             f"stroke='{WHITE}' stroke-width='2'/>"
             f"<circle cx='14' cy='14' r='4.5' fill='{WHITE}'/></svg>")


def frame(title, accent, sub):
    """The page's framed header. `accent` is the one highlighted word."""
    st.markdown(
        f"<div class='or-frame'><div class='or-title'>{title} "
        f"<em>{accent}</em></div><div class='or-sub'>{sub}</div></div>",
        unsafe_allow_html=True)
