"""Criterion 8: every Alpaca call passes through one shared limiter, a call log in PostgreSQL
(D-057) that allows 180 calls in any 60 seconds, however many processes make them."""

import threading
import time
from contextlib import nullcontext
from datetime import timedelta

import pytest
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session

from stock_predictor.db.tables import AlpacaCall
from stock_predictor.prices.interface import SessionFactory
from stock_predictor.prices.ratelimit import (
    CALLS_PER_MINUTE,
    WINDOW,
    RateLimitedSource,
    RateLimiter,
)
from tests.fakes import AFTER_SAMPLE, SampleSource


def _count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(AlpacaCall)) or 0


def test_the_limit_is_180_calls_in_60_seconds() -> None:
    assert CALLS_PER_MINUTE == 180
    assert WINDOW == timedelta(seconds=60)


def test_each_acquire_logs_one_call(db_session: Session) -> None:
    limiter = RateLimiter(lambda: nullcontext(db_session))
    for _ in range(3):
        limiter.acquire()
    assert _count(db_session) == 3


def test_a_full_minute_waits_then_goes_ahead(db_session: Session) -> None:
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        # Time passes: the logged calls are now over a minute old.
        db_session.execute(update(AlpacaCall).values(called_at=func.now() - timedelta(minutes=2)))

    limiter = RateLimiter(lambda: nullcontext(db_session), limit=5, sleep=sleep)
    for _ in range(5):
        limiter.acquire()
    assert waits == []
    limiter.acquire()  # the sixth in the same minute
    assert len(waits) == 1 and 0 < waits[0] <= 60
    assert _count(db_session) == 1  # the old rows were deleted, the new call logged


def test_rows_older_than_a_minute_are_deleted(db_session: Session) -> None:
    db_session.execute(
        text("INSERT INTO alpaca_call (called_at) VALUES (now() - interval '61 seconds')")
    )
    RateLimiter(lambda: nullcontext(db_session)).acquire()
    assert _count(db_session) == 1


def test_concurrent_callers_never_exceed_the_limit(engine: Engine, clean_tables: None) -> None:
    limit, window = 5, timedelta(seconds=1)

    def sessions() -> SessionFactory:
        return lambda: Session(engine)

    limiter = RateLimiter(sessions(), limit=limit, window=window, sleep=time.sleep)
    over: list[int] = []

    def worker() -> None:
        for _ in range(3):
            limiter.acquire()
            with Session(engine) as session:
                in_window = session.scalar(
                    select(func.count()).where(
                        AlpacaCall.called_at > func.clock_timestamp() - window
                    )
                )
            if in_window and in_window > limit:
                over.append(in_window)

    started = time.monotonic()
    threads = [threading.Thread(target=worker) for _ in range(4)]  # 12 calls, 5 per second
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    elapsed = time.monotonic() - started
    with engine.begin() as connection:  # this test commits; leave the log empty for the others
        connection.execute(text("TRUNCATE alpaca_call"))
    assert not any(thread.is_alive() for thread in threads)
    assert over == []
    assert elapsed >= 1.0  # 12 calls can't fit in the first second at 5 a second


def test_every_source_call_goes_through_the_limiter(db_session: Session) -> None:
    source = SampleSource()
    limited = RateLimitedSource(source, RateLimiter(lambda: nullcontext(db_session)))
    limited.fetch_calendar(AFTER_SAMPLE.date(), AFTER_SAMPLE.date())
    limited.fetch_tradable_symbols()
    limited.fetch_bars("AAPL", "1d", AFTER_SAMPLE, AFTER_SAMPLE)
    assert source.calls == 3
    assert _count(db_session) == 3


def test_without_a_key_nothing_is_counted(db_session: Session) -> None:
    source = SampleSource(configured=False)
    limited = RateLimitedSource(source, RateLimiter(lambda: nullcontext(db_session)))
    limited.fetch_tradable_symbols()
    assert _count(db_session) == 0


@pytest.mark.parametrize("call", ["bars", "calendar", "assets"])
def test_a_failing_call_still_counts(db_session: Session, call: str) -> None:
    """The call was made, so it used budget even though it failed."""
    from stock_predictor.prices.interface import PriceDataUnavailable

    source = SampleSource()
    source.fail = True
    limited = RateLimitedSource(source, RateLimiter(lambda: nullcontext(db_session)))
    with pytest.raises(PriceDataUnavailable):
        if call == "bars":
            limited.fetch_bars("AAPL", "1d", AFTER_SAMPLE, AFTER_SAMPLE)
        elif call == "calendar":
            limited.fetch_calendar(AFTER_SAMPLE.date(), AFTER_SAMPLE.date())
        else:
            limited.fetch_tradable_symbols()
    assert _count(db_session) == 1
