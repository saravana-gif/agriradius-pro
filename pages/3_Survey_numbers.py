import streamlit as st

st.set_page_config(page_title="Survey numbers", page_icon="🧾",
                   layout="centered")

from core.auth_gate import require_password  # noqa: E402

if not require_password():
    st.stop()

from ui.survey_page import survey_page  # noqa: E402

survey_page()
