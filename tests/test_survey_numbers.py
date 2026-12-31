"""Survey numbers: K-GIS client, saved copies, page. No network."""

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
