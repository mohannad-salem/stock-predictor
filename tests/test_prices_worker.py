"""Criteria 3 and 9 at startup: only the worker runs the stock-list check and the calendar refresh,
neither can stop it from starting, and with no key both are skipped with a log line."""

import threading
from contextlib import nullcontext

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stock_predictor import worker
from stock_predictor.db.tables import MarketDay
from stock_predictor.prices.cache import CachedPriceProvider
from stock_predictor.prices.factory import PriceTools
from tests.fakes import AFTER_SAMPLE, SampleSource


def _tools(db_session: Session, source: SampleSource) -> PriceTools:
    sessions = lambda: nullcontext(db_session)  # noqa: E731
    return PriceTools(CachedPriceProvider(sessions, source), source, sessions, lambda: AFTER_SAMPLE)


def test_startup_checks_the_stock_list_once_and_loads_the_calendar(db_session: Session) -> None:
    source = SampleSource()
    source.tradable = {"AAPL"}
    worker.run_startup_checks(_tools(db_session, source))
    assert source.asset_calls == 1
    assert len(source.calendar_calls) == 1
    assert db_session.scalar(select(func.count()).select_from(MarketDay)) == 14


def test_startup_without_a_key_skips_both_with_log_lines(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    source = SampleSource(configured=False)
    with caplog.at_level("INFO"):
        worker.run_startup_checks(_tools(db_session, source))
    assert source.calls == 0
    assert "Stock list check skipped" in caplog.text
    assert "calendar refresh skipped" in caplog.text


def test_startup_survives_alpaca_being_down(db_session: Session) -> None:
    source = SampleSource()
    source.fail = True
    worker.run_startup_checks(_tools(db_session, source))  # no exception
    assert db_session.scalar(select(func.count()).select_from(MarketDay)) == 0


def test_run_starts_up_then_stops_when_told(db_session: Session) -> None:
    source = SampleSource()
    stop = threading.Event()
    stop.set()
    worker.run(stop, _tools(db_session, source))
    assert source.asset_calls == 1
