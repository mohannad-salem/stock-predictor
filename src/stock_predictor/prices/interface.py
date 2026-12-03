"""The price provider's public interface: bars, the market calendar and the error states.

Everything outside `prices/` (the model, timeframes, scoring, the web app) depends only on what is
in this file. Times are timezone-aware UTC (D-034); prices are exact decimals.

Which bars exist (D-010): only bars that ended at least 15 minutes ago are ever returned, so the
answer for a given range can grow as time passes but a bar, once returned, never changes.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal, Protocol
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

NEW_YORK = ZoneInfo("America/New_York")

Resolution = Literal["1m", "1d"]
MINUTE: Resolution = "1m"
DAY: Resolution = "1d"

# Alpaca's free plan serves full-market (SIP) bars only once they are this old (D-010).
BAR_DELAY = timedelta(minutes=15)

Clock = Callable[[], datetime]
SessionFactory = Callable[[], AbstractContextManager[Session]]


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Bar:
    """One price bar. `bar_start` is the minute's start, or midnight New York time for a day."""

    ticker: str
    resolution: Resolution
    bar_start: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int


@dataclass(frozen=True)
class TradingDay:
    """One day the market is open. `close_time` is 13:00 ET on early-close half-days (D-025)."""

    date: date
    open_time: datetime
    close_time: datetime


@dataclass(frozen=True)
class MarketCalendar:
    """The trading days in a date range. A date in the range that isn't listed is closed."""

    start: date
    end: date
    days: tuple[TradingDay, ...]  # sorted by date

    def day(self, on: date) -> TradingDay | None:
        """The trading day for this date, or None when the market is closed all day."""
        for trading_day in self.days:
            if trading_day.date == on:
                return trading_day
        return None

    def session_at(self, moment: datetime) -> TradingDay | None:
        """The trading day whose session contains `moment` (open <= moment < close), if any."""
        for trading_day in self.days:
            if trading_day.open_time <= moment < trading_day.close_time:
                return trading_day
        return None


@dataclass(frozen=True)
class CalendarUnavailable:
    """The calendar can't be answered for the dates asked: never guess (D-026, criterion 9)."""

    reason: str


class PriceDataUnavailable(Exception):
    """Prices couldn't be provided: no key, Alpaca failed, or the calendar is unavailable."""


class PriceProvider(Protocol):
    """What the rest of the app uses. Real: `CachedPriceProvider`. Tests: `tests/fakes.py`."""

    def get_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> list[Bar]:
        """Bars with `start <= bar_start < end`, oldest first, only those that ended >= 15 minutes
        ago. A minute with no trades has no bar. Minute bars are regular-session only. Raises
        PriceDataUnavailable when the bars can't be fetched."""
        ...

    def get_calendar(self, start: date, end: date) -> MarketCalendar | CalendarUnavailable:
        """The trading days from `start` to `end` inclusive, read from the cache only (D-052)."""
        ...


class MarketDataSource(Protocol):
    """The raw provider behind the cache: one method per Alpaca call. Each call may raise
    PriceDataUnavailable. `AlpacaSource` is the real one; tests use a sample-backed one."""

    @property
    def configured(self) -> bool: ...

    def fetch_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> Sequence[Bar]: ...

    def fetch_calendar(self, start: date, end: date) -> Sequence[TradingDay]: ...

    def fetch_tradable_symbols(self) -> set[str]: ...


def minute_floor(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


def settled_end(now: datetime) -> datetime:
    """Minute bars starting before this have ended at least 15 minutes ago."""
    return minute_floor(now - BAR_DELAY)


def day_bar_start(on: date) -> datetime:
    """A daily bar starts at midnight New York time, as Alpaca's do."""
    return datetime(on.year, on.month, on.day, tzinfo=NEW_YORK).astimezone(UTC)


def day_bar_available(day: TradingDay, now: datetime) -> bool:
    """A daily bar is final once the session has closed and 15 minutes have passed."""
    return day.close_time + BAR_DELAY <= now
