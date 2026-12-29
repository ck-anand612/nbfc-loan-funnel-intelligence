"""Phase 3 tests verifying SQL funnel, reason, channel, TAT, and guardrail math."""

from __future__ import annotations

from pathlib import Path

# pyrefly: ignore[missing-import]
import duckdb
import pytest

SQL_DIR = Path("sql")


@pytest.fixture
def fixture_con() -> duckdb.DuckDBPyConnection:
    """Create an in-memory DuckDB with a hand-crafted 10-application fixture.

    Applications (snapshot_at = 2026-06-30 23:59:59, stall_threshold_days = 7):
      APP-01: dealer, disbursed, total_tat = 40.0 h
      APP-02: dealer, disbursed, total_tat = 60.0 h
      APP-03: digital, disbursed, total_tat = 20.0 h
      APP-04: dealer, dropped_off at application (APP_INCOMPLETE_FORM)
      APP-05: branch, stalled at kyc (>= 7d idle)
      APP-06: dealer, credit_decision rejected (CD_LOW_CREDIT_SCORE)
      APP-07: branch, credit_decision rejected (CD_FIELD_VERIFICATION_FAILED)
      APP-08: digital, credit_decision dropped_off (CD_WITHDREW_WAIT)
      APP-09: dealer, approval dropped_off (APR_OFFER_DECLINED) -> approved_not_disbursed
      APP-10: branch, in_progress at approval (< 7d idle) -> completed stages 1-3, NOT mature at stage 4
    """
    con = duckdb.connect(":memory:")
    con.execute((SQL_DIR / "00_schema.sql").read_text(encoding="utf-8"))

    con.execute(
        """
        INSERT INTO pipeline_metadata VALUES (
            1, 42, 'fixture', '2026-06-30 23:59:59', 7.0, 10, 29, '2026-06-30T23:59:59Z', 'synthetic fixture'
        );
        INSERT INTO channels VALUES
            ('dealer', 'Vehicle Dealership', 'assisted'),
            ('branch', 'Branch', 'assisted'),
            ('digital', 'Digital', 'self_serve');
        INSERT INTO stage_reasons VALUES
            ('APP_INCOMPLETE_FORM', 'application', 'dropped_off', 'incomplete_application', 'Incomplete form'),
            ('KYC_STALLED_VERIFICATION', 'kyc', 'stalled', 'processing_delay_stall', 'KYC stalled'),
            ('CD_LOW_CREDIT_SCORE', 'credit_decision', 'rejected', 'credit_rejection', 'Low credit score'),
            ('CD_FIELD_VERIFICATION_FAILED', 'credit_decision', 'rejected', 'credit_rejection', 'Field verification failed'),
            ('CD_WITHDREW_WAIT', 'credit_decision', 'dropped_off', 'customer_withdrawal', 'Withdrew while waiting'),
            ('APR_OFFER_DECLINED', 'approval', 'dropped_off', 'approved_not_disbursed', 'Offer declined');

        INSERT INTO applications VALUES
            ('APP-01', 'dealer', 'car', 500000, '2026-05-01 00:00:00', 'disbursement', 'disbursed', NULL, '2026-05-02 16:00:00', 40.0, TRUE, FALSE),
            ('APP-02', 'dealer', 'car', 600000, '2026-05-02 00:00:00', 'disbursement', 'disbursed', NULL, '2026-05-04 12:00:00', 60.0, TRUE, FALSE),
            ('APP-03', 'digital', 'car', 400000, '2026-05-03 00:00:00', 'disbursement', 'disbursed', NULL, '2026-05-03 20:00:00', 20.0, TRUE, FALSE),
            ('APP-04', 'dealer', 'car', 450000, '2026-05-04 00:00:00', 'application', 'dropped_off', 'APP_INCOMPLETE_FORM', '2026-05-04 02:00:00', 2.0, FALSE, FALSE),
            ('APP-05', 'branch', 'commercial_vehicle', 900000, '2026-05-05 00:00:00', 'kyc', 'stalled', 'KYC_STALLED_VERIFICATION', NULL, NULL, FALSE, FALSE),
            ('APP-06', 'dealer', 'car', 500000, '2026-05-06 00:00:00', 'credit_decision', 'rejected', 'CD_LOW_CREDIT_SCORE', '2026-05-07 00:00:00', 24.0, FALSE, FALSE),
            ('APP-07', 'branch', 'commercial_vehicle', 1000000, '2026-05-07 00:00:00', 'credit_decision', 'rejected', 'CD_FIELD_VERIFICATION_FAILED', '2026-05-08 00:00:00', 24.0, FALSE, FALSE),
            ('APP-08', 'digital', 'car', 400000, '2026-05-08 00:00:00', 'credit_decision', 'dropped_off', 'CD_WITHDREW_WAIT', '2026-05-09 00:00:00', 24.0, FALSE, FALSE),
            ('APP-09', 'dealer', 'car', 500000, '2026-05-09 00:00:00', 'approval', 'dropped_off', 'APR_OFFER_DECLINED', '2026-05-11 00:00:00', 48.0, TRUE, TRUE),
            ('APP-10', 'branch', 'car', 500000, '2026-06-28 00:00:00', 'approval', 'in_progress', NULL, NULL, NULL, TRUE, FALSE);

        INSERT INTO stage_events VALUES
            -- APP-01 (disbursed)
            ('E01', 'APP-01', 1, 'application', '2026-05-01 00:00:00', '2026-05-01 02:00:00', 'completed', NULL, 2.0),
            ('E02', 'APP-01', 2, 'kyc', '2026-05-01 02:00:00', '2026-05-01 14:00:00', 'completed', NULL, 12.0),
            ('E03', 'APP-01', 3, 'credit_decision', '2026-05-01 14:00:00', '2026-05-02 02:00:00', 'completed', NULL, 12.0),
            ('E04', 'APP-01', 4, 'approval', '2026-05-02 02:00:00', '2026-05-02 10:00:00', 'completed', NULL, 8.0),
            ('E05', 'APP-01', 5, 'disbursement', '2026-05-02 10:00:00', '2026-05-02 16:00:00', 'completed', NULL, 6.0),
            -- APP-02 (disbursed)
            ('E06', 'APP-02', 1, 'application', '2026-05-02 00:00:00', '2026-05-02 04:00:00', 'completed', NULL, 4.0),
            ('E07', 'APP-02', 2, 'kyc', '2026-05-02 04:00:00', '2026-05-03 04:00:00', 'completed', NULL, 24.0),
            ('E08', 'APP-02', 3, 'credit_decision', '2026-05-03 04:00:00', '2026-05-03 16:00:00', 'completed', NULL, 12.0),
            ('E09', 'APP-02', 4, 'approval', '2026-05-03 16:00:00', '2026-05-04 04:00:00', 'completed', NULL, 12.0),
            ('E10', 'APP-02', 5, 'disbursement', '2026-05-04 04:00:00', '2026-05-04 12:00:00', 'completed', NULL, 8.0),
            -- APP-03 (disbursed)
            ('E11', 'APP-03', 1, 'application', '2026-05-03 00:00:00', '2026-05-03 01:00:00', 'completed', NULL, 1.0),
            ('E12', 'APP-03', 2, 'kyc', '2026-05-03 01:00:00', '2026-05-03 05:00:00', 'completed', NULL, 4.0),
            ('E13', 'APP-03', 3, 'credit_decision', '2026-05-03 05:00:00', '2026-05-03 10:00:00', 'completed', NULL, 5.0),
            ('E14', 'APP-03', 4, 'approval', '2026-05-03 10:00:00', '2026-05-03 15:00:00', 'completed', NULL, 5.0),
            ('E15', 'APP-03', 5, 'disbursement', '2026-05-03 15:00:00', '2026-05-03 20:00:00', 'completed', NULL, 5.0),
            -- APP-04 (dropped at application)
            ('E16', 'APP-04', 1, 'application', '2026-05-04 00:00:00', '2026-05-04 02:00:00', 'dropped_off', 'APP_INCOMPLETE_FORM', 2.0),
            -- APP-05 (stalled at kyc >= 7d)
            ('E17', 'APP-05', 1, 'application', '2026-05-05 00:00:00', '2026-05-05 02:00:00', 'completed', NULL, 2.0),
            ('E18', 'APP-05', 2, 'kyc', '2026-05-05 02:00:00', NULL, 'stalled', 'KYC_STALLED_VERIFICATION', NULL),
            -- APP-06 (credit rejected - score)
            ('E19', 'APP-06', 1, 'application', '2026-05-06 00:00:00', '2026-05-06 02:00:00', 'completed', NULL, 2.0),
            ('E20', 'APP-06', 2, 'kyc', '2026-05-06 02:00:00', '2026-05-06 10:00:00', 'completed', NULL, 8.0),
            ('E21', 'APP-06', 3, 'credit_decision', '2026-05-06 10:00:00', '2026-05-07 00:00:00', 'rejected', 'CD_LOW_CREDIT_SCORE', 14.0),
            -- APP-07 (credit rejected - field verification)
            ('E22', 'APP-07', 1, 'application', '2026-05-07 00:00:00', '2026-05-07 02:00:00', 'completed', NULL, 2.0),
            ('E23', 'APP-07', 2, 'kyc', '2026-05-07 02:00:00', '2026-05-07 10:00:00', 'completed', NULL, 8.0),
            ('E24', 'APP-07', 3, 'credit_decision', '2026-05-07 10:00:00', '2026-05-08 00:00:00', 'rejected', 'CD_FIELD_VERIFICATION_FAILED', 14.0),
            -- APP-08 (credit withdrawn while waiting)
            ('E25', 'APP-08', 1, 'application', '2026-05-08 00:00:00', '2026-05-08 02:00:00', 'completed', NULL, 2.0),
            ('E26', 'APP-08', 2, 'kyc', '2026-05-08 02:00:00', '2026-05-08 10:00:00', 'completed', NULL, 8.0),
            ('E27', 'APP-08', 3, 'credit_decision', '2026-05-08 10:00:00', '2026-05-09 00:00:00', 'dropped_off', 'CD_WITHDREW_WAIT', 14.0),
            -- APP-09 (approval dropped_off -> approved_not_disbursed)
            ('E28', 'APP-09', 1, 'application', '2026-05-09 00:00:00', '2026-05-09 02:00:00', 'completed', NULL, 2.0),
            ('E29', 'APP-09', 2, 'kyc', '2026-05-09 02:00:00', '2026-05-09 10:00:00', 'completed', NULL, 8.0),
            ('E30', 'APP-09', 3, 'credit_decision', '2026-05-09 10:00:00', '2026-05-10 00:00:00', 'completed', NULL, 14.0),
            ('E31', 'APP-09', 4, 'approval', '2026-05-10 00:00:00', '2026-05-11 00:00:00', 'dropped_off', 'APR_OFFER_DECLINED', 24.0),
            -- APP-10 (in_progress at approval < 7d; completed stages 1..3!)
            ('E32', 'APP-10', 1, 'application', '2026-06-28 00:00:00', '2026-06-28 02:00:00', 'completed', NULL, 2.0),
            ('E33', 'APP-10', 2, 'kyc', '2026-06-28 02:00:00', '2026-06-28 10:00:00', 'completed', NULL, 8.0),
            ('E34', 'APP-10', 3, 'credit_decision', '2026-06-28 10:00:00', '2026-06-28 20:00:00', 'completed', NULL, 10.0),
            ('E35', 'APP-10', 4, 'approval', '2026-06-28 20:00:00', NULL, 'in_progress', NULL, NULL);
        """
    )
    con.execute((SQL_DIR / "06_marts.sql").read_text(encoding="utf-8"))
    yield con
    con.close()


def test_funnel_overview_math(fixture_con: duckdb.DuckDBPyConnection) -> None:
    df = fixture_con.execute((SQL_DIR / "01_funnel_overview.sql").read_text(encoding="utf-8")).df()
    assert len(df) == 5

    # North star: 3 disbursed / 9 mature apps (APP-10 excluded as in_progress)
    assert df.loc[0, "total_apps"] == 10
    assert df.loc[0, "mature_apps"] == 9
    assert df.loc[0, "disbursed_apps"] == 3
    assert df.loc[0, "north_star_mature_conversion_rate"] == pytest.approx(3 / 9)

    # Approved but not disbursed: only APP-09 (APP-10 is in_progress, excluded)
    assert df.loc[0, "approved_not_disbursed_apps"] == 1
    assert df.loc[0, "approved_not_disbursed_rate"] == pytest.approx(1 / 4)

    # APP-10 completed stages 1..3, so it MUST still count in completed at stage 1..3
    s1 = df[df["stage_name"] == "application"].iloc[0]
    assert s1["entrants"] == 10 and s1["completed"] == 9
    assert s1["stage_conversion_rate"] == pytest.approx(9 / 10)

    # KYC has stalled APP-05 -> stays IN mature denominator (9 mature, 8 completed)
    s2 = df[df["stage_name"] == "kyc"].iloc[0]
    assert s2["entrants"] == 9 and s2["mature_entrants"] == 9 and s2["completed"] == 8
    assert s2["stage_conversion_rate"] == pytest.approx(8 / 9)

    # Approval has in_progress APP-10 -> excluded from mature entrants (5 entrants, 4 mature, 3 completed)
    s4 = df[df["stage_name"] == "approval"].iloc[0]
    assert s4["entrants"] == 5 and s4["mature_entrants"] == 4 and s4["completed"] == 3
    assert s4["stage_conversion_rate"] == pytest.approx(3 / 4)
    assert s4["raw_stage_conversion_rate"] == pytest.approx(3 / 5)


def test_dropoff_reasons_excludes_in_progress(fixture_con: duckdb.DuckDBPyConnection) -> None:
    df = fixture_con.execute((SQL_DIR / "02_dropoff_reasons.sql").read_text(encoding="utf-8")).df()
    # Total non-disbursed mature apps = 6 (APP-04..APP-09); APP-10 (in_progress) excluded
    assert df["app_count"].sum() == 6
    assert df["cumulative_pareto_share"].iloc[-1] == pytest.approx(1.0)
    assert "CD_FIELD_VERIFICATION_FAILED" in set(df["reason_code"])
    assert "CD_WITHDREW_WAIT" in set(df["reason_code"])


def test_channel_comparison_disbursed_only_tat(fixture_con: duckdb.DuckDBPyConnection) -> None:
    df = fixture_con.execute((SQL_DIR / "03_channel_comparison.sql").read_text(encoding="utf-8")).df()
    dealer = df[df["channel_id"] == "dealer"].iloc[0]
    # Dealer disbursed = APP-01 (40h), APP-02 (60h) -> median = 50h (excludes APP-04, 06, 09!)
    assert dealer["disbursed_median_tat_hours"] == pytest.approx(50.0)
    assert dealer["mature_disbursal_rate"] == pytest.approx(2 / 5)

    branch = df[df["channel_id"] == "branch"].iloc[0]
    # Branch has 0 disbursed -> disbursed_median_tat_hours MUST be NULL (NaN in pandas)
    assert branch["disbursed_apps"] == 0
    assert branch["disbursed_median_tat_hours"] != branch["disbursed_median_tat_hours"]  # NaN check
    # Branch mature apps = APP-05, APP-07 (APP-10 is in_progress)
    assert branch["mature_apps"] == 2
    assert branch["in_progress_apps"] == 1


def test_guardrails_includes_field_verification_failed(fixture_con: duckdb.DuckDBPyConnection) -> None:
    df = fixture_con.execute((SQL_DIR / "05_guardrails.sql").read_text(encoding="utf-8")).df()
    assert df["rejected_count"].sum() == 2  # APP-06 + APP-07
    assert df["field_verif_rejected_count"].sum() == 1  # APP-07
    assert df["withdrawn_while_waiting_count"].sum() == 1  # APP-08


def test_incomplete_flag_on_latest_month_and_week(fixture_con: duckdb.DuckDBPyConnection) -> None:
    months = fixture_con.execute("SELECT cohort_month, is_incomplete FROM mart_monthly_trends ORDER BY 1").df()
    assert bool(months.iloc[0]["is_incomplete"]) is False  # May cohort is complete
    assert bool(months.iloc[-1]["is_incomplete"]) is True  # June cohort has in_progress APP-10

    weeks = fixture_con.execute("SELECT cohort_week, is_incomplete FROM mart_weekly_trends ORDER BY 1").df()
    assert bool(weeks.iloc[-1]["is_incomplete"]) is True


def test_zero_row_cohort_returns_nulls() -> None:
    con = duckdb.connect(":memory:")
    con.execute((SQL_DIR / "00_schema.sql").read_text(encoding="utf-8"))
    con.execute(
        "INSERT INTO pipeline_metadata VALUES (1, 1, 'empty', '2026-06-30 23:59:59', 7.0, 1, 1, 'now', 'empty')"
    )
    df = con.execute((SQL_DIR / "01_funnel_overview.sql").read_text(encoding="utf-8")).df()
    assert len(df) == 0
    df_ch = con.execute((SQL_DIR / "03_channel_comparison.sql").read_text(encoding="utf-8")).df()
    assert len(df_ch) == 0
    con.close()
