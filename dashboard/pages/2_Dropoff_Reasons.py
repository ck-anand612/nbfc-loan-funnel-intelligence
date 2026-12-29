"""Page 2: Drop-off, Withdrawal, Rejection & Stall Reasons (Phase 5 MVP)."""

from __future__ import annotations

import streamlit as st

from dashboard.components.charts import build_pareto_bar, format_outcome_col
from dashboard.components.kpi_cards import render_empty_state
from dashboard.data_access import STAGE_LABELS

st.header("Drop-off Reasons")
st.caption(
    "Why decided applications dropped off, withdrew, were rejected, or stalled "
    "(in-progress applications are excluded because they have not failed yet)."
)

bundle = st.session_state["dash_bundle"]
if bundle.get("empty"):
    render_empty_state()
    st.stop()

reasons_df = bundle["reasons"]
if len(reasons_df) == 0:
    st.info("No dropped-off, rejected, or stalled applications in the selected filter.")
    st.stop()

top_n = min(12, len(reasons_df))
st.subheader(f"Top {top_n} reasons by applications lost (all stages)")
st.plotly_chart(build_pareto_bar(reasons_df, top_n=top_n), use_container_width=True)

st.subheader(f"All {len(reasons_df)} reasons breakdown")
tbl = reasons_df.copy()
tbl["Stage"] = tbl["stage_name"].map(lambda s: STAGE_LABELS.get(s, s))
tbl["Outcome"] = format_outcome_col(tbl["outcome_type"])
tbl["Share"] = tbl["pct_of_all_exits"].apply(
    lambda v: f"{v * 100:.1f}%" if v == v else "N/A"
)
tbl["Cumul."] = tbl["cumulative_pareto_share"].apply(
    lambda v: f"{v * 100:.1f}%" if v == v else "N/A"
)

st.dataframe(
    tbl[["Stage", "Outcome", "reason_label", "app_count", "Share", "Cumul."]].rename(
        columns={"reason_label": "Reason", "app_count": "Apps"}
    ),
    hide_index=True,
    use_container_width=True,
)
st.caption(
    "Note: ‘Field verification failed’ is recorded as a rejection at Credit Decision "
    "(not purely credit-score based) and is included in the credit rejection rate."
)
