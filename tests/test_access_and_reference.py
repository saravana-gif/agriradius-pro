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
