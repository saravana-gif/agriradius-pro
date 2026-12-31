"""Central configuration for AgriRadius Pro.

All application-wide constants live here. Do not hardcode paths or
credentials elsewhere in the codebase.
"""

from datetime import date
from pathlib import Path

# --- Google Earth Engine ---
PROJECT_ID = "agriradius"

# --- Paths ---
PROJECT_ROOT = Path(__file__).resolve().parent
BOUNDARIES_DIR = PROJECT_ROOT / "boundaries"
LOGOS_DIR = PROJECT_ROOT / "assets" / "logos"
LOGO_PATH = LOGOS_DIR / "oneroot_horizontal_orange.png"   # PDF, cards
LOGO_SVG_PATH = LOGOS_DIR / "oneroot_horizontal_orange.svg"
LEAF_SVG_PATH = LOGOS_DIR / "oneroot_leaf.svg"
FAVICON_PATH = LOGOS_DIR / "oneroot_leaf.png"

# --- App defaults ---
APP_NAME = "OneRoot Ground Intel"
COMPANY = "OneRoot (ENP Farms Private Limited)"
APP_VERSION = "0.9.0"
DEFAULT_LAT = 11.923456
DEFAULT_LON = 76.940123
DEFAULT_RADIUS_KM = 10
# Default to the most recent COMPLETE year: the crop detectors
# (plantation / maize / paddy / coconut) are calibrated on full-year
# phenology, so a partial current year makes their layers read empty.
# The current year is still selectable for current-season classifier
# work (field_calib.py), just not the default.
# Worked out from the date so nobody has to edit this each January.
_THIS_YEAR = date.today().year
DEFAULT_YEAR = _THIS_YEAR - 1
AVAILABLE_YEARS = [*range(DEFAULT_YEAR, 2022, -1), _THIS_YEAR]
