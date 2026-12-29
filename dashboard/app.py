"""Main entrypoint for the NBFC Loan Funnel Intelligence Streamlit dashboard (Phase 5 MVP)."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure repo root is on sys.path when launched via `streamlit run dashboard/app.py`.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import streamlit as st

from dashboard.components.filters import render_sidebar_filters
from dashboard.components.kpi_cards import render_app_header, render_disclaimer_banner
from dashboard.data_access import data_ready, db_cache_key, load_metadata, query_filtered_bundle

st.set_page_config(
    page_title="NBFC Loan Funnel Intelligence",
    page_icon="📊",
    layout="wide",
)

if not data_ready():
    try:
        with st.spinner(
            "Building synthetic dataset, database, and analytics outputs for first-time setup..."
        ):
            from src.run_pipeline import run_pipeline

            run_pipeline()
    except Exception as exc:
        st.error(
            f"Automatic data pipeline build failed: {type(exc).__name__}: {exc}"
        )
        st.exception(exc)
        st.stop()

    if not data_ready():
        st.error(
            "The pipeline finished, but the expected database or processed outputs "
            "are still missing (`data/nbfc_funnel.duckdb`, `data/processed/recommendations.json`)."
        )
        st.stop()

pages = [
    st.Page("pages/1_Overview.py", title="Overview", icon="🏠", default=True),
    st.Page("pages/2_Dropoff_Reasons.py", title="Drop-off Reasons", icon="📉"),
    st.Page("pages/3_Channel_Performance.py", title="Channel Performance", icon="🔀"),
    st.Page("pages/4_Turnaround_Time.py", title="Turnaround Time", icon="⏱️"),
    st.Page("pages/5_Recommendations.py", title="Recommendations", icon="💡"),
]

# Resolve active page BEFORE rendering sidebar filters so we can hide filters
# on the Recommendations page (which reflects the full dataset).
nav = st.navigation(pages)

cache_key = db_cache_key()
meta = load_metadata(cache_key)
st.session_state["dash_meta"] = meta
st.session_state["dash_cache_key"] = cache_key

if nav.title != "Recommendations":
    channels, vehicles, start_d, end_d = render_sidebar_filters(meta)
    st.session_state["dash_bundle"] = query_filtered_bundle(
        cache_key, channels, vehicles, start_d, end_d
    )

# Persistent shared header and synthetic-data disclaimer on every page
render_app_header()
render_disclaimer_banner(meta)

nav.run()
