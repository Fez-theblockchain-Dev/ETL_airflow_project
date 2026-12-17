"""Central configuration. Everything tunable lives here or in environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Asset:
    product_id: str  # Coinbase trading pair, e.g. "BTC-USD"
    symbol: str
    name: str


ASSETS: tuple[Asset, ...] = (
    Asset("BTC-USD", "BTC", "Bitcoin"),
    Asset("ETH-USD", "ETH", "Ethereum"),
    Asset("SOL-USD", "SOL", "Solana"),
    Asset("XRP-USD", "XRP", "XRP"),
    Asset("ADA-USD", "ADA", "Cardano"),
    Asset("DOGE-USD", "DOGE", "Dogecoin"),
    Asset("AVAX-USD", "AVAX", "Avalanche"),
    Asset("LINK-USD", "LINK", "Chainlink"),
)

PRODUCT_IDS: tuple[str, ...] = tuple(a.product_id for a in ASSETS)

COINBASE_BASE_URL = os.getenv("COINBASE_BASE_URL", "https://api.exchange.coinbase.com")
SOURCE_NAME = "coinbase_exchange"

# Daily incremental runs re-pull a short overlap so late corrections are picked up.
DEFAULT_LOOKBACK_DAYS = int(os.getenv("DEFAULT_LOOKBACK_DAYS", "7"))

# Data-quality: how many days old the newest complete candle may be.
FRESHNESS_TOLERANCE_DAYS = 2
# A daily move bigger than this is flagged (warning, not failure).
EXTREME_MOVE_THRESHOLD = 0.5

SQL_DIR = Path(os.getenv("CRYPTO_ETL_SQL_DIR", Path(__file__).resolve().parents[2] / "sql"))


def warehouse_dsn() -> str:
    """DSN for the analytics warehouse, e.g. postgresql://etl:etl@localhost:5433/warehouse."""
    dsn = os.getenv("WAREHOUSE_DSN")
    if not dsn:
        raise RuntimeError("WAREHOUSE_DSN is not set. Copy .env.example to .env or export it.")
    return dsn
