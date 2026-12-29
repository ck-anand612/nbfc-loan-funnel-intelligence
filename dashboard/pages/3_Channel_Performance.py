"""Page 3: Channel Performance Comparison (Phase 5 MVP)."""

from __future__ import annotations

import streamlit as st

from dashboard.components.charts import build_channel_stage_chart
from dashboard.components.kpi_cards import fmt_hours, fmt_pct, render_empty_state
from dashboard.data_access import CHANNEL_LABELS

st.header("Channel Performance")
st.caption("Comparing Vehicle Dealership, Branch, and Digital on conversion, time to disbursal, and credit guardrails.")

bundle = st.session_state["dash_bundle"]
if bundle.get("empty"):
    render_empty_state()
    st.stop()

ch_df = bundle["channels"].copy()

st.subheader("Channel scorecard")
display = ch_df.copy()
display["Channel"] = display["channel_id"].map(lambda c: CHANNEL_LABELS.get(c, c))
display["Disb. rate"] = display.apply(lambda r: fmt_pct(r["mature_disbursal_rate"]), axis=1)
display["KYC stall"] = display.apply(lambda r: fmt_pct(r["kyc_stall_share"]), axis=1)
display["Appr. lost"] = display.apply(lambda r: fmt_pct(r["approved_not_disbursed_rate"]), axis=1)
display["Credit rej."] = display.apply(lambda r: fmt_pct(r["credit_rejection_rate"]), axis=1)
display["Time to disbursal"] = display["disbursed_median_tat_hours"].apply(fmt_hours)

st.dataframe(
    display[
        [
            "Channel", "total_apps", "mature_apps", "disbursed_apps",
            "in_progress_apps", "Disb. rate", "KYC stall",
            "Appr. lost", "Credit rej.", "Time to disbursal",
        ]
    ].rename(
        columns={
            "total_apps": "Total",
            "mature_apps": "Decided",
            "disbursed_apps": "Disb.",
            "in_progress_apps": "Open",
        }
    ),
    hide_index=True,
    use_container_width=True,
)
st.caption(
    "‘Time to disbursal’ is the median application-to-disbursement duration for disbursed loans only. "
    "‘Appr. lost’ = approved, not disbursed as a share of decided credit-passed applications."
)

if len(ch_df) < 2:
    st.info("Select 2 or more channels in the sidebar to compare channels side by side.")

st.subheader("Stage-to-stage conversion by channel (decided applications)")
st.plotly_chart(build_channel_stage_chart(bundle["channel_stage"]), use_container_width=True)
