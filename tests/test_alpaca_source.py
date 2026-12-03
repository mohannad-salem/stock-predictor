"""The Alpaca adapter's mapping, with the Alpaca client's methods replaced: no network, no key.

Tests never import the Alpaca client (D-056), so the replies are plain look-alike objects.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
import requests

from stock_predictor.config import load_settings
from stock_predictor.prices.alpaca_source import AlpacaSource, UnconfiguredSource, build_source
from stock_predictor.prices.interface import PriceDataUnavailable

START = datetime(2024, 11, 20, 14, 30, tzinfo=UTC)
END = datetime(2024, 11, 20, 21, 0, tzinfo=UTC)


def _source() -> AlpacaSource:
    return AlpacaSource("key", "secret")


def test_bars_become_decimal_bars_in_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    source = _source()
    seen: list[Any] = []
    row = SimpleNamespace(
        timestamp=START,
        open=227.89,
        high=227.91,
        low=227.87,
        close=227.9,
        volume=8764.0,
    )

    def get_stock_bars(request: Any) -> Any:
        seen.append(request)
        return SimpleNamespace(data={"AAPL": [row]})

    monkeypatch.setattr(source._data, "get_stock_bars", get_stock_bars)
    bars = source.fetch_bars("AAPL", "1m", START, END)
    assert len(bars) == 1
    bar = bars[0]
    assert (bar.ticker, bar.resolution, bar.volume) == ("AAPL", "1m", 8764)
    assert bar.bar_start == START
    assert bar.open == Decimal("227.89") and bar.close == Decimal("227.9")
    assert seen[0].feed.value == "sip"  # full-market bars, never IEX (D-010)
    assert seen[0].timeframe.value == "1Min"


def test_a_ticker_with_no_bars_gives_an_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    source = _source()
    monkeypatch.setattr(source._data, "get_stock_bars", lambda request: SimpleNamespace(data={}))
    assert source.fetch_bars("AAPL", "1d", START, END) == []


def test_calendar_times_are_new_york_time_converted_to_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    source = _source()

    def row(day: date, close_hour: int) -> Any:  # Alpaca's times are New York wall-clock, no zone
        opens = datetime(day.year, day.month, day.day, 9, 30)
        closes = datetime(day.year, day.month, day.day, close_hour, 0)
        return SimpleNamespace(date=day, open=opens, close=closes)

    rows = [row(date(2024, 7, 3), 13), row(date(2024, 11, 29), 13)]
    monkeypatch.setattr(source._trading, "get_calendar", lambda request: rows)
    summer, winter = source.fetch_calendar(date(2024, 7, 1), date(2024, 11, 30))
    assert summer.close_time == datetime(2024, 7, 3, 17, 0, tzinfo=UTC)  # daylight time, UTC-4
    assert winter.open_time == datetime(2024, 11, 29, 14, 30, tzinfo=UTC)  # standard time, UTC-5
    assert winter.close_time == datetime(2024, 11, 29, 18, 0, tzinfo=UTC)


def test_tradable_symbols_come_from_one_asset_call(monkeypatch: pytest.MonkeyPatch) -> None:
    source = _source()
    calls: list[Any] = []

    def get_all_assets(request: Any) -> list[Any]:
        calls.append(request)
        return [
            SimpleNamespace(symbol="AAPL", tradable=True),
            SimpleNamespace(symbol="HALT", tradable=False),
        ]

    monkeypatch.setattr(source._trading, "get_all_assets", get_all_assets)
    assert source.fetch_tradable_symbols() == {"AAPL"}
    assert len(calls) == 1


def test_alpaca_errors_become_price_data_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    source = _source()

    def boom(request: Any) -> None:
        raise requests.ConnectionError("down")

    monkeypatch.setattr(source._data, "get_stock_bars", boom)
    monkeypatch.setattr(source._trading, "get_calendar", boom)
    monkeypatch.setattr(source._trading, "get_all_assets", boom)
    with pytest.raises(PriceDataUnavailable):
        source.fetch_bars("AAPL", "1m", START, END)
    with pytest.raises(PriceDataUnavailable):
        source.fetch_calendar(date(2024, 11, 1), date(2024, 11, 30))
    with pytest.raises(PriceDataUnavailable):
        source.fetch_tradable_symbols()


def test_no_key_builds_a_source_that_is_unavailable_not_broken() -> None:
    source = build_source(load_settings())  # the test environment sets no key
    assert isinstance(source, UnconfiguredSource) and not source.configured
    with pytest.raises(PriceDataUnavailable):
        source.fetch_tradable_symbols()
