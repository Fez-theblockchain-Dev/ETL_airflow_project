"""Colors and Plotly styling for the dashboard.

The categorical palette is validated for color-vision deficiency in both modes
(adjacent CVD ΔE >= 11.8 light / 10.1 dark). Colors are bound to the asset, in a fixed
order, so filtering never repaints the remaining series.
"""

from __future__ import annotations

from dataclasses import dataclass

import plotly.graph_objects as go

ASSET_ORDER = ["BTC", "ETH", "SOL", "XRP", "ADA", "DOGE", "AVAX", "LINK"]


@dataclass(frozen=True)
class Theme:
    mode: str
    surface: str
    text_primary: str
    text_secondary: str
    grid: str
    axis: str
    series: tuple[str, ...]
    muted: str
    diverging_neg: str  # red pole
    diverging_mid: str
    diverging_pos: str  # blue pole

    def asset_color(self, symbol: str) -> str:
        try:
            return self.series[ASSET_ORDER.index(symbol)]
        except ValueError:
            return self.muted


LIGHT = Theme(
    mode="light",
    surface="#ffffff",
    text_primary="#191919",
    text_secondary="#666666",
    grid="#e7e7e7",
    axis="#c2c2c2",
    series=("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"),
    muted="#a3a3a3",
    diverging_neg="#dc3c3d",
    diverging_mid="#efefef",
    diverging_pos="#1b64be",
)

DARK = Theme(
    mode="dark",
    surface="#191919",
    text_primary="#efefef",
    text_secondary="#9c9c9c",
    grid="#303030",
    axis="#474747",
    series=("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"),
    muted="#6b6b6b",
    diverging_neg="#eb6263",
    diverging_mid="#383838",
    diverging_pos="#338ced",
)

FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'


def get_theme(mode: str | None) -> Theme:
    return DARK if mode == "dark" else LIGHT


def apply_layout(fig: go.Figure, theme: Theme, *, height: int = 360) -> go.Figure:
    """Recessive chrome: hairline grid, no plot border, transparent background."""
    axis = {
        "gridcolor": theme.grid,
        "linecolor": theme.axis,
        "zeroline": False,
        "automargin": True,
        "tickfont": {"color": theme.text_secondary, "size": 12},
        "title": {"font": {"color": theme.text_secondary, "size": 12}},
    }
    fig.update_layout(
        height=height,
        margin={"l": 8, "r": 8, "t": 8, "b": 8},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": FONT, "color": theme.text_primary, "size": 13},
        hoverlabel={"font": {"family": FONT}},
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "x": 0,
            "font": {"color": theme.text_secondary},
            "bgcolor": "rgba(0,0,0,0)",
        },
        xaxis=axis,
        yaxis=axis,
    )
    return fig
