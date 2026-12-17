-- Warehouse schema. Idempotent: safe to run at the start of every pipeline run.
--
--   raw      untouched API responses (JSONB), append-only, for replay and auditing
--   staging  typed, validated, de-duplicated daily prices (one row per asset per day)
--   marts    analytics-ready tables the dashboard reads
--   audit    data-quality results and quarantined records

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS marts;
CREATE SCHEMA IF NOT EXISTS audit;

-- raw ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw.api_batches (
    batch_id      BIGSERIAL PRIMARY KEY,
    source        TEXT        NOT NULL,
    product_id    TEXT        NOT NULL,
    window_start  TIMESTAMPTZ NOT NULL,
    window_end    TIMESTAMPTZ NOT NULL,
    run_id        TEXT        NOT NULL,
    record_count  INTEGER     NOT NULL,
    payload       JSONB       NOT NULL,
    ingested_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_api_batches_run ON raw.api_batches (run_id);

-- staging ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS staging.daily_prices (
    product_id       TEXT          NOT NULL,
    price_date       DATE          NOT NULL,
    open             NUMERIC(24,10) NOT NULL,
    high             NUMERIC(24,10) NOT NULL,
    low              NUMERIC(24,10) NOT NULL,
    close            NUMERIC(24,10) NOT NULL,
    volume           NUMERIC(30,10) NOT NULL,
    source_batch_id  BIGINT        NOT NULL REFERENCES raw.api_batches (batch_id),
    loaded_at        TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (product_id, price_date)
);

-- marts --------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS marts.dim_asset (
    product_id  TEXT PRIMARY KEY,
    symbol      TEXT NOT NULL,
    name        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marts.fct_daily_metrics (
    product_id                 TEXT    NOT NULL REFERENCES marts.dim_asset (product_id),
    price_date                 DATE    NOT NULL,
    open                       NUMERIC NOT NULL,
    high                       NUMERIC NOT NULL,
    low                        NUMERIC NOT NULL,
    close                      NUMERIC NOT NULL,
    volume                     NUMERIC NOT NULL,
    volume_usd                 NUMERIC NOT NULL,   -- volume * close (approximate)
    daily_return               NUMERIC,            -- close / previous close - 1
    return_7d                  NUMERIC,
    return_30d                 NUMERIC,
    ma_7                       NUMERIC,
    ma_30                      NUMERIC,
    ma_200                     NUMERIC,
    volatility_30d_annualized  NUMERIC,            -- stddev of 30 daily log returns * sqrt(365)
    running_peak               NUMERIC NOT NULL,
    drawdown                   NUMERIC NOT NULL,   -- close / running peak - 1 (<= 0)
    built_at                   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (product_id, price_date)
);

-- audit --------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit.data_quality_results (
    id            BIGSERIAL PRIMARY KEY,
    run_id        TEXT        NOT NULL,
    check_name    TEXT        NOT NULL,
    severity      TEXT        NOT NULL CHECK (severity IN ('error', 'warn')),
    description   TEXT        NOT NULL,
    failing_rows  BIGINT      NOT NULL,
    passed        BOOLEAN     NOT NULL,
    checked_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit.rejected_records (
    id           BIGSERIAL PRIMARY KEY,
    batch_id     BIGINT      NOT NULL REFERENCES raw.api_batches (batch_id),
    product_id   TEXT        NOT NULL,
    record       JSONB       NOT NULL,
    reason       TEXT        NOT NULL,
    rejected_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Views the dashboard reads -----------------------------------------------
CREATE OR REPLACE VIEW marts.v_asset_summary AS
SELECT DISTINCT ON (f.product_id)
    f.product_id,
    a.symbol,
    a.name,
    f.price_date AS as_of_date,
    f.close,
    f.daily_return,
    f.return_7d,
    f.return_30d,
    f.volatility_30d_annualized,
    f.drawdown,
    f.volume_usd
FROM marts.fct_daily_metrics f
JOIN marts.dim_asset a USING (product_id)
ORDER BY f.product_id, f.price_date DESC;

CREATE OR REPLACE VIEW audit.v_latest_quality_run AS
SELECT r.*
FROM audit.data_quality_results r
WHERE r.run_id = (
    SELECT run_id FROM audit.data_quality_results ORDER BY checked_at DESC LIMIT 1);

CREATE OR REPLACE VIEW audit.v_pipeline_runs AS
SELECT
    run_id,
    min(ingested_at)    AS started_at,
    max(ingested_at)    AS last_ingested_at,
    count(*)            AS api_batches,
    sum(record_count)   AS raw_records
FROM raw.api_batches
GROUP BY run_id;

-- The dashboard connects with a read-only role (created by docker/postgres init).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dashboard_reader') THEN
        GRANT USAGE ON SCHEMA marts, audit TO dashboard_reader;
        GRANT SELECT ON ALL TABLES IN SCHEMA marts, audit TO dashboard_reader;
    END IF;
END $$;
