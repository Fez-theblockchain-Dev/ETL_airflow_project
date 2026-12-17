"""Data-quality gate.

Each check is a SQL query returning the number of offending rows. ``error`` checks fail
the pipeline run (so bad data never reaches the dashboard silently); ``warn`` checks are
recorded for visibility only. Every result is persisted to ``audit.data_quality_results``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

import psycopg

from crypto_etl import config

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Check:
    name: str
    severity: str  # "error" | "warn"
    description: str
    sql: str


@dataclass(frozen=True)
class CheckResult:
    name: str
    severity: str
    failing_rows: int

    @property
    def passed(self) -> bool:
        return self.failing_rows == 0


class DataQualityError(RuntimeError):
    pass


CHECKS: tuple[Check, ...] = (
    Check(
        "expected_assets_present",
        "error",
        "Every configured asset has rows in staging",
        """
        SELECT count(*) FROM unnest(%(product_ids)s::text[]) AS e(product_id)
        WHERE NOT EXISTS (
            SELECT 1 FROM staging.daily_prices p WHERE p.product_id = e.product_id)
        """,
    ),
    Check(
        "prices_positive",
        "error",
        "Open/high/low/close are strictly positive",
        "SELECT count(*) FROM staging.daily_prices WHERE LEAST(open, high, low, close) <= 0",
    ),
    Check(
        "ohlc_consistent",
        "error",
        "low <= open, close <= high",
        """
        SELECT count(*) FROM staging.daily_prices
        WHERE high < low OR open NOT BETWEEN low AND high OR close NOT BETWEEN low AND high
        """,
    ),
    Check(
        "no_incomplete_days",
        "error",
        "No candle for a day that has not closed yet",
        "SELECT count(*) FROM staging.daily_prices WHERE price_date >= %(as_of)s",
    ),
    Check(
        "freshness",
        "error",
        f"Newest candle per asset is at most {config.FRESHNESS_TOLERANCE_DAYS} days old",
        """
        SELECT count(*) FROM (
            SELECT product_id, max(price_date) AS latest
            FROM staging.daily_prices GROUP BY product_id) t
        WHERE latest < %(as_of)s::date - %(tolerance)s::int
        """,
    ),
    Check(
        "date_continuity",
        "warn",
        "No missing days inside each asset's history",
        """
        SELECT count(*) FROM (
            SELECT price_date - lag(price_date) OVER (
                       PARTITION BY product_id ORDER BY price_date) AS gap
            FROM staging.daily_prices) t
        WHERE gap > 1
        """,
    ),
    Check(
        "marts_row_parity",
        "error",
        "fct_daily_metrics has exactly one row per staging row",
        "SELECT abs((SELECT count(*) FROM staging.daily_prices) "
        "- (SELECT count(*) FROM marts.fct_daily_metrics))",
    ),
    Check(
        "extreme_daily_moves",
        "warn",
        f"Daily moves above {config.EXTREME_MOVE_THRESHOLD:.0%} (possible bad tick)",
        "SELECT count(*) FROM marts.fct_daily_metrics WHERE abs(daily_return) > %(extreme)s",
    ),
)


def run_checks(conn: psycopg.Connection, *, as_of: date, run_id: str) -> list[CheckResult]:
    params: dict[str, Any] = {
        "product_ids": list(config.PRODUCT_IDS),
        "as_of": as_of,
        "tolerance": config.FRESHNESS_TOLERANCE_DAYS,
        "extreme": config.EXTREME_MOVE_THRESHOLD,
    }
    results: list[CheckResult] = []
    for check in CHECKS:
        failing = int(conn.execute(check.sql, params).fetchone()[0])
        result = CheckResult(check.name, check.severity, failing)
        results.append(result)
        conn.execute(
            """
            INSERT INTO audit.data_quality_results
                (run_id, check_name, severity, description, failing_rows, passed)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (run_id, check.name, check.severity, check.description, failing, result.passed),
        )
        level = logging.INFO if result.passed else logging.WARNING
        log.log(level, "DQ %-26s %-5s failing_rows=%s", check.name, check.severity, failing)
    return results


def raise_on_failures(results: list[CheckResult]) -> None:
    failed = [r for r in results if r.severity == "error" and not r.passed]
    if failed:
        summary = ", ".join(f"{r.name} ({r.failing_rows})" for r in failed)
        raise DataQualityError(f"Data-quality checks failed: {summary}")
