"""Automated tests for sidebar filters and the Reset filters callback."""

from __future__ import annotations

from datetime import date

from streamlit.testing.v1 import AppTest


def _filter_app() -> None:
    """Minimal Streamlit harness rendering the real sidebar filters."""
    from datetime import date

    import streamlit as st

    from dashboard.components.filters import render_sidebar_filters

    meta = {
        "min_date": date(2026, 1, 1),
        "max_date": date(2026, 6, 30),
        "snapshot_at": "2026-06-30 23:59:59",
        "stall_threshold_days": 7.0,
    }
    ch, vt, sd, ed = render_sidebar_filters(meta)
    st.write(f"ch={list(ch)}|vt={list(vt)}|sd={sd}|ed={ed}")


def test_reset_filters_restores_all_defaults() -> None:
    at = AppTest.from_function(_filter_app, default_timeout=20)
    at.run()

    # Initial defaults
    assert at.sidebar.multiselect[0].value == ["dealer", "branch", "digital"]
    assert at.sidebar.multiselect[1].value == ["car", "commercial_vehicle"]
    assert at.sidebar.date_input[0].value == (date(2026, 1, 1), date(2026, 6, 30))

    # Change EVERY filter (channel, vehicle type, date range)
    at.sidebar.multiselect[0].set_value(["dealer"]).run()
    assert at.sidebar.multiselect[0].value == ["dealer"]

    at.sidebar.multiselect[1].set_value(["commercial_vehicle"]).run()
    assert at.sidebar.multiselect[1].value == ["commercial_vehicle"]

    at.sidebar.date_input[0].set_value((date(2026, 3, 1), date(2026, 4, 15))).run()
    assert at.sidebar.date_input[0].value == (date(2026, 3, 1), date(2026, 4, 15))

    # Click Reset filters and verify ALL 3 filters return to full defaults
    at.sidebar.button[0].click().run()
    assert not at.exception
    assert at.sidebar.multiselect[0].value == ["dealer", "branch", "digital"]
    assert at.sidebar.multiselect[1].value == ["car", "commercial_vehicle"]
    assert at.sidebar.date_input[0].value == (date(2026, 1, 1), date(2026, 6, 30))
    assert (
        at.markdown[0].value
        == "ch=['dealer', 'branch', 'digital']|vt=['car', 'commercial_vehicle']|sd=2026-01-01|ed=2026-06-30"
    )


def test_reset_filters_from_empty_selection() -> None:
    at = AppTest.from_function(_filter_app, default_timeout=20)
    at.run()

    at.sidebar.multiselect[0].set_value([]).run()
    at.sidebar.multiselect[1].set_value([]).run()
    at.sidebar.button[0].click().run()

    assert not at.exception
    assert at.sidebar.multiselect[0].value == ["dealer", "branch", "digital"]
    assert at.sidebar.multiselect[1].value == ["car", "commercial_vehicle"]
    assert at.sidebar.date_input[0].value == (date(2026, 1, 1), date(2026, 6, 30))


def test_reset_filters_from_single_date_selection() -> None:
    at = AppTest.from_function(_filter_app, default_timeout=20)
    at.run()

    at.sidebar.date_input[0].set_value((date(2026, 5, 10),)).run()
    assert len(at.sidebar.date_input[0].value) == 1

    at.sidebar.button[0].click().run()
    assert not at.exception
    assert at.sidebar.date_input[0].value == (date(2026, 1, 1), date(2026, 6, 30))
