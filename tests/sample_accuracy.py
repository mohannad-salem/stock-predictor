"""How the stand-in's tested accuracy is measured on the generated sample (D-031, D-051).

The stand-in always says "up", so its accuracy is the share of up results among the windows that
moved. A window is a start time (any minute of a regular session after the open), the end time
the timeframe gives, a start price (close of the last bar that ended by the start) and an end
price (close of the last bar that ended by the end time, D-020). 15m, 1h and 4h are exact elapsed
time; 1d, 1w and 1mo end at the same New York clock time, one day, 7 days and one calendar month
later (D-058, D-059, D-061). Intraday windows must end at or before that day's close (D-008,
D-025, D-041). A window that ends after the sample's last bar is left out, and so are flat
results (D-022).

This is test-side code on purpose: the migration holds the resulting numbers, and
`tests/test_model_registration.py` fails if they drift from what this computes.
"""

import calendar
from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from stock_predictor.prices.interface import NEW_YORK, Bar, TradingDay
from tests.fakes import sample_bars, sample_days

TIMEFRAMES = ("15m", "1h", "4h", "1d", "1w", "1mo")
_INTRADAY = {"15m": timedelta(minutes=15), "1h": timedelta(hours=1), "4h": timedelta(hours=4)}
_ONE_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True)
class Accuracy:
    timeframe: str
    ups: int
    downs: int

    @property
    def sample_size(self) -> int:
        return self.ups + self.downs

    @property
    def accuracy(self) -> float:
        """Share of up results; 0.5 (the coin flip) when no window moved."""
        return self.ups / self.sample_size if self.sample_size else 0.5


def _same_ny_clock_time(local: datetime) -> datetime:
    """A New York wall-clock time as UTC. A time that doesn't exist (March) moves forward, and one
    that happens twice (November) uses the first (D-059)."""
    utc = local.replace(fold=0).astimezone(UTC)
    return utc.astimezone(NEW_YORK).astimezone(UTC)


def add_days(moment: datetime, days: int) -> datetime:
    """`days` calendar days later at the same New York clock time (D-058)."""
    local = moment.astimezone(NEW_YORK)
    return _same_ny_clock_time(
        (local.replace(tzinfo=None) + timedelta(days=days)).replace(tzinfo=NEW_YORK)
    )


def add_one_month(moment: datetime) -> datetime:
    """One calendar month later at the same New York clock time; a missing day moves back to the
    month's last day (D-061)."""
    local = moment.astimezone(NEW_YORK)
    year = local.year + local.month // 12
    month = local.month % 12 + 1
    day = min(local.day, calendar.monthrange(year, month)[1])
    return _same_ny_clock_time(local.replace(year=year, month=month, day=day))


def end_time(timeframe: str, start: datetime) -> datetime:
    if timeframe in _INTRADAY:
        return start + _INTRADAY[timeframe]
    if timeframe == "1d":
        return add_days(start, 1)
    if timeframe == "1w":
        return add_days(start, 7)
    return add_one_month(start)


def measure_stand_in(
    bars: list[Bar] | None = None, days: list[TradingDay] | None = None
) -> dict[str, Accuracy]:
    bars = sample_bars("1m") if bars is None else bars
    days = sample_days() if days is None else days
    ups = dict.fromkeys(TIMEFRAMES, 0)
    downs = dict.fromkeys(TIMEFRAMES, 0)
    for ticker in sorted({bar.ticker for bar in bars}):
        mine = sorted((b for b in bars if b.ticker == ticker), key=lambda b: b.bar_start)
        _count_ticker(mine, days, ups, downs)
    return {t: Accuracy(t, ups[t], downs[t]) for t in TIMEFRAMES}


def _count_ticker(
    mine: list[Bar], days: list[TradingDay], ups: dict[str, int], downs: dict[str, int]
) -> None:
    ends = [b.bar_start + _ONE_MINUTE for b in mine]

    def price_at(moment: datetime) -> Bar | None:
        index = bisect_right(ends, moment)
        return mine[index - 1] if index else None

    for day in days:
        moment = day.open_time + _ONE_MINUTE
        while moment <= day.close_time:
            start_bar = price_at(moment)
            for timeframe in TIMEFRAMES:
                end = end_time(timeframe, moment)
                if timeframe in _INTRADAY and end > day.close_time:
                    continue
                if end > ends[-1] or start_bar is None:
                    continue
                end_bar = price_at(end)
                assert end_bar is not None
                if end_bar.close > start_bar.close:
                    ups[timeframe] += 1
                elif end_bar.close < start_bar.close:
                    downs[timeframe] += 1
            moment += _ONE_MINUTE
