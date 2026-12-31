"""Read the text a person copied from their own Bhoomi RTC page.

Bhoomi has no open service for owner and hissa: its page needs a
personal login and a CAPTCHA. So staff open it themselves, copy the
page and paste it here. Nothing in this app contacts Bhoomi.

Checked against the live page on 2026-12-31. Copied, the owner table is
tab separated and the rest is "Name : value" lines. No Streamlit here.
"""

import difflib
import re

COLUMNS = ("owner", "extent", "land_type", "restriction", "court_stay",
           "conversion")


class NotBhoomi(ValueError):
    """The text is not an opened RTC. The message is fit for staff."""


def _field(text, name):
    m = re.search(rf"^[ \t]*{name}[ \t]*:[ \t]*(.*?)[ \t]*$", text,
                  re.M | re.I)
    return m.group(1).strip() if m else ""


def acres(extent):
    """'1.20.8' (acre.gunta.anna) -> 1.51. None if it is not that."""
    m = re.fullmatch(r"\s*(\d+)[.\-](\d+)(?:[.\-](\d+(?:\.\d+)?))?\s*",
                     str(extent or ""))
    if not m or int(m.group(2)) >= 40:
        return None
    return round(int(m.group(1)) + int(m.group(2)) / 40
                 + float(m.group(3) or 0) / 640, 2)


def parse(text):
    """Copied page -> dict with `owners`, a list of COLUMNS dicts."""
    text = str(text or "").replace("\r\n", "\n").replace("\xa0", " ")
    head = re.search(r"^[ \t]*Owner[ \t]*\t.*Extent.*$", text, re.M | re.I)
    out = {"village": _field(text, "Village"),
           "survey_no": _field(text, "Survey Number"),
           "surnoc": _field(text, "Surnoc"),
           "hissa": _field(text, "Hissa No"),
           "period": _field(text, "Period"),
           "mutation": "", "owners": []}
    if not head or not out["survey_no"]:
        raise NotBhoomi(
            "That is not a complete Bhoomi record. In Bhoomi, open the "
            "record until the owner's name shows, then select the whole "
            "page, copy it and paste it here.")
    m = re.search(r"mutation in progress[^:\n]*:[ \t]*(\w+)", text, re.I)
    out["mutation"] = m.group(1) if m else ""
    for line in text[head.end():].lstrip("\n").split("\n"):
        cells = [c.strip() for c in line.split("\t")]
        if len(cells) < 3:
            if line.strip():
                break               # "Details": the table has ended
            continue
        if cells[0]:
            cells += [""] * (len(COLUMNS) - len(cells))
            out["owners"].append(dict(zip(COLUMNS, cells)))
    if not out["owners"]:
        raise NotBhoomi("No owner is listed in that record.")
    return out


def label(record):
    """Surnoc and hissa as one label: '1', 'A/1', '' for none."""
    parts = [str(record.get(k) or "").strip() for k in ("surnoc", "hissa")]
    return "/".join(p for p in parts if p and p != "*")


def same_village(a, b):
    """Bhoomi and K-GIS spell villages differently: Galipura, Gaalipura."""
    a, b = (re.sub(r"[^a-z]", "", str(s or "").lower()) for s in (a, b))
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.7
