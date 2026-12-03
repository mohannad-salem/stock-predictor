"""The shared Alpaca rate limiter: a call log in PostgreSQL (D-057, criterion 8).

Before every Alpaca call, from the web or the worker, `acquire()` takes a database lock, counts the
calls logged in the last 60 seconds and waits while the count is at the limit. All times come from
the database clock, so the two processes can't disagree.
"""

import logging
import time
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, insert, select

from stock_predictor.db.tables import AlpacaCall
from stock_predictor.prices.interface import (
    Bar,
    MarketDataSource,
    Resolution,
    SessionFactory,
    TradingDay,
)

log = logging.getLogger("stock_predictor.prices")

# Alpaca's free plan allows about 200 calls a minute; 180 leaves room for timing slack (D-057).
CALLS_PER_MINUTE = 180
WINDOW = timedelta(seconds=60)
_LOCK_KEY = 5_706_057  # arbitrary; the advisory lock that serialises everyone's count-then-insert


class RateLimiter:
    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        limit: int = CALLS_PER_MINUTE,
        window: timedelta = WINDOW,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._session_factory = session_factory
        self._limit = limit
        self._window = window
        self._sleep = sleep

    def acquire(self) -> None:
        """Log one call, first waiting for room if the last minute is full."""
        while True:
            wait = self._try_acquire()
            if wait is None:
                return
            log.info("Alpaca rate limit reached; waiting %.1f seconds", wait)
            self._sleep(wait)

    def _try_acquire(self) -> float | None:
        """Log a call and return None, or return how many seconds to wait before trying again."""
        with self._session_factory() as session:
            session.execute(select(func.pg_advisory_xact_lock(_LOCK_KEY)))
            now = func.clock_timestamp()
            session.execute(delete(AlpacaCall).where(AlpacaCall.called_at <= now - self._window))
            count, oldest = session.execute(
                select(func.count(), func.min(AlpacaCall.called_at))
            ).one()
            if count < self._limit:
                session.execute(insert(AlpacaCall).values(called_at=now))
                session.commit()
                return None
            seconds = session.execute(
                select(func.extract("epoch", oldest + self._window - now))
            ).scalar_one()
            session.commit()
            return max(float(seconds), 0.05)


class RateLimitedSource:
    """Wraps a source so that every call first passes through the limiter (criterion 8)."""

    def __init__(self, source: MarketDataSource, limiter: RateLimiter) -> None:
        self._source = source
        self._limiter = limiter

    @property
    def configured(self) -> bool:
        return self._source.configured

    def _gate(self) -> None:
        # With no key there is no call to count: the source fails straight away.
        if self._source.configured:
            self._limiter.acquire()

    def fetch_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> Sequence[Bar]:
        self._gate()
        return self._source.fetch_bars(ticker, resolution, start, end)

    def fetch_calendar(self, start: date, end: date) -> Sequence[TradingDay]:
        self._gate()
        return self._source.fetch_calendar(start, end)

    def fetch_tradable_symbols(self) -> set[str]:
        self._gate()
        return self._source.fetch_tradable_symbols()
