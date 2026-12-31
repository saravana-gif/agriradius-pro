"""Survey numbers: tap the land, or search village + number.

survey_page() is a light page for the field. The main map reuses
add_land(), new_tap(), look_up() and details(), so the land can be seen
together with the other layers.
"""

import json

import pandas as pd
import streamlit as st

from core import survey_numbers as sn
from ui import brand

START = (11.9261, 76.9437)          # Chamarajanagar town
MAX_LABELS = 700
THALAVADI = "Thalavadi (Tamil Nadu)"
POPUP_HISSAS = 5


def _officer():
    return (st.session_state.get("user") or {}).get("email", "")


@st.cache_data(show_spinner="Loading the village list...", ttl=86400,
               max_entries=4)
def _villages(district):
    from gis import admin_areas
    name = admin_areas.find_district("karnataka", district)
    g = admin_areas.district_villages("karnataka", name) if name else None
    # vilcode11 equals the LGD code for every Karnataka village, and is
    # the one the shared loader keeps.
    if g is None or "vilcode11" not in g.columns:
        return []
    d = pd.DataFrame({"name": g["vilname11"].astype(str),
                      "taluk": g["sdtname"].astype(str).str.title(),
                      "lgd": pd.to_numeric(g["vilcode11"],
                                           errors="coerce").fillna(0)
                      .astype(int)})
    d = d[d.lgd > 0].drop_duplicates("lgd").sort_values(["taluk", "name"])
    return d.to_dict("records")


def _select(s):
    from shapely.geometry import shape
    p = shape(s["outline"]).representative_point()
    st.session_state.sv_pick = s
    st.session_state.sv_tn = None
    st.session_state.sv_center = (p.y, p.x)
    st.session_state.sv_zoom = 17
    st.session_state.sv_point = None


def selection():
    """The place last chosen on either map, or None."""
    return (st.session_state.get("sv_point")
            or st.session_state.get("sv_center"))


def look_up(lat, lon):
    """Point -> survey number (Karnataka) or village only (elsewhere)."""
    try:
        with st.spinner("Finding the survey number..."):
            _select(sn.at_point(lat, lon))
        st.session_state.sv_point = (lat, lon)
        st.session_state.sv_pending = st.session_state.sv_note = None
        return
    except sn.SurveyError as e:
        err = e
    st.session_state.sv_pending = None
    st.session_state.sv_pick = None
    st.session_state.sv_tn = None
    st.session_state.sv_point = None
    st.session_state.sv_center = (lat, lon)
    st.session_state.sv_zoom = 16
    if isinstance(err, sn.OutsideKarnataka) and _in_tamil_nadu(lat, lon):
        st.session_state.sv_tn = {"lat": lat, "lon": lon,
                                  "village": _near_village(lat, lon)}
        st.session_state.sv_note = None
    else:
        st.session_state.sv_msg = st.session_state.sv_note = str(err)


def _in_tamil_nadu(lat, lon):
    """Not proof, only the best guess: apart from Thalavadi, the bundled
    Tamil Nadu village file has no Erode district."""
    from gis.boundary_loader import STATE_BBOXES
    from gis.spatial import village_at_point
    b = STATE_BBOXES["tamilnadu"]
    if not (b[0] <= lon <= b[2] and b[1] <= lat <= b[3]):
        return False
    state = (village_at_point(lat, lon) or {}).get("State", "")
    return not state or "tamil" in state.lower()


@st.cache_data(ttl=3600, show_spinner=False)
def _tn_villages():
    """Tamil Nadu rows of the Villages sheet, active or not: `active`
    only decides who gets alerts, and here we just want the name."""
    from core import sheets, watched_villages as wv
    raw = sheets.read_existing(wv.SHEET_TAB) if sheets.is_enabled() \
        else None
    if raw is None:
        return []
    raw = raw.rename(columns=lambda c: str(c).strip().lower())
    df = wv.normalise(raw.drop(columns=["active"], errors="ignore"))
    return df[df.state.str.contains("tamil", case=False)].to_dict("records")


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _thalavadi_villages():
    """Thalavadi villages from the bundled boundaries: name -> point."""
    from gis.admin_areas import district_villages
    try:
        d = district_villages("tamilnadu", "Erode")
    except Exception:
        return {}
    if d is None:
        return {}
    p = d.geometry.representative_point()
    return {n: {"lat": y, "lon": x}
            for n, y, x in zip(d["vilname11"], p.y, p.x)}


def _near_village(lat, lon):
    """The village on the map here, else the closest listed one in 3 km."""
    try:
        from gis.spatial import village_at_point
        name = (village_at_point(lat, lon) or {}).get("Village")
        if name:
            return str(name)
        from core import field_reports as fr
        d, v = fr.nearest(_tn_villages(), lat, lon)[0]
        return v["village"] if d <= 3 else ""
    except Exception:
        return ""                   # only a suggestion; staff can type it


def _gps():
    if st.button("📍 Use my location", width="stretch"):
        st.session_state.sv_gps = True
    if not st.session_state.get("sv_gps"):
        return
    try:
        from streamlit_js_eval import get_geolocation
        loc = get_geolocation()
    except Exception:
        loc = None
    if loc and loc.get("coords"):
        st.session_state.sv_gps = False
        c = loc["coords"]
        look_up(c["latitude"], c["longitude"])
        st.rerun()
    st.caption("Waiting for the phone's location - allow it when asked.")


def _paste():
    """A Google Maps link or coordinates -> the same as a tap."""
    with st.form("sv_paste", border=False):
        c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
        text = c1.text_input("Google Maps link or coordinates",
                             placeholder="11.9261, 76.9437")
        go = c2.form_submit_button("Find", type="primary", width="stretch")
    if go:
        from core.location import parse_location
        hit = parse_location(text)
        if not hit:
            st.warning("No location found in that. Paste a Google Maps "
                       "link, or coordinates like 11.9261, 76.9437.")
            return
        look_up(*hit)
        st.rerun()


def _search():
    """Village + number search. Returns the opened village, if any."""
    c1, c2 = st.columns(2)
    district = c1.selectbox("Area", sn.DISTRICTS + [THALAVADI])
    if district == THALAVADI:
        tn = {**{v["village"]: v for v in _tn_villages()},
              **_thalavadi_villages()}
        name = c2.selectbox("Village", sorted(tn))
        if name and st.button("Go to village", width="stretch"):
            st.session_state.sv_pick = st.session_state.sv_tn = None
            st.session_state.sv_center = (tn[name]["lat"],
                                          tn[name]["lon"])
            st.session_state.sv_zoom = 16
            st.rerun()
        return
    rows = _villages(district)
    if not rows:
        _villages.clear()           # do not remember a failure all day
        st.warning("The village list could not be loaded.")
        return
    taluk = c2.selectbox("Taluk", sorted({r["taluk"] for r in rows}))
    by = {r["lgd"]: r["name"] for r in rows if r["taluk"] == taluk}
    with st.form("sv_search"):
        c1, c2 = st.columns([2, 1])
        lgd = c1.selectbox("Village", list(by), format_func=by.get)
        num = c2.text_input("Survey no.", placeholder="151")
        go = st.form_submit_button("🔍 Show on map", type="primary",
                                   width="stretch")
    if go:
        try:
            with st.spinner("Asking K-GIS..."):
                _select(sn.survey(sn.village_by_lgd(lgd), num))
            st.rerun()
        except sn.SurveyError as e:
            st.warning(str(e))


def _add_labels(m, features):
    """Survey numbers printed on the map once zoomed in enough."""
    import folium
    from shapely.geometry import shape

    for f in features[:MAX_LABELS]:
        p = shape(f["geometry"]).representative_point()
        no = f["properties"]["survey_no"]
        folium.Marker([p.y, p.x], icon=folium.DivIcon(
            icon_size=(40, 16), icon_anchor=(20, 8), class_name="sylab",
            html="<div style='text-align:center;font:700 14px sans-serif;"
                 "color:#fff;text-shadow:0 0 3px #000,0 0 3px #000;"
                 f"pointer-events:none'>{no}</div>")).add_to(m)


def watch(m):
    """The map's own part: a card the instant land is clicked, as Google
    Maps does, and no numbers or card when too far out to read them.
    The land itself comes from add_land, which can change without the
    map being rebuilt - a click during a rebuild would be lost."""
    from branca.element import MacroElement
    from jinja2 import Template
    macro = MacroElement()
    macro.wait = _CARD + "Finding the survey number...</div>"
    macro._template = Template("""
        {% macro script(this, kwargs) %}
        (function(){
            var map = {{ this._parent.get_name() }};
            var shown = null;
            function inRing(x, y, r){
                var c = false;
                for (var i = 0, j = r.length - 1; i < r.length; j = i++)
                    if ((r[i][1] > y) != (r[j][1] > y) &&
                        x < (r[j][0] - r[i][0]) * (y - r[i][1]) /
                            (r[j][1] - r[i][1]) + r[i][0]) c = !c;
                return c;
            }
            function near(){
                var on = map.getZoom() >= 16;
                map.getContainer().querySelectorAll('.sylab,.sycard').forEach(
                    function(e){ e.style.display = on ? '' : 'none';
                                 e.style.pointerEvents = 'none'; });
            }
            window.landDrawn = function(tap){
                near();
                if (!shown) return;
                var at = shown.getLatLng();
                if (tap && Math.abs(at.lat - tap[0]) < 2e-6 &&
                        Math.abs(at.lng - tap[1]) < 2e-6){
                    map.removeLayer(shown);
                    shown = null;
                } else      // clicked again meanwhile: keep the newer card
                    map.getContainer().querySelectorAll('.sycard').forEach(
                        function(n){ n.style.display = 'none'; });
            };
            map.on('zoomend', near);
            map.on('click', function(e){
                var hit = (window.landCards || []).find(function(l){
                    return l.rings.some(function(p){
                        return p.filter(function(r){
                            return inRing(e.latlng.lng, e.latlng.lat, r);
                        }).length % 2 == 1; }); });
                map.getContainer().querySelectorAll('.sycard').forEach(
                    function(n){ n.style.display = 'none'; });
                if (shown) map.removeLayer(shown);
                shown = L.marker(e.latlng, {interactive: false,
                    icon: L.divIcon({iconSize: [0, 0], className: 'sytap',
                        html: hit ? hit.card : {{ this.wait | tojson }}})
                }).addTo(map);
            });
        })();
        {% endmacro %}""")
    m.add_child(macro)


def _cards(m, land):
    """Hand the drawn land and its cards to watch()'s click."""
    from branca.element import MacroElement
    from jinja2 import Template
    macro = MacroElement()
    macro.land = [{"rings": r["outline"]["coordinates"]
                   if r["outline"]["type"] == "MultiPolygon"
                   else [r["outline"]["coordinates"]],
                   "card": _land_card(r)} for r in land]
    macro.tap = st.session_state.get("sv_tap")
    macro._template = Template("""
        {% macro script(this, kwargs) %}
        window.landCards = {{ this.land | tojson }};
        setTimeout(function(){
            if (window.landDrawn) window.landDrawn({{ this.tap | tojson }});
        }, 0);
        {% endmacro %}""")
    m.add_child(macro)


def _middle(land):
    from shapely.geometry import shape
    p = shape(land["outline"]).representative_point()
    return p.y, p.x


_CARD = ("<div style='position:absolute;bottom:42px;left:0;"
         "transform:translateX(-50%);width:max-content;max-width:240px;"
         "padding:8px 12px;border-radius:8px;background:#fff;"
         "box-shadow:0 1px 6px rgba(0,0,0,.45);pointer-events:none;"
         "font:13px/1.45 sans-serif;color:#212721'>")


def _land_card(pick, at=None):
    """The land's details as a card on the map. Names only for those
    allowed to read them. Escaped: the text was pasted in by people."""
    from html import escape
    from core.auth_gate import can_see_owner_details
    out = [f"<b>Survey no. {escape(str(pick['survey_no']))}</b>",
           f"{escape(pick['name'])}, {escape(pick['hobli'])} hobli",
           f"{escape(pick['taluk'])} taluk",
           f"<b>{pick['acres']:.2f} acres</b> mapped"]
    by = sn.newest(sn.owners(can_see_owner_details(),
                             kgis_id=pick["kgis_id"],
                             survey_no=pick["survey_no"]))
    for h, rows in list(by.items())[:POPUP_HISSAS]:
        for r in rows[:3]:
            out.append(f"<b>{escape(_hissa_name(h))}</b>: "
                       f"{escape(r['owner'])} ({escape(r['extent'] or '-')}"
                       f", {escape(r['land_type'] or '-')})")
    if len(by) > POPUP_HISSAS:
        out.append(f"and {len(by) - POPUP_HISSAS} more hissas below")
    if not by:
        out.append("Owner and hissa: not saved yet")
    lat, lon = at or _middle(pick)
    # The link takes the click; the rest of the card lets it through.
    out.append(
        "<a style='pointer-events:auto;color:#212721;font-weight:700' "
        "onclick='event.stopPropagation()' target='_blank' rel='noopener' "
        "href='https://www.google.com/maps/dir/?api=1&destination="
        f"{lat:.6f},{lon:.6f}'>Directions</a> &nbsp; Full details below")
    return _CARD + "<br>".join(out) + "</div>"


def saved_land(bounds):
    """Numbers to draw: the open village if there is one, else what is
    saved inside the box. (GeoJSON or None, total)."""
    pick = st.session_state.get("sv_pick")
    return (sn.geojson(kgis_id=pick["kgis_id"]) if pick
            else sn.geojson(bounds=bounds))


@st.cache_data(ttl=86400, max_entries=500,
               show_spinner="Finding the survey numbers around here...")
def _load_near(lat, lon):
    sn.load_near(lat, lon)


def _place(lat, lon):
    lat, lon = selection() or (lat, lon)
    return round(lat, 5), round(lon, 5)


def neighbours_pending(lat, lon):
    return not st.session_state.get("sv_tn") and \
        _place(lat, lon) != st.session_state.get("sv_loaded")


def load_neighbours(lat, lon, holder):
    """Fetch what lies around the chosen land, after the land itself is
    on screen: this takes 10 seconds or more in a new place."""
    if not neighbours_pending(lat, lon):
        return
    place = _place(lat, lon)
    try:
        with holder.container():
            _load_near(*place)
    except sn.NoAnswer as e:
        st.session_state.sv_msg = str(e)
    st.session_state.sv_loaded = place
    st.rerun()


def near_selection(lat, lon, wait=False):
    """The few numbers around the place chosen, else around (lat, lon).
    The place itself may be a road or town land with no number."""
    if st.session_state.get("sv_tn"):
        return []                       # Tamil Nadu has no survey map
    lat, lon = _place(lat, lon)
    if wait:
        try:
            _load_near(lat, lon)
        except sn.NoAnswer as e:
            st.warning(str(e))
    return sn.near(lat, lon)


def near_table(rows):
    """What is known about each of those numbers, one line each."""
    from core.auth_gate import can_see_owner_details
    if not rows:
        return
    allowed = can_see_owner_details()
    out = []
    for r in rows:
        where = {"kgis_id": r["kgis_id"], "survey_no": r["survey_no"]}
        line = {"Survey no.": r["survey_no"], "Village": r["name"],
                "Acres": r["acres"], "Hissas saved": ", ".join(
                    h or "-" for h in sn.saved_hissas(**where))}
        if allowed:
            line["Owners saved"] = ", ".join(dict.fromkeys(
                o["owner"] for g in sn.newest(
                    sn.owners(True, **where)).values() for o in g))
        out.append(line)
    st.markdown(f"**Nearest {len(rows)} survey numbers**")
    st.dataframe(pd.DataFrame(out), hide_index=True, width="stretch")


def add_land(m, gj, line="#ffd54f", fill=0.12, land=()):
    """Draw survey numbers and the chosen land on a folium map or feature
    group. Nothing here takes clicks, so a tap reaches the map itself."""
    import folium
    pick = st.session_state.get("sv_pick")
    tn = st.session_state.get("sv_tn")
    if gj:
        folium.GeoJson(
            gj, name="Survey numbers", interactive=False,
            style_function=lambda f: {"color": line, "weight": 2.5,
                                      "fillOpacity": 0}).add_to(m)
        _add_labels(m, gj["features"])
    if pick:
        folium.GeoJson(
            {"type": "FeatureCollection", "features": [
                {"type": "Feature", "properties": {},
                 "geometry": p["geometry"]} for p in pick["plots"]]},
            interactive=False,
            style_function=lambda f: {"color": "#ffffff", "weight": 1,
                                      "dashArray": "4",
                                      "fillOpacity": 0}).add_to(m)
        folium.GeoJson(
            {"type": "Feature", "properties": {},
             "geometry": pick["outline"]}, interactive=False,
            style_function=lambda f: {"color": "#ff3d00", "weight": 4,
                                      "fillOpacity": fill}).add_to(m)
        at = st.session_state.get("sv_point") or _middle(pick)
        folium.Marker(at, icon=brand.pin(), interactive=False).add_to(m)
        # A marker, not a Leaflet popup: a popup opened before the map
        # moves to the land stays behind at the old place.
        folium.Marker(at, interactive=False, icon=folium.DivIcon(
            icon_size=(0, 0), class_name="sycard",
            html=_land_card(pick, at))).add_to(m)
    elif st.session_state.get("sv_note") and selection():
        # Say on the map itself why this spot opened nothing.
        from html import escape
        folium.Marker(selection(), interactive=False, icon=folium.DivIcon(
            icon_size=(0, 0), class_name="sycard",
            html=_CARD + escape(st.session_state.sv_note)
            + "</div>")).add_to(m)
    if tn:
        folium.Marker([tn["lat"], tn["lon"]], interactive=False,
                      icon=brand.pin()).add_to(m)
    for p in sn.point_labels():
        folium.CircleMarker(
            [p["lat"], p["lon"]], radius=6, color="#00e5ff", fill=True,
            tooltip=f"Sy. {p['survey_no']}"
                    f"{'/' + p['hissa'] if p['hissa'] else ''}").add_to(m)
    _cards(m, land)


def new_tap(out):
    """(lat, lon) of a click not handled yet, else None. Shared by both
    maps, so the same click is never looked up twice."""
    c = (out or {}).get("last_clicked")
    if not c:
        return None
    tap = (round(c["lat"], 6), round(c["lng"], 6))
    # Pending until looked up: a click cut short by a rerun is not lost.
    if tap == st.session_state.get("sv_tap") and \
            tap != st.session_state.get("sv_pending"):
        return None
    st.session_state.sv_tap = st.session_state.sv_pending = tap
    return tap


def _whole_village():
    """True once "Show all" was pressed for the village now open."""
    pick = st.session_state.get("sv_pick")
    return bool(pick) and \
        st.session_state.get("sv_whole") == pick["kgis_id"]


def _map():
    import folium
    from streamlit_folium import st_folium
    from ui.map_engine import MapEngine

    lat, lon = st.session_state.get("sv_center", START)
    # A fixed start: the view is moved below, without a rebuild.
    m = MapEngine(*START, zoom=13, basemap="Satellite").map
    watch(m)
    group = folium.FeatureGroup()
    pad = 0.03
    land = []
    if selection() and not _whole_village():
        land = near_selection(lat, lon)
        gj = sn.as_geojson(land)
        total = len(gj["features"]) if gj else 0
    else:
        gj, total = saved_land((lon - pad, lat - pad, lon + pad, lat + pad))
    add_land(group, gj, land=land)

    out = st_folium(m, height=460, use_container_width=True,
                    feature_group_to_add=group,
                    center=(lat, lon),
                    zoom=st.session_state.get("sv_zoom", 13),
                    returned_objects=["last_clicked"], key="sv_map")
    if gj and total > len(gj["features"]):
        st.caption(f"Showing {len(gj['features']):,} of {total:,}.")
    tap = new_tap(out)
    if tap:
        look_up(*tap)
        st.rerun()


def _load_whole(pick):
    if _whole_village():
        return
    if not st.button(f"Show all survey numbers in {pick['name']}",
                     width="stretch",
                     help="About 1-3 minutes the first time, then saved "
                          "for everyone."):
        return
    if not sn.is_complete(pick["kgis_id"]):
        bar = st.progress(0.0, "Reading the village...")
        try:
            sn.load_village(
                pick, lambda n, found: bar.progress(
                    min(0.95, n / 600), f"{found} survey numbers so far..."))
        except sn.SurveyError as e:
            st.warning(f"{e} What was read so far is saved - press again to "
                       "carry on.")
            return
    st.session_state.sv_whole = pick["kgis_id"]
    st.session_state.sv_zoom = 16
    st.rerun()


def _plots(pick):
    """Plots of the number, with the hissa staff read from the RTC."""
    known = sn.hissas(pick["kgis_id"], pick["survey_no"])
    n = len(pick["plots"])
    st.markdown(f"**Plots inside this number: {n}** (dashed lines)")
    st.caption(
        "These look like hissa plots, but K-GIS does not say which hissa "
        "each one is. Open the RTC, match by extent, and type the hissa "
        "here. Leave it blank if unsure.")
    df = pd.DataFrame([{"Plot": i, "Acres": p["acres"],
                        "Hissa": known.get(p["key"], "")}
                       for i, p in enumerate(pick["plots"], 1)])
    with st.form(f"sv_h_{pick['kgis_id']}_{pick['survey_no']}"):
        new = st.data_editor(
            df, hide_index=True, width="stretch",
            disabled=["Plot", "Acres"], height=min(400, 38 * (n + 1) + 3))
        if st.form_submit_button("💾 Save hissa numbers"):
            try:
                changed = 0
                for p, h in zip(pick["plots"], new["Hissa"]):
                    h = str(h or "").strip()
                    if h != known.get(p["key"], ""):
                        lat, lon = map(float, p["key"].split(","))
                        sn.save_label(
                            pick["survey_no"], h, pick["kgis_id"],
                            p["key"], pick["name"], lat=lat, lon=lon,
                            officer=_officer())
                        changed += 1
                st.success(f"Saved {changed} hissa number(s).")
            except sn.SurveyError as e:
                st.warning(str(e))


CROPS = [("cropland", "Farmland"), ("coconut_arecanut",
                                   "Coconut / arecanut"),
         ("banana", "Banana"), ("maize", "Maize / rainy-season crop"),
         ("paddy", "Paddy")]


def _crop_check(geometry, lat, lon, acres, district, key):
    """Satellite crop + irrigation for one piece of land, on request."""
    from config import AVAILABLE_YEARS, DEFAULT_YEAR
    st.markdown("#### Crop and irrigation")
    year = st.selectbox("Year", AVAILABLE_YEARS,
                        index=AVAILABLE_YEARS.index(DEFAULT_YEAR))
    slot = f"sv_crop_{key}_{year}"
    if st.button("🛰 Check this land", width="stretch"):
        st.session_state[slot] = True
    if not st.session_state.get(slot):
        return
    from gee import survey_land as sl
    gj = json.dumps(geometry, sort_keys=True)
    args = (round(lat, 5), round(lon, 5), 0.0, year, gj)
    try:
        from gee.auth import initialize
        initialize()
        crops = sl.crop_acres(*args)
        water = sl.irrigation_acres(*args, district)
    except Exception as e:
        from core import usage
        st.warning(usage.friendly(e) or
                   f"The satellite check failed: {type(e).__name__}.")
        return
    st.dataframe(pd.DataFrame(
        [{"Signal": label, "Acres": crops[k],
          "% of land": round(100 * crops[k] / acres) if acres else 0}
         for k, label in CROPS]
        + [{"Signal": "Irrigated (green in summer)",
            "Acres": water["summer_green"],
            "% of land": round(100 * water["summer_green"] / acres)
            if acres else 0},
           {"Signal": "Irrigated (2+ methods agree)",
            "Acres": water["two_methods"],
            "% of land": round(100 * water["two_methods"] / acres)
            if acres else 0}]), hide_index=True, width="stretch")
    st.caption("Satellite estimate, not a record. Rows can overlap and "
               "need not add up. Turmeric and chilli are not detected yet.")
    if acres < sl.SMALL_AC:
        st.warning("This land is under 1 acre. Neighbouring fields affect "
                   "the result, so check it on the ground.")


def _hissa_name(h):
    return f"Hissa {h}" if h else "No hissa"


def _show_owners(by_hissa):
    """Details of one hissa, chosen from those saved."""
    from core.bhoomi_text import acres
    if len(by_hissa) > 1:
        h = st.selectbox("Hissa", list(by_hissa), format_func=_hissa_name)
    else:
        h = next(iter(by_hissa))
        st.markdown(f"**{_hissa_name(h)}**")
    rows = by_hissa[h]
    st.dataframe(pd.DataFrame([{
        "Owner": r["owner"], "Extent (acre.gunta.anna)": r["extent"],
        "Acres": acres(r["extent"]), "Land type": r["land_type"]}
        for r in rows]), hide_index=True, width="stretch")
    facts = [(name, ", ".join(dict.fromkeys(
        r[k] for r in rows if r.get(k)))) for name, k in (
        ("Government restriction", "restriction"),
        ("Court stay", "court_stay"), ("Land conversion", "conversion"),
        ("Mutation in progress", "mutation"), ("Record period", "period"),
        ("Other details", "note"))]
    if not rows[0]["kgis_id"]:          # a spot: the number was typed
        facts.insert(0, ("Survey number", rows[0]["survey_no"]))
    facts = [f for f in facts if f[1]]
    if facts:
        st.dataframe(pd.DataFrame(facts, columns=["Detail", "Record"]),
                     hide_index=True, width="stretch")
    st.caption(f"Saved by {rows[0]['officer']} on "
               f"{rows[0]['saved_at'][:10]}. The record may have changed "
               "since then.")


def _paste_rtc(pick, lat, lon):
    """One paste from the officer's own Bhoomi page fills everything."""
    st.markdown("**Get the owner and hissa from Bhoomi**")
    st.markdown(
        "1. Open Bhoomi, sign in, and choose the land as below.\n"
        "2. When the owner's name shows, select the whole page and copy "
        "it. On a computer: Ctrl+A, then Ctrl+C.\n"
        "3. Paste it here and save. Repeat for each hissa.")
    _official_record(pick)
    with st.form("sv_rtc", clear_on_submit=True):
        text = st.text_area("Paste the Bhoomi page here", height=110)
        if st.form_submit_button("💾 Fill in from Bhoomi", type="primary",
                                 width="stretch"):
            try:
                h = sn.save_rtc(text, pick, _officer(), lat, lon)
                st.session_state.sv_owner_msg = f"saved: {_hissa_name(h)}"
                st.rerun()
            except sn.SurveyError as e:
                st.warning(str(e))


def _owner_details(survey_no, pick=None, **place):
    """Owner and hissa details for this land, and the ways to add them."""
    from core.auth_gate import (can_see_owner_details,
                                identity_is_verified)
    if not identity_is_verified():
        st.info("Owner details can be saved and seen only after signing in "
                "with Google. Sign-in is not set up at this address.")
        return
    done = st.session_state.pop("sv_owner_msg", None)
    if done:
        st.success(f"Owner details {done}.")
    where = {k: place.get(k) for k in ("kgis_id", "lat", "lon")}
    rows = sn.owners(can_see_owner_details(), survey_no=survey_no, **where)
    if rows:
        _show_owners(sn.newest(rows))
    elif pick:
        saved = sn.saved_hissas(pick["kgis_id"], survey_no)
        if saved:
            st.info("Owner details are saved for "
                    f"{', '.join(map(_hissa_name, saved))}. Only managers "
                    "can see them.")
    if pick:
        with st.expander("Add a hissa from Bhoomi", expanded=not rows):
            _paste_rtc(pick, place.get("lat"), place.get("lon"))
    with st.expander("Type the details in", expanded=not (rows or pick)):
        with st.form("sv_owner_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            no = survey_no or c1.text_input("Survey no.", key="sv_o_no")
            hissa = (c1 if survey_no else c2).text_input("Hissa no.")
            owner = st.text_input("Owner's name", help="As in the official "
                                  "record. Put a comma between joint "
                                  "owners. Leave empty to delete your "
                                  "entry for this hissa.")
            c1, c2 = st.columns(2)
            extent = c1.text_input("Extent", placeholder="0.10.0",
                                   help="As the record shows it: "
                                        "acre.gunta.anna")
            kind = c2.selectbox("Land type",
                                ["", "Private", "Government", "Other"])
            note = st.text_input("Other details", placeholder="Court stay, "
                                 "restriction, land conversion...")
            if st.form_submit_button("💾 Save owner details",
                                     width="stretch"):
                try:
                    st.session_state.sv_owner_msg = sn.save_owner(
                        no, hissa, owner, _officer(), extent, kind, note,
                        **place)
                    st.rerun()
                except sn.SurveyError as e:
                    st.warning(str(e))
        st.caption("Personal data. Once saved, only app owners and managers "
                   "can see it. To correct your entry, save it again.")


def _official_record(pick):
    """What to pick on the state's own RTC page."""
    st.dataframe(pd.DataFrame([
        ("District", pick["district"]), ("Taluk", pick["taluk"]),
        ("Hobli", pick["hobli"]), ("Village", pick["name"]),
        ("Survey number", str(pick["survey_no"])),
        ("Surnoc and hissa", "Choose from the lists Bhoomi shows"),
    ], columns=["In Bhoomi", "Choose"]), hide_index=True, width="stretch")
    st.link_button("Open the official record (Bhoomi)", sn.RTC_URL,
                   width="stretch")


def _card(pick, whole_village=True):
    from shapely.geometry import shape
    p = shape(pick["outline"]).representative_point()
    st.subheader(f"Survey no. {pick['survey_no']}, {pick['name']}")
    c1, c2 = st.columns([1, 2])
    c1.metric("Mapped extent", f"{pick['acres']:.2f} ac")
    c2.markdown(f"Hobli: **{pick['hobli']}**  \nTaluk: **{pick['taluk']}** "
                f" \nDistrict: **{pick['district']}**")
    st.link_button("🧭 Directions",
                   "https://www.google.com/maps/dir/?api=1&destination="
                   f"{p.y:.6f},{p.x:.6f}")
    st.markdown("#### Owner and hissa")
    lat, lon = st.session_state.get("sv_point") or (p.y, p.x)
    _owner_details(pick["survey_no"], pick, kgis_id=pick["kgis_id"],
                   village=pick["name"], lat=lat, lon=lon)
    if whole_village:
        _load_whole(pick)
    _crop_check(pick["outline"], p.y, p.x, pick["acres"],
                pick["district"], f"{pick['kgis_id']}_{pick['survey_no']}")
    _plots(pick)


def _tn_card(tn):
    from shapely.geometry import Point, mapping
    st.subheader("Tamil Nadu" + (f", near {tn['village']}"
                                 if tn.get("village") else ""))
    st.info("Tamil Nadu has no open survey-number service, so the app "
            "cannot fill this in. Look it up in the official viewer (it "
            "asks you to sign in), then save it here for this spot.")
    st.link_button("Open Tamil Nilam GI Viewer", sn.TN_VIEWER_URL)
    st.caption(f"This spot: {tn['lat']:.6f}, {tn['lon']:.6f}")
    with st.form("sv_tn_form", clear_on_submit=True):
        village = st.text_input("Village", value=tn.get("village", ""))
        c1, c2 = st.columns(2)
        no = c1.text_input("Survey no.")
        sub = c2.text_input("Sub-division no.")
        if st.form_submit_button("💾 Save for this spot", type="primary"):
            try:
                sn.save_label(no, sub, village=village.strip()[:60],
                              state="Tamil Nadu", lat=tn["lat"],
                              lon=tn["lon"], officer=_officer())
                st.success("Saved. It appears on the map as a blue dot.")
            except sn.SurveyError as e:
                st.warning(str(e))
    st.markdown("#### Owner")
    _owner_details(None, village=tn.get("village", ""), state="Tamil Nadu",
                   lat=tn["lat"], lon=tn["lon"])
    # 30 m circle = 0.7 acre, about 28 satellite pixels.
    lat, lon = tn["lat"], tn["lon"]
    from pyproj import Transformer
    from shapely.ops import transform
    fwd = Transformer.from_crs(4326, 32643, always_xy=True).transform
    back = Transformer.from_crs(32643, 4326, always_xy=True).transform
    circle = Point(*fwd(lon, lat)).buffer(30)
    st.caption("The check below covers a 30 m circle around this spot.")
    _crop_check(mapping(transform(back, circle)), lat, lon,
                circle.area / sn.SQM_PER_ACRE, "Erode",
                f"tn_{lat:.5f}_{lon:.5f}")


def message():
    msg = st.session_state.pop("sv_msg", None)
    if msg:
        st.warning(msg)


def details(whole_village=True):
    """Everything known about the chosen land. False if none is chosen."""
    if st.session_state.get("sv_pick"):
        _card(st.session_state.sv_pick, whole_village)
    elif st.session_state.get("sv_tn"):
        _tn_card(st.session_state.sv_tn)
    else:
        return False
    return True


def survey_page():
    st.title("Survey numbers")
    st.caption("Tap the land on the map, paste a Google Maps location, or "
               "search by village and number.")
    message()
    _gps()
    _paste()
    with st.expander("Search by village and survey number"):
        _search()
    holder = st.empty()
    _map()
    details()
    if selection() and not _whole_village():
        load_neighbours(*selection(), holder)
    st.divider()
    st.caption(sn.DISCLAIMER)
