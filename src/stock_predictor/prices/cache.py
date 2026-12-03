"""The real price provider: bars through the PriceBar cache, calendar from the MarketDay cache.

Cache rules (D-010, criterion 7). Only bars that ended at least 15 minutes ago are fetched or
stored, so a stored bar is final. Nothing else records which ranges were fetched, so coverage is
read from the bars themselves:

- 1-minute bars are fetched a whole trading session at a time (open to close, regular hours only).
  A session is covered up to `settled_end(fetched_at)` of its newest stored bar, because a fetch
  at time t returns every bar that had ended by t - 15 minutes. Later requests fetch only what is
  newer than that (starting again from the newest stored bar, which refreshes `fetched_at`).
- 1-day bars: a trading day's bar is wanted once the session has been closed for 15 minutes; it
  is covered if it is stored. Missing days are fetched in one call.

A bar Alpaca doesn't have (a minute with no trades, or a ticker with no data at all) leaves nothing
to remember it by, so asking for it again calls Alpaca again.
"""

import logging
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from stock_predictor.db.tables import PriceBar
from stock_predictor.prices.interface import (
    DAY,
    MINUTE,
    NEW_YORK,
    Bar,
    CalendarUnavailable,
    Clock,
    MarketCalendar,
    MarketDataSource,
    PriceDataUnavailable,
    Resolution,
    SessionFactory,
    TradingDay,
    day_bar_available,
    day_bar_start,
    settled_end,
    utc_now,
)
from stock_predictor.prices.market_calendar import read_calendar

log = logging.getLogger("stock_predictor.prices")


class CachedPriceProvider:
    def __init__(
        self,
        session_factory: SessionFactory,
        source: MarketDataSource,
        clock: Clock = utc_now,
    ) -> None:
        self._session_factory = session_factory
        self._source = source
        self._clock = clock

    def get_calendar(self, start: date, end: date) -> MarketCalendar | CalendarUnavailable:
        return read_calendar(self._session_factory, start, end)

    def get_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> list[Bar]:
        if start.tzinfo is None or end.tzinfo is None:
            raise ValueError("start and end must be timezone-aware")
        now = self._clock()
        end = min(end, now)  # nothing later than now exists yet
        if end <= start:
            return []
        # The New York dates the range touches. A session never crosses midnight New York time.
        calendar = self.get_calendar(
            start.astimezone(NEW_YORK).date(), end.astimezone(NEW_YORK).date()
        )
        if isinstance(calendar, CalendarUnavailable):
            raise PriceDataUnavailable(calendar.reason)
        with self._session_factory() as session:
            if resolution == MINUTE:
                wanted_end = min(end, settled_end(now))
                for day in calendar.days:
                    self._ensure_minutes(session, ticker, day, start, wanted_end, now)
                return self._read(session, ticker, resolution, start, wanted_end)
            days = [d for d in calendar.days if day_bar_available(d, now)]
            starts = {day_bar_start(d.date) for d in days}
            self._ensure_days(session, ticker, days, start, end)
            return [
                bar
                for bar in self._read(session, ticker, resolution, start, end)
                if bar.bar_start in starts
            ]

    # -- 1-minute bars -------------------------------------------------------------------

    def _ensure_minutes(
        self,
        session: Session,
        ticker: str,
        day: TradingDay,
        start: datetime,
        wanted_end: datetime,
        now: datetime,
    ) -> None:
        need_end = min(wanted_end, day.close_time)
        if max(start, day.open_time) >= need_end:
            return
        newest, fetched_at = session.execute(
            select(func.max(PriceBar.bar_start), func.max(PriceBar.fetched_at)).where(
                PriceBar.ticker == ticker,
                PriceBar.resolution == MINUTE,
                PriceBar.bar_start >= day.open_time,
                PriceBar.bar_start < day.close_time,
            )
        ).one()
        if fetched_at is not None and settled_end(fetched_at) >= need_end:
            return  # a fetch made after these bars had settled already covers them
        fetch_start = day.open_time if newest is None else newest
        fetch_end = min(day.close_time, settled_end(now))
        if fetch_start >= fetch_end:
            return
        bars = self._source.fetch_bars(ticker, MINUTE, fetch_start, fetch_end)
        self._store(session, ticker, MINUTE, bars, now)

    # -- 1-day bars ----------------------------------------------------------------------

    def _ensure_days(
        self,
        session: Session,
        ticker: str,
        days: list[TradingDay],
        start: datetime,
        end: datetime,
    ) -> None:
        in_range = [d for d in days if start <= day_bar_start(d.date) < end]
        if not in_range:
            return
        stored = set(
            session.scalars(
                select(PriceBar.bar_start).where(
                    PriceBar.ticker == ticker,
                    PriceBar.resolution == DAY,
                    PriceBar.bar_start >= day_bar_start(in_range[0].date),
                    PriceBar.bar_start <= day_bar_start(in_range[-1].date),
                )
            )
        )
        missing = [day_bar_start(d.date) for d in in_range if day_bar_start(d.date) not in stored]
        if not missing:
            return
        bars = self._source.fetch_bars(ticker, DAY, missing[0], missing[-1] + timedelta(hours=1))
        self._store(session, ticker, DAY, bars, self._clock())

    # -- the PriceBar table --------------------------------------------------------------

    def _store(
        self,
        session: Session,
        ticker: str,
        resolution: Resolution,
        bars: Sequence[Bar],
        fetched_at: datetime,
    ) -> None:
        rows = [
            {
                "ticker": ticker,
                "resolution": resolution,
                "bar_start": bar.bar_start,
                "open": bar.open,
                "high": bar.high,
                "low": bar.low,
                "close": bar.close,
                "volume": bar.volume,
                "fetched_at": fetched_at,
            }
            for bar in bars
        ]
        if rows:
            statement = insert(PriceBar).values(rows)
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[PriceBar.ticker, PriceBar.resolution, PriceBar.bar_start],
                    set_={
                        name: getattr(statement.excluded, name)
                        for name in ("open", "high", "low", "close", "volume", "fetched_at")
                    },
                )
            )
        session.commit()

    def _read(
        self,
        session: Session,
        ticker: str,
        resolution: Resolution,
        start: datetime,
        end: datetime,
    ) -> list[Bar]:
        rows = session.scalars(
            select(PriceBar)
            .where(
                PriceBar.ticker == ticker,
                PriceBar.resolution == resolution,
                PriceBar.bar_start >= start,
                PriceBar.bar_start < end,
            )
            .order_by(PriceBar.bar_start)
        )
        return [
            Bar(
                ticker=row.ticker,
                resolution=resolution,
                bar_start=row.bar_start.astimezone(UTC),
                open=row.open,
                high=row.high,
                low=row.low,
                close=row.close,
                volume=row.volume,
            )
            for row in rows
        ]
