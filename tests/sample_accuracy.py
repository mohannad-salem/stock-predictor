"""How the stand-in's tested accuracy is measured on the generated sample (D-031, D-051).

The stand-in always says "up", so its accuracy is the share of up results among the windows that
moved. A window is a start time (any minute of a regular session after the open), the end time
the timeframe gives (15m, 1h, 4h after the start; 1d, 1w as 24 hours and 7 days; 1mo as one
calendar month in New York time), a start price (close of the last bar that ended by the start)
and an end price (close of the last bar that ended by the end time, D-020). Intraday windows must
end at or before that day's close (D-008, D-025, D-041). A window that ends after the sample's
last bar is left out, and so are flat results (D-022).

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


def add_one_month(moment: datetime) -> datetime:
    local = moment.astimezone(NEW_YORK)
    month_index = local.month  # next month is month_index + 1
    year = local.year + month_index // 12
    month = month_index % 12 + 1
    day = min(local.day, calendar.monthrange(year, month)[1])
    return local.replace(year=year, month=month, day=day).astimezone(UTC)


def end_time(timeframe: str, start: datetime) -> datetime:
    if timeframe in _INTRADAY:
        return start + _INTRADAY[timeframe]
    if timeframe == "1d":
        return start + timedelta(days=1)
    if timeframe == "1w":
        return start + timedelta(days=7)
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
