import streamlit as st

from config import FAVICON_PATH

st.set_page_config(page_title="Field report", page_icon=str(FAVICON_PATH),
                   layout="centered")

from core.auth_gate import require_password  # noqa: E402
from ui import brand  # noqa: E402

brand.apply()

if not require_password():
    st.stop()

from ui.field_report_page import field_report_page  # noqa: E402

field_report_page()
