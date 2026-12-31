"""Switched-off accounts stay out; reference tables stay in step."""

import datetime

import config
from core import auth_gate, msp, permissions


def test_disabled_company_account_is_refused(monkeypatch):
    rows = [{"email": "gone@oneroot.farm", "name": "", "role": "analyst",
             "active": False, "added_at": ""}]
    monkeypatch.setattr(permissions, "_load", lambda force=False: rows)
    said = []
    monkeypatch.setattr(auth_gate, "_denied",
                        lambda m, *a, **k: said.append(m))
    monkeypatch.setattr(auth_gate, "_domain", lambda: "oneroot.farm")
    assert auth_gate._authorise("gone@oneroot.farm") is None
    assert "turned off" in said[0]
    assert auth_gate._authorise("new@oneroot.farm")["role"] == "analyst"


def test_default_year_is_the_last_complete_one():
    this = datetime.date.today().year
    assert config.DEFAULT_YEAR == config.AVAILABLE_YEARS[0] == this - 1
    assert this in config.AVAILABLE_YEARS and 2023 in config.AVAILABLE_YEARS


def test_msp_table():
    assert msp.msp_for_commodity("Maize")["msp"] == 2410
    assert msp.msp_for_commodity("Copra")["year"] == "2027"


def test_identity_needs_a_real_sign_in(monkeypatch):
    class Ctx:
        headers = {}
    monkeypatch.setattr(auth_gate.st, "context", Ctx, raising=False)
    monkeypatch.setattr(auth_gate, "_native_configured", lambda: False)
    for headers, ok in (({"Host": "x.streamlit.app"}, False), ({}, False),
                        ({"Host": "localhost:8501"}, True),
                        ({"Host": "localhost.evil.com"}, False),
                        ({"Host": "x", "Cf-Access-Authenticated-User-Email":
                          "a@oneroot.farm"}, True)):
        Ctx.headers = headers
        assert auth_gate.identity_is_verified() is ok, headers


def test_thalavadi_villages_are_on_the_map():
    from gis.spatial import village_at_point
    v = village_at_point(11.7800, 77.0000)
    assert v["Taluk"] == "Thalavadi" and v["District"] == "Erode"
    assert "KARNATAKA" in village_at_point(11.9261, 76.9437)["State"].upper()


def test_district_list_follows_a_new_boundary_file(tmp_path, monkeypatch):
    from gis import admin_areas
    monkeypatch.setattr(admin_areas, "CACHE", tmp_path)
    (tmp_path / "district_index_tamilnadu.json").write_text('{"Old": [1]}')
    assert "Erode" in admin_areas.list_districts("tamilnadu")
