"""Page 4: Time to Disbursal, Stage Speed & Stalled Age Groups (Phase 5 MVP)."""

from __future__ import annotations

# pyrefly: ignore[missing-import]
import plotly.express as px
import streamlit as st

from dashboard.components.charts import build_p50_p90_chart, build_tat_heatmap, format_outcome_col
from dashboard.components.kpi_cards import fmt_hours, render_empty_state
from dashboard.data_access import CHANNEL_LABELS, STAGE_LABELS

st.header("Time to Disbursal & Speed")
st.caption(
    "Completed stage processing times, disbursed-only overall time to disbursal, "
    "and how long open applications have been waiting."
)

bundle = st.session_state["dash_bundle"]
if bundle.get("empty"):
    render_empty_state()
    st.stop()

st.metric(
    "Median time to disbursal (disbursed loans only)",
    fmt_hours(bundle["headline"]["disbursed_median_tat_hours"]),
    delta_color="off",
    delta_arrow="off",
)

tat_df = bundle["tat"]
if len(tat_df) == 0:
    st.info("No completed stage events match the selected filters.")
    st.stop()

col_a, col_b = st.columns(2)
with col_a:
    st.subheader("Typical (median) completed hours")
    st.plotly_chart(build_tat_heatmap(tat_df), use_container_width=True)

with col_b:
    st.subheader("Typical vs. slow-tail (90th percentile)")
    available_ch = list(tat_df["channel_id"].unique())
    selected_ch = st.selectbox(
        "Channel",
        options=available_ch,
        format_func=lambda c: CHANNEL_LABELS.get(c, c),
    )
    st.plotly_chart(build_p50_p90_chart(tat_df, channel_id=selected_ch), use_container_width=True)

st.divider()
st.subheader("Stalled applications by age group (≥ 7 days idle)")
st.info(
    "Note: **this simulation never closes stalled files**, so older stalled applications "
    "keep accumulating idle days right up to the snapshot date."
)

buckets_df = bundle["stalled_buckets"]
if len(buckets_df) == 0:
    st.info("No stalled applications in the selected filter.")
else:
    bc1, bc2 = st.columns([1.2, 1])
    with bc1:
        fig_b = px.bar(
            buckets_df,
            x="age_group",
            y="stalled_count",
            text="stalled_count",
            labels={"age_group": "Age group", "stalled_count": "Stalled applications"},
            height=290,
        )
        fig_b.update_traces(marker_color="#d97706", textposition="outside")
        fig_b.update_layout(margin=dict(l=20, r=20, t=20, b=20))
        st.plotly_chart(fig_b, use_container_width=True)
    with bc2:
        total_stalled = int(buckets_df["stalled_count"].sum())
        btbl = buckets_df[["age_group", "stalled_count"]].copy()
        btbl["Share"] = btbl["stalled_count"].apply(
            lambda n: f"{(int(n) / total_stalled) * 100:.1f}%" if total_stalled else "N/A"
        )
        st.dataframe(
            btbl.rename(columns={"age_group": "Age group", "stalled_count": "Apps"}),
            hide_index=True,
            use_container_width=True,
        )

st.divider()
st.subheader("Open applications by stage (excluded from closed medians)")
aging_df = bundle["aging"].copy()
if len(aging_df) == 0:
    st.info("No stalled or in-progress applications in the selected filter.")
else:
    aging_df["Stage"] = aging_df["stage_name"].map(lambda s: STAGE_LABELS.get(s, s))
    aging_df["Status"] = format_outcome_col(aging_df["stage_status"])
    aging_df["Median idle"] = aging_df["median_idle_hours"].apply(fmt_hours)
    aging_df["Longest idle"] = aging_df["max_idle_hours"].apply(fmt_hours)
    st.dataframe(
        aging_df[["Stage", "Status", "open_count", "Median idle", "Longest idle"]].rename(
            columns={"open_count": "Apps"}
        ),
        hide_index=True,
        use_container_width=True,
    )
