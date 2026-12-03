"""Stand-ins for Alpaca, built from the generated sample (criterion 5, D-023). No key, no network.

- `FakePriceProvider`: replaces the whole price provider (`PriceProvider`). Later tests (model,
  timeframes, scoring, the web app) use this one. Move `.now` to play the clock forward.
- `SampleSource`: replaces Alpaca behind the cache (`MarketDataSource`), counting calls, so the
  cache, the calendar refresh and the rate limiter can be tested for real.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime

from stock_predictor.prices.interface import (
    Bar,
    CalendarUnavailable,
    MarketCalendar,
    PriceDataUnavailable,
    Resolution,
    TradingDay,
    day_bar_available,
    day_bar_start,
    settled_end,
)
from tests.sample import SampleBar, SampleDay, load_bars, load_calendar, load_manifest

# A moment after the last sample day has settled: every sample bar is available.
AFTER_SAMPLE = datetime(2024, 12, 9, 15, 0, tzinfo=UTC)


def sample_bars(resolution: Resolution) -> list[Bar]:
    return [
        Bar(b.ticker, resolution, b.bar_start, b.open, b.high, b.low, b.close, b.volume)
        for b in load_bars(resolution)
    ]


def sample_days() -> list[TradingDay]:
    return [TradingDay(d.date, d.open_time, d.close_time) for d in load_calendar()]


__all__ = [
    "AFTER_SAMPLE",
    "FakePriceProvider",
    "SampleBar",
    "SampleDay",
    "SampleSource",
    "load_manifest",
    "sample_bars",
    "sample_days",
]


class FakePriceProvider:
    """Serves the sample with the real provider's rules: only bars that ended 15+ minutes before
    `now` exist, and the calendar answers only for the sample's own dates."""

    def __init__(self, now: datetime = AFTER_SAMPLE, *, calendar_available: bool = True) -> None:
        self.now = now
        self.calendar_available = calendar_available
        self._days = sample_days()
        self._bars = {r: sample_bars(r) for r in ("1m", "1d")}

    def get_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> list[Bar]:
        if start.tzinfo is None or end.tzinfo is None:
            raise ValueError("start and end must be timezone-aware")
        if resolution == "1m":
            end = min(end, settled_end(self.now))
            wanted = lambda bar: True  # noqa: E731
        else:
            ready = {day_bar_start(d.date) for d in self._days if day_bar_available(d, self.now)}
            wanted = lambda bar: bar.bar_start in ready  # noqa: E731
        return [
            bar
            for bar in self._bars[resolution]
            if bar.ticker == ticker and start <= bar.bar_start < end and wanted(bar)
        ]

    def get_calendar(self, start: date, end: date) -> MarketCalendar | CalendarUnavailable:
        if not self.calendar_available:
            return CalendarUnavailable("The fake calendar is switched off.")
        first, last = self._days[0].date, self._days[-1].date
        if start < first or end > last:
            return CalendarUnavailable(f"The sample calendar covers {first} to {last}.")
        return MarketCalendar(start, end, tuple(d for d in self._days if start <= d.date <= end))


class SampleSource:
    """A `MarketDataSource` over the sample. Counts every call; can be told to fail."""

    def __init__(self, *, configured: bool = True) -> None:
        self.configured = configured
        self.fail = False
        self.bar_calls: list[tuple[str, str, datetime, datetime]] = []
        self.calendar_calls: list[tuple[date, date]] = []
        self.asset_calls = 0
        self.tradable: set[str] = set()
        self._bars = {r: sample_bars(r) for r in ("1m", "1d")}
        self._days = sample_days()

    @property
    def calls(self) -> int:
        return len(self.bar_calls) + len(self.calendar_calls) + self.asset_calls

    def _check(self) -> None:
        if self.fail:
            raise PriceDataUnavailable("sample source told to fail")

    def fetch_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> Sequence[Bar]:
        self.bar_calls.append((ticker, resolution, start, end))
        self._check()
        return [
            b for b in self._bars[resolution] if b.ticker == ticker and start <= b.bar_start < end
        ]

    def fetch_calendar(self, start: date, end: date) -> Sequence[TradingDay]:
        self.calendar_calls.append((start, end))
        self._check()
        # Like Alpaca, answer for any range; the sample just has days in a few weeks of 2024.
        return [d for d in self._days if start <= d.date <= end]

    def fetch_tradable_symbols(self) -> set[str]:
        self.asset_calls += 1
        self._check()
        return set(self.tradable)
