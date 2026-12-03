"""The only module that imports the Alpaca client (D-010, D-056, criterion 6).

`AlpacaSource` makes exactly one HTTP call per method, so the rate limiter in front of it counts
real calls. Callers never use it directly: `CachedPriceProvider` does, through the limiter.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal

import requests
from alpaca.common.exceptions import APIError
from alpaca.data.enums import DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import AssetClass, AssetStatus
from alpaca.trading.requests import GetAssetsRequest, GetCalendarRequest

from stock_predictor.config import Settings
from stock_predictor.prices.interface import (
    NEW_YORK,
    Bar,
    PriceDataUnavailable,
    Resolution,
    TradingDay,
)

# Alpaca's calendar and asset list are on the Trading API. Free-plan keys are paper keys, which
# only work against the paper host, so that is the default.
USE_PAPER_TRADING_HOST = True

_TIMEFRAMES = {"1m": TimeFrame.Minute, "1d": TimeFrame.Day}
_FAILURES = (APIError, requests.RequestException, ValueError)


def _price(value: float) -> Decimal:
    return Decimal(str(value))


class UnconfiguredSource:
    """Used when no Alpaca key is set: cached data still works, every fetch is "unavailable"."""

    configured = False

    def _fail(self) -> PriceDataUnavailable:
        return PriceDataUnavailable(
            "No Alpaca key is set (ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY)"
        )

    def fetch_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> Sequence[Bar]:
        raise self._fail()

    def fetch_calendar(self, start: date, end: date) -> Sequence[TradingDay]:
        raise self._fail()

    def fetch_tradable_symbols(self) -> set[str]:
        raise self._fail()


class AlpacaSource:
    configured = True

    def __init__(self, key_id: str, secret_key: str) -> None:
        self._data = StockHistoricalDataClient(key_id, secret_key)
        self._trading = TradingClient(key_id, secret_key, paper=USE_PAPER_TRADING_HOST)

    def fetch_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> Sequence[Bar]:
        """One call. Callers keep each request under one page (10,000 bars): a day of minutes
        or a few decades of days."""
        request = StockBarsRequest(
            symbol_or_symbols=ticker,
            timeframe=_TIMEFRAMES[resolution],
            start=start,
            end=end,
            feed=DataFeed.SIP,  # full-market bars, not the single-exchange IEX feed (D-010)
        )
        try:
            result = self._data.get_stock_bars(request)
        except _FAILURES as error:
            raise PriceDataUnavailable(f"Alpaca bars request failed: {error}") from error
        return [
            Bar(
                ticker=ticker,
                resolution=resolution,
                bar_start=bar.timestamp.astimezone(UTC),
                open=_price(bar.open),
                high=_price(bar.high),
                low=_price(bar.low),
                close=_price(bar.close),
                volume=int(bar.volume),
            )
            for bar in result.data.get(ticker, [])  # type: ignore[union-attr]
        ]

    def fetch_calendar(self, start: date, end: date) -> Sequence[TradingDay]:
        try:
            rows = self._trading.get_calendar(GetCalendarRequest(start=start, end=end))
        except _FAILURES as error:
            raise PriceDataUnavailable(f"Alpaca calendar request failed: {error}") from error
        return [
            TradingDay(
                date=row.date,  # type: ignore[union-attr]
                # Alpaca gives New York wall-clock times with no zone.
                open_time=row.open.replace(tzinfo=NEW_YORK).astimezone(UTC),  # type: ignore[union-attr]
                close_time=row.close.replace(tzinfo=NEW_YORK).astimezone(UTC),  # type: ignore[union-attr]
            )
            for row in rows
        ]

    def fetch_tradable_symbols(self) -> set[str]:
        """One call to the asset list (D-028)."""
        try:
            assets = self._trading.get_all_assets(
                GetAssetsRequest(status=AssetStatus.ACTIVE, asset_class=AssetClass.US_EQUITY)
            )
        except _FAILURES as error:
            raise PriceDataUnavailable(f"Alpaca asset list request failed: {error}") from error
        return {asset.symbol for asset in assets if asset.tradable}  # type: ignore[union-attr]


def build_source(settings: Settings) -> AlpacaSource | UnconfiguredSource:
    if settings.alpaca_api_key_id and settings.alpaca_api_secret_key:
        return AlpacaSource(settings.alpaca_api_key_id, settings.alpaca_api_secret_key)
    return UnconfiguredSource()
