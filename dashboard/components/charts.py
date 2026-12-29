"""Reusable Plotly chart builders with simple human labels."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from dashboard.data_access import CHANNEL_LABELS, OUTCOME_LABELS, STAGE_LABELS


def build_funnel_chart(funnel_df: pd.DataFrame, disbursed_count: int, total_apps: int) -> go.Figure:
    """Build 5-stage funnel chart plus final Disbursed bar (% of all applications)."""
    df = funnel_df.copy()
    labels = [STAGE_LABELS.get(s, s) for s in df["stage_name"]] + ["Disbursed"]
    values = [int(x) for x in df["entrants"]] + [int(disbursed_count)]
    colors = ["#1f4e79", "#2e75b6", "#4f94cd", "#7fb3d5", "#8fbfe0", "#2ca02c"]

    customdata = [
        [
            f"{r['stage_conversion_rate'] * 100:.1f}%"
            if pd.notna(r["stage_conversion_rate"])
            else "N/A",
            int(r["mature_lost"]),
            int(r["in_progress"]),
            f"{(int(r['entrants']) / total_apps * 100):.1f}%" if total_apps else "N/A",
        ]
        for _, r in df.iterrows()
    ]
    customdata.append(
        [
            "Final outcome",
            0,
            0,
            f"{(int(disbursed_count) / total_apps * 100):.1f}%" if total_apps else "N/A",
        ]
    )

    fig = go.Figure(
        go.Funnel(
            y=labels,
            x=values,
            textinfo="value+percent initial",
            marker={"color": colors},
            hovertemplate=(
                "<b>%{y}</b><br>"
                "Applications: %{x:,} (%{customdata[3]} of all applications)<br>"
                "Stage conversion (decided): %{customdata[0]}<br>"
                "Decided lost: %{customdata[1]:,}<br>"
                "In progress: %{customdata[2]:,}<extra></extra>"
            ),
            customdata=customdata,
        )
    )
    fig.update_layout(margin=dict(l=20, r=20, t=20, b=20), height=400)
    return fig


def build_trend_chart(trend_df: pd.DataFrame, period_label: str) -> go.Figure:
    """Plot decided-application disbursal rate over time with y-axis starting at 0."""
    df = trend_df.copy()
    df["rate_pct"] = df["mature_disbursal_rate"] * 100.0
    complete = df[~df["is_incomplete"]]
    incomplete = df[df["is_incomplete"]]

    fig = go.Figure()
    if len(complete) > 0:
        fig.add_trace(
            go.Scatter(
                x=complete["period"],
                y=complete["rate_pct"],
                mode="lines+markers",
                name="Complete periods",
                line=dict(color="#1f4e79", width=2.5),
                marker=dict(size=7, color="#1f4e79"),
                hovertemplate=(
                    "<b>%{x}</b> (Complete)<br>"
                    "Disbursal rate: %{y:.1f}%<br>"
                    "Decided applications: %{customdata[0]:,}<br>"
                    "Disbursed: %{customdata[1]:,}<extra></extra>"
                ),
                customdata=complete[["mature_apps", "disbursed_apps"]].values,
            )
        )
    if len(incomplete) > 0:
        if len(complete) > 0:
            bridge = pd.concat([complete.iloc[[-1]], incomplete])
            fig.add_trace(
                go.Scatter(
                    x=bridge["period"],
                    y=bridge["rate_pct"],
                    mode="lines",
                    line=dict(color="#d97706", width=2, dash="dash"),
                    showlegend=False,
                    hoverinfo="skip",
                )
            )
        fig.add_trace(
            go.Scatter(
                x=incomplete["period"],
                y=incomplete["rate_pct"],
                mode="markers",
                name="Incomplete (still has in-progress apps)",
                marker=dict(size=10, color="#ffffff", line=dict(color="#d97706", width=2.5)),
                hovertemplate=(
                    "<b>%{x}</b> (Incomplete)<br>"
                    "Disbursal rate: %{y:.1f}%<br>"
                    "Decided applications: %{customdata[0]:,}<br>"
                    "In progress: %{customdata[1]:,}<extra></extra>"
                ),
                customdata=incomplete[["mature_apps", "in_progress_apps"]].values,
            )
        )
    max_y = float(df["rate_pct"].max()) if len(df) > 0 and df["rate_pct"].notna().any() else 30.0
    fig.update_layout(
        xaxis_title=period_label,
        yaxis=dict(
            title="Disbursal rate (% of decided applications)",
            rangemode="tozero",
            range=[0, max(10.0, max_y * 1.2)],
        ),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=20, r=20, t=45, b=20),
        height=340,
    )
    return fig


def build_pareto_bar(reasons_df: pd.DataFrame, top_n: int = 12) -> go.Figure:
    """Horizontal bar chart ordered strictly largest-to-smallest across all stages."""
    df = reasons_df.head(top_n).copy()
    df["stage_label"] = df["stage_name"].map(lambda s: STAGE_LABELS.get(s, s))
    fig = px.bar(
        df,
        x="app_count",
        y="reason_label",
        color="stage_label",
        orientation="h",
        labels={"app_count": "Applications lost", "reason_label": "Reason", "stage_label": "Stage"},
        height=max(360, len(df) * 32 + 90),
    )
    fig.update_layout(
        yaxis=dict(categoryorder="total ascending", automargin=True),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=20, r=20, t=45, b=20),
    )
    return fig


def build_channel_stage_chart(ch_stage_df: pd.DataFrame) -> go.Figure:
    """Grouped bar chart of stage conversion by channel with clearly visible legend."""
    df = ch_stage_df.copy()
    df["channel_label"] = df["channel_id"].map(lambda c: CHANNEL_LABELS.get(c, c))
    df["stage_label"] = df["stage_name"].map(lambda s: STAGE_LABELS.get(s, s))
    df["conv_pct"] = df["stage_conversion_rate"] * 100.0
    fig = px.bar(
        df,
        x="stage_label",
        y="conv_pct",
        color="channel_label",
        barmode="group",
        labels={"stage_label": "Stage", "conv_pct": "Conversion (% of decided)", "channel_label": "Channel"},
        height=390,
    )
    fig.update_layout(
        showlegend=True,
        legend=dict(
            title_text="Channel",
            orientation="h",
            yanchor="bottom",
            y=1.04,
            xanchor="left",
            x=0,
        ),
        yaxis=dict(rangemode="tozero"),
        margin=dict(l=20, r=20, t=70, b=20),
    )
    return fig


def build_tat_heatmap(tat_df: pd.DataFrame) -> go.Figure:
    df = tat_df.copy()
    df["stage_label"] = df["stage_name"].map(lambda s: STAGE_LABELS.get(s, s))
    df["channel_label"] = df["channel_id"].map(lambda c: CHANNEL_LABELS.get(c, c))
    stage_order = [STAGE_LABELS[s] for s in ["application", "kyc", "credit_decision", "approval", "disbursement"]]
    pivot = df.pivot_table(index="stage_label", columns="channel_label", values="median_tat_hours")
    pivot = pivot.reindex([s for s in stage_order if s in pivot.index])
    fig = px.imshow(
        pivot,
        text_auto=".1f",
        aspect="auto",
        color_continuous_scale="YlOrRd",
        labels=dict(x="Channel", y="Stage", color="Median hours"),
    )
    fig.update_layout(margin=dict(l=20, r=20, t=20, b=20), height=340)
    return fig


def build_p50_p90_chart(tat_df: pd.DataFrame, channel_id: str | None = None) -> go.Figure:
    """Show exact median (p50) vs 90th-percentile (p90) time without averaging medians."""
    df = tat_df.copy()
    if channel_id:
        df = df[df["channel_id"] == channel_id]
    df = df.sort_values("stage_order")
    df["stage_label"] = df["stage_name"].map(lambda s: STAGE_LABELS.get(s, s))
    melted = df.melt(
        id_vars="stage_label",
        value_vars=["median_tat_hours", "p90_tat_hours"],
        var_name="metric",
        value_name="hours",
    )
    melted["metric"] = melted["metric"].map({
        "median_tat_hours": "Typical (median)",
        "p90_tat_hours": "Slow tail (90th percentile)",
    })
    fig = px.bar(
        melted,
        x="stage_label",
        y="hours",
        color="metric",
        barmode="group",
        labels={"stage_label": "Stage", "hours": "Hours", "metric": "Metric"},
        height=340,
    )
    fig.update_layout(
        margin=dict(l=20, r=20, t=55, b=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="left", x=0),
    )
    return fig


def format_outcome_col(series: pd.Series) -> pd.Series:
    return series.map(lambda o: OUTCOME_LABELS.get(o, o))
