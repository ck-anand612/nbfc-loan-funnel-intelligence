"""Persistent disclaimer banner and reusable KPI strip components."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from dashboard.data_access import STAGE_LABELS


def fmt_pct(num: float | None, denom: float | None = None) -> str:
    """Format a ratio as XX.X%, returning 'N/A' on null/zero denominators."""
    if num is None or pd.isna(num):
        return "N/A"
    if denom is not None:
        if denom == 0 or pd.isna(denom):
            return "N/A"
        return f"{(float(num) / float(denom)) * 100:.1f}%"
    return f"{float(num) * 100:.1f}%"


def fmt_hours(val: float | None) -> str:
    if val is None or pd.isna(val):
        return "N/A"
    h = float(val)
    return f"{h:.1f} hrs ({h / 24.0:.1f} d)"


def render_app_header() -> None:
    """Render the shared app title and tagline at the top of every page."""
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 3.5rem !important;
        }
        [data-testid="stMainBlockContainer"] h1 {
            font-size: 1.85rem !important;
            padding-top: 0 !important;
            margin-top: 0 !important;
            margin-bottom: 0.1rem !important;
            line-height: 1.2 !important;
        }
        [data-testid="stMainBlockContainer"] [data-testid="stCaptionContainer"] {
            margin-top: 0 !important;
            margin-bottom: 0.35rem !important;
        }
        [data-testid="stMainBlockContainer"] [data-testid="stAlert"] {
            margin-bottom: 0.35rem !important;
        }
        [data-testid="stMainBlockContainer"] h2 {
            padding-top: 0.25rem !important;
            margin-top: 0.2rem !important;
            margin-bottom: 0.25rem !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.title("NBFC Loan Funnel Intelligence")
    st.caption("Find where vehicle-loan applications drop off, why, and what to fix first.")


def render_disclaimer_banner(meta: dict[str, Any]) -> None:
    """Render the synthetic-data disclaimer at the top of every page."""
    st.warning(
        f"**Synthetic data disclaimer:** {meta['synthetic_disclaimer']}",
        icon="⚠️",
    )


def render_empty_state() -> None:
    """Render a friendly empty-filter message."""
    st.info(
        "No applications match the selected filters. Adjust your filters or click "
        "**Reset filters** in the sidebar."
    )


def render_kpi_strip(bundle: dict[str, Any]) -> None:
    """Render North Star, supporting, and guardrail KPI cards (no delta arrows)."""
    h = bundle["headline"]
    cd = bundle["credit_kpi"]
    funnel = bundle["funnel"]

    total_apps = int(h["total_apps"])
    decided_apps = int(h["mature_apps"])
    disbursed_apps = int(h["disbursed_apps"])
    in_prog_apps = int(h["in_progress_apps"])
    kyc_stalled = int(h["kyc_stalled_apps"])
    and_apps = int(h["approved_not_disbursed_apps"])
    decided_cp = int(h["mature_credit_passed_apps"])

    if len(funnel) > 0:
        worst = funnel.sort_values(by=["mature_lost", "stage_order"], ascending=[False, True]).iloc[0]
        bottleneck_label = STAGE_LABELS.get(str(worst["stage_name"]), str(worst["stage_name"]))
        bottleneck_delta = f"{int(worst['mature_lost']):,} lost"
    else:
        bottleneck_label = "N/A"
        bottleneck_delta = None

    row1 = st.columns(4)
    row1[0].metric(
        "Total applications",
        f"{total_apps:,}",
        f"{decided_apps:,} decided",
        delta_color="off",
        delta_arrow="off",
    )
    row1[1].metric(
        "Disbursal rate (decided applications)",
        fmt_pct(disbursed_apps, decided_apps),
        f"{disbursed_apps:,} disbursed",
        delta_color="off",
        delta_arrow="off",
    )
    row1[2].metric(
        "In progress (< 7 days)",
        f"{in_prog_apps:,}",
        fmt_pct(in_prog_apps, total_apps),
        delta_color="off",
        delta_arrow="off",
    )
    row1[3].metric(
        "Median time to disbursal",
        fmt_hours(h["disbursed_median_tat_hours"]),
        "Disbursed loans only",
        delta_color="off",
        delta_arrow="off",
    )

    row2 = st.columns(4)
    row2[0].metric(
        "Biggest drop-off stage",
        bottleneck_label,
        bottleneck_delta,
        delta_color="off",
        delta_arrow="off",
    )
    row2[1].metric(
        "KYC stalled (≥ 7 days)",
        fmt_pct(kyc_stalled, decided_apps),
        f"{kyc_stalled:,} apps",
        delta_color="off",
        delta_arrow="off",
    )
    row2[2].metric(
        "Approved, not disbursed",
        fmt_pct(and_apps, decided_cp),
        f"{and_apps:,} apps",
        delta_color="off",
        delta_arrow="off",
    )
    row2[3].metric(
        "Credit rejection rate (guardrail)",
        fmt_pct(cd["cd_rej"], cd["mature_cd"]),
        f"{int(cd['cd_rej']):,} rejected",
        delta_color="off",
        delta_arrow="off",
    )
