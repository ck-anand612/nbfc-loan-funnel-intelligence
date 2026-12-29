"""Sidebar filters with safe 1-tuple date_input guard and Reset Filters button."""

from __future__ import annotations

from datetime import date
from typing import Any

import streamlit as st

from dashboard.data_access import CHANNEL_LABELS, VEHICLE_LABELS


def render_sidebar_filters(meta: dict[str, Any]) -> tuple[tuple[str, ...], tuple[str, ...], date, date]:
    """Render persistent sidebar filters and return selected values."""
    all_channels = list(CHANNEL_LABELS.keys())
    all_vehicles = list(VEHICLE_LABELS.keys())
    min_date: date = meta["min_date"]
    max_date: date = meta["max_date"]

    # Initialize session_state defaults once
    if "filter_channels" not in st.session_state:
        st.session_state["filter_channels"] = all_channels
    if "filter_vehicles" not in st.session_state:
        st.session_state["filter_vehicles"] = all_vehicles
    if "filter_dates" not in st.session_state:
        st.session_state["filter_dates"] = (min_date, max_date)

    def _reset_filters() -> None:
        st.session_state["filter_channels"] = all_channels
        st.session_state["filter_vehicles"] = all_vehicles
        st.session_state["filter_dates"] = (min_date, max_date)

    with st.sidebar:
        st.header("Filters")
        selected_channels = st.multiselect(
            "Channel",
            options=all_channels,
            format_func=lambda c: CHANNEL_LABELS.get(c, c),
            key="filter_channels",
        )
        selected_vehicles = st.multiselect(
            "Vehicle type",
            options=all_vehicles,
            format_func=lambda v: VEHICLE_LABELS.get(v, v),
            key="filter_vehicles",
        )
        picked_dates = st.date_input(
            "Application date range",
            min_value=min_date,
            max_value=max_date,
            key="filter_dates",
        )
        st.button("Reset filters", on_click=_reset_filters, use_container_width=True)
        st.caption(
            f"Snapshot date: {meta['snapshot_at'][:10]} · "
            f"Stall rule: ≥ {meta['stall_threshold_days']:.0f} days idle"
        )

    # Guard Streamlit date_input mid-selection 1-element tuple (EC-DASH-02)
    if isinstance(picked_dates, (list, tuple)):
        if len(picked_dates) == 2:
            start_d, end_d = picked_dates[0], picked_dates[1]
        elif len(picked_dates) == 1:
            start_d, end_d = picked_dates[0], max_date
            st.sidebar.info("Select an end date to narrow the range.")
        else:
            start_d, end_d = min_date, max_date
    else:
        start_d, end_d = picked_dates, max_date

    return tuple(selected_channels), tuple(selected_vehicles), start_d, end_d
