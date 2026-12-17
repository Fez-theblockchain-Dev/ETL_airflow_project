"""Chart builders. Pure functions (DataFrame in, Figure out) so they are unit-testable."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from theme import Theme, apply_layout

PRICE_HOVER = "%{x|%b %d, %Y}<br>%{fullData.name}: $%{y:,.4~f}<extra></extra>"


def indexed_performance(metrics: pd.DataFrame, symbols: list[str], start) -> pd.DataFrame:
    """Close prices rebased to 100 on the first date at or after ``start``, per asset."""
    df = metrics[(metrics["symbol"].isin(symbols)) & (metrics["price_date"] >= start)]
    df = df.sort_values(["symbol", "price_date"]).copy()
    first = df.groupby("symbol")["close"].transform("first")
    df["indexed"] = df["close"] / first * 100
    return df[["symbol", "price_date", "close", "indexed"]]


def return_correlations(metrics: pd.DataFrame, symbols: list[str], start) -> pd.DataFrame:
    df = metrics[(metrics["symbol"].isin(symbols)) & (metrics["price_date"] >= start)]
    wide = df.pivot(index="price_date", columns="symbol", values="daily_return")
    return wide[[s for s in symbols if s in wide]].corr()


def price_chart(asset: pd.DataFrame, symbol: str, theme: Theme) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=asset["price_date"],
            y=asset["close"],
            name=f"{symbol} close",
            line={"color": theme.asset_color(symbol), "width": 2},
            hovertemplate=PRICE_HOVER,
        )
    )
    fig.add_trace(
        go.Scatter(
            x=asset["price_date"],
            y=asset["ma_30"],
            name="30-day average",
            line={"color": theme.text_secondary, "width": 1.5},
            hovertemplate=PRICE_HOVER,
        )
    )
    if asset["ma_200"].notna().any():
        fig.add_trace(
            go.Scatter(
                x=asset["price_date"],
                y=asset["ma_200"],
                name="200-day average",
                line={"color": theme.muted, "width": 1.5, "dash": "dot"},
                hovertemplate=PRICE_HOVER,
            )
        )
    apply_layout(fig, theme)
    fig.update_layout(hovermode="x unified")
    fig.update_yaxes(tickprefix="$", tickformat=",.4~r")
    return fig


def performance_chart(indexed: pd.DataFrame, theme: Theme) -> go.Figure:
    fig = go.Figure()
    fig.add_hline(y=100, line={"color": theme.axis, "width": 1})
    for symbol, grp in indexed.groupby("symbol", sort=False):
        color = theme.asset_color(symbol)
        fig.add_trace(
            go.Scatter(
                x=grp["price_date"],
                y=grp["indexed"],
                name=symbol,
                mode="lines",
                line={"color": color, "width": 2},
                customdata=grp["close"],
                hovertemplate=symbol + ": %{y:.1f} ($%{customdata:,.4~f})<extra></extra>",
            )
        )
        last = grp.iloc[-1]
        # Direct end label in text ink; the line color beside it carries identity.
        fig.add_annotation(
            x=last["price_date"],
            y=last["indexed"],
            text=f"{symbol} {last['indexed'] - 100:+.0f}%",
            showarrow=False,
            xanchor="left",
            xshift=6,
            font={"color": theme.text_primary, "size": 12},
        )
    apply_layout(fig, theme, height=400)
    fig.update_layout(hovermode="x unified", margin={"r": 80})
    fig.update_yaxes(title_text="Indexed to 100 at start of range")
    return fig


def drawdown_chart(asset: pd.DataFrame, symbol: str, theme: Theme) -> go.Figure:
    color = theme.asset_color(symbol)
    fig = go.Figure(
        go.Scatter(
            x=asset["price_date"],
            y=asset["drawdown"],
            name="Drawdown",
            mode="lines",
            line={"color": color, "width": 2},
            fill="tozeroy",
            fillcolor=_with_alpha(color, 0.15),
            hovertemplate="%{x|%b %d, %Y}<br>%{y:.1%} below peak<extra></extra>",
        )
    )
    apply_layout(fig, theme, height=260)
    fig.update_yaxes(tickformat=".0%")
    return fig


def risk_return_chart(summary: pd.DataFrame, theme: Theme) -> go.Figure:
    """30-day return vs annualized volatility. One series: labels, not colors, name assets."""
    df = summary.dropna(subset=["volatility_30d_annualized", "return_30d"])
    fig = go.Figure(
        go.Scatter(
            x=df["volatility_30d_annualized"],
            y=df["return_30d"],
            mode="markers+text",
            text=df["symbol"],
            textposition="top center",
            textfont={"color": theme.text_primary, "size": 12},
            marker={
                "size": 11,
                "color": theme.series[0],
                "line": {"color": theme.surface, "width": 2},
            },
            customdata=df["name"],
            hovertemplate="%{customdata}<br>30d return %{y:.1%}<br>"
            "Volatility %{x:.0%}<extra></extra>",
        )
    )
    fig.add_hline(y=0, line={"color": theme.axis, "width": 1})
    apply_layout(fig, theme)
    fig.update_xaxes(title_text="Volatility (30-day, annualized)", tickformat=".0%")
    fig.update_yaxes(title_text="Return (30-day)", tickformat=".0%")
    return fig


def correlation_heatmap(corr: pd.DataFrame, theme: Theme) -> go.Figure:
    fig = go.Figure(
        go.Heatmap(
            z=corr.values,
            x=list(corr.columns),
            y=list(corr.index),
            zmin=-1,
            zmax=1,
            colorscale=[
                [0, theme.diverging_neg],
                [0.5, theme.diverging_mid],
                [1, theme.diverging_pos],
            ],
            xgap=2,
            ygap=2,
            text=corr.round(2).values,
            texttemplate="%{text:.2f}",
            colorbar={"thickness": 10, "tickfont": {"color": theme.text_secondary}},
            hovertemplate="%{y} vs %{x}: %{z:.2f}<extra></extra>",
        )
    )
    apply_layout(fig, theme)
    fig.update_xaxes(showgrid=False, side="bottom")
    fig.update_yaxes(showgrid=False, autorange="reversed")
    return fig


def _with_alpha(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"
