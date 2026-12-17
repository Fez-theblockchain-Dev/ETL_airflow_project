-- Rebuild marts.fct_daily_metrics from staging.
-- The caller runs this inside a single transaction, so readers keep seeing the previous
-- version until it commits (DELETE rather than TRUNCATE avoids an exclusive lock that
-- would block dashboard queries). A full rebuild is cheap at this size (a few thousand
-- rows) and keeps window metrics correct when history is backfilled; at scale this
-- becomes an incremental merge over the last N days (N = largest window, here 200).

DELETE FROM marts.fct_daily_metrics;

INSERT INTO marts.fct_daily_metrics (
    product_id, price_date, open, high, low, close, volume, volume_usd,
    daily_return, return_7d, return_30d, ma_7, ma_30, ma_200,
    volatility_30d_annualized, running_peak, drawdown
)
WITH lagged AS (
    SELECT
        p.*,
        lag(close, 1)  OVER w AS close_1d_ago,
        lag(close, 7)  OVER w AS close_7d_ago,
        lag(close, 30) OVER w AS close_30d_ago
    FROM staging.daily_prices p
    WINDOW w AS (PARTITION BY product_id ORDER BY price_date)
),
returns AS (
    SELECT
        *,
        close / NULLIF(close_1d_ago, 0) - 1      AS daily_return,
        ln(close / NULLIF(close_1d_ago, 0))      AS log_return
    FROM lagged
),
windowed AS (
    SELECT
        *,
        count(*)                OVER w7   AS n7,
        avg(close)              OVER w7   AS avg7,
        count(*)                OVER w30  AS n30,
        avg(close)              OVER w30  AS avg30,
        count(log_return)       OVER w30  AS n_ret30,
        stddev_samp(log_return) OVER w30  AS sd_ret30,
        count(*)                OVER w200 AS n200,
        avg(close)              OVER w200 AS avg200,
        max(close)              OVER wall AS running_peak
    FROM returns
    WINDOW
        w7   AS (PARTITION BY product_id ORDER BY price_date ROWS BETWEEN 6   PRECEDING AND CURRENT ROW),
        w30  AS (PARTITION BY product_id ORDER BY price_date ROWS BETWEEN 29  PRECEDING AND CURRENT ROW),
        w200 AS (PARTITION BY product_id ORDER BY price_date ROWS BETWEEN 199 PRECEDING AND CURRENT ROW),
        wall AS (PARTITION BY product_id ORDER BY price_date ROWS UNBOUNDED PRECEDING)
)
SELECT
    product_id,
    price_date,
    open, high, low, close, volume,
    volume * close                                           AS volume_usd,
    daily_return,
    close / NULLIF(close_7d_ago, 0)  - 1                     AS return_7d,
    close / NULLIF(close_30d_ago, 0) - 1                     AS return_30d,
    -- Only report a moving average once the full window is available.
    CASE WHEN n7   = 7   THEN avg7   END                     AS ma_7,
    CASE WHEN n30  = 30  THEN avg30  END                     AS ma_30,
    CASE WHEN n200 = 200 THEN avg200 END                     AS ma_200,
    CASE WHEN n_ret30 = 30 THEN sd_ret30 * sqrt(365) END     AS volatility_30d_annualized,
    running_peak,
    close / running_peak - 1                                 AS drawdown
FROM windowed;
