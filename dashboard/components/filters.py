"""Sidebar filters with safe 1-tuple date_input guard and Reset Filters callback."""

from __future__ import annotations

from datetime import date
from typing import Any

import streamlit as st

from dashboard.data_access import CHANNEL_LABELS, VEHICLE_LABELS

CHANNELS_KEY = "filter_channels"
VEHICLES_KEY = "filter_vehicles"
DATES_KEY = "filter_dates"
RESET_BTN_KEY = "reset_filters_btn"


def reset_filters_callback(
    all_channels: list[str],
    all_vehicles: list[str],
    min_date: date,
    max_date: date,
) -> None:
    """Restore all channels, both vehicle types, and the full date range."""
    st.session_state[CHANNELS_KEY] = list(all_channels)
    st.session_state[VEHICLES_KEY] = list(all_vehicles)
    st.session_state[DATES_KEY] = (min_date, max_date)


def _ensure_filter_defaults(
    all_channels: list[str],
    all_vehicles: list[str],
    min_date: date,
    max_date: date,
) -> None:
    """Initialize filter session-state keys if missing (e.g., first load or after page switch)."""
    if CHANNELS_KEY not in st.session_state:
        st.session_state[CHANNELS_KEY] = list(all_channels)
    if VEHICLES_KEY not in st.session_state:
        st.session_state[VEHICLES_KEY] = list(all_vehicles)
    if DATES_KEY not in st.session_state:
        st.session_state[DATES_KEY] = (min_date, max_date)


def render_sidebar_filters(
    meta: dict[str, Any],
) -> tuple[tuple[str, ...], tuple[str, ...], date, date]:
    """Render persistent sidebar filters and return selected values."""
    all_channels = list(CHANNEL_LABELS.keys())
    all_vehicles = list(VEHICLE_LABELS.keys())
    min_date: date = meta["min_date"]
    max_date: date = meta["max_date"]

    _ensure_filter_defaults(all_channels, all_vehicles, min_date, max_date)

    with st.sidebar:
        st.header("Filters")
        selected_channels = st.multiselect(
            "Channel",
            options=all_channels,
            format_func=lambda c: CHANNEL_LABELS.get(c, c),
            key=CHANNELS_KEY,
        )
        selected_vehicles = st.multiselect(
            "Vehicle type",
            options=all_vehicles,
            format_func=lambda v: VEHICLE_LABELS.get(v, v),
            key=VEHICLES_KEY,
        )
        picked_dates = st.date_input(
            "Application date range",
            min_value=min_date,
            max_value=max_date,
            key=DATES_KEY,
        )
        st.button(
            "Reset filters",
            key=RESET_BTN_KEY,
            on_click=reset_filters_callback,
            args=(all_channels, all_vehicles, min_date, max_date),
            use_container_width=True,
        )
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
