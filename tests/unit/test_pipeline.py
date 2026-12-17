from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from crypto_etl.pipeline import Window, plan_window
from crypto_etl.quality import CheckResult, DataQualityError, raise_on_failures

UTC = timezone.utc


def test_plan_window_aligns_to_utc_midnight():
    w = plan_window(datetime(2026, 12, 16, 14, 30, tzinfo=UTC), lookback_days=7)
    assert w.end == datetime(2026, 12, 16, tzinfo=UTC)
    assert w.start == w.end - timedelta(days=7)
    assert w.end_date.isoformat() == "2026-12-16"


def test_plan_window_converts_other_timezones():
    tz = timezone(timedelta(hours=-5))
    w = plan_window(datetime(2026, 12, 16, 22, 0, tzinfo=tz), lookback_days=1)  # 03:00 UTC 17th
    assert w.end == datetime(2026, 12, 17, tzinfo=UTC)


def test_plan_window_rejects_non_positive_lookback():
    with pytest.raises(ValueError):
        plan_window(datetime(2026, 1, 1, tzinfo=UTC), 0)


def test_window_round_trips_through_xcom_dict():
    w = plan_window(datetime(2026, 12, 16, tzinfo=UTC), 30)
    assert Window.from_dict(w.to_dict()) == w


def test_only_error_checks_fail_the_run():
    raise_on_failures([CheckResult("a", "warn", 3), CheckResult("b", "error", 0)])
    with pytest.raises(DataQualityError, match="freshness"):
        raise_on_failures([CheckResult("freshness", "error", 2)])
