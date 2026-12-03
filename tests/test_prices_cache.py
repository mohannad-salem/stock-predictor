"""Criteria 7 and 5: bars are cached, so a repeat request doesn't call Alpaca; and the fake
provider behaves like the real one. Uses the generated sample behind a call-counting source."""

from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stock_predictor.db.tables import PriceBar
from stock_predictor.prices.cache import CachedPriceProvider
from stock_predictor.prices.interface import (
    CalendarUnavailable,
    MarketCalendar,
    PriceDataUnavailable,
    SessionFactory,
)
from stock_predictor.prices.market_calendar import refresh_calendar
from tests.fakes import AFTER_SAMPLE, FakePriceProvider, SampleSource, sample_bars

DAY_START = datetime(2024, 11, 20, 14, 30, tzinfo=UTC)
DAY_END = datetime(2024, 11, 20, 21, 0, tzinfo=UTC)
EXPECTED_1M = {(b.ticker, b.bar_start): b for b in sample_bars("1m")}


class Clock:
    def __init__(self, now: datetime = AFTER_SAMPLE) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def source() -> SampleSource:
    return SampleSource()


@pytest.fixture
def sessions(db_session: Session) -> SessionFactory:
    return lambda: nullcontext(db_session)


@pytest.fixture
def make_provider(
    sessions: SessionFactory, source: SampleSource, clock: Clock
) -> Callable[..., CachedPriceProvider]:
    def make(*, calendar: bool = True) -> CachedPriceProvider:
        if calendar:
            assert refresh_calendar(sessions, source, clock)
            source.calendar_calls.clear()
        return CachedPriceProvider(sessions, source, clock)

    return make


def _expected(ticker: str, start: datetime, end: datetime, resolution: str = "1m") -> list[object]:
    return [b for b in sample_bars(resolution) if b.ticker == ticker and start <= b.bar_start < end]  # type: ignore[arg-type]


def test_second_request_is_served_from_the_cache(
    make_provider: Callable[..., CachedPriceProvider], source: SampleSource
) -> None:
    provider = make_provider()
    first = provider.get_bars("AAPL", "1m", DAY_START, DAY_END)
    assert first == _expected("AAPL", DAY_START, DAY_END)
    assert len(source.bar_calls) == 1

    again = provider.get_bars("AAPL", "1m", DAY_START, DAY_END)
    inside = provider.get_bars("AAPL", "1m", DAY_START + timedelta(hours=2), DAY_END)
    assert again == first
    assert inside == _expected("AAPL", DAY_START + timedelta(hours=2), DAY_END)
    assert len(source.bar_calls) == 1  # nothing more went to Alpaca


def test_missing_minute_bars_stay_missing(
    make_provider: Callable[..., CachedPriceProvider],
) -> None:
    bars = make_provider().get_bars("AAPL", "1m", DAY_START, DAY_END)
    starts = {b.bar_start for b in bars}
    assert datetime(2024, 11, 20, 19, 6, tzinfo=UTC) not in starts  # a gap in the sample
    assert datetime(2024, 11, 20, 19, 5, tzinfo=UTC) in starts


def test_each_day_is_fetched_once_and_tickers_are_separate(
    make_provider: Callable[..., CachedPriceProvider], source: SampleSource
) -> None:
    provider = make_provider()
    start, end = datetime(2024, 11, 20, tzinfo=UTC), datetime(2024, 11, 23, tzinfo=UTC)
    bars = provider.get_bars("MSFT", "1m", start, end)
    assert bars == _expected("MSFT", start, end)
    assert len(source.bar_calls) == 3  # 20th, 21st and 22nd: one call per session
    provider.get_bars("MSFT", "1m", start, end)
    assert len(source.bar_calls) == 3
    provider.get_bars("JPM", "1m", DAY_START, DAY_END)
    assert len(source.bar_calls) == 4


def test_closed_days_need_no_call(
    make_provider: Callable[..., CachedPriceProvider], source: SampleSource
) -> None:
    saturday = datetime(2024, 11, 23, 14, 30, tzinfo=UTC)
    holiday = datetime(2024, 11, 28, 14, 30, tzinfo=UTC)  # Thanksgiving
    provider = make_provider()
    assert provider.get_bars("AAPL", "1m", saturday, saturday + timedelta(days=2)) == []
    assert provider.get_bars("AAPL", "1m", holiday, holiday + timedelta(hours=6)) == []
    assert source.bar_calls == []


def test_half_day_stops_at_its_early_close(
    make_provider: Callable[..., CachedPriceProvider],
) -> None:
    start, end = datetime(2024, 11, 29, tzinfo=UTC), datetime(2024, 11, 30, tzinfo=UTC)
    bars = make_provider().get_bars("JPM", "1m", start, end)
    assert bars == _expected("JPM", start, end)
    assert max(b.bar_start for b in bars) == datetime(2024, 11, 29, 17, 59, tzinfo=UTC)


def test_only_bars_at_least_15_minutes_old_are_returned_and_stored(
    make_provider: Callable[..., CachedPriceProvider],
    source: SampleSource,
    clock: Clock,
    db_session: Session,
) -> None:
    clock.now = datetime(2024, 12, 5, 18, 0, tzinfo=UTC)  # 13:00 ET on a normal day
    provider = make_provider()
    start, end = datetime(2024, 12, 5, 14, 30, tzinfo=UTC), datetime(2024, 12, 5, 21, 0, tzinfo=UTC)
    bars = provider.get_bars("AAPL", "1m", start, end)
    cutoff = datetime(2024, 12, 5, 17, 45, tzinfo=UTC)  # a minute bar starting here ends at 17:46
    assert bars == _expected("AAPL", start, cutoff)
    assert db_session.scalar(select(func.max(PriceBar.bar_start))) < cutoff

    provider.get_bars("AAPL", "1m", start, end)
    assert len(source.bar_calls) == 1  # asking again at the same time costs nothing

    # Half an hour later: only the newer bars are fetched, from the newest stored bar on.
    clock.now = datetime(2024, 12, 5, 18, 30, tzinfo=UTC)
    later = provider.get_bars("AAPL", "1m", start, end)
    assert later == _expected("AAPL", start, datetime(2024, 12, 5, 18, 15, tzinfo=UTC))
    assert len(source.bar_calls) == 2
    assert source.bar_calls[1][2] == max(b.bar_start for b in bars)

    clock.now = datetime(2024, 12, 5, 22, 0, tzinfo=UTC)  # after the close
    assert provider.get_bars("AAPL", "1m", start, end) == _expected("AAPL", start, end)
    provider.get_bars("AAPL", "1m", start, end)
    assert len(source.bar_calls) == 3


def test_daily_bars_are_cached_and_wait_for_the_close(
    make_provider: Callable[..., CachedPriceProvider], source: SampleSource, clock: Clock
) -> None:
    clock.now = datetime(2024, 12, 5, 21, 10, tzinfo=UTC)  # closed 10 minutes ago
    provider = make_provider()
    start, end = datetime(2024, 11, 18, 5, tzinfo=UTC), datetime(2024, 12, 7, tzinfo=UTC)
    bars = provider.get_bars("AAPL", "1d", start, end)
    assert [b.bar_start.date() for b in bars][-1] == date(2024, 12, 4)  # 5th isn't final yet
    assert len(bars) == 12
    assert len(source.bar_calls) == 1
    assert provider.get_bars("AAPL", "1d", start, end) == bars
    assert len(source.bar_calls) == 1

    clock.now = AFTER_SAMPLE
    full = provider.get_bars("AAPL", "1d", start, end)
    assert full == _expected("AAPL", start, end, "1d")
    assert len(full) == 14
    assert len(source.bar_calls) == 2  # one more call, for the 5th and 6th only
    assert source.bar_calls[1][2] == datetime(2024, 12, 5, 5, 0, tzinfo=UTC)


def test_the_fake_provider_matches_the_real_one(
    make_provider: Callable[..., CachedPriceProvider], clock: Clock
) -> None:
    provider = make_provider()
    fake = FakePriceProvider()
    start, end = datetime(2024, 11, 18, 5, tzinfo=UTC), datetime(2024, 12, 7, tzinfo=UTC)
    moments = [
        datetime(2024, 11, 20, 15, 0, tzinfo=UTC),
        datetime(2024, 11, 29, 17, 20, tzinfo=UTC),  # inside the half-day's last hour
        datetime(2024, 12, 5, 21, 10, tzinfo=UTC),
        AFTER_SAMPLE,
    ]
    for moment in moments:
        clock.now = moment
        fake.now = moment
        for ticker in ("AAPL", "MSFT", "JPM"):
            for resolution in ("1m", "1d"):
                assert provider.get_bars(ticker, resolution, start, end) == fake.get_bars(  # type: ignore[arg-type]
                    ticker, resolution, start, end
                ), (moment, ticker, resolution)
    assert provider.get_calendar(date(2024, 11, 18), date(2024, 12, 6)) == fake.get_calendar(
        date(2024, 11, 18), date(2024, 12, 6)
    )


def test_without_a_cached_calendar_bars_are_unavailable_not_guessed(
    make_provider: Callable[..., CachedPriceProvider], source: SampleSource
) -> None:
    provider = make_provider(calendar=False)
    assert isinstance(
        provider.get_calendar(date(2024, 11, 20), date(2024, 11, 21)), CalendarUnavailable
    )
    with pytest.raises(PriceDataUnavailable):
        provider.get_bars("AAPL", "1m", DAY_START, DAY_END)
    assert source.calls == 0


def test_a_failed_fetch_is_unavailable_and_caches_nothing(
    make_provider: Callable[..., CachedPriceProvider], source: SampleSource, db_session: Session
) -> None:
    provider = make_provider()
    source.fail = True
    with pytest.raises(PriceDataUnavailable):
        provider.get_bars("AAPL", "1m", DAY_START, DAY_END)
    assert db_session.scalar(select(func.count()).select_from(PriceBar)) == 0
    source.fail = False
    assert provider.get_bars("AAPL", "1m", DAY_START, DAY_END)  # recovers on the next try


def test_a_naive_time_is_refused(make_provider: Callable[..., CachedPriceProvider]) -> None:
    with pytest.raises(ValueError):
        make_provider().get_bars("AAPL", "1m", datetime(2024, 11, 20, 14, 30), DAY_END)


def test_fake_provider_calendar_states() -> None:
    fake = FakePriceProvider()
    calendar = fake.get_calendar(date(2024, 11, 27), date(2024, 11, 30))
    assert isinstance(calendar, MarketCalendar)
    assert [d.date.day for d in calendar.days] == [27, 29]  # the 28th is Thanksgiving
    assert calendar.day(date(2024, 11, 29)) is not None
    assert calendar.day(date(2024, 11, 28)) is None
    assert isinstance(fake.get_calendar(date(2030, 1, 1), date(2030, 2, 1)), CalendarUnavailable)
    assert isinstance(
        FakePriceProvider(calendar_available=False).get_calendar(
            date(2024, 11, 27), date(2024, 11, 28)
        ),
        CalendarUnavailable,
    )
