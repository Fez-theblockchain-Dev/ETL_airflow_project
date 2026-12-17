"""Smoke test: the whole Streamlit app renders from the CSV snapshot without errors."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = Path(__file__).resolve().parents[2] / "dashboard" / "app.py"


def test_app_renders_from_snapshot(monkeypatch):
    monkeypatch.delenv("DASHBOARD_DSN", raising=False)
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception
    assert at.title[0].value == "Crypto Market Pipeline"
    assert len(at.tabs) == 3
    assert any("checks passed" in s.value for s in at.success)


def test_switching_asset_and_range(monkeypatch):
    monkeypatch.delenv("DASHBOARD_DSN", raising=False)
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    at.selectbox[0].select("ETH").run()
    assert not at.exception
    assert at.metric[0].label == "ETH close"
