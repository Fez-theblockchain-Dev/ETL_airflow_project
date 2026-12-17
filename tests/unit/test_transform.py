from __future__ import annotations

from datetime import date, datetime, timezone

from factories import make_candles

from crypto_etl.transform import candles_to_frame, validate_prices

START = datetime(2025, 3, 1, tzinfo=timezone.utc)


def test_candles_to_frame_types_and_dates():
    df = candles_to_frame("BTC-USD", make_candles(START, 3))
    assert list(df.columns) == [
        "product_id",
        "price_date",
        "open",
        "high",
        "low",
        "close",
        "volume",
    ]
    assert set(df["price_date"]) == {date(2025, 3, 1), date(2025, 3, 2), date(2025, 3, 3)}
    assert (df["product_id"] == "BTC-USD").all()


def test_empty_payload():
    df = candles_to_frame("BTC-USD", [])
    valid, rejected = validate_prices(df, date(2025, 3, 3))
    assert valid.empty and rejected.empty


def test_excludes_incomplete_day_at_or_after_window_end():
    df = candles_to_frame("BTC-USD", make_candles(START, 3))
    valid, rejected = validate_prices(df, window_end=date(2025, 3, 3))
    assert valid["price_date"].max() == date(2025, 3, 2)
    assert rejected.empty


def test_rejects_bad_rows_with_reasons():
    candles = make_candles(START, 5)
    candles[0][4] = -1.0  # negative close
    candles[1][2] = candles[1][1] / 2  # high below low
    candles[2][4] = None  # missing close
    df = candles_to_frame("BTC-USD", candles)
    valid, rejected = validate_prices(df, window_end=date(2025, 4, 1))
    assert len(valid) == 2
    assert set(rejected["reason"]) == {
        "non_positive_price",
        "high_below_low",
        "null_or_non_numeric",
    }


def test_deduplicates_overlapping_candles():
    candles = make_candles(START, 3)
    df = candles_to_frame("BTC-USD", candles + candles[:1])
    valid, _ = validate_prices(df, window_end=date(2025, 4, 1))
    assert len(valid) == 3
    assert valid["price_date"].is_monotonic_increasing
