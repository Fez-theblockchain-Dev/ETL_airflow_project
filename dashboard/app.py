"""Crypto market dashboard, built on the warehouse marts produced by the Airflow pipeline.

Run locally:  streamlit run dashboard/app.py
"""

from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

import charts  # noqa: E402
import data  # noqa: E402
from theme import ASSET_ORDER, get_theme  # noqa: E402

st.set_page_config(page_title="Crypto Market Pipeline", page_icon="📈", layout="wide")

RANGES = {"30D": 30, "90D": 90, "1Y": 365, "All": None}


@st.cache_data(ttl=300, show_spinner=False)
def load(name: str) -> pd.DataFrame:
    return data.load(name)


def fmt_price(value: float) -> str:
    if value >= 1000:
        return f"${value:,.0f}"
    if value >= 1:
        return f"${value:,.2f}"
    return f"${value:,.4f}"


def fmt_pct(value: float | None) -> str:
    return "–" if value is None or pd.isna(value) else f"{value:+.1%}"


# The app is pinned to the light theme in .streamlit/config.toml; DARK is kept validated
# in theme.py for when it is switched.
theme = get_theme("light")

try:
    metrics, summary = load("metrics"), load("summary")
except Exception as exc:  # noqa: BLE001 - show a friendly message instead of a traceback
    st.error(f"Could not reach the warehouse ({data.source()}): {exc}")
    st.stop()

if metrics.empty:
    st.title("Crypto Market Pipeline")
    st.info(
        "No data yet. Start the stack with `make up`, then load history with "
        "`make backfill` and refresh this page once the Airflow run finishes."
    )
    st.stop()

symbols = [s for s in ASSET_ORDER if s in set(metrics["symbol"])]
as_of = metrics["price_date"].max()

# --- Header -------------------------------------------------------------------
head_l, head_r = st.columns([3, 1])
with head_l:
    st.title("Crypto Market Pipeline")
    st.caption(
        f"Daily OHLCV for {len(symbols)} assets from the Coinbase Exchange API, loaded by an "
        f"Airflow ETL into a Postgres warehouse. Data through **{as_of:%b %d, %Y}** (UTC). "
        f"Source: {data.source()}."
    )
with head_r:
    quality = load("quality")
    if not quality.empty:
        errors = quality[(quality["severity"] == "error") & ~quality["passed"]]
        warns = quality[(quality["severity"] == "warn") & ~quality["passed"]]
        if not errors.empty:
            st.error(f"Data quality: {len(errors)} check(s) failing", icon="🚨")
        elif not warns.empty:
            st.warning(f"Data quality: passed with {len(warns)} warning(s)", icon="⚠️")
        else:
            st.success(f"Data quality: all {len(quality)} checks passed", icon="✅")

# --- Filters (one row, above all charts) ---------------------------------------
f1, f2, f3 = st.columns([1, 1, 2])
with f1:
    focus = st.selectbox("Asset", symbols, index=0)
with f2:
    range_key = st.segmented_control("Range", list(RANGES), default="1Y") or "1Y"
with f3:
    compare = st.multiselect("Compare", symbols, default=symbols[:4])

days = RANGES[range_key]
start = metrics["price_date"].min() if days is None else as_of - timedelta(days=days)
in_range = metrics[metrics["price_date"] >= start]

overview, deep_dive, health = st.tabs(["Market overview", "Asset deep dive", "Pipeline health"])

# --- Market overview ----------------------------------------------------------
with overview:
    st.subheader("Relative performance")
    st.caption("Each asset's close rebased to 100 at the start of the selected range.")
    if compare:
        perf = charts.indexed_performance(metrics, compare, start)
        st.plotly_chart(charts.performance_chart(perf, theme), width="stretch", theme=None)
    else:
        st.info("Pick at least one asset to compare.")

    left, right = st.columns(2)
    with left:
        st.subheader("Risk vs. return")
        st.caption("Last 30 days. Up and to the left is better.")
        st.plotly_chart(charts.risk_return_chart(summary, theme), width="stretch", theme=None)
    with right:
        st.subheader("Correlation of daily returns")
        st.caption("Pearson correlation over the selected range. Blue = move together.")
        corr = charts.return_correlations(metrics, symbols, start)
        st.plotly_chart(charts.correlation_heatmap(corr, theme), width="stretch", theme=None)

    st.subheader("Latest snapshot")
    table = summary.assign(
        order=summary["symbol"].map({s: i for i, s in enumerate(ASSET_ORDER)})
    ).sort_values("order")
    st.dataframe(
        table[
            [
                "symbol",
                "name",
                "close",
                "daily_return",
                "return_7d",
                "return_30d",
                "volatility_30d_annualized",
                "drawdown",
                "volume_usd",
            ]
        ],
        hide_index=True,
        width="stretch",
        column_config={
            "symbol": "Symbol",
            "name": "Asset",
            "close": st.column_config.NumberColumn("Close", format="$%.4g"),
            "daily_return": st.column_config.NumberColumn("24h", format="percent"),
            "return_7d": st.column_config.NumberColumn("7d", format="percent"),
            "return_30d": st.column_config.NumberColumn("30d", format="percent"),
            "volatility_30d_annualized": st.column_config.NumberColumn(
                "Volatility (ann.)", format="percent"
            ),
            "drawdown": st.column_config.NumberColumn("From peak", format="percent"),
            "volume_usd": st.column_config.NumberColumn("Volume (USD)", format="compact"),
        },
    )

# --- Asset deep dive ----------------------------------------------------------
with deep_dive:
    asset = in_range[in_range["symbol"] == focus]
    latest = summary[summary["symbol"] == focus].iloc[0]

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric(
        f"{focus} close",
        fmt_price(latest["close"]),
        fmt_pct(latest["daily_return"]),
        help="Latest complete daily close, change vs previous day",
    )
    k2.metric("7-day change", fmt_pct(latest["return_7d"]))
    k3.metric("30-day change", fmt_pct(latest["return_30d"]))
    k4.metric(
        "Volatility (30d, annualized)",
        f"{latest['volatility_30d_annualized']:.0%}"
        if pd.notna(latest["volatility_30d_annualized"])
        else "–",
    )
    k5.metric(
        "Below all-time peak*",
        f"{latest['drawdown']:.1%}",
        help="*Peak within the history loaded into the warehouse",
    )

    st.subheader(f"{focus} price and moving averages")
    st.plotly_chart(charts.price_chart(asset, focus, theme), width="stretch", theme=None)

    st.subheader("Drawdown from peak")
    st.plotly_chart(charts.drawdown_chart(asset, focus, theme), width="stretch", theme=None)

    with st.expander("Show data table"):
        st.dataframe(
            asset.sort_values("price_date", ascending=False)[
                [
                    "price_date",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume_usd",
                    "daily_return",
                    "ma_30",
                    "volatility_30d_annualized",
                ]
            ],
            hide_index=True,
            width="stretch",
        )

# --- Pipeline health ----------------------------------------------------------
with health:
    st.subheader("Latest data-quality run")
    if quality.empty:
        st.info("No data-quality results recorded yet.")
    else:
        q = quality.copy()
        q["status"] = q.apply(
            lambda r: (
                "✅ Pass" if r["passed"] else ("🚨 Fail" if r["severity"] == "error" else "⚠️ Warn")
            ),
            axis=1,
        )
        st.caption(f"Run `{q['run_id'].iloc[0]}` at {q['checked_at'].iloc[0]:%Y-%m-%d %H:%M} UTC")
        st.dataframe(
            q[["status", "check_name", "severity", "description", "failing_rows"]],
            hide_index=True,
            width="stretch",
            column_config={"check_name": "Check", "failing_rows": "Failing rows"},
        )

    st.subheader("Recent pipeline runs")
    runs = load("runs")
    if runs.empty:
        st.info("No runs recorded yet.")
    else:
        st.dataframe(runs, hide_index=True, width="stretch")

    c1, c2, c3 = st.columns(3)
    c1.metric("Rows in fct_daily_metrics", f"{len(metrics):,}")
    c2.metric("Assets", len(symbols))
    c3.metric("History", f"{metrics['price_date'].min():%b %Y} – {as_of:%b %Y}")
