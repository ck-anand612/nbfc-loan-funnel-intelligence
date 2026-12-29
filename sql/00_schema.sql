-- NBFC Loan Funnel Intelligence — Normalized DuckDB Schema (Phase 2 MVP)
-- Source of truth for table definitions, enum constraints, and analytical indexes.

CREATE TABLE pipeline_metadata (
    run_id                INTEGER PRIMARY KEY CHECK (run_id = 1),
    seed                  INTEGER NOT NULL,
    config_hash           VARCHAR,
    snapshot_at           TIMESTAMP NOT NULL,
    stall_threshold_days  DOUBLE NOT NULL CHECK (stall_threshold_days > 0),
    n_applications        INTEGER NOT NULL CHECK (n_applications >= 1),
    n_stage_events        INTEGER NOT NULL CHECK (n_stage_events >= 1),
    generated_at_utc      VARCHAR NOT NULL,
    synthetic_disclaimer  VARCHAR NOT NULL
);

CREATE TABLE channels (
    channel_id        VARCHAR PRIMARY KEY CHECK (channel_id IN ('dealer', 'branch', 'digital')),
    channel_name      VARCHAR NOT NULL,
    acquisition_type  VARCHAR NOT NULL CHECK (acquisition_type IN ('assisted', 'self_serve'))
);

CREATE TABLE stage_reasons (
    reason_code      VARCHAR PRIMARY KEY,
    stage_name       VARCHAR NOT NULL CHECK (
                         stage_name IN ('application', 'kyc', 'credit_decision', 'approval', 'disbursement')
                     ),
    outcome_type     VARCHAR NOT NULL CHECK (outcome_type IN ('dropped_off', 'rejected', 'stalled')),
    reason_category  VARCHAR NOT NULL,
    reason_label     VARCHAR NOT NULL
);

CREATE TABLE applications (
    application_id             VARCHAR PRIMARY KEY,
    channel_id                 VARCHAR NOT NULL
                                   CHECK (channel_id IN ('dealer', 'branch', 'digital'))
                                   REFERENCES channels (channel_id),
    vehicle_type               VARCHAR NOT NULL
                                   CHECK (vehicle_type IN ('car', 'commercial_vehicle')),
    loan_amount_inr            DOUBLE NOT NULL CHECK (loan_amount_inr > 0),
    applied_at                 TIMESTAMP NOT NULL,
    final_stage                VARCHAR NOT NULL CHECK (
                                   final_stage IN ('application', 'kyc', 'credit_decision', 'approval', 'disbursement')
                               ),
    final_status               VARCHAR NOT NULL CHECK (
                                   final_status IN ('disbursed', 'dropped_off', 'rejected', 'stalled', 'in_progress')
                               ),
    terminal_reason_code       VARCHAR REFERENCES stage_reasons (reason_code),
    closed_at                  TIMESTAMP,
    total_tat_hours            DOUBLE CHECK (total_tat_hours IS NULL OR total_tat_hours >= 0),
    passed_credit_decision     BOOLEAN NOT NULL,
    is_approved_not_disbursed  BOOLEAN NOT NULL
);

CREATE TABLE stage_events (
    event_id         VARCHAR PRIMARY KEY,
    application_id   VARCHAR NOT NULL REFERENCES applications (application_id),
    stage_order      INTEGER NOT NULL CHECK (stage_order BETWEEN 1 AND 5),
    stage_name       VARCHAR NOT NULL CHECK (
                         stage_name IN ('application', 'kyc', 'credit_decision', 'approval', 'disbursement')
                     ),
    entered_at       TIMESTAMP NOT NULL,
    exited_at        TIMESTAMP,
    stage_status     VARCHAR NOT NULL CHECK (
                         stage_status IN ('completed', 'dropped_off', 'rejected', 'stalled', 'in_progress')
                     ),
    reason_code      VARCHAR REFERENCES stage_reasons (reason_code),
    stage_tat_hours  DOUBLE CHECK (stage_tat_hours IS NULL OR stage_tat_hours >= 0),
    UNIQUE (application_id, stage_order)
);

-- Analytical indexes for fast funnel, channel, date, and TAT queries
CREATE INDEX idx_applications_channel_applied ON applications (channel_id, applied_at);
CREATE INDEX idx_applications_vehicle_status ON applications (vehicle_type, final_status);
CREATE INDEX idx_stage_events_app_order ON stage_events (application_id, stage_order);
CREATE INDEX idx_stage_events_stage_status ON stage_events (stage_name, stage_status);
