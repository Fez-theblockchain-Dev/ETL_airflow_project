from __future__ import annotations

import pandas as pd
import pytest

pytest.importorskip("plotly")

import charts  # noqa: E402
from theme import DARK, LIGHT  # noqa: E402


@pytest.fixture
def metrics() -> pd.DataFrame:
    dates = pd.date_range("2026-01-01", periods=5)
    rows = []
    for symbol, base in (("BTC", 100.0), ("ETH", 10.0)):
        for i, d in enumerate(dates):
            rows.append(
                {
                    "symbol": symbol,
                    "price_date": d,
                    "close": base * (1 + 0.1 * i),
                    "daily_return": 0.1 if i else None,
                }
            )
    return pd.DataFrame(rows)


def test_indexed_performance_starts_at_100(metrics):
    out = charts.indexed_performance(metrics, ["BTC", "ETH"], pd.Timestamp("2026-01-02"))
    firsts = out.groupby("symbol")["indexed"].first()
    assert firsts.round(6).eq(100).all()


def test_colors_follow_the_asset_not_its_position():
    assert LIGHT.asset_color("ETH") == LIGHT.series[1]
    assert DARK.asset_color("ETH") == DARK.series[1]
    assert LIGHT.asset_color("UNKNOWN") == LIGHT.muted


def test_performance_chart_has_one_trace_per_asset(metrics):
    perf = charts.indexed_performance(metrics, ["ETH"], pd.Timestamp("2026-01-01"))
    fig = charts.performance_chart(perf, LIGHT)
    assert [t.name for t in fig.data] == ["ETH"]
    assert fig.data[0].line.color == LIGHT.asset_color("ETH")
