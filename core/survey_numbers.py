"""Survey numbers on the map (Karnataka), fetched on demand and saved.

SOURCE
------
K-GIS, run by KSRSAC - the agency behind Dishaank. Its Web API page
(https://kgis.ksrsac.in/kgis/webapi.aspx) documents these GET services
with their URLs; they answered without a key when checked 2026-12-31:

    getlocationdetails   point -> village + survey number
    kgisadminhierarchy   LGD village code -> K-GIS village id
    geomForSurveyNum     K-GIS village id + survey number -> outlines

Quirks found by testing, not documented:
  * geomForSurveyNum returns UTM 43N metres even when asked for DD.
  * One survey number comes back as SEVERAL polygons that tile it.
    They look like hissa plots but carry no hissa number, so we show
    them as "plots" and let staff record the hissa from the RTC.
  * `surveyno` (list numbers in a village) returned nothing here, so a
    whole village is read by counting up from 1.
  * surveynum "0" means no survey number is mapped at that point.

TERMS: free, but K-GIS forbids commercial use, warns against data
misuse, and says the maps are not for legal use. The owner confirmed
NGO use and chose ON DEMAND (2026-12-31): fetch what staff open, keep
it, never sweep a district.

Tamil Nadu (Thalavadi) publishes no open survey API - its viewer needs
a login. There staff save the number they read at a tapped point.

Everything is kept in data/store/survey.sqlite (gitignored, survives
deploys). No Streamlit import here.
"""

import datetime
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager

from config import PROJECT_ROOT

BASE = "https://kgis.ksrsac.in:9000/genericwebservices/ws"
DB_PATH = PROJECT_ROOT / "data" / "store" / "survey.sqlite"
TIMEOUT = 25
SQM_PER_ACRE = 4046.8564224

# Districts offered in the village picker. Tapping works anywhere in
# Karnataka; add a district here once a village in it has been checked.
DISTRICTS = ["Chamarajanagar"]

# Village read: gentle on a government server, and stop once this many
# numbers in a row do not exist (villages have small gaps).
WORKERS = 3
MISS_LIMIT = 40
MAX_NUMBER = 3000

RTC_URL = "https://landrecords.karnataka.gov.in/service2/"
TN_VIEWER_URL = "https://tngis.tn.gov.in/apps/gi_viewer/"

DISCLAIMER = ("Source: K-GIS (KSRSAC). For guidance only - not a legal "
              "boundary. Non-commercial use.")

RTC_COLUMNS = ("restriction", "court_stay", "conversion", "mutation",
               "period")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS village (
    kgis_id   TEXT PRIMARY KEY,
    lgd       TEXT, name TEXT, hobli TEXT, taluk TEXT, district TEXT,
    complete  INTEGER NOT NULL DEFAULT 0    -- whole village read
);
CREATE INDEX IF NOT EXISTS village_lgd ON village (lgd);
CREATE TABLE IF NOT EXISTS survey (
    kgis_id   TEXT NOT NULL,
    survey_no TEXT NOT NULL,
    found     INTEGER NOT NULL,             -- 0 = no such number
    acres     REAL,
    minx REAL, miny REAL, maxx REAL, maxy REAL,
    outline   TEXT,                         -- GeoJSON geometry, 4326
    plots     TEXT,                         -- [{key, acres, geometry}]
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (kgis_id, survey_no)
);
CREATE INDEX IF NOT EXISTS survey_box ON survey (minx, maxx, miny, maxy);
-- Typed in by staff: hissa of a K-GIS plot, or a Tamil Nadu number.
CREATE TABLE IF NOT EXISTS staff_label (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    kgis_id   TEXT, survey_no TEXT NOT NULL, plot_key TEXT,
    hissa     TEXT NOT NULL DEFAULT '',
    village   TEXT, state TEXT, lat REAL, lon REAL,
    officer   TEXT, saved_at TEXT NOT NULL
);
-- Typed in by staff from the RTC. PERSONAL DATA: read it only through
-- owners(), which limits who sees what.
CREATE TABLE IF NOT EXISTS owner_record (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    kgis_id   TEXT, survey_no TEXT NOT NULL,
    hissa     TEXT NOT NULL DEFAULT '',
    owner     TEXT NOT NULL,
    extent    TEXT, land_type TEXT, note TEXT,
    village   TEXT, state TEXT, lat REAL, lon REAL,
    officer   TEXT NOT NULL, saved_at TEXT NOT NULL
);
"""


class SurveyError(Exception):
    """A message fit to show to staff."""


class NoAnswer(SurveyError):
    """The K-GIS server is down or slow."""


class OutsideKarnataka(SurveyError):
    """K-GIS does not cover this point."""


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


@contextmanager
def _db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(DB_PATH), timeout=20)) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(_SCHEMA)
        have = {r["name"] for r in
                con.execute("PRAGMA table_info(owner_record)")}
        for col in RTC_COLUMNS:         # added after the first release
            if col not in have:
                con.execute(f"ALTER TABLE owner_record ADD COLUMN {col} "
                            "TEXT")
        with con:
            yield con


def clean_number(text):
    """'151/2' or ' 151 ' -> '151'. K-GIS only knows the main number."""
    m = re.match(r"\s*0*(\d{1,4})\s*(?:[/*\-].*)?$", str(text or ""))
    if not m or m.group(1) == "0":
        raise SurveyError("Type a survey number such as 151 or 151/2.")
    return m.group(1)


def _get(path, params=None):
    import requests
    try:
        r = requests.get(f"{BASE}/{path}", params=params, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError) as e:
        raise NoAnswer(
            "The K-GIS server did not answer. Try again in a minute; "
            "places already opened still work.") from e


# ---------------------------------------------------------------- villages
def _save_village(row):
    with _db() as con:
        con.execute(
            "INSERT INTO village (kgis_id, lgd, name, hobli, taluk, "
            "district) VALUES (:kgis_id, :lgd, :name, :hobli, :taluk, "
            ":district) ON CONFLICT(kgis_id) DO UPDATE SET lgd=:lgd, "
            "name=:name, hobli=:hobli, taluk=:taluk, district=:district",
            row)


def village_by_lgd(lgd):
    """Village dict for an LGD code (asks K-GIS once, then saved)."""
    lgd = str(lgd or "").strip()
    if not lgd.isdigit() or lgd == "0":
        raise SurveyError("This village has no code to look it up by.")
    with _db() as con:
        r = con.execute("SELECT * FROM village WHERE lgd=?",
                        (lgd,)).fetchone()
    if r:
        return dict(r)
    j = _get("kgisadminhierarchy", {"deptcode": "01", "applncode": "0102",
                                    "code": lgd, "type": "lgd"})
    j = j[0] if isinstance(j, list) and j else {}
    if not j.get("kgisvillageid"):
        raise SurveyError("K-GIS has no survey map under this village's "
                          "code. Towns are often missing.")

    def t(k):
        return str(j.get(k) or "").strip()

    row = {"kgis_id": t("kgisvillageid"), "lgd": lgd,
           "name": t("villageName"), "hobli": t("hobliName"),
           "taluk": t("talukName"), "district": t("districtName")}
    _save_village(row)
    return {**row, "complete": 0}


# ----------------------------------------------------------------- outlines
def _parse(rows):
    """K-GIS polygons (UTM 43N) -> (outline, plots) in lat/lon."""
    from pyproj import Transformer
    from shapely import wkt
    from shapely.geometry import mapping
    from shapely.ops import transform, unary_union

    to_ll = Transformer.from_crs(32643, 4326, always_xy=True).transform
    plots, shapes = [], []
    for r in rows if isinstance(rows, list) else []:
        text = str(r.get("geom") or "")
        if not text.upper().startswith(("POLYGON", "MULTIPOLYGON")):
            continue
        g = wkt.loads(text)
        g = g if g.is_valid else g.buffer(0)
        if g.is_empty:
            continue
        shapes.append(g)
        p = to_ll(*g.representative_point().coords[0])
        plots.append({"key": f"{p[1]:.6f},{p[0]:.6f}",
                      "acres": round(g.area / SQM_PER_ACRE, 2),
                      "geometry": mapping(transform(to_ll, g))})
    if not shapes:
        return None, []
    whole = unary_union(shapes)
    plots.sort(key=lambda p: -p["acres"])
    return {"acres": round(whole.area / SQM_PER_ACRE, 2),
            "shape": transform(to_ll, whole)}, plots


def _fetch(kgis_id, number):
    """Ask K-GIS for one survey number -> row for the survey table."""
    from shapely.geometry import mapping
    whole, plots = _parse(_get(f"geomForSurveyNum/{kgis_id}/{number}/DD"))
    row = {"kgis_id": str(kgis_id), "survey_no": str(number), "found": 0,
           "acres": None, "minx": None, "miny": None, "maxx": None,
           "maxy": None, "outline": None, "plots": None,
           "fetched_at": _now()}
    if whole:
        b = whole["shape"].bounds
        row.update(found=1, acres=whole["acres"], minx=b[0], miny=b[1],
                   maxx=b[2], maxy=b[3],
                   outline=json.dumps(mapping(whole["shape"])),
                   plots=json.dumps(plots))
    return row


def _save_surveys(rows):
    with _db() as con:
        con.executemany(
            "INSERT OR REPLACE INTO survey VALUES (:kgis_id, :survey_no, "
            ":found, :acres, :minx, :miny, :maxx, :maxy, :outline, :plots, "
            ":fetched_at)", rows)


def _out(row, village=None):
    d = dict(row)
    d["outline"] = json.loads(d["outline"])
    d["plots"] = json.loads(d["plots"])
    if village:
        d.update({k: village[k] for k in
                  ("name", "hobli", "taluk", "district")})
    return d


def survey(village, number):
    """One survey number of a village, with its outline and plots."""
    number = clean_number(number)
    with _db() as con:
        r = con.execute("SELECT * FROM survey WHERE kgis_id=? AND "
                        "survey_no=? AND found=1",
                        (village["kgis_id"], number)).fetchone()
    if r is None:
        r = _fetch(village["kgis_id"], number)
        _save_surveys([r])
    if not r["found"]:
        raise SurveyError(f"K-GIS has no survey number {number} in "
                          f"{village['name']}.")
    return _out(r, village)


def saved_at_point(lat, lon):
    """Saved survey containing the point, or None. No network."""
    from shapely.geometry import Point, shape
    p = Point(lon, lat)
    with _db() as con:
        rows = con.execute(
            "SELECT s.*, v.name, v.hobli, v.taluk, v.district FROM survey "
            "s JOIN village v USING (kgis_id) WHERE found=1 AND minx<=? "
            "AND maxx>=? AND miny<=? AND maxy>=?",
            (lon, lon, lat, lat)).fetchall()
    for r in rows:
        if shape(json.loads(r["outline"])).contains(p):
            return _out(r)
    return None


def at_point(lat, lon):
    """Survey number under a tapped point (saved copy first)."""
    hit = saved_at_point(lat, lon)
    if hit:
        return hit
    j = _get("getlocationdetails",
             {"coordinates": f"{lat:.6f},{lon:.6f}", "type": "dd"})
    j = j[0] if isinstance(j, list) and j else {}
    if "outside" in str(j.get("message", "")).lower():
        raise OutsideKarnataka("This point is outside Karnataka.")
    if str(j.get("type", "")).lower() == "urban":
        raise SurveyError("This point is inside a town. K-GIS gives survey "
                          "numbers for villages only.")
    number = str(j.get("surveynum") or "").strip()
    m = re.match(r"0*([1-9]\d{0,3})(?!\d)", number)
    if not m:
        raise SurveyError(
            f"No survey number is mapped at this point"
            f"{' in ' + j['villageName'] if j.get('villageName') else ''}. "
            f"It may be a road, stream, tank or town land.")
    return survey(village_by_lgd(j.get("LGD_VillageCode")), m.group(1))


NEAR = 20               # the owner's limit: more cannot be read on a map
# Metres out and points per ring. Farm numbers here are 100-300 m wide.
RINGS = ((70, 6), (150, 10), (260, 12), (400, 14), (560, 18))


def _around(lat, lon, metres, n):
    from math import cos, pi, radians, sin
    for i in range(n):
        a = 2 * pi * i / n
        yield (lat + metres * sin(a) / 110574,
               lon + metres * cos(a) / (111320 * cos(radians(lat))))


def near(lat, lon, limit=NEAR):
    """The saved survey numbers closest to a point, nearest first."""
    from math import cos, radians
    from shapely.affinity import scale
    from shapely.geometry import Point, shape
    box = 0.02                                          # about 2 km
    with _db() as con:
        rows = con.execute(
            "SELECT s.*, v.name, v.hobli, v.taluk, v.district FROM survey "
            "s JOIN village v USING (kgis_id) WHERE found=1 AND minx<=? "
            "AND maxx>=? AND miny<=? AND maxy>=?",
            (lon + box, lon - box, lat + box, lat - box)).fetchall()
    kx, at = cos(radians(lat)), Point(lon, lat)

    def far(r):
        g = shape(json.loads(r["outline"]))
        return scale(g, kx, 1, origin=(lon, lat)).distance(at)
    return [_out(r) for r in sorted(rows, key=far)[:limit]]


def load_near(lat, lon, limit=NEAR):
    """Ask K-GIS what lies around a point until `limit` numbers are
    known. At most 61 small questions, and none for land already saved."""
    seen = set()

    def ask(p):
        try:
            s = at_point(*p)
            return s["kgis_id"], s["survey_no"]
        except NoAnswer:
            raise
        except OutsideKarnataka:
            return "outside"
        except SurveyError:
            return None                 # road, tank or town: no number

    with ThreadPoolExecutor(WORKERS) as pool:
        for ring in (((0, 1),) + RINGS):
            hits = set(pool.map(ask, _around(lat, lon, *ring)))
            if hits == {"outside"}:
                break
            seen |= hits - {None, "outside"}
            if len(seen) >= limit:
                break


def load_village(village, progress=None):
    """Read every survey number of ONE village. Returns count found.

    Saved in batches, so an interrupted read carries on where it
    stopped. A failed request aborts before `complete` is set: a server
    error must never be recorded as "no such number".
    """
    kid = village["kgis_id"]
    with _db() as con:
        have = {r["survey_no"]: r["found"] for r in con.execute(
            "SELECT survey_no, found FROM survey WHERE kgis_id=?", (kid,))}
    misses = found = 0
    step = WORKERS * 4
    with ThreadPoolExecutor(WORKERS) as pool:
        for start in range(1, MAX_NUMBER, step):
            nums = [str(n) for n in range(start, start + step)]
            rows = list(pool.map(lambda n: _fetch(kid, n),
                                 [n for n in nums if n not in have]))
            if rows:
                _save_surveys(rows)
                have.update({r["survey_no"]: r["found"] for r in rows})
            for n in nums:
                misses = 0 if have[n] else misses + 1
                found += have[n]
            if progress:
                progress(start + step - 1, found)
            if misses >= MISS_LIMIT:
                break
    if found:
        with _db() as con:
            con.execute("UPDATE village SET complete=1 WHERE kgis_id=?",
                        (kid,))
    return found


def is_complete(kgis_id):
    with _db() as con:
        r = con.execute("SELECT complete FROM village WHERE kgis_id=?",
                        (str(kgis_id),)).fetchone()
    return bool(r and r["complete"])


def geojson(bounds=None, kgis_id=None, limit=4000):
    """Saved surveys as (GeoJSON, total). Filter by box or village."""
    sql = ("SELECT s.survey_no, s.acres, s.outline, v.name FROM survey s "
           "JOIN village v USING (kgis_id) WHERE found=1")
    args = []
    if kgis_id:
        sql += " AND s.kgis_id=?"
        args.append(str(kgis_id))
    if bounds:
        sql += " AND maxx>=? AND minx<=? AND maxy>=? AND miny<=?"
        args += [bounds[0], bounds[2], bounds[1], bounds[3]]
    with _db() as con:
        rows = con.execute(sql, args).fetchall()
    return as_geojson(rows[:limit]), len(rows)


def as_geojson(rows):
    """Survey rows -> GeoJSON for the maps, or None."""
    feats = [{"type": "Feature", "geometry": (
                  json.loads(r["outline"]) if isinstance(r["outline"], str)
                  else r["outline"]),
              "properties": {"_fill": "#ffd54f",
                             "survey_no": r["survey_no"],
                             "district": f"{r['name']} - Sy. "
                                         f"{r['survey_no']}",
                             "val": f"{r['acres']:.2f} ac"}}
             for r in rows]
    return ({"type": "FeatureCollection", "features": feats}
            if feats else None)


# ------------------------------------------------------------- staff labels
def _clean_label(survey_no, hissa):
    survey_no = str(survey_no or "").strip()[:20]
    hissa = str(hissa or "").strip()[:20]
    ok = r"[\w/\-*. ]+"
    if not re.fullmatch(ok, survey_no) or (
            hissa and not re.fullmatch(ok, hissa)):
        raise SurveyError("Use only letters, numbers, / and - here.")
    return survey_no, hissa


def save_label(survey_no, hissa="", kgis_id=None, plot_key=None,
               village="", state="Karnataka", lat=None, lon=None,
               officer=""):
    """Record what staff read from the official record."""
    survey_no, hissa = _clean_label(survey_no, hissa)
    with _db() as con:
        con.execute(
            "INSERT INTO staff_label (kgis_id, survey_no, plot_key, hissa, "
            "village, state, lat, lon, officer, saved_at) VALUES "
            "(?,?,?,?,?,?,?,?,?,?)",
            (kgis_id, survey_no, plot_key, hissa, village, state, lat, lon,
             officer, _now()))


def hissas(kgis_id, survey_no):
    """{plot_key: hissa} - the newest entry for each plot."""
    with _db() as con:
        return {r["plot_key"]: r["hissa"] for r in con.execute(
            "SELECT plot_key, hissa FROM staff_label WHERE kgis_id=? AND "
            "survey_no=? AND plot_key IS NOT NULL ORDER BY id",
            (str(kgis_id), str(survey_no)))}


def point_labels(state="Tamil Nadu"):
    """Numbers staff saved at a point, where no survey map is open."""
    with _db() as con:
        return [dict(r) for r in con.execute(
            "SELECT * FROM staff_label WHERE state=? AND lat IS NOT NULL "
            "ORDER BY id", (state,))]


# ------------------------------------------------------------ owner details
SPOT_DEG = 0.0003       # ~30 m: "the same spot" where no map gives an id


def save_owner(survey_no, hissa, owner, officer, extent="", land_type="",
               note="", kgis_id=None, village="", state="Karnataka",
               lat=None, lon=None):
    """Keep what one officer read in the RTC for one hissa. Saving again
    replaces that officer's entry; an empty name deletes it. Returns
    "saved" or "deleted"."""
    survey_no, hissa = _clean_label(survey_no, hissa)
    officer = str(officer or "").strip().lower()
    if not officer:
        raise SurveyError("Sign in first, so the entry has a name on it.")
    owner = str(owner or "").strip()[:200]
    with _db() as con:
        con.execute(
            "DELETE FROM owner_record WHERE survey_no=? AND hissa=? AND "
            "officer=? AND " + _PLACE,
            (survey_no, hissa, officer, *_place(kgis_id, lat, lon)))
        if not owner:
            return "deleted"
        con.execute(
            "INSERT INTO owner_record (kgis_id, survey_no, hissa, owner, "
            "extent, land_type, note, village, state, lat, lon, officer, "
            "saved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (None if kgis_id is None else str(kgis_id), survey_no, hissa,
             owner, str(extent or "").strip()[:40], land_type,
             str(note or "").strip()[:300], village, state, lat, lon,
             officer, _now()))
    return "saved"


def save_rtc(text, pick, officer, lat=None, lon=None):
    """Save every owner in a pasted Bhoomi page. Returns the hissa label.

    Refuses a page for other land than `pick`: a name on the wrong land
    is worse than none."""
    from core import bhoomi_text as bt
    try:
        r = bt.parse(text)
    except bt.NotBhoomi as e:
        raise SurveyError(str(e)) from e
    if (clean_number(r["survey_no"]) != str(pick["survey_no"])
            or not bt.same_village(r["village"], pick["name"])):
        raise SurveyError(
            f"That record is for survey {r['survey_no']}, {r['village']}, "
            f"but the map is on survey {pick['survey_no']}, "
            f"{pick['name']}. Nothing was saved.")
    survey_no, hissa = _clean_label(pick["survey_no"], bt.label(r))
    officer = str(officer or "").strip().lower()
    if not officer:
        raise SurveyError("Sign in first, so the entry has a name on it.")
    kid, now = str(pick["kgis_id"]), _now()
    with _db() as con:
        con.execute("DELETE FROM owner_record WHERE kgis_id=? AND "
                    "survey_no=? AND hissa=? AND officer=?",
                    (kid, survey_no, hissa, officer))
        con.executemany(
            "INSERT INTO owner_record (kgis_id, survey_no, hissa, owner, "
            "extent, land_type, restriction, court_stay, conversion, "
            "mutation, period, village, state, lat, lon, officer, "
            "saved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(kid, survey_no, hissa, o["owner"][:200], o["extent"][:40],
              o["land_type"][:40], o["restriction"][:80],
              o["court_stay"][:80], o["conversion"][:80], r["mutation"],
              r["period"][:80], pick["name"], "Karnataka", lat, lon,
              officer, now) for o in r["owners"]])
    return hissa


def saved_hissas(kgis_id, survey_no):
    """Hissas that have owner details saved. No names, so for everyone."""
    with _db() as con:
        return [r[0] for r in con.execute(
            "SELECT DISTINCT hissa FROM owner_record WHERE kgis_id=? AND "
            "survey_no=? ORDER BY CAST(hissa AS INTEGER), hissa",
            (str(kgis_id), str(survey_no)))]


def newest(rows):
    """{hissa: rows} keeping only the latest save of each hissa."""
    out = {}
    for r in rows:
        old = out.get(r["hissa"])
        key = (r["saved_at"], r["officer"])
        if not old or key > (old[0]["saved_at"], old[0]["officer"]):
            out[r["hissa"]] = [r]
        elif key == (old[0]["saved_at"], old[0]["officer"]):
            old.append(r)
    return out


_PLACE = ("((kgis_id IS NOT NULL AND kgis_id=?) OR (kgis_id IS NULL AND "
          "? AND abs(lat-?)<? AND abs(lon-?)<?))")


def _place(kgis_id, lat, lon):
    spot = kgis_id is None and lat is not None and lon is not None
    return (None if kgis_id is None else str(kgis_id), spot,
            lat, SPOT_DEG, lon, SPOT_DEG)


def owners(allowed, kgis_id=None, survey_no=None, lat=None, lon=None):
    """Owner entries for a survey number, or for a spot. `allowed` is
    auth_gate.can_see_owner_details(): without it nothing is returned."""
    if not allowed:
        return []
    sql = "SELECT * FROM owner_record WHERE " + _PLACE
    args = list(_place(kgis_id, lat, lon))
    if survey_no is not None:
        sql += " AND survey_no=?"
        args.append(str(survey_no))
    with _db() as con:
        return [dict(r) for r in con.execute(sql + " ORDER BY CAST(hissa AS "
                                             "INTEGER), hissa, id",
                                             args)]
