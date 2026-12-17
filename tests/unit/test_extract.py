from __future__ import annotations

from datetime import datetime, timezone

import pytest
import responses

from crypto_etl.extract import CoinbaseClient, ExtractError, date_chunks

UTC = timezone.utc
BASE = "https://api.example.test"
URL = f"{BASE}/products/BTC-USD/candles"


def test_date_chunks_splits_long_windows_without_gaps():
    start, end = datetime(2025, 1, 1, tzinfo=UTC), datetime(2026, 2, 5, tzinfo=UTC)  # 400 days
    chunks = list(date_chunks(start, end, max_days=300))
    assert len(chunks) == 2
    assert chunks[0][0] == start and chunks[-1][1] == end
    assert chunks[0][1] == chunks[1][0]


def test_date_chunks_empty_window():
    t = datetime(2025, 1, 1, tzinfo=UTC)
    assert list(date_chunks(t, t)) == []


@responses.activate
def test_get_daily_candles_requests_each_chunk_with_half_open_end():
    responses.add(responses.GET, URL, json=[[1, 1, 2, 1, 2, 10]])
    responses.add(responses.GET, URL, json=[[2, 1, 2, 1, 2, 10]])
    client = CoinbaseClient(base_url=BASE, backoff_seconds=0)

    out = client.get_daily_candles(
        "BTC-USD", datetime(2025, 1, 1, tzinfo=UTC), datetime(2026, 2, 5, tzinfo=UTC)
    )

    assert len(out) == 2
    assert len(responses.calls) == 2
    first = responses.calls[0].request
    assert "granularity=86400" in first.url
    assert "end=2025-10-27T23%3A59%3A59Z" in first.url  # chunk end minus one second


@responses.activate
def test_retries_on_rate_limit_then_succeeds():
    responses.add(responses.GET, URL, status=429)
    responses.add(responses.GET, URL, json=[])
    client = CoinbaseClient(base_url=BASE, backoff_seconds=0)
    assert (
        client.get_daily_candles(
            "BTC-USD", datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC)
        )
        == []
    )
    assert len(responses.calls) == 2


@responses.activate
def test_client_error_is_not_retried():
    responses.add(responses.GET, URL, status=404, json={"message": "NotFound"})
    client = CoinbaseClient(base_url=BASE, backoff_seconds=0)
    with pytest.raises(ExtractError, match="404"):
        client.get_daily_candles(
            "BTC-USD", datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC)
        )
    assert len(responses.calls) == 1


@responses.activate
def test_gives_up_after_max_retries():
    for _ in range(3):
        responses.add(responses.GET, URL, status=503)
    client = CoinbaseClient(base_url=BASE, backoff_seconds=0, max_retries=3)
    with pytest.raises(ExtractError, match="503"):
        client.get_daily_candles(
            "BTC-USD", datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC)
        )
