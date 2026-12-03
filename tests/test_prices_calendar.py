"""Criterion 9: the calendar is cached in MarketDay, refreshed at most daily, covers at least two
months ahead, and says "unavailable" instead of guessing."""

from collections.abc import Sequence
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stock_predictor.db.tables import MarketDay
from stock_predictor.prices.interface import (
    NEW_YORK,
    Bar,
    CalendarUnavailable,
    MarketCalendar,
    Resolution,
    SessionFactory,
    TradingDay,
)
from stock_predictor.prices.market_calendar import (
    HORIZON_DAYS,
    calendar_is_due,
    read_calendar,
    refresh_calendar,
)
from tests.fakes import AFTER_SAMPLE, SampleSource


class WeekdaySource:
    """Every Monday to Friday is a normal trading day: lets a test run at any date."""

    configured = True

    def __init__(self) -> None:
        self.calls = 0
        self.closed: set[date] = set()
        self.fail = False

    def fetch_calendar(self, start: date, end: date) -> Sequence[TradingDay]:
        from stock_predictor.prices.interface import PriceDataUnavailable

        self.calls += 1
        if self.fail:
            raise PriceDataUnavailable("down")
        days = []
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            if day.weekday() < 5 and day not in self.closed:
                opens = datetime(day.year, day.month, day.day, 9, 30, tzinfo=NEW_YORK)
                closes = datetime(day.year, day.month, day.day, 16, 0, tzinfo=NEW_YORK)
                days.append(TradingDay(day, opens.astimezone(UTC), closes.astimezone(UTC)))
        return days

    def fetch_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> Sequence[Bar]:
        raise AssertionError("not used")

    def fetch_tradable_symbols(self) -> set[str]:
        raise AssertionError("not used")


@pytest.fixture
def sessions(db_session: Session) -> SessionFactory:
    return lambda: nullcontext(db_session)


def test_nothing_cached_means_unavailable(sessions: SessionFactory) -> None:
    result = read_calendar(sessions, date(2024, 11, 20), date(2024, 11, 21))
    assert isinstance(result, CalendarUnavailable)
    assert result.reason


def test_refresh_fills_the_cache_and_covers_two_months_ahead(sessions: SessionFactory) -> None:
    source = WeekdaySource()
    now = datetime(2026, 12, 3, 19, 0, tzinfo=UTC)
    assert refresh_calendar(sessions, source, lambda: now)
    today = date(2026, 12, 3)
    result = read_calendar(sessions, today, today + timedelta(days=61))
    assert isinstance(result, MarketCalendar)
    assert result.day(today) is not None
    assert result.day(date(2026, 12, 5)) is None  # a Saturday: closed
    assert HORIZON_DAYS >= 61
    # Not further than it fetched.
    assert isinstance(
        read_calendar(sessions, today, today + timedelta(days=HORIZON_DAYS + 10)),
        CalendarUnavailable,
    )


def test_refreshed_at_most_once_a_day(sessions: SessionFactory) -> None:
    source = WeekdaySource()
    now = datetime(2026, 12, 3, 19, 0, tzinfo=UTC)
    assert calendar_is_due(sessions, now)
    assert refresh_calendar(sessions, source, lambda: now)
    assert not calendar_is_due(sessions, now + timedelta(hours=23))
    assert not refresh_calendar(sessions, source, lambda: now + timedelta(hours=23))
    assert source.calls == 1
    assert refresh_calendar(sessions, source, lambda: now + timedelta(hours=24))
    assert source.calls == 2


def test_a_failed_refresh_keeps_the_old_cache(
    sessions: SessionFactory, db_session: Session
) -> None:
    source = WeekdaySource()
    now = datetime(2026, 12, 3, 19, 0, tzinfo=UTC)
    refresh_calendar(sessions, source, lambda: now)
    before = db_session.scalar(select(func.count()).select_from(MarketDay))
    source.fail = True
    assert not refresh_calendar(sessions, source, lambda: now + timedelta(days=2))
    assert db_session.scalar(select(func.count()).select_from(MarketDay)) == before
    # Still served for the dates it covers, still unavailable beyond them.
    assert isinstance(read_calendar(sessions, date(2026, 12, 3), date(2027, 1, 20)), MarketCalendar)
    assert isinstance(
        read_calendar(sessions, date(2026, 12, 3), date(2027, 6, 1)), CalendarUnavailable
    )


def test_a_failed_first_load_leaves_it_unavailable(sessions: SessionFactory) -> None:
    source = WeekdaySource()
    source.fail = True
    assert not refresh_calendar(sessions, source, lambda: AFTER_SAMPLE)
    assert isinstance(
        read_calendar(sessions, date(2024, 12, 2), date(2024, 12, 3)), CalendarUnavailable
    )


def test_a_newly_closed_day_is_dropped_on_the_next_refresh(sessions: SessionFactory) -> None:
    source = WeekdaySource()
    now = datetime(2026, 12, 3, 19, 0, tzinfo=UTC)
    refresh_calendar(sessions, source, lambda: now)
    day = date(2026, 12, 24)
    first = read_calendar(sessions, day, day)
    assert isinstance(first, MarketCalendar) and first.day(day) is not None
    source.closed.add(day)
    refresh_calendar(sessions, source, lambda: now + timedelta(days=1))
    second = read_calendar(sessions, day, day)
    assert isinstance(second, MarketCalendar) and second.day(day) is None


def test_no_key_skips_the_refresh(
    sessions: SessionFactory, caplog: pytest.LogCaptureFixture
) -> None:
    source = SampleSource(configured=False)
    with caplog.at_level("INFO"):
        assert not refresh_calendar(sessions, source, lambda: AFTER_SAMPLE)
    assert source.calls == 0
    assert "no Alpaca key" in caplog.text


def test_sample_calendar_has_the_holiday_and_the_half_day(sessions: SessionFactory) -> None:
    refresh_calendar(sessions, SampleSource(), lambda: AFTER_SAMPLE)
    result = read_calendar(sessions, date(2024, 11, 25), date(2024, 12, 2))
    assert isinstance(result, MarketCalendar)
    assert result.day(date(2024, 11, 28)) is None  # Thanksgiving
    assert result.day(date(2024, 11, 30)) is None  # Saturday
    half = result.day(date(2024, 11, 29))
    assert half is not None and half.close_time == datetime(2024, 11, 29, 18, 0, tzinfo=UTC)
    assert result.session_at(datetime(2024, 11, 29, 17, 59, tzinfo=UTC)) == half
    assert result.session_at(datetime(2024, 11, 29, 18, 0, tzinfo=UTC)) is None


def test_end_before_start_is_refused(sessions: SessionFactory) -> None:
    with pytest.raises(ValueError):
        read_calendar(sessions, date(2024, 12, 2), date(2024, 12, 1))
