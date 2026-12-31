"""Survey numbers: K-GIS client, saved copies, page. No network."""

import json
import pytest

from core import survey_numbers as sn

E0, N0 = 717000, 1344000          # UTM 43N, near Kollegal


def _sq(x, y, s=100):
    pts = [(x, y), (x + s, y), (x + s, y + s), (x, y + s), (x, y)]
    return {"message": "200", "geom": "POLYGON ((" + ", ".join(
        f"{a} {b}" for a, b in pts) + "))"}


VILLAGE = {"kgisvillageid": "25380", "villageName": "Hosamalangi",
           "hobliName": "Kasaba", "talukName": "Kollegal ",
           "districtName": "Chamarajanagara"}


@pytest.fixture
def kgis(monkeypatch, tmp_path):
    """Fake K-GIS: surveys 1-3 and 5, number 1 in two plots."""
    monkeypatch.setattr(sn, "DB_PATH", tmp_path / "survey.sqlite")
    calls = []
    point = {"message": "200", "type": "Rural", "surveynum": "1",
             "villageName": "Hosamalangi", "LGD_VillageCode": "619832"}

    def get(path, params=None):
        calls.append(path)
        if path == "getlocationdetails":
            return [point]
        if path == "kgisadminhierarchy":
            return [VILLAGE] if params["code"] == "619832" else []
        n = int(path.split("/")[2])
        if n == 1:
            return [_sq(E0, N0), _sq(E0 + 100, N0)]
        return [_sq(E0 + 200 * n, N0)] if n in (2, 3, 5) else []

    monkeypatch.setattr(sn, "_get", get)
    return calls, point


def _inside():
    from pyproj import Transformer
    lon, lat = Transformer.from_crs(32643, 4326, always_xy=True).transform(
        E0 + 50, N0 + 50)
    return lat, lon


@pytest.mark.parametrize("text,want", [
    ("151", "151"), (" 151/2 ", "151"), ("151*1", "151"), ("007", "7")])
def test_clean_number(text, want):
    assert sn.clean_number(text) == want


@pytest.mark.parametrize("text", ["", "0", "abc", "1; DROP", "../1"])
def test_clean_number_rejects(text):
    with pytest.raises(sn.SurveyError):
        sn.clean_number(text)


def test_point_then_saved_copy(kgis):
    calls, _ = kgis
    lat, lon = _inside()
    s = sn.at_point(lat, lon)
    assert (s["survey_no"], s["name"], s["taluk"]) == (
        "1", "Hosamalangi", "Kollegal")
    assert s["acres"] == pytest.approx(4.94, abs=0.01)   # 2 ha
    assert [p["acres"] for p in s["plots"]] == [2.47, 2.47]
    assert 11 < s["miny"] < 13 and 76 < s["minx"] < 78   # lat/lon, not UTM
    n = len(calls)
    assert sn.at_point(lat, lon)["survey_no"] == "1"
    assert len(calls) == n                               # no second fetch


def test_outside_karnataka(kgis):
    _, point = kgis
    point.clear()
    point["message"] = "204:co ordinates lie outside Karnataka boundary"
    with pytest.raises(sn.OutsideKarnataka):
        sn.at_point(11.78, 77.0)


def test_no_number_town_and_unknown(kgis):
    _, point = kgis
    point["surveynum"] = "0"
    with pytest.raises(sn.SurveyError, match="No survey number"):
        sn.at_point(11.9, 76.9)
    point["type"] = "Urban"
    with pytest.raises(sn.SurveyError, match="town"):
        sn.at_point(11.9, 76.9)
    v = sn.village_by_lgd(619832)
    with pytest.raises(sn.SurveyError, match="no survey number 4"):
        sn.survey(v, "4")
    with pytest.raises(sn.SurveyError, match="no survey map"):
        sn.village_by_lgd(803202)


def test_load_village_crosses_gaps_and_resumes(kgis):
    calls, _ = kgis
    v = sn.village_by_lgd(619832)
    assert sn.load_village(v) == 4                       # 4 is a gap
    assert sn.is_complete("25380")
    gj, total = sn.geojson(kgis_id="25380")
    assert total == 4 and gj["features"][0]["properties"]["survey_no"]
    n = len(calls)
    sn.load_village(v)
    assert len(calls) == n


def test_server_error_is_not_saved_as_missing(kgis, monkeypatch):
    v = sn.village_by_lgd(619832)
    good = sn._get

    def flaky(path, params=None):
        if path.endswith("/3/DD"):
            raise sn.SurveyError("down")
        return good(path, params)

    monkeypatch.setattr(sn, "_get", flaky)
    with pytest.raises(sn.SurveyError):
        sn.load_village(v)
    assert not sn.is_complete("25380")
    monkeypatch.setattr(sn, "_get", good)
    assert sn.load_village(v) == 4


def test_labels(kgis):
    s = sn.survey(sn.village_by_lgd(619832), "1")
    key = s["plots"][0]["key"]
    sn.save_label("1", "2", "25380", key)
    sn.save_label("1", "2A", "25380", key)
    assert sn.hissas("25380", "1") == {key: "2A"}        # newest wins
    sn.save_label("45", "3B", state="Tamil Nadu", lat=11.78, lon=77.0,
                  village="Thalavadi")
    assert [p["survey_no"] for p in sn.point_labels()] == ["45"]
    with pytest.raises(sn.SurveyError):
        sn.save_label("<b>1</b>")


@pytest.fixture
def page(kgis, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from gis import admin_areas
    monkeypatch.setenv("DEV_EMAIL", "officer@oneroot.farm")
    import geopandas as gpd
    from shapely.geometry import Point
    monkeypatch.setattr(admin_areas, "find_district", lambda s, d: d)
    monkeypatch.setattr(
        admin_areas, "district_villages", lambda s, d: gpd.GeoDataFrame(
            {"vilname11": ["Hosamalangi", "No code"],
             "sdtname": ["Kollegal"] * 2, "vilcode11": ["619832", "0"]},
            geometry=[Point(77, 12)] * 2, crs=4326))
    return AppTest.from_file(
        str(Path(__file__).parents[1] / "pages/3_Survey_numbers.py"),
        default_timeout=60)


def test_page_search(page):
    page.run()
    assert not page.exception, page.exception
    next(t for t in page.text_input if t.label == "Survey no.").set_value(
        "1/2")
    next(b for b in page.button if "Show on map" in b.label).click().run()
    assert not page.exception, page.exception
    assert any("Survey no. 1, Hosamalangi" in h.value
               for h in page.subheader)


def test_page_tamil_nadu_spot(page):
    page.session_state["sv_tn"] = {
        "lat": 11.78, "lon": 77.0, "village": "Thalavadi"}
    page.run()
    assert not page.exception, page.exception
    no = next(t for t in page.text_input if t.label == "Survey no."
              and t.placeholder != "151")
    no.set_value("45")
    next(b for b in page.button if "Save for this spot" in b.label
         ).click().run()
    assert sn.point_labels()[0]["village"] == "Thalavadi"


def test_owner_details_are_private(kgis):
    a, b = "a@oneroot.farm", "b@oneroot.farm"
    here = {"kgis_id": "25380"}
    assert sn.save_owner("1", "2", "Owner One", a, "0.10.0", "Private",
                         **here) == "saved"
    sn.save_owner("1", "2", "Owner Two", b, **here)
    assert len(sn.owners(True, survey_no="1", **here)) == 2
    assert sn.owners(False, survey_no="1", **here) == []
    sn.save_owner("1", "2", "Corrected", a, **here)      # replaces own only
    assert {r["owner"] for r in sn.owners(True, **here)} == {
        "Corrected", "Owner Two"}
    assert sn.save_owner("1", "2", "", a, **here) == "deleted"
    assert [r["owner"] for r in sn.owners(True, **here)] == ["Owner Two"]
    with pytest.raises(sn.SurveyError, match="Sign in"):
        sn.save_owner("1", "2", "X", "", **here)


def test_owner_details_at_a_tamil_nadu_spot(kgis):
    a = "a@oneroot.farm"
    sn.save_owner("45", "3B", "Owner", a, state="Tamil Nadu",
                  lat=11.78, lon=77.0)
    assert len(sn.owners(True, lat=11.7801, lon=77.0001)) == 1
    assert sn.owners(True, lat=11.79, lon=77.0) == []
    assert sn.owners(True, kgis_id="25380") == []


def test_owner_form_hidden_without_a_real_sign_in(page):
    page.session_state["sv_tn"] = {"lat": 11.78, "lon": 77.0}
    page.run()
    assert not page.exception, page.exception
    assert not any(t.label == "Owner's name" for t in page.text_input)
    assert any("only after signing in" in i.value for i in page.info)


def test_page_paste_and_owner_form(page, monkeypatch):
    from core import auth_gate
    monkeypatch.setattr(auth_gate, "identity_is_verified", lambda: True)
    page.run()
    next(t for t in page.text_input if "Google Maps" in t.label).set_value(
        "11.9, 76.9")
    next(b for b in page.button if b.label == "Find").click().run()
    assert not page.exception, page.exception
    assert any("Survey no. 1, Hosamalangi" in h.value
               for h in page.subheader)
    next(t for t in page.text_input if t.label == "Owner's name").set_value(
        "Test Owner")
    next(b for b in page.button if "Save owner" in b.label).click().run()
    assert not page.exception, page.exception
    assert any("saved" in s.value for s in page.success)
    rows = sn.owners(True, kgis_id="25380")
    assert [r["owner"] for r in rows] == ["Test Owner"]

    def shown():
        return any("Test Owner" in d.value.to_string()
                   for d in page.dataframe)
    for role, sees in (("analyst", False), ("viewer", False),
                       ("manager", True), ("owner", True)):
        monkeypatch.setattr(auth_gate, "current_role", lambda r=role: r)
        page.run()
        assert not page.exception, page.exception
        assert shown() is sees, role


def rtc(hissa="1", village="HOSAMALANGI", number="1", surnoc="*",
        owners=("ರೈತ ಒಂದು\t0.10.0\tPrivate\tNo\tNo\tNo",)):
    """The shape of a copied Bhoomi page, with made-up people."""
    return ("Bhoomi Online\nSelect Survey Number\nDistrict\nVillage\n"
            "Survey Number\n.\nSurnoc\nHissa No\nPeriod\n"
            "Is there any mutation in progress for this survey number? : No"
            "\nOwner\tExtent\tType of land\tIs there any government "
            "restriction?\tIs there any court stay?\tHas land conversion "
            "taken place?\n" + "\n".join(owners) +
            f"\nDetails\nVillage : {village}\nSurvey Number : {number}\n"
            f"Surnoc : {surnoc}\nHissa No : {hissa}\n"
            "Period : 2019-11-21 10:40:00 To Till Date (2026-2027)\n")


def test_read_a_copied_bhoomi_page():
    from core import bhoomi_text as bt
    r = bt.parse(rtc(owners=("ರೈತ ಒಂದು\t0.10.0\tPrivate\tNo\tNo\tNo",
                             "Farmer Two\t1.20.8\tPrivate\tYes\tNo\tNo")
                     ).replace("\n", "\r\n"))
    assert [o["owner"] for o in r["owners"]] == ["ರೈತ ಒಂದು", "Farmer Two"]
    assert r["owners"][1]["restriction"] == "Yes"
    assert (r["survey_no"], r["hissa"], r["mutation"]) == ("1", "1", "No")
    assert r["period"].endswith("(2026-2027)")
    assert bt.label(r) == "1"
    assert bt.label({"surnoc": "A", "hissa": "2"}) == "A/2"
    assert bt.label({"surnoc": "*", "hissa": "*"}) == ""
    assert bt.acres("0.10.0") == 0.25 and bt.acres("1.20.8") == 1.51
    assert bt.acres("4 acres") is None
    for bad in ("", "hello", rtc(owners=())):
        with pytest.raises(bt.NotBhoomi):
            bt.parse(bad)


def test_save_a_pasted_record(kgis):
    s = sn.survey(sn.village_by_lgd(619832), "1")
    a, b = "a@oneroot.farm", "b@oneroot.farm"
    sn.save_rtc(rtc(), s, a)
    sn.save_rtc(rtc(), s, a)                        # again: no duplicate
    two = ("One\t0.10.0\tPrivate\tNo\tNo\tNo",
           "Two\t0.5.0\tPrivate\tNo\tNo\tNo")
    sn.save_rtc(rtc(hissa="10", owners=two), s, a)
    sn.save_rtc(rtc(hissa="2"), s, b)
    rows = sn.owners(True, kgis_id="25380", survey_no="1")
    assert [r["hissa"] for r in rows] == ["1", "2", "10", "10"]
    assert sn.saved_hissas("25380", "1") == ["1", "2", "10"]
    assert len(sn.newest(rows)["10"]) == 2
    for wrong in (rtc(number="7"), rtc(village="BADANAGUPPE")):
        with pytest.raises(sn.SurveyError, match="Nothing was saved"):
            sn.save_rtc(wrong, s, a)


def test_older_store_gains_the_new_columns(kgis):
    import sqlite3
    sn.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(sn.DB_PATH)
    con.execute("CREATE TABLE owner_record (id INTEGER PRIMARY KEY, kgis_id "
                "TEXT, survey_no TEXT, hissa TEXT, owner TEXT, extent TEXT, "
                "land_type TEXT, note TEXT, village TEXT, state TEXT, lat "
                "REAL, lon REAL, officer TEXT, saved_at TEXT)")
    con.commit()
    con.close()
    sn.save_rtc(rtc(), sn.survey(sn.village_by_lgd(619832), "1"), "a@x.y")
    assert sn.owners(True, kgis_id="25380")[0]["court_stay"] == "No"


def test_page_fills_in_from_bhoomi(page, monkeypatch):
    from core import auth_gate
    from ui import survey_page
    monkeypatch.setattr(auth_gate, "identity_is_verified", lambda: True)
    pick = sn.survey(sn.village_by_lgd(619832), "1")
    page.session_state["sv_pick"] = pick
    page.run()
    page.text_area[0].set_value(rtc(owners=(
        "<b>Asha</b>\t0.10.0\tPrivate\tNo\tNo\tNo",)))
    next(b for b in page.button if "Fill in from" in b.label).click().run()
    assert not page.exception, page.exception
    assert any("Hissa 1" in s.value for s in page.success)
    for role, sees in (("manager", True), ("analyst", False)):
        monkeypatch.setattr(auth_gate, "current_role", lambda r=role: r)
        page.run()
        assert not page.exception, page.exception
        assert any("Asha" in d.value.to_string()
                   for d in page.dataframe) is sees
        card = survey_page._land_card(pick)
        assert ("&lt;b&gt;Asha" in card) is sees and "<b>Asha" not in card
        assert any("Hissa 1" in i.value for i in page.info) is not sees


def test_survey_layer_is_a_tick_box_like_the_others():
    from streamlit.testing.v1 import AppTest

    def app():
        from ui.layer_manager import layer_manager
        from utils.state import initialize_state
        initialize_state()
        layer_manager()
    at = AppTest.from_function(app, default_timeout=60).run()
    assert not at.exception, at.exception
    box = at.checkbox(key="layer_survey_numbers")
    assert not box.value
    box.check().run()
    at.run()
    assert at.session_state.layer_visibility["survey_numbers"]


def test_button_ticks_the_box_and_opens_the_clicked_land():
    from streamlit.testing.v1 import AppTest

    def app():
        from types import SimpleNamespace
        import streamlit as st
        from ui import mapview
        from ui.layer_manager import layer_manager
        from utils.state import initialize_state
        initialize_state()
        layer_manager()
        ss = st.session_state
        ss.setdefault("looked", [])
        ss.setdefault("map_0", {"last_clicked": {"lat": 11.9, "lng": 76.9}})
        if ss.layer_visibility["survey_numbers"]:
            mapview._follow_location(SimpleNamespace(
                look_up=lambda *a: ss.looked.append(a),
                selection=lambda: ss.looked[-1]))
        else:
            st.button("show", on_click=mapview._show_survey_numbers)
    at = AppTest.from_function(app, default_timeout=60).run()
    next(b for b in at.button if b.label == "show").click().run()
    assert not at.exception, at.exception
    assert at.checkbox(key="layer_survey_numbers").value
    at.run()
    assert at.session_state.looked == [(11.9, 76.9)]
    at.checkbox(key="layer_survey_numbers").uncheck().run()
    assert not at.session_state.layer_visibility["survey_numbers"]


def test_ticking_the_layer_moves_the_map_close_enough_to_read():
    """In a town the exact spot has no number, and the map used to stay
    so far out that the numbers around it could not be seen."""
    from streamlit.testing.v1 import AppTest

    def app():
        import streamlit as st
        from core import survey_numbers as sn
        from ui import mapview, survey_page as sp
        ss = st.session_state
        for k, v in {"lat": 11.92, "lon": 76.94, "map_zoom": 11}.items():
            ss.setdefault(k, v)

        def town(lat, lon):
            raise sn.SurveyError("inside a town")
        real, sn.at_point = sn.at_point, town
        try:
            mapview._follow_location(sp)
        finally:
            sn.at_point = real
    at = AppTest.from_function(app).run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss.map_zoom == 16 and ss.map_center == [11.92, 76.94]
    ss.map_zoom = 13                    # zooming out afterwards is kept
    at.run()
    assert at.session_state.map_zoom == 13


def test_click_on_the_main_map_opens_the_land(kgis):
    from streamlit.testing.v1 import AppTest

    def app():
        import folium
        import streamlit as st
        from ui import mapview, multimap, survey_page as sp
        ss = st.session_state
        ss.setdefault("layer_visibility", {"survey_numbers": True})
        ss.setdefault("input_method", "Manual Coordinates")
        ss.setdefault("map_zoom", 11)
        ss.setdefault("lat", 11.9)
        ss.setdefault("lon", 76.9)
        ss.setdefault("sv_followed", (11.9, 76.9))
        if ss.get("sv_tap"):
            mapview._follow_location(sp)
        ss.setdefault("clicks", 0)
        look = sp.look_up
        sp.look_up = lambda *a: (ss.update(clicks=ss.clicks + 1), look(*a))
        try:
            mapview._tapped_land({"last_clicked": {"lat": 11.9,
                                                   "lng": 76.9}})
        finally:
            sp.look_up = look
        m = folium.Map()
        sp.add_land(m, sp.saved_land(None)[0], fill=0)
        ss.html = m.get_root().render()
        ss.land = multimap._chosen_land()
    at = AppTest.from_function(app, default_timeout=60).run()
    assert not at.exception, at.exception
    assert at.session_state.clicks == 1             # not looked up again
    assert at.session_state.map_zoom == 16
    assert any("Survey no. 1, Hosamalangi" in h.value for h in at.subheader)
    assert "Survey no. 1" in at.session_state.html
    assert at.session_state.land["label"] == "Sy. 1, Hosamalangi"
    next(b for b in at.button if "Close land" in b.label).click().run()
    assert at.session_state.sv_pick is None and not at.exception


def _square(no, lat, lon, half=0.0005):
    ring = [[lon - half, lat - half], [lon + half, lat - half],
            [lon + half, lat + half], [lon - half, lat + half],
            [lon - half, lat - half]]
    g = json.dumps({"type": "Polygon", "coordinates": [ring]})
    return {"kgis_id": "25380", "survey_no": str(no), "found": 1,
            "acres": 1.0, "minx": lon - half, "miny": lat - half,
            "maxx": lon + half, "maxy": lat + half, "outline": g,
            "plots": "[]", "fetched_at": "2026-12-31"}


def test_only_the_nearest_numbers_are_shown(kgis):
    sn.village_by_lgd(619832)
    sn._save_surveys([_square(n, 11.5, 76.5 + n * 0.00101)
                      for n in range(25)][::-1])
    rows = sn.near(11.5, 76.5)
    assert [r["survey_no"] for r in rows] == [str(n) for n in range(20)]
    assert len(sn.as_geojson(rows)["features"]) == 20
    assert sn.as_geojson([]) is None
    assert sn.near(12.5, 76.5) == []


def test_neighbours_load_gently(monkeypatch):
    asked = []

    def land(lat, lon):
        asked.append(1)
        if len(asked) % 2:
            raise sn.SurveyError("road")
        return {"kgis_id": "1", "survey_no": str(len(asked))}
    monkeypatch.setattr(sn, "at_point", land)
    sn.load_near(11.9, 76.9)
    assert len(asked) <= 61

    def outside(lat, lon):
        asked.append(1)
        raise sn.OutsideKarnataka("x")
    asked.clear()
    monkeypatch.setattr(sn, "at_point", outside)
    sn.load_near(11.78, 77.0)
    assert len(asked) == 1

    def down(lat, lon):
        raise sn.NoAnswer("down")
    monkeypatch.setattr(sn, "at_point", down)
    with pytest.raises(sn.NoAnswer):
        sn.load_near(11.9, 76.9)


def test_typed_location_is_a_selection():
    from streamlit.testing.v1 import AppTest

    def app():
        from types import SimpleNamespace
        import streamlit as st
        from ui.mapview import _follow_location
        ss = st.session_state
        ss.setdefault("lat", 11.9)
        ss.setdefault("lon", 76.9)
        ss.setdefault("looked", [])
        _follow_location(SimpleNamespace(
            look_up=lambda *a: ss.looked.append(a),
            selection=lambda: ss.looked[-1] if ss.looked else None))
    at = AppTest.from_function(app).run()
    at.run()
    assert at.session_state.looked == [(11.9, 76.9)]
    at.session_state.sv_pick = {"survey_no": "1"}
    at.run()
    assert len(at.session_state.looked) == 1        # a click is kept
    at.session_state.lat = 11.95
    at.run()
    assert at.session_state.looked[-1] == (11.95, 76.9)


def test_new_land_does_not_rebuild_the_map(kgis, monkeypatch):
    """Clicks made while the map is rebuilt are lost, so new land goes in
    a feature group and the map itself stays the same."""
    import folium
    from streamlit_folium import _get_map_string, generate_js_hash
    from ui import survey_page as sp
    monkeypatch.setattr(sp.st, "session_state", {})
    land = sn.survey(sn.village_by_lgd(619832), "1")
    hashes = set()
    for rows in ([], [land]):
        m, group = folium.Map(), folium.FeatureGroup()
        sp.watch(m)
        sp.add_land(group, sn.as_geojson(rows), land=rows)
        hashes.add(generate_js_hash(_get_map_string(m), "k"))
    assert len(hashes) == 1


def test_first_click_keeps_the_view():
    """st_folium reports the map's start until the map itself answers."""
    from ui.mapview import _untouched
    start = {"center": {"lat": 11.9, "lng": 76.9}, "zoom": 11}
    assert _untouched(start, 11.9, 76.9) and _untouched(None, 11.9, 76.9)
    assert not _untouched({**start, "zoom": 16}, 11.9, 76.9)


def test_click_cut_short_by_a_rerun_is_not_lost(kgis, monkeypatch):
    from ui import survey_page as sp

    class State(dict):
        __getattr__, __setattr__ = dict.get, dict.__setitem__
    monkeypatch.setattr(sp.st, "session_state", State())
    out = {"last_clicked": {"lat": 11.9, "lng": 76.9}}
    assert sp.new_tap(out) == (11.9, 76.9)
    assert sp.new_tap(out) == (11.9, 76.9)          # never looked up
    sp.look_up(11.9, 76.9)
    assert sp.new_tap(out) is None


def test_card_is_ready_in_the_map_for_an_instant_click(kgis, monkeypatch):
    import folium
    from ui import survey_page as sp
    monkeypatch.setattr(sp.st, "session_state", {})
    land = sn.survey(sn.village_by_lgd(619832), "1")
    m = folium.Map()
    sp.watch(m)
    sp.add_land(m, sn.as_geojson([land]), land=[land])
    html = m.get_root().render()
    assert "Survey no. 1" in html and "Finding the survey number" in html
    assert "Directions" in html


def test_neighbours_load_once_after_the_land_is_shown(monkeypatch):
    from streamlit.testing.v1 import AppTest

    def app():
        import streamlit as st
        from core import survey_numbers as sn
        from ui import survey_page as sp
        ss = st.session_state
        ss.setdefault("asked", 0)
        ss.setdefault("sv_center", (12.3, 76.1))
        real = sp._load_near
        sp._load_near = lambda *a: ss.update(asked=ss.asked + 1)
        try:
            holder = st.empty()
            st.write("land")
            sp.load_neighbours(12.3, 76.1, holder)
        finally:
            sp._load_near = real
    at = AppTest.from_function(app).run()
    at.run()
    assert not at.exception and at.session_state.asked == 1
