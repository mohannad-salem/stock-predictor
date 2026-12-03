"""The timeframe rules as plain functions (D-050).

One copy of the rules, used by the picker, the server re-check on Predict (criterion 13) and the
end-time calculation (criterion 14), so what the page offers and what the server accepts can't
disagree. Nothing here touches the database or the network: the caller passes in the current time
and a `MarketCalendar` read from the price provider.

Rules (D-006, D-008, D-020, D-022, D-025, D-041):
- Only the six keys 15m, 1h, 4h, 1d, 1w and 1mo exist.
- 15m, 1h and 4h are offered only while the market is open, and only if they end at or before that
  day's actual close (13:00 ET on half-days). Ending exactly at the close is allowed.
- A timeframe whose start price and end price would be the same closing price is not offered.
- 15m, 1h and 4h end that long after the start (exact elapsed time). 1d, 1w and 1mo end 1 day, 7
  days and 1 calendar month later at the same New York clock time (D-020, D-058), so a 1d can last
  23 or 25 real hours across a daylight-saving change. A clock time that doesn't exist moves
  forward to the next valid time, and one that happens twice uses the first (D-059). A month end
  the next month doesn't have moves back to its last day (D-061). D-020 is to be revisited.
- `result_due_at` is the end time plus 15 minutes (D-010).
"""

import calendar as _calendar
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from stock_predictor.prices.interface import BAR_DELAY, NEW_YORK, MarketCalendar, TradingDay

Timeframe = Literal["15m", "1h", "4h", "1d", "1w", "1mo"]
TIMEFRAMES: tuple[Timeframe, ...] = ("15m", "1h", "4h", "1d", "1w", "1mo")

Unavailable = Literal["market_closed", "ends_after_close", "same_close"]

_INTRADAY: dict[str, timedelta] = {
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "4h": timedelta(hours=4),
}

# The result is due once the end price's bar is at least this old (D-010).
RESULT_DELAY = BAR_DELAY

# The longest run of closed days (long weekend plus a holiday) is well under this many days.
_LOOKBACK = timedelta(days=10)


class CalendarDoesNotCover(Exception):
    """The calendar doesn't reach far enough to answer. Never guess: treat it like an unavailable
    calendar (criterion 9)."""


def is_timeframe(value: object) -> bool:
    return isinstance(value, str) and value in TIMEFRAMES


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise ValueError("times must be timezone-aware")
    return moment.astimezone(UTC)


def _add_month(local: datetime) -> datetime:
    """One calendar month later, same wall-clock time; the day is capped at the month's length."""
    index = local.year * 12 + (local.month - 1) + 1
    year, month = index // 12, index % 12 + 1
    last_day = _calendar.monthrange(year, month)[1]
    return local.replace(year=year, month=month, day=min(local.day, last_day))


def end_time(timeframe: Timeframe, start: datetime) -> datetime:
    """When the prediction ends, in UTC (D-008, D-020, D-058, D-059)."""
    start = _utc(start)
    if timeframe in _INTRADAY:
        return start + _INTRADAY[timeframe]
    # Same New York clock time on a later day. fold=0 gives D-059: a time that doesn't exist is
    # read with the offset from before the change (02:30 becomes 03:30 EDT), and a time that
    # happens twice is the first one.
    local = start.astimezone(NEW_YORK).replace(fold=0)
    if timeframe == "1d":
        later = local + timedelta(days=1)
    elif timeframe == "1w":
        later = local + timedelta(days=7)
    elif timeframe == "1mo":
        later = _add_month(local)
    else:
        raise ValueError(f"unknown timeframe: {timeframe!r}")
    return later.replace(fold=0).astimezone(UTC)


def result_due_at(timeframe: Timeframe, start: datetime) -> datetime:
    """When the result is expected: the end time plus 15 minutes."""
    return end_time(timeframe, start) + RESULT_DELAY


def calendar_range(moment: datetime) -> tuple[date, date]:
    """The dates to ask the price provider's calendar for so every rule here can be answered at
    `moment`: from before the last close up to the end of a 1-month prediction."""
    start = _utc(moment)
    first = (start - _LOOKBACK).astimezone(NEW_YORK).date()
    last = end_time("1mo", start).astimezone(NEW_YORK).date()
    return first, last


def _is_trading(day: TradingDay, moment: datetime) -> bool:
    """Strictly inside the session. At the open the price is still the previous close; at the
    close the price is that day's close."""
    return day.open_time < moment < day.close_time


def _price_reference(moment: datetime, calendar: MarketCalendar) -> TradingDay | None:
    """The trading day whose close is the price at `moment`, or None when the market is trading
    at `moment` (the price is then a live one, never a close)."""
    if any(_is_trading(day, moment) for day in calendar.days):
        return None
    closed = [day for day in calendar.days if day.close_time <= moment]
    if not closed:
        raise CalendarDoesNotCover(f"no close in the calendar before {moment.isoformat()}")
    return closed[-1]


def _require_covers(calendar: MarketCalendar, moment: datetime) -> None:
    """The calendar must include the New York date of `moment` (else it reads as closed)."""
    on = moment.astimezone(NEW_YORK).date()
    if not calendar.start <= on <= calendar.end:
        raise CalendarDoesNotCover(f"calendar covers {calendar.start} to {calendar.end}, not {on}")


def _same_close(timeframe: Timeframe, start: datetime, calendar: MarketCalendar) -> bool:
    end = end_time(timeframe, start)
    _require_covers(calendar, start)
    _require_covers(calendar, end)
    start_close = _price_reference(start, calendar)
    end_close = _price_reference(end, calendar)
    return start_close is not None and end_close is not None and start_close == end_close


def unavailable_reason(
    timeframe: Timeframe, now: datetime, calendar: MarketCalendar
) -> Unavailable | None:
    """Why this timeframe can't be picked at `now`, or None when it can (D-008, D-022).

    Raises CalendarDoesNotCover when the calendar can't answer."""
    if not is_timeframe(timeframe):
        raise ValueError(f"unknown timeframe: {timeframe!r}")
    now = _utc(now)
    if timeframe in _INTRADAY:
        _require_covers(calendar, now)
        session = calendar.session_at(now)
        if session is None:
            return "market_closed"
        if end_time(timeframe, now) > session.close_time:
            return "ends_after_close"
        return None
    return "same_close" if _same_close(timeframe, now, calendar) else None


def allowed_timeframes(now: datetime, calendar: MarketCalendar) -> tuple[Timeframe, ...]:
    """The timeframes the picker offers at `now`, in the picker's order (criteria 11 and 12)."""
    return tuple(t for t in TIMEFRAMES if unavailable_reason(t, now, calendar) is None)


def is_allowed(timeframe: str, now: datetime, calendar: MarketCalendar) -> bool:
    """The server re-check on Predict (criterion 13): false for any key not in the six."""
    if not is_timeframe(timeframe):
        return False
    return unavailable_reason(timeframe, now, calendar) is None  # type: ignore[arg-type]
