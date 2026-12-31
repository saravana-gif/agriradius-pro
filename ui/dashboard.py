import streamlit as st

from ui import brand
from ui.sidebar import sidebar
from ui.layer_manager import layer_manager
from ui.mapview import mapview
from ui.results import results
from ui.project_panel import project_panel


# Use the FULL width available: when the sidebar is collapsed the map
# and report tables expand into the freed space.
_CSS = """
<style>
.block-container{ padding:3.4rem 2.2rem 2.5rem; max-width:100%; }
@media (max-width:640px){
  .block-container{ padding-left:.7rem; padding-right:.7rem; }
}
</style>
"""


def dashboard():

    st.markdown(_CSS, unsafe_allow_html=True)

    brand.frame("Ground", "Intel",
                "Satellite crop intelligence, live from Earth Engine")

    st.markdown(
        "<div class='or-note'>\U0001F6F0 <b>Free open-source build</b> "
        "(Google Earth Engine) on a shared monthly compute budget — "
        "please test mindfully: one heavy layer at a time, reasonable "
        "radius, no rapid repeat clicks. Live usage is in the sidebar's "
        "<b>Service health</b> panel.</div>",
        unsafe_allow_html=True)

    # All controls live in the collapsible sidebar - on mobile it
    # folds into a hamburger menu and the map/results get full width.
    with st.sidebar:
        from ui.help import help_button
        help_button()
        sidebar()
        st.divider()
        layer_manager()
        st.divider()
        project_panel()
        st.divider()
        from core.usage import health_panel
        health_panel()
        try:
            from core.usage import _repair_log_panel
            _repair_log_panel()
        except Exception:
            pass          # a diagnostics panel must never break the app

    mapview()

    st.divider()

    # Region reports (District / State / Multiple points) render
    # above the standard analysis tabs.
    _mode = st.session_state.get("mode", "")
    if _mode in ("District", "State", "Multiple points"):
        from ui import region_report as _rr
        if _mode == "District":
            _rr.district_report()
        elif _mode == "State":
            _rr.state_report()
        else:
            _rr.multipoint_report()
        st.divider()

    results()
