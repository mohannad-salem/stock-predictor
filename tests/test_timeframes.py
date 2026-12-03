"""Criteria 11 and 12 (which timeframes are offered) and the end-time rules for criterion 14.

Run against the T2 sample calendar: a normal week, the Thanksgiving holiday (2024-11-28), the
half-day after it (2024-11-29, close 13:00 ET) and two weekends. The sample ends on 2024-12-06, so
the calendar is extended with plain weekdays to cover a month ahead (the real one always does).
"""

from datetime import UTC, date, datetime, timedelta

import pytest

from stock_predictor.db.tables import TIMEFRAMES as TABLE_TIMEFRAMES
from stock_predictor.prices.interface import NEW_YORK, MarketCalendar, TradingDay
from stock_predictor.timeframes import (
    TIMEFRAMES,
    CalendarDoesNotCover,
    allowed_timeframes,
    calendar_range,
    end_time,
    is_allowed,
    result_due_at,
    unavailable_reason,
)
from tests.fakes import sample_days

DAILY = ("1d", "1w", "1mo")


def et(text: str) -> datetime:
    """'2024-12-03 15:00' as New York time -> UTC."""
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK).astimezone(UTC)


def _weekday_session(on: date) -> TradingDay:
    return TradingDay(on, et(f"{on} 09:30"), et(f"{on} 16:00"))


def extended_calendar() -> MarketCalendar:
    days = sample_days()
    on = days[-1].date + timedelta(days=1)
    while on <= date(2025, 2, 28):
        if on.weekday() < 5 and on not in (date(2024, 12, 25), date(2025, 1, 1)):
            days.append(_weekday_session(on))
        on += timedelta(days=1)
    return MarketCalendar(days[0].date, days[-1].date, tuple(days))


@pytest.fixture(scope="module")
def cal() -> MarketCalendar:
    return extended_calendar()


def offered(now: str, cal: MarketCalendar) -> tuple[str, ...]:
    return allowed_timeframes(et(now), cal)


def test_the_keys_are_the_six_and_match_the_database() -> None:
    assert TIMEFRAMES == ("15m", "1h", "4h", "1d", "1w", "1mo")
    assert TIMEFRAMES == TABLE_TIMEFRAMES


# --- criterion 11: intraday keys ------------------------------------------------------------


def test_normal_day_morning_offers_everything(cal: MarketCalendar) -> None:
    # Tuesday 2024-12-03, 10:00 ET: 4h ends 14:00, before the 16:00 close.
    assert offered("2024-12-03 10:00", cal) == ("15m", "1h", "4h", "1d", "1w", "1mo")


def test_normal_day_afternoon_drops_what_ends_after_the_close(cal: MarketCalendar) -> None:
    assert offered("2024-12-03 12:30", cal) == ("15m", "1h", "1d", "1w", "1mo")  # 4h -> 16:30
    assert offered("2024-12-03 15:30", cal) == ("15m", "1d", "1w", "1mo")  # 1h -> 16:30
    assert offered("2024-12-03 15:50", cal) == ("1d", "1w", "1mo")  # 15m -> 16:05


def test_ending_exactly_at_the_close_is_offered(cal: MarketCalendar) -> None:
    assert "1h" in offered("2024-12-03 15:00", cal)  # 15:00 + 1h = 16:00
    assert "4h" in offered("2024-12-03 12:00", cal)  # 12:00 + 4h = 16:00
    assert "15m" in offered("2024-12-03 15:45", cal)  # 15:45 + 15m = 16:00


def test_one_second_past_the_latest_start_is_not_offered(cal: MarketCalendar) -> None:
    now = et("2024-12-03 15:00") + timedelta(seconds=1)
    assert "1h" not in allowed_timeframes(now, cal)
    assert unavailable_reason("1h", now, cal) == "ends_after_close"
    assert unavailable_reason("1h", et("2024-12-03 15:00"), cal) is None


def test_half_day_uses_the_13_00_close(cal: MarketCalendar) -> None:
    # Friday 2024-11-29 closes at 13:00 ET, so 4h can never end in time (the open is 09:30).
    assert offered("2024-11-29 09:45", cal) == ("15m", "1h", "1d", "1w", "1mo")
    assert "1h" in offered("2024-11-29 12:00", cal)  # 12:00 + 1h = 13:00 exactly
    assert "1h" not in offered("2024-11-29 12:01", cal)
    assert "15m" in offered("2024-11-29 12:45", cal)  # ends exactly at 13:00
    assert "15m" not in offered("2024-11-29 12:46", cal)
    # 14:00 is inside a normal day's session but after this day's early close.
    assert offered("2024-11-29 14:00", cal) == ("1w", "1mo")  # 1d: Friday close -> Saturday


@pytest.mark.parametrize("now", ["2024-11-23 11:00", "2024-12-01 11:00"])  # Saturday, Sunday
def test_weekend_offers_no_intraday_key(now: str, cal: MarketCalendar) -> None:
    assert not set(offered(now, cal)) & {"15m", "1h", "4h"}
    assert unavailable_reason("15m", et(now), cal) == "market_closed"


def test_holiday_offers_no_intraday_key(cal: MarketCalendar) -> None:
    # Thanksgiving, Thursday 2024-11-28, 11:00 ET: a weekday, but the market is closed.
    assert offered("2024-11-28 11:00", cal) == ("1d", "1w", "1mo")


def test_outside_hours_on_a_trading_day_offers_no_intraday_key(cal: MarketCalendar) -> None:
    assert not set(offered("2024-12-03 08:00", cal)) & {"15m", "1h", "4h"}
    assert not set(offered("2024-12-03 17:00", cal)) & {"15m", "1h", "4h"}


def test_the_open_is_open_and_the_close_is_closed(cal: MarketCalendar) -> None:
    assert "15m" in offered("2024-12-03 09:30", cal)
    assert not set(offered("2024-12-03 16:00", cal)) & {"15m", "1h", "4h"}
    assert "15m" not in offered("2024-12-03 09:29", cal)


# --- criterion 12: the same close ------------------------------------------------------------


def test_one_day_is_hidden_on_a_friday_after_the_close(cal: MarketCalendar) -> None:
    # Friday 2024-11-22 17:00 ET: Friday's close both at the start and 24h later.
    assert offered("2024-11-22 17:00", cal) == ("1w", "1mo")
    assert unavailable_reason("1d", et("2024-11-22 17:00"), cal) == "same_close"


@pytest.mark.parametrize("now", ["2024-11-23 11:00", "2024-11-23 23:00", "2024-12-01 08:00"])
def test_one_day_is_hidden_on_a_weekend(now: str, cal: MarketCalendar) -> None:
    # Saturday, and Sunday until 24 hours before Monday's open: Friday's close both times.
    assert "1d" not in offered(now, cal)
    assert {"1w", "1mo"} <= set(offered(now, cal))


def test_one_day_from_late_sunday_ends_while_monday_trades(cal: MarketCalendar) -> None:
    # Sunday 11:00 + 24h = Monday 11:00, a live price, not Friday's close: a different price.
    assert "1d" in offered("2024-12-01 11:00", cal)
    assert "1d" not in offered("2024-12-01 09:30", cal)  # ends Monday 09:30, the open: still Friday


def test_one_day_is_hidden_the_evening_before_a_holiday(cal: MarketCalendar) -> None:
    # Wednesday 2024-11-27 after the close: Thursday is Thanksgiving, so the end price is still
    # Wednesday's close.
    assert "1d" not in offered("2024-11-27 17:00", cal)


def test_one_day_is_offered_when_the_close_differs(cal: MarketCalendar) -> None:
    assert "1d" in offered("2024-12-02 17:00", cal)  # Monday close -> Tuesday close
    assert "1d" in offered("2024-12-02 08:00", cal)  # pre-open: Friday close -> Monday close
    assert "1d" in offered("2024-11-28 20:00", cal)  # holiday evening: Wed close -> Fri close
    assert "1d" in offered("2024-11-22 10:00", cal)  # Friday morning: live price -> Friday close
    assert "1d" in offered("2024-11-28 11:00", cal)  # holiday: Wed close -> live price on Friday


def test_week_and_month_are_offered_after_the_close_and_on_weekends(cal: MarketCalendar) -> None:
    for now in ("2024-11-22 17:00", "2024-11-23 11:00", "2024-12-01 11:00", "2024-11-28 11:00"):
        assert {"1w", "1mo"} <= set(offered(now, cal)), now


def test_only_daily_or_longer_keys_can_hit_the_same_close(cal: MarketCalendar) -> None:
    for now in ("2024-11-22 17:00", "2024-11-23 11:00", "2024-11-27 17:00"):
        for key in ("15m", "1h", "4h"):
            assert unavailable_reason(key, et(now), cal) == "market_closed"  # type: ignore[arg-type]


# --- the server re-check (criterion 13 uses these) ---------------------------------------------


def test_is_allowed_matches_the_picker_and_rejects_other_keys(cal: MarketCalendar) -> None:
    now = et("2024-12-03 15:30")
    for key in TIMEFRAMES:
        assert is_allowed(key, now, cal) == (key in allowed_timeframes(now, cal))
    for bad in ("", "30m", "2h", "1D", "1M", "1y", "day", "15 m"):
        assert not is_allowed(bad, now, cal)


# --- a calendar that doesn't reach is never guessed at -------------------------------------------


def test_the_raw_sample_calendar_is_too_short_for_one_month() -> None:
    raw = MarketCalendar(sample_days()[0].date, sample_days()[-1].date, tuple(sample_days()))
    with pytest.raises(CalendarDoesNotCover):
        allowed_timeframes(et("2024-12-03 10:00"), raw)


def test_a_calendar_that_starts_after_the_moment_raises(cal: MarketCalendar) -> None:
    with pytest.raises(CalendarDoesNotCover):
        allowed_timeframes(et("2024-11-10 10:00"), cal)


def test_a_calendar_with_no_earlier_close_raises(cal: MarketCalendar) -> None:
    # 2024-11-18 08:00 ET is before the first listed session: the previous close is unknown.
    with pytest.raises(CalendarDoesNotCover):
        unavailable_reason("1d", et("2024-11-18 08:00"), cal)


def test_calendar_range_is_enough_for_every_rule() -> None:
    first, last = calendar_range(et("2024-12-03 10:00"))
    assert first <= date(2024, 11, 23)
    assert last >= date(2025, 1, 3)


# --- end times (D-008, D-020) and result_due_at (D-010) ---------------------------------------


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("15m", "2024-12-03 10:15"),
        ("1h", "2024-12-03 11:00"),
        ("4h", "2024-12-03 14:00"),
        ("1d", "2024-12-04 10:00"),
        ("1w", "2024-12-10 10:00"),
        ("1mo", "2025-01-03 10:00"),
    ],
)
def test_end_times(key: str, expected: str) -> None:
    assert end_time(key, et("2024-12-03 10:00")) == et(expected)  # type: ignore[arg-type]


def test_result_is_due_15_minutes_after_the_end() -> None:
    for key in TIMEFRAMES:
        start = et("2024-12-03 10:00")
        assert result_due_at(key, start) == end_time(key, start) + timedelta(minutes=15)
    assert result_due_at("1h", et("2024-12-03 10:00")) == et("2024-12-03 11:15")


def test_end_times_are_in_utc_and_need_an_aware_start() -> None:
    assert end_time("1h", et("2024-12-03 10:00")).utcoffset() == timedelta(0)
    with pytest.raises(ValueError):
        end_time("1h", datetime(2024, 12, 3, 10, 0))


def ny(text: str, *, fold: int = 0) -> datetime:
    """New York clock time, written exactly (no shifting), as UTC."""
    local = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK, fold=fold)
    return local.astimezone(UTC)


def as_et(moment: datetime) -> str:
    return moment.astimezone(NEW_YORK).strftime("%Y-%m-%d %H:%M %Z")


# Criterion 11b (D-058): 1d, 1w and 1mo keep the New York clock time across a clock change.
# US clocks: forward on 2024-03-10 (EST -> EDT), back on 2024-11-03 (EDT -> EST).


def test_one_day_across_the_november_change_lasts_25_hours() -> None:
    start = et("2024-11-02 12:00")  # Saturday noon EDT = 16:00 UTC
    end = end_time("1d", start)
    assert end == datetime(2024, 11, 3, 17, 0, tzinfo=UTC)
    assert as_et(end) == "2024-11-03 12:00 EST"
    assert end - start == timedelta(hours=25)
    assert as_et(result_due_at("1d", start)) == "2024-11-03 12:15 EST"
    assert result_due_at("1d", start) == datetime(2024, 11, 3, 17, 15, tzinfo=UTC)


def test_one_day_across_the_march_change_lasts_23_hours() -> None:
    start = et("2024-03-09 12:00")  # Saturday noon EST = 17:00 UTC
    end = end_time("1d", start)
    assert end == datetime(2024, 3, 10, 16, 0, tzinfo=UTC)
    assert as_et(end) == "2024-03-10 12:00 EDT"
    assert end - start == timedelta(hours=23)
    assert result_due_at("1d", start) == datetime(2024, 3, 10, 16, 15, tzinfo=UTC)
    assert as_et(result_due_at("1d", start)) == "2024-03-10 12:15 EDT"


def test_one_week_keeps_the_new_york_clock_time_across_both_changes() -> None:
    nov = end_time("1w", et("2024-11-01 12:00"))  # Friday noon EDT
    assert nov == datetime(2024, 11, 8, 17, 0, tzinfo=UTC)
    assert as_et(nov) == "2024-11-08 12:00 EST"
    assert as_et(result_due_at("1w", et("2024-11-01 12:00"))) == "2024-11-08 12:15 EST"
    mar = end_time("1w", et("2024-03-08 12:00"))  # Friday noon EST
    assert mar == datetime(2024, 3, 15, 16, 0, tzinfo=UTC)
    assert as_et(mar) == "2024-03-15 12:00 EDT"
    assert result_due_at("1w", et("2024-03-08 12:00")) == datetime(2024, 3, 15, 16, 15, tzinfo=UTC)


def test_one_month_keeps_the_new_york_clock_time_across_a_change() -> None:
    assert end_time("1mo", et("2024-10-15 12:00")) == datetime(2024, 11, 15, 17, 0, tzinfo=UTC)
    assert end_time("1mo", et("2024-02-15 12:00")) == datetime(2024, 3, 15, 16, 0, tzinfo=UTC)


@pytest.mark.parametrize("key", ["15m", "1h", "4h"])
def test_intraday_is_exact_elapsed_time_across_a_change(key: str) -> None:
    delta = {"15m": timedelta(minutes=15), "1h": timedelta(hours=1), "4h": timedelta(hours=4)}[key]
    for start in (
        datetime(2024, 11, 3, 4, 50, tzinfo=UTC),  # 00:50 EDT, the hour before the repeat
        datetime(2024, 3, 10, 6, 50, tzinfo=UTC),  # 01:50 EST, the hour before the skip
    ):
        assert end_time(key, start) == start + delta  # type: ignore[arg-type]
        assert result_due_at(key, start) == start + delta + timedelta(minutes=15)  # type: ignore[arg-type]
    # 01:50 EST + 15m is 03:05 EDT: the skipped hour costs no real time.
    end = end_time("15m", datetime(2024, 3, 10, 6, 50, tzinfo=UTC))
    assert as_et(end) == "2024-03-10 03:05 EDT"


def test_a_clock_time_that_does_not_exist_moves_forward_d059() -> None:
    # A 1d made Saturday 02:30 EST before the March change ends Sunday 03:30 EDT.
    start = ny("2024-03-09 02:30")
    end = end_time("1d", start)
    assert as_et(end) == "2024-03-10 03:30 EDT"
    assert end == datetime(2024, 3, 10, 7, 30, tzinfo=UTC)
    assert as_et(result_due_at("1d", start)) == "2024-03-10 03:45 EDT"
    # The same for 1w and 1mo landing in the skipped hour.
    assert as_et(end_time("1w", ny("2024-03-03 02:30"))) == "2024-03-10 03:30 EDT"
    assert as_et(end_time("1mo", ny("2024-02-10 02:30"))) == "2024-03-10 03:30 EDT"


def test_a_clock_time_that_happens_twice_uses_the_first_d059() -> None:
    # A 1d made Saturday 01:30 EDT before the November change ends the first Sunday 01:30 (EDT).
    start = ny("2024-11-02 01:30")
    end = end_time("1d", start)
    assert end == datetime(2024, 11, 3, 5, 30, tzinfo=UTC)
    assert as_et(end) == "2024-11-03 01:30 EDT"
    assert as_et(result_due_at("1d", start)) == "2024-11-03 01:45 EDT"
    assert as_et(end_time("1w", ny("2024-10-27 01:30"))) == "2024-11-03 01:30 EDT"
    assert as_et(end_time("1mo", ny("2024-10-03 01:30"))) == "2024-11-03 01:30 EDT"


def test_a_start_in_the_repeated_hour_still_ends_at_the_same_clock_time() -> None:
    # Start at the second 01:30 (EST) on the November change day: 1d ends Monday 01:30 EST.
    start = ny("2024-11-03 01:30", fold=1)
    assert start == datetime(2024, 11, 3, 6, 30, tzinfo=UTC)
    assert as_et(end_time("1d", start)) == "2024-11-04 01:30 EST"


@pytest.mark.parametrize(
    ("start", "expected"),
    [
        ("2024-12-15 10:00", "2025-01-15 10:00"),  # into the next year
        ("2024-12-31 10:00", "2025-01-31 10:00"),
        ("2025-01-31 10:00", "2025-02-28 10:00"),  # day capped at the month's length
        ("2024-01-31 10:00", "2024-02-29 10:00"),  # leap year
        ("2024-10-31 10:00", "2024-11-30 10:00"),
        ("2024-03-31 10:00", "2024-04-30 10:00"),
        ("2024-11-15 10:00", "2024-12-15 10:00"),
    ],
)
def test_one_month_is_a_calendar_month(start: str, expected: str) -> None:
    assert end_time("1mo", et(start)) == et(expected)


def test_end_time_uses_the_same_rules_as_the_picker(cal: MarketCalendar) -> None:
    # 15:00 + 1h ends exactly at the close, and that is also what the picker offered.
    start = et("2024-12-03 15:00")
    assert "1h" in allowed_timeframes(start, cal)
    assert end_time("1h", start) == cal.day(date(2024, 12, 3)).close_time  # type: ignore[union-attr]
