import streamlit as st
from streamlit_folium import st_folium

from gee.tiles import fresh_tile_url
from ui.map_engine import MapEngine

LAND_ZOOM = 16          # close enough to see one survey number


@st.cache_data(show_spinner=False, ttl=3600, max_entries=4)
def _district_gdf(state_key, district):
    from gis import admin_areas
    return admin_areas.district_villages(state_key, district)


def _overlay(engine, url, name, opacity):
    """Add a tile overlay, and SAY SO when a layer cannot be drawn.

    Silence was the old failure mode: an expired Earth Engine token
    made every layer render as plain satellite with no hint that
    anything was wrong. Now a missing layer always announces itself.
    """
    if not url:
        st.warning(
            f"**{name}** could not be drawn just now - Earth Engine "
            "did not return a usable tile layer. Click **Refresh "
            "map**; if it persists, the shared compute budget may be "
            "throttled.")
        return False
    engine.add_tile_overlay(url, name, opacity=opacity)
    return True


def _region_geometry(engine, mode):
    """Draw district villages / state extent / compare points."""
    region = st.session_state.get("region") or {}

    if mode == "Multiple points":
        pts = st.session_state.get("multi_points") or []
        if pts:
            engine.add_points(pts)
            lats = [p[0] for p in pts]
            lons = [p[1] for p in pts]
            engine.fit_bounds(min(lons) - 0.1, min(lats) - 0.1,
                              max(lons) + 0.1, max(lats) + 0.1)
        else:
            st.caption("Add points in the sidebar to see them here.")
        return

    if mode == "District" and region.get("kind") == "district":
        from gis import shc_layer
        gj = None
        with st.spinner("Painting villages by measured soil health "
                        "(cached lab data)..."):
            try:
                gj = shc_layer.geojson_district(
                    region["state"], region["district"])
            except Exception:
                gj = None
        if gj:
            engine.add_choropleth(gj, "Soil health score",
                                  fill_opacity=0.65)
            legend = "  ·  ".join(
                f"{lab}" for _, _, lab in shc_layer.SCORE_BINS)
            st.caption(
                f"**{region['district'].title()}** - "
                f"{len(gj['features']):,} villages coloured by "
                f"measured soil-health score (green = better): "
                f"{legend}; grey = no lab samples. Hover any village "
                "for its score, reasons and sample count. Full "
                "report below the map.")
            b = None
            with st.spinner(""):
                gdf = _district_gdf(region["state"],
                                    region["district"])
                if gdf is not None and not gdf.empty:
                    b = gdf.total_bounds
            if b is not None:
                engine.fit_bounds(b[0], b[1], b[2], b[3])
            return
        # Fallback: plain borders if the colour join failed
        with st.spinner("Loading district boundaries..."):
            gdf = _district_gdf(region["state"], region["district"])
        if gdf is None or gdf.empty:
            st.warning("Could not load this district's villages.")
            return
        show = gdf.copy()
        show["geometry"] = show.geometry.simplify(
            0.0002, preserve_topology=True)
        engine.add_villages(
            show,
            popup_fields=["vilname11", "sdtname", "dtname", "stname"],
            popup_aliases=["Village", "Taluk", "District", "State"],
        )
        b = gdf.total_bounds
        engine.fit_bounds(b[0], b[1], b[2], b[3])
        st.caption(
            f"**{region['district'].title()}** - {len(gdf):,} village "
            "boundaries (soil colours unavailable right now).")
        return

    if mode == "State" and region.get("kind") == "state":
        from gis.boundary_loader import STATE_BBOXES
        bb = STATE_BBOXES.get(region["state"])
        if bb:
            engine.fit_bounds(bb[0], bb[1], bb[2], bb[3])
        st.caption(
            "State view - district rankings and state-wide village "
            "rankings are in the report below the map. Open a "
            "district (sidebar → District) for its exact village "
            "borders.")
        return

    st.caption("Choose a region in the sidebar and open its report.")


def _render_map(engine):
    map_data = st_folium(
        engine.render(),
        width=None,
        height=650,
        returned_objects=["center", "zoom"],
        key=f"map_{st.session_state.get('map_refresh', 0)}",
    )
    if map_data:
        c = map_data.get("center")
        if c and "lat" in c and "lng" in c:
            st.session_state.map_center = [c["lat"], c["lng"]]
        if map_data.get("zoom") is not None:
            st.session_state.map_zoom = map_data["zoom"]


def _untouched(map_data, lat, lon):
    """True while the survey map has not reported its view yet: until
    then st_folium answers with the fixed start, not what is on screen."""
    c = (map_data or {}).get("center") or {}
    return (c.get("lat"), c.get("lng"), map_data.get("zoom")) == (
        lat, lon, 11) if map_data else True


def _keep_view(map_data):
    if map_data:
        c = map_data.get("center")
        if c and "lat" in c and "lng" in c:
            st.session_state.map_center = [c["lat"], c["lng"]]
        if map_data.get("zoom") is not None:
            st.session_state.map_zoom = map_data["zoom"]


def _show_survey_numbers():
    """Ticks the layer's box, and opens the land last clicked. Run as a
    callback, so the box stays the layer's only switch."""
    from ui.survey_page import new_tap
    st.session_state["layer_survey_numbers"] = True
    st.session_state.sv_go = new_tap(st.session_state.get(
        f"map_{st.session_state.get('map_refresh', 0)}"))


def _follow_location(sp):
    """A place searched or typed in the sidebar is a selection too."""
    here = (st.session_state.lat, st.session_state.lon)
    before = st.session_state.get("sv_followed")
    st.session_state.sv_followed = here
    go = st.session_state.pop("sv_go", None)
    if go:
        sp.look_up(*go)
    elif before != here and (before or not sp.selection()):
        sp.look_up(*here)
    # Ticking the layer or choosing a place moves the map there: from
    # further out the borders and numbers are too small to see.
    at = sp.selection()
    if at != st.session_state.get("sv_shown"):
        st.session_state.sv_shown = at
        st.session_state.map_center = list(at)
        st.session_state.map_zoom = max(
            LAND_ZOOM, st.session_state.get("map_zoom") or 0)


def _tapped_land(map_data, land=()):
    """Look up a new click, then show the chosen land under the map."""
    from ui import survey_page as sp
    tap = sp.new_tap(map_data)
    if tap:
        sp.look_up(*tap)
        if st.session_state.input_method == "Map Click":
            st.session_state.lat, st.session_state.lon = tap
            st.session_state.sv_followed = tap
        if (st.session_state.get("map_zoom") or 0) >= LAND_ZOOM:
            st.session_state.sv_shown = sp.selection()  # leave the view
        st.rerun()
    sp.near_table(land)
    if sp.details(whole_village=False):
        if st.button("✖ Close land details"):
            st.session_state.sv_pick = st.session_state.sv_tn = None
            st.rerun()
        st.divider()


def mapview():

    vis = st.session_state.layer_visibility
    _op = float(st.session_state.get("overlay_opacity", 0.5))

    # --- View mode: single map vs multi-layer comparison grid ---
    view_mode = st.radio(
        "🗺️ Map view",
        ["Single map", "Compare layers (grid)"],
        horizontal=True,
        key="map_view_mode",
        help="Compare shows every ticked overlay layer in its own panel "
             "with synced or independent zoom and a full-screen option.",
    )
    if not vis.get("survey_numbers") and st.session_state.get(
            "mode", "Area (radius)") == "Area (radius)":
        st.button("🧾 Show survey numbers and land borders",
                  type="primary", on_click=_show_survey_numbers,
                  help="Click land on the map first to open that land. "
                       "Untick the layer in the sidebar to hide it.")
    if view_mode == "Compare layers (grid)":
        from ui.multimap import multimap_view
        multimap_view()
        return

    lat = st.session_state.lat
    lon = st.session_state.lon

    # --- Preserve the user's pan/zoom across reruns ---
    # If the selected point changed (search / manual / map click),
    # recenter on it; otherwise keep the view the user navigated to.
    anchor = (round(lat, 6), round(lon, 6))

    if st.session_state.get("map_anchor") != anchor:
        st.session_state.map_anchor = anchor
        st.session_state.map_center = [lat, lon]

    if vis.get("survey_numbers") and st.session_state.get(
            "mode", "Area (radius)") == "Area (radius)":
        from ui import survey_page
        _follow_location(survey_page)       # may zoom in: before the map
    else:
        st.session_state.sv_shown = None

    center = st.session_state.get("map_center", [lat, lon])
    zoom = int(st.session_state.get("map_zoom", 11))

    # The survey layer starts the map at a fixed view and moves it from
    # outside: a new start would rebuild the map and lose clicks.
    survey_on = bool(vis.get("survey_numbers"))
    engine = MapEngine(
        lat,
        lon,
        zoom=11 if survey_on else zoom,
        basemap=st.session_state.basemap,
        center=None if survey_on else center,
    )
    survey_map = {}

    mode = st.session_state.get("mode", "Area (radius)")

    # --- Region modes draw their own geometry and skip the
    #     radius-based overlay machinery entirely. ---
    if mode in ("District", "State", "Multiple points"):
        _region_geometry(engine, mode)
        _render_map(engine)
        return

    if vis.get("marker"):
        # Under the survey layer the pin must let the click through.
        engine.add_marker(clickable=not vis.get("survey_numbers"))

    # The buffer circle only makes sense in Area mode.
    if vis.get("buffer") and \
            st.session_state.get("mode") == "Area (radius)":
        engine.add_buffer(st.session_state.radius)

    if vis.get("villages"):

        from gis.spatial import villages_in_buffer

        try:
            gdf = villages_in_buffer(
                st.session_state.lat,
                st.session_state.lon,
                st.session_state.radius
            )
            # Keep the map light: simplify outlines (~30 m tolerance)
            # and cap how many polygons go into the page. A 100 km
            # radius can hit thousands of villages, which used to
            # build an enormous map and stall the free server.
            MAX_VILLAGES = 1200
            if len(gdf):
                gdf = gdf.copy()
                gdf["geometry"] = gdf.geometry.simplify(
                    0.0003, preserve_topology=True)
            if len(gdf) > MAX_VILLAGES:
                st.caption(
                    f"Showing {MAX_VILLAGES} of {len(gdf)} villages "
                    "on the map (all are counted in the Villages tab). "
                    "Reduce the radius to see every outline.")
                gdf = gdf.head(MAX_VILLAGES)
            engine.add_villages(
                gdf,
                # A popup swallows the click the survey layer needs.
                popup_fields=None if vis.get("survey_numbers") else [
                    "vilname11", "sdtname", "dtname", "stname"],
                popup_aliases=["Village", "Taluk", "District", "State"],
            )
        except Exception as e:
            from core import usage as _u
            _u.note_error("earth_engine", e)
            st.warning(_u.friendly(e) or f"Could not load villages: {e}")

    if vis.get("dynamic_world"):

        from gee.dynamic_world import get_tile_url

        try:
            from core import usage as _u
            _u.bump("earth_engine")
            url = fresh_tile_url(
                get_tile_url,
                st.session_state.lat,
                st.session_state.lon,
                st.session_state.radius,
                st.session_state.year
            )
            _overlay(engine, url, "Dynamic World", _op)
        except Exception as e:
            from core import usage as _u
            _u.note_error("earth_engine", e)
            st.warning(_u.friendly(e) or f"Could not load Dynamic World overlay: {e}")

    if vis.get("cropland_confidence"):

        from gee.worldcover import confidence_tile_url

        try:
            from core import usage as _u
            _u.bump("earth_engine")
            url = fresh_tile_url(
                confidence_tile_url,
                st.session_state.lat,
                st.session_state.lon,
                st.session_state.radius,
                st.session_state.year
            )
            _overlay(engine, url, "Cropland Confidence", _op)
        except Exception as e:
            from core import usage as _u
            _u.note_error("earth_engine", e)
            st.warning(_u.friendly(e) or f"Could not load confidence layer: {e}")

    if vis.get("paddy"):

        from gee.paddy import paddy_tile_url

        try:
            from core import usage as _u
            _u.bump("earth_engine")
            url = fresh_tile_url(
                paddy_tile_url,
                st.session_state.lat,
                st.session_state.lon,
                st.session_state.radius,
                st.session_state.year
            )
            _overlay(engine, url, "Paddy Fields", _op)
        except Exception as e:
            from core import usage as _u
            _u.note_error("earth_engine", e)
            st.warning(_u.friendly(e) or f"Could not load paddy layer: {e}")

    if vis.get("plantation"):

        from gee.plantation import plantation_tile_url

        try:
            from core import usage as _u
            _u.bump("earth_engine")
            url = fresh_tile_url(
                plantation_tile_url,
                st.session_state.lat,
                st.session_state.lon,
                st.session_state.radius,
                st.session_state.year
            )
            _overlay(engine, url, "Plantations", _op)
        except Exception as e:
            from core import usage as _u
            _u.note_error("earth_engine", e)
            st.warning(_u.friendly(e) or f"Could not load plantation layer: {e}")

    if vis.get("banana"):

        from gee.plantation import banana_tile_url

        try:
            from core import usage as _u
            _u.bump("earth_engine")
            url = fresh_tile_url(
                banana_tile_url,
                st.session_state.lat,
                st.session_state.lon,
                st.session_state.radius,
                st.session_state.year
            )
            _overlay(engine, url, "Banana", _op)
        except Exception as e:
            from core import usage as _u
            _u.note_error("earth_engine", e)
            st.warning(_u.friendly(e) or f"Could not load banana layer: {e}")

    if vis.get("worldcereal"):

        from gee.worldcereal import worldcereal_tile_url

        try:
            from core import usage as _u
            _u.bump("earth_engine")
            url = fresh_tile_url(
                worldcereal_tile_url,
                st.session_state.lat,
                st.session_state.lon,
                st.session_state.radius,
            )
            _overlay(engine, url, "WorldCereal Cropland", _op)
        except Exception as e:
            from core import usage as _u
            _u.note_error("earth_engine", e)
            st.warning(_u.friendly(e) or f"Could not load WorldCereal layer: {e}")

    if vis.get("maize"):

        from gee.maize import maize_tile_url

        try:
            from core import usage as _u
            _u.bump("earth_engine")
            url = fresh_tile_url(
                maize_tile_url,
                st.session_state.lat,
                st.session_state.lon,
                st.session_state.radius,
                st.session_state.year
            )
            _overlay(engine, url, "Maize", _op)
        except Exception as e:
            from core import usage as _u
            _u.note_error("earth_engine", e)
            st.warning(_u.friendly(e) or f"Could not load maize layer: {e}")

    if vis.get("aquaculture"):

        from gee.aquaculture import aquaculture_tile_url

        try:
            from core import usage as _u
            _u.bump("earth_engine")
            url = fresh_tile_url(
                aquaculture_tile_url,
                st.session_state.lat,
                st.session_state.lon,
                st.session_state.radius,
                st.session_state.year
            )
            _overlay(engine, url, "Aquaculture ponds", _op)
        except Exception as e:
            from core import usage as _u
            _u.note_error("earth_engine", e)
            st.warning(_u.friendly(e) or f"Could not load aquaculture layer: {e}")

    for soil_layer in ("soil_ph", "soil_oc", "soil_n"):

        if vis.get(soil_layer):

            from gee.soil import soil_tile_url

            try:
                from core import usage as _u
                _u.bump("earth_engine")
                url = fresh_tile_url(
                    soil_tile_url,
                    st.session_state.lat,
                    st.session_state.lon,
                    st.session_state.radius,
                    soil_layer
                )
                _overlay(engine, url, soil_layer, _op)
            except Exception as e:
                from core import usage as _u
                _u.note_error("earth_engine", e)
                st.warning(_u.friendly(e) or f"Could not load {soil_layer}: {e}")

    if vis.get("shc"):

        from gis import shc_layer

        try:
            metric = st.session_state.get("shc_map_metric", "n_low")
            label = shc_layer.METRICS.get(
                metric, shc_layer.METRICS["n_low"])[0]
            _shc_args = (
                metric,
                round(float(st.session_state.lat), 4),
                round(float(st.session_state.lon), 4),
                float(st.session_state.get("radius", 10)),
            )
            res_mode = st.session_state.get(
                "shc_map_res", "District average")

            gj = None
            if str(res_mode).startswith("Village"):
                with st.spinner(
                        "Fetching village-level SHC lab results..."):
                    gj = shc_layer.geojson_villages(*_shc_args)
                if gj is None:
                    st.caption(
                        "No village-level SHC data here - showing "
                        "the district average instead.")
            if gj is None:
                gj = shc_layer.geojson_for(*_shc_args)

            if gj:
                engine.add_choropleth(
                    gj, label,
                    fill_opacity=min(0.8, _op + 0.1))
            else:
                st.caption(
                    "No SHC district data inside the selected area "
                    "(coverage: Karnataka & Tamil Nadu).")
        except Exception as e:
            st.warning(f"Could not load SHC district layer: {e}")

    # --- Irrigation: four satellite views + the measured district
    #     source split. Kept as separate layers so you can see where
    #     independent methods agree. ---
    _IRR_TILES = (
        ("plantation_net", "gee.forest", "plantation_net_tile_url",
         "Plantation net of forest"),
        ("forest_cover", "gee.forest", "forest_tile_url",
         "Forest - natural vs planted (GFC2020)"),
        ("farmland_trees", "gee.forest", "farmland_trees_tile_url",
         "Farmland trees (tree crops, not forest)"),
        ("irrigation_evidence", "gee.irrigation", "evidence_tile_url",
         "Irrigation confidence (methods agreeing)"),
        ("irrigation_summer", "gee.irrigation",
         "summer_green_tile_url",
         "Irrigated cropland (summer green)"),
        ("irrigation_events", "gee.irrigation", "s1_event_tile_url",
         "Irrigation events (radar)"),
        ("irrigation_water_source", "gee.irrigation",
         "water_source_tile_url",
         "Canal/tank-fed vs borewell-fed"),
        ("irrigation_multicrop", "gee.irrigation",
         "multicrop_tile_url", "Multi-crop land (2+ crops/yr)"),
        ("irrigation_lgrip", "gee.irrigation", "lgrip_tile_url",
         "LGRIP30 irrigated vs rain-fed"),
        ("irrigation_worldcereal", "gee.irrigation",
         "worldcereal_irrigation_tile_url",
         "WorldCereal irrigation (lower bound)"),
    )
    for _lid, _mod, _fn, _label in _IRR_TILES:
        if not vis.get(_lid):
            continue
        try:
            import importlib
            from core import usage as _u
            _u.bump("earth_engine")
            _f = getattr(importlib.import_module(_mod), _fn)
            url = fresh_tile_url(
                _f,
                st.session_state.lat,
                st.session_state.lon,
                st.session_state.radius,
                st.session_state.year,
            )
            _overlay(engine, url, _label, _op)
        except Exception as e:
            from core import usage as _u
            _u.note_error("earth_engine", e)
            st.warning(_u.friendly(e) or f"Could not load {_label}: {e}")

    if vis.get("irrigation_command"):

        from gis import command_area_layer

        try:
            gj = command_area_layer.geojson_for(
                round(float(st.session_state.lat), 4),
                round(float(st.session_state.lon), 4),
                float(st.session_state.get("radius", 10)))
            if gj:
                engine.add_choropleth(
                    gj, "Canal command areas (India-WRIS)",
                    fill_opacity=min(0.55, _op))
                st.caption(command_area_layer.source_note())
            else:
                st.caption(
                    "No canal command areas here. "
                    + command_area_layer.source_note())
        except Exception as e:
            st.warning(f"Could not load command areas: {e}")

    if vis.get("irrigation_source"):

        from gis import irrigation_layer

        try:
            _lat = round(float(st.session_state.lat), 4)
            _lon = round(float(st.session_state.lon), 4)
            _rad = float(st.session_state.get("radius", 10))
            res = st.session_state.get(
                "irrigation_res", "Village detail (measured, live)")

            gj, label = None, ""
            if str(res).startswith("Village"):
                vm = st.session_state.get(
                    "irrigation_village_metric", "irrigated_pct")
                label = irrigation_layer.VILLAGE_METRICS.get(
                    vm,
                    irrigation_layer.VILLAGE_METRICS[
                        "irrigated_pct"])[0]
                with st.spinner("Measuring irrigation village by "
                                "village (first run 1-3 min)..."):
                    gj = irrigation_layer.geojson_villages(
                        vm, _lat, _lon, _rad,
                        int(st.session_state.get("year", 2025)))
                if gj is None:
                    why = st.session_state.get(
                        "irrigation_village_reason",
                        "no reason recorded")
                    st.caption(
                        f"Village-level irrigation could not be drawn "
                        f"here because {why}. Showing the district "
                        f"statistics instead - the legend below "
                        f"reflects what is actually on the map.")
                    st.session_state["irrigation_drawn_res"] = \
                        "district"
                else:
                    st.session_state["irrigation_drawn_res"] = \
                        "village"

            if gj is None:
                st.session_state["irrigation_drawn_res"] = "district"
                metric = st.session_state.get(
                    "irrigation_metric", "borewell_pct")
                label = irrigation_layer.METRICS.get(
                    metric,
                    irrigation_layer.METRICS["borewell_pct"])[0]
                gj = irrigation_layer.geojson_for(
                    metric, _lat, _lon, _rad)

            if gj:
                engine.add_choropleth(
                    gj, f"Irrigation - {label}",
                    fill_opacity=min(0.8, _op + 0.1))
            else:
                st.caption(
                    "No irrigation data could be drawn here. The "
                    "government source split covers Karnataka only; "
                    "village-level measurement needs cropland and "
                    "village boundaries in the circle.")
        except Exception as e:
            st.warning(f"Could not load the irrigation layer: {e}")

    if vis.get("coconut_survey"):

        from gis import crop_survey_layer

        try:
            metric = st.session_state.get(
                "coconut_survey_metric", "intensity")
            label = crop_survey_layer.METRICS.get(
                metric, crop_survey_layer.METRICS["intensity"])[0]
            gj = crop_survey_layer.geojson_villages(
                metric,
                round(float(st.session_state.lat), 4),
                round(float(st.session_state.lon), 4),
                float(st.session_state.get("radius", 10)),
            )
            if gj:
                engine.add_choropleth(
                    gj, f"Coconut survey - {label}",
                    fill_opacity=min(0.8, _op + 0.1))
            else:
                st.caption(
                    "No coconut crop-survey records inside this area "
                    "(survey covers Hassan, Mandya, Tumakuru, "
                    "Ramanagara, Chitradurga and Mysuru).")
        except Exception as e:
            st.warning(f"Could not load the coconut survey layer: {e}")

    land = []
    finding = st.empty()        # seen above the map while numbers load
    if vis.get("survey_numbers"):

        # Only the few numbers around the selection: more cannot be read,
        # and the map must never sweep K-GIS.
        try:
            from core import survey_numbers as sn
            from ui import survey_page as sp

            land = sp.near_selection(float(st.session_state.lat),
                                     float(st.session_state.lon))
            gj = sn.as_geojson(land)
            # Yellow is lost on a pale street map; the chosen land is not
            # filled, so the layer under it keeps its true colour.
            import folium
            group = folium.FeatureGroup()
            sp.watch(engine.map)
            survey_map = {"feature_group_to_add": group,
                          "center": tuple(center), "zoom": zoom}
            sp.add_land(group, gj, fill=0, land=land, line=(
                "#ffd54f" if "atellite" in st.session_state.basemap
                or "ybrid" in st.session_state.basemap else "#212721"))
            st.caption(
                f"Shows the {sn.NEAR} survey numbers nearest to your "
                "selection. Click any land outside a town to move there. "
                + sn.DISCLAIMER)
            sp.message()
            if not land and not st.session_state.get("sv_tn") and \
                    not sp.neighbours_pending(st.session_state.lat,
                                              st.session_state.lon):
                st.info("No survey numbers found near this place. Click "
                        "farmland outside the town, or type a farm's "
                        "location in the sidebar.")
        except Exception as e:
            st.warning(f"Could not load the survey numbers layer: {e}")

    if vis.get("field_parcels"):

        try:
            from core import field_boundaries as fb
            from gis import parcels_layer

            if not fb.available():
                st.caption(
                    "Field parcels are not set up on this server yet "
                    "- open the Field Parcels tab and press 'Find "
                    "field parcel data' once.")
            else:
                lat = round(float(st.session_state.lat), 4)
                lon = round(float(st.session_state.lon), 4)
                radius = float(st.session_state.get("radius", 10))

                # Reuse the tab's result when it has already been
                # loaded. This read is a network round trip; drawing
                # the layer must not silently repeat it, and the map
                # must not disagree with the tab beside it.
                key = f"parcels_{lat:.4f}_{lon:.4f}_{radius}"
                cached = st.session_state.get(key)
                if cached:
                    pgdf, _pinfo = cached
                else:
                    pgdf, _pinfo = fb.parcels(lat, lon, radius)
                    st.session_state[key] = (pgdf, _pinfo)

                gj, pl_info = parcels_layer.geojson_parcels(pgdf)
                if gj:
                    engine.add_choropleth(
                        gj, "Field parcels (by size)",
                        fill_opacity=min(0.75, _op + 0.05),
                        tooltip_aliases=["Parcel size", "Size band"])
                cap = parcels_layer.caption(pl_info)
                if cap:
                    st.caption(cap)
                st.caption("⚠ " + fb.caveat())
        except Exception as e:
            st.warning(f"Could not load the field parcels layer: {e}")

    # --- Refresh button: remounts the map so any tiles that failed
    # to load (Earth Engine timeouts at high zoom) are re-requested,
    # without having to nudge the opacity slider. ---
    rc1, rc2 = st.columns([1, 4])
    with rc1:
        if st.button("🔄 Refresh map", width="stretch",
                     help="Rebuild every overlay with a fresh Earth "
                          "Engine token and reload the tiles"):
            # Force brand-new tile URLs, not just a map remount: a
            # stale token is exactly what makes layers look absent.
            for _mod, _fns in (
                    ("gee.dynamic_world", ["get_tile_url"]),
                    ("gee.worldcover", ["confidence_tile_url"]),
                    ("gee.paddy", ["paddy_tile_url"]),
                    ("gee.plantation", ["plantation_tile_url",
                                        "banana_tile_url"]),
                    ("gee.maize", ["maize_tile_url"]),
                    ("gee.worldcereal", ["worldcereal_tile_url"]),
                    ("gee.aquaculture", ["aquaculture_tile_url"]),
                    ("gee.soil", ["soil_tile_url"])):
                try:
                    import importlib
                    m = importlib.import_module(_mod)
                    for _fn in _fns:
                        getattr(m, _fn).clear()
                except Exception:
                    continue
            st.session_state.tile_health = {
                "checked": 0, "renewed": 0, "failed": 0}
            st.session_state.map_refresh = \
                st.session_state.get("map_refresh", 0) + 1
    with rc2:
        st.caption(
            "If an overlay looks missing, click Refresh map - it "
            "rebuilds each layer with a fresh Earth Engine token. "
            "Layer health is shown in the sidebar's Service health "
            "panel.")

    map_data = st_folium(
        engine.render(),
        width=None,
        height=650,
        returned_objects=["last_clicked", "center", "zoom"],
        key=f"map_{st.session_state.get('map_refresh', 0)}",
        **survey_map,
    )

    # Capture the current view so changing a setting (opacity, layers)
    # keeps the same place instead of snapping back to the point.
    if not (survey_on and _untouched(map_data, lat, lon)):
        _keep_view(map_data)

    if vis.get("survey_numbers"):
        _tapped_land(map_data, land)
        from ui import survey_page
        survey_page.load_neighbours(lat, lon, finding)

    # Map click
    if (
        st.session_state.input_method == "Map Click"
        and map_data
        and map_data.get("last_clicked")
    ):
        clicked = map_data["last_clicked"]

        st.session_state.lat = clicked["lat"]
        st.session_state.lon = clicked["lng"]

        st.rerun()

    # Panels under the map. Failures are SHOWN, never swallowed - a
    # silent 'except: pass' here once hid a crashed panel completely
    # and it just looked like missing data.
    # Irrigation and Forest live in their own Analysis Results tabs
    # (💧 Irrigation, 🌳 Forest vs Farmland). They are deliberately NOT
    # repeated here: the same widget keys rendering twice in one run
    # raises a duplicate-key error.
    for _label, _mod, _fn in (
            ("Measured coconut (crop survey)",
             "ui.crop_survey_panel", "coconut_survey_panel"),):
        try:
            import importlib
            getattr(importlib.import_module(_mod), _fn)()
        except Exception as e:
            st.caption(
                f"⚠ The **{_label}** panel could not render here: "
                f"{type(e).__name__}: {e}")
