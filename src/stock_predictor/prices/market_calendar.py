"""The market calendar cache (D-026, D-052, criterion 9).

Only the worker calls `refresh_calendar` (about once a day); the web app only calls
`read_calendar`, which never touches Alpaca. A refresh stores the trading days from
LOOKBACK_DAYS before it to HORIZON_DAYS after it. The cache covers the dates from its first to its
last stored trading day (a little less than it fetched, which errs on the safe side); dates in
that span with no row are closed days. Anything outside it is "unavailable", never a guess.
"""

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from stock_predictor.db.tables import MarketDay
from stock_predictor.prices.interface import (
    NEW_YORK,
    CalendarUnavailable,
    Clock,
    MarketCalendar,
    MarketDataSource,
    PriceDataUnavailable,
    SessionFactory,
    TradingDay,
)

log = logging.getLogger("stock_predictor.prices")

REFRESH_EVERY = timedelta(hours=24)  # refreshed at most once a day
LOOKBACK_DAYS = 45
HORIZON_DAYS = 90  # the cache must always cover at least the next 2 months (criterion 9)


def _et_date(moment: datetime) -> date:
    return moment.astimezone(NEW_YORK).date()


def read_calendar(
    session_factory: SessionFactory, start: date, end: date
) -> MarketCalendar | CalendarUnavailable:
    """The trading days from `start` to `end` inclusive, from the cache only."""
    if end < start:
        raise ValueError("end is before start")
    with session_factory() as session:
        covered_from, covered_to = session.execute(
            select(func.min(MarketDay.date), func.max(MarketDay.date))
        ).one()
        if covered_from is None:
            return CalendarUnavailable("The market calendar hasn't been loaded yet.")
        if start < covered_from or end > covered_to:
            return CalendarUnavailable(
                f"The cached market calendar covers {covered_from} to {covered_to}, "
                f"not {start} to {end}."
            )
        rows = session.scalars(
            select(MarketDay)
            .where(MarketDay.date >= start, MarketDay.date <= end)
            .order_by(MarketDay.date)
        ).all()
        days = tuple(TradingDay(row.date, row.open_time, row.close_time) for row in rows)
    return MarketCalendar(start, end, days)


def calendar_is_due(session_factory: SessionFactory, now: datetime) -> bool:
    with session_factory() as session:
        last = session.scalar(select(func.max(MarketDay.fetched_at)))
    return last is None or now - last >= REFRESH_EVERY


def refresh_calendar(
    session_factory: SessionFactory,
    source: MarketDataSource,
    clock: Clock,
    *,
    force: bool = False,
    lookback_days: int = LOOKBACK_DAYS,
) -> bool:
    """Fetch the calendar if the cache is more than a day old. Returns True if it was refreshed.

    `lookback_days` lets a caller that needs older history (model training) extend the cache.

    Never raises for a failed fetch: it logs a warning and keeps the old cache, which
    `read_calendar` keeps serving for the dates it still covers.
    """
    now = clock()
    if not source.configured:
        log.info("Market calendar refresh skipped: no Alpaca key is set.")
        return False
    if not force and not calendar_is_due(session_factory, now):
        return False
    today = _et_date(now)
    try:
        days = source.fetch_calendar(
            today - timedelta(days=lookback_days), today + timedelta(days=HORIZON_DAYS)
        )
    except PriceDataUnavailable as error:
        log.warning("Market calendar refresh failed, keeping the cached calendar: %s", error)
        return False
    if not days:
        log.warning("Market calendar refresh returned no days, keeping the cached calendar.")
        return False
    rows = [
        {
            "date": day.date,
            "open_time": day.open_time,
            "close_time": day.close_time,
            "fetched_at": now,
        }
        for day in days
    ]
    window_start = today - timedelta(days=lookback_days)
    window_end = today + timedelta(days=HORIZON_DAYS)
    with session_factory() as session:
        # A day Alpaca no longer lists in this window (a changed closure) must not linger.
        session.execute(
            delete(MarketDay).where(
                MarketDay.date >= window_start,
                MarketDay.date <= window_end,
                MarketDay.date.not_in([day.date for day in days]),
            )
        )
        statement = insert(MarketDay).values(rows)
        session.execute(
            statement.on_conflict_do_update(
                index_elements=[MarketDay.date],
                set_={
                    "open_time": statement.excluded.open_time,
                    "close_time": statement.excluded.close_time,
                    "fetched_at": statement.excluded.fetched_at,
                },
            )
        )
        session.commit()
    log.info("Market calendar refreshed: %d trading days.", len(days))
    return True
