"""Page 1: Funnel Overview & Trends (Phase 5 MVP)."""

from __future__ import annotations

import streamlit as st

from dashboard.components.charts import build_funnel_chart, build_trend_chart
from dashboard.components.kpi_cards import render_empty_state, render_kpi_strip
from dashboard.data_access import STAGE_LABELS

st.header("Overview — Vehicle Loan Funnel")
st.caption("Where applicants drop off between application and disbursement.")

bundle = st.session_state["dash_bundle"]
if bundle.get("empty"):
    render_empty_state()
    st.stop()

render_kpi_strip(bundle)
st.divider()

h = bundle["headline"]
col_left, col_right = st.columns([1.15, 1.05])
with col_left:
    st.subheader("Loan funnel (share of all applications)")
    st.plotly_chart(
        build_funnel_chart(bundle["funnel"], int(h["disbursed_apps"]), int(h["total_apps"])),
        use_container_width=True,
    )

with col_right:
    st.subheader("Stage-by-stage breakdown")
    fdf = bundle["funnel"].copy()
    fdf["Stage"] = fdf["stage_name"].map(lambda s: STAGE_LABELS.get(s, s))
    fdf["Conv. %"] = fdf["stage_conversion_rate"].apply(
        lambda v: f"{v * 100:.1f}%" if v == v else "N/A"
    )
    display_cols = {
        "Stage": "Stage",
        "entrants": "In",
        "mature_entrants": "Decided",
        "completed": "Done",
        "dropped_off": "Dropped",
        "rejected": "Rejected",
        "stalled": "Stalled",
        "in_progress": "Open",
        "Conv. %": "Conv. %",
    }
    st.dataframe(
        fdf[list(display_cols.keys())].rename(columns=display_cols),
        hide_index=True,
        use_container_width=True,
    )
    st.caption(
        "‘Decided’ excludes applications still in progress (< 7 days idle) at that stage; "
        "earlier stages they already completed still count under ‘Done’."
    )

st.divider()
st.subheader("Disbursal rate trend (decided applications)")
granularity = st.radio("View trend by", ["Monthly", "Weekly"], horizontal=True)
trend_df = bundle["monthly"] if granularity == "Monthly" else bundle["weekly"]
if trend_df["is_incomplete"].any():
    st.info(
        "Hollow orange markers show **incomplete recent periods** that still contain "
        "in-progress applications (or fall within the 7-day stall window). "
        "Rates for those periods can still move as applications finish."
    )
st.plotly_chart(build_trend_chart(trend_df, granularity), use_container_width=True)
