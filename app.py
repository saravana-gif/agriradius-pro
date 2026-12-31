import streamlit as st

from config import APP_NAME, FAVICON_PATH

# Must be the first Streamlit command
st.set_page_config(
    page_title=APP_NAME,
    page_icon=str(FAVICON_PATH),
    layout="wide",
    initial_sidebar_state="expanded"
)

from core.auth_gate import require_password
from ui import brand
from gee.auth import initialize
from utils.state import initialize_state
from ui.dashboard import dashboard


@st.cache_resource
def _boundary_bootstrap():
    """Kick off the one-shot data fetchers in the background (each
    exits immediately when its data is already present). Runs once per
    server process; never blocks the UI.

    The server is the only place these can run: it has open internet
    and an Indian IP, which several of these government services
    require. Nothing here needs a shell session - a deploy is enough.
    """
    import subprocess
    import sys as _sys
    from config import PROJECT_ROOT

    import os

    # The Minor Irrigation Census harvester needs the data.gov.in key -
    # the same one the mandi prices already use.
    env = dict(os.environ)
    try:
        from core.secrets import get as _secret
        key = _secret("DATA_GOV_API_KEY")
        if key:
            env["DATA_GOV_API_KEY"] = str(key)
    except Exception:
        pass

    # Log, do not discard. These fetchers repair bundled data, and
    # sending their output to DEVNULL meant a fetcher could fail on
    # every restart for weeks with nothing to show for it - which is
    # how Tamil Nadu's boundaries stayed broken. A log file costs
    # nothing and turns "it should have fixed itself" into something
    # checkable.
    logdir = PROJECT_ROOT / "logs"
    try:
        logdir.mkdir(exist_ok=True)
    except Exception:
        logdir = None

    for script in ("fetch_boundaries.py",
                   "fetch_wris_command_areas.py",
                   "fetch_mi_census.py"):
        try:
            if logdir is not None:
                log = open(logdir / f"{script}.log", "ab", buffering=0)
                out = err = log
            else:
                out = err = subprocess.DEVNULL
            subprocess.Popen(
                ["nice", "-n", "10", _sys.executable,
                 str(PROJECT_ROOT / "scripts" / script)],
                stdout=out, stderr=err, env=env)
        except Exception:
            continue
    return True


_boundary_bootstrap()
brand.apply()

# Shared-password gate (only active if APP_PASSWORD is set in secrets).
if not require_password():
    st.stop()

initialize()
initialize_state()

dashboard()
