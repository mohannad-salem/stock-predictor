"""Criteria 23 to 27: scoring, the concurrent-pass guard, the worker's catch-up and /health."""

import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from stock_predictor import worker
from stock_predictor.db.tables import ModelVersion, Prediction
from stock_predictor.prices import PriceDataUnavailable
from stock_predictor.prices.cache import CachedPriceProvider
from stock_predictor.prices.factory import PriceTools
from stock_predictor.prices.interface import (
    Bar,
    CalendarUnavailable,
    MarketCalendar,
    Resolution,
    settled_end,
)
from stock_predictor.scoring import catch_up, outcome_for, run_pass
from tests.fakes import AFTER_SAMPLE, FakePriceProvider, SampleSource, sample_bars

MINUTE = timedelta(minutes=1)
MODEL = "scoring-test-model"
PRESSED = datetime(2024, 12, 3, 15, 0, 30, tzinfo=UTC)  # a Tuesday, market open


def _close_of(ticker: str, bar_start: datetime) -> Decimal:
    return next(
        b.close for b in sample_bars("1m") if b.ticker == ticker and b.bar_start == bar_start
    )


def _model(session: Session) -> None:
    if session.get(ModelVersion, MODEL) is None:
        session.add(
            ModelVersion(
                id=MODEL, kind="stand-in", trained_at=PRESSED, accuracy_source="generated_sample"
            )
        )
        session.flush()


def _prediction(
    session: Session,
    *,
    ticker: str = "AAPL",
    pressed: datetime = PRESSED,
    length: timedelta = timedelta(minutes=15),
    direction: str = "up",
    start_price: Decimal | None = None,
) -> Prediction:
    """A pending prediction as Predict (T6) will save it: start price empty, times stored."""
    _model(session)
    prediction = Prediction(
        ticker=ticker,
        timeframe="15m",
        created_at=pressed,
        start_price=start_price,
        start_price_time=None,
        end_time=pressed + length,
        result_due_at=pressed + length + timedelta(minutes=15),
        direction=direction,
        probability=0.5,
        model_version_id=MODEL,
        status="pending",
        requester_ip_hash="hash",
    )
    session.add(prediction)
    session.commit()  # the passes work in their own transactions and need to see the row
    return prediction


def _factory(session: Session) -> Callable[[], nullcontext[Session]]:
    return lambda: nullcontext(session)


def _pass(session: Session, provider: FakePriceProvider, now: datetime) -> None:
    provider.now = now
    run_pass(_factory(session), provider, lambda: now)
    session.expire_all()


# --- criterion 24: outcomes --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("direction", "start", "end", "expected"),
    [
        ("up", "100", "101", "yes"),
        ("up", "100", "99", "no"),
        ("down", "100", "99", "yes"),
        ("down", "100", "101", "no"),
        ("up", "100", "100.000000", "no_change"),
        ("down", "100", "100", "no_change"),
        ("up", "0.1", "0.1000001", "yes"),  # no float noise: prices are exact decimals
    ],
)
def test_outcome_is_yes_no_or_no_change(
    direction: str, start: str, end: str, expected: str
) -> None:
    assert outcome_for(direction, Decimal(start), Decimal(end)) == expected


def test_a_flat_result_is_stored_as_no_change(db_session: Session) -> None:
    flat = _close_of("AAPL", PRESSED.replace(second=0) - MINUTE)
    p = _prediction(db_session, start_price=flat)
    provider = FakePriceProvider(AFTER_SAMPLE)
    # Make the end price equal to the start price by pretending the start was the end bar's close.
    end_close = _close_of("AAPL", datetime(2024, 12, 3, 15, 14, tzinfo=UTC))
    p.start_price = end_close
    db_session.commit()
    _pass(db_session, provider, AFTER_SAMPLE)
    assert (p.status, p.outcome) == ("scored", "no_change")


# --- criterion 23: when to score, and which price -----------------------------------------------


def test_not_scored_before_the_end_bar_is_15_minutes_old(db_session: Session) -> None:
    p = _prediction(db_session, start_price=Decimal("1"))
    provider = FakePriceProvider()
    _pass(db_session, provider, p.result_due_at - timedelta(seconds=1))
    assert p.status == "pending"
    assert p.end_price is None


def test_scored_once_due_with_the_last_full_bar_at_or_before_the_end_time(
    db_session: Session,
) -> None:
    p = _prediction(db_session, start_price=Decimal("1"))  # end_time 15:15:30
    _pass(db_session, FakePriceProvider(), p.result_due_at)
    assert p.status == "scored"
    assert p.outcome == "yes"  # the sample's prices are far above 1 and the prediction is "up"
    # The 15:15 bar is still running at 15:15:30, so the last full bar is 15:14 (it ended 15:15).
    assert p.end_price == _close_of("AAPL", datetime(2024, 12, 3, 15, 14, tzinfo=UTC))
    assert p.end_price_time == datetime(2024, 12, 3, 15, 15, tzinfo=UTC)
    assert p.scored_at == p.result_due_at


def test_a_missing_minute_bar_uses_the_one_before(db_session: Session) -> None:
    # AAPL has no 18:27 bar on 5 December (see the sample manifest).
    pressed = datetime(2024, 12, 5, 18, 12, tzinfo=UTC)
    p = _prediction(db_session, pressed=pressed, start_price=Decimal("1"))  # end_time 18:27
    _pass(db_session, FakePriceProvider(), AFTER_SAMPLE)
    assert p.end_price_time == datetime(2024, 12, 5, 18, 27, tzinfo=UTC)
    assert p.end_price == _close_of("AAPL", datetime(2024, 12, 5, 18, 26, tzinfo=UTC))


def test_an_end_time_when_the_market_is_closed_uses_the_last_close(db_session: Session) -> None:
    pressed = datetime(2024, 11, 30, 15, 0, tzinfo=UTC)  # a Saturday
    p = _prediction(
        db_session, pressed=pressed, length=timedelta(hours=24), start_price=Decimal("1")
    )
    _pass(db_session, FakePriceProvider(), AFTER_SAMPLE)
    # Friday 29 November was a half-day: the last bar started 12:59 ET = 17:59Z, closing at 13:00.
    assert p.end_price_time == datetime(2024, 11, 29, 18, 0, tzinfo=UTC)
    assert p.end_price == _close_of("AAPL", datetime(2024, 11, 29, 17, 59, tzinfo=UTC))


def test_prices_unavailable_leaves_it_pending_and_it_is_scored_on_a_later_pass(
    db_session: Session,
) -> None:
    class Down(FakePriceProvider):
        down = True

        def get_bars(
            self, ticker: str, resolution: Resolution, start: datetime, end: datetime
        ) -> list[Bar]:
            if self.down:
                raise PriceDataUnavailable("down")
            return super().get_bars(ticker, resolution, start, end)

    p = _prediction(db_session, start_price=Decimal("1"))
    provider = Down()
    _pass(db_session, provider, AFTER_SAMPLE)
    assert p.status == "pending"
    provider.down = False
    _pass(db_session, provider, AFTER_SAMPLE)
    assert p.status == "scored"


def test_an_already_scored_prediction_is_left_alone(db_session: Session) -> None:
    p = _prediction(db_session, start_price=Decimal("1"))
    provider = FakePriceProvider()
    _pass(db_session, provider, AFTER_SAMPLE)
    first = (p.end_price, p.scored_at, p.outcome)
    _pass(db_session, provider, AFTER_SAMPLE + timedelta(hours=1))
    assert (p.end_price, p.scored_at, p.outcome) == first


# --- the worker's start-price fill (criterion 26, D-039) -----------------------------------------


def test_start_price_is_filled_only_once_the_start_bar_is_15_minutes_old(
    db_session: Session,
) -> None:
    p = _prediction(db_session)  # pressed 15:00:30; the last full bar is 14:59, ended 15:00
    provider = FakePriceProvider()
    _pass(db_session, provider, datetime(2024, 12, 3, 15, 14, 59, tzinfo=UTC))
    assert p.start_price is None
    _pass(db_session, provider, datetime(2024, 12, 3, 15, 15, tzinfo=UTC))
    assert p.start_price == _close_of("AAPL", datetime(2024, 12, 3, 14, 59, tzinfo=UTC))
    assert p.start_price_time == datetime(2024, 12, 3, 15, 0, tzinfo=UTC)
    assert p.status == "pending"


def test_start_price_when_the_market_was_closed_is_the_last_close(db_session: Session) -> None:
    pressed = datetime(2024, 12, 1, 15, 0, tzinfo=UTC)  # a Sunday
    p = _prediction(db_session, pressed=pressed, length=timedelta(hours=24))
    _pass(db_session, FakePriceProvider(), pressed + timedelta(minutes=15))
    assert p.start_price_time == datetime(2024, 11, 29, 18, 0, tzinfo=UTC)
    assert p.start_price == _close_of("AAPL", datetime(2024, 11, 29, 17, 59, tzinfo=UTC))


# --- criterion 26: catch-up --------------------------------------------------------------------


def test_catch_up_fills_start_prices_then_scores_from_historical_prices(
    db_session: Session,
) -> None:
    """The worker was stopped from just after the first press until long after everything was due.
    Every price must be the one from the time, not whatever the market is doing at catch-up."""
    early = datetime(2024, 12, 2, 15, 0, 20, tzinfo=UTC)
    just_before_stop = datetime(2024, 12, 3, 19, 59, 45, tzinfo=UTC)
    a = _prediction(db_session, pressed=early, direction="up")
    b = _prediction(db_session, ticker="MSFT", pressed=just_before_stop, direction="down")
    assert a.start_price is None
    assert b.start_price is None

    provider = FakePriceProvider(AFTER_SAMPLE)
    result = catch_up(_factory(db_session), provider, lambda: AFTER_SAMPLE)
    db_session.expire_all()

    assert (result.filled, result.scored) == (2, 2)
    assert a.start_price == _close_of("AAPL", datetime(2024, 12, 2, 15, 0, tzinfo=UTC) - MINUTE)
    assert a.end_price_time == early + timedelta(minutes=15, seconds=-20)
    assert a.end_price == _close_of("AAPL", a.end_price_time - MINUTE)
    assert b.start_price == _close_of("MSFT", datetime(2024, 12, 3, 19, 59, tzinfo=UTC) - MINUTE)
    assert b.end_price == _close_of("MSFT", datetime(2024, 12, 3, 20, 13, tzinfo=UTC))
    for p in (a, b):
        assert p.status == "scored"
        assert p.outcome == outcome_for(p.direction, p.start_price, p.end_price)  # type: ignore[arg-type]
    # Not the last bar of the sample, which is what "the price now" would be.
    last_close = [x.close for x in sample_bars("1m") if x.ticker == "AAPL"][-1]
    assert a.end_price != last_close


def test_the_worker_catches_up_on_start_before_its_loop(db_session: Session) -> None:
    p = _prediction(db_session)
    source = SampleSource()
    sessions = _factory(db_session)
    tools = PriceTools(
        CachedPriceProvider(sessions, source), source, sessions, lambda: AFTER_SAMPLE
    )
    stop = threading.Event()
    stop.set()
    worker.run(stop, tools)
    db_session.expire_all()
    assert p.status == "scored"


def test_a_crashing_pass_does_not_stop_the_worker(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_: object, **__: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(worker, "catch_up", boom)
    monkeypatch.setattr(worker, "run_pass", boom)
    source = SampleSource()
    sessions = _factory(db_session)
    tools = PriceTools(
        CachedPriceProvider(sessions, source), source, sessions, lambda: AFTER_SAMPLE
    )
    worker.score_pending(tools, starting=True)
    worker.score_pending(tools)  # no exception


# --- criterion 25: two passes at once ----------------------------------------------------------


@pytest.fixture
def committed_predictions(engine: Engine) -> Iterator[list[uuid.UUID]]:
    """Rows that really commit (the passes use their own connections), removed afterwards."""
    with Session(engine) as session:
        _model(session)
        ids = [
            _prediction(
                session,
                pressed=datetime(2024, 12, 3, 15, 0, 30, tzinfo=UTC) + timedelta(minutes=i),
                start_price=Decimal("1"),
            ).id
            for i in range(6)
        ]
    try:
        yield ids
    finally:
        with Session(engine) as session:
            session.execute(delete(Prediction).where(Prediction.model_version_id == MODEL))
            session.execute(delete(ModelVersion).where(ModelVersion.id == MODEL))
            session.commit()


class _MeetingProvider(FakePriceProvider):
    """Makes both passes be inside a price lookup at the same moment, counting lookups."""

    def __init__(self) -> None:
        super().__init__(AFTER_SAMPLE)
        self.barrier = threading.Barrier(2, timeout=10)
        self.met: set[int] = set()
        self.lookups = 0
        self._lock = threading.Lock()

    def get_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> list[Bar]:
        with self._lock:
            self.lookups += 1
            first = threading.get_ident() not in self.met
            self.met.add(threading.get_ident())
        if first:
            self.barrier.wait()  # raises BrokenBarrierError if the other pass never gets here
        return super().get_bars(ticker, resolution, start, end)


def test_two_passes_at_once_never_score_a_prediction_twice(
    engine: Engine, committed_predictions: list[uuid.UUID]
) -> None:
    provider = _MeetingProvider()
    results: list[object] = []
    errors: list[BaseException] = []

    def one_pass() -> None:
        try:
            results.append(run_pass(lambda: Session(engine), provider, lambda: AFTER_SAMPLE))
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=one_pass) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors

    total = sum(r.scored for r in results)  # type: ignore[attr-defined]
    assert total == len(committed_predictions)  # each one scored by exactly one pass
    assert provider.lookups == len(committed_predictions)  # one end-price lookup each, none twice
    assert all(r.scored > 0 for r in results)  # type: ignore[attr-defined]
    with Session(engine) as session:
        rows = session.scalars(select(Prediction).where(Prediction.id.in_(committed_predictions)))
        assert {row.status for row in rows} == {"scored"}


# --- criterion 27: /health ---------------------------------------------------------------------


class _LiveProvider:
    """Prices around the real now: a bar for every minute that has settled, close = the minute."""

    def get_bars(
        self, ticker: str, resolution: Resolution, start: datetime, end: datetime
    ) -> list[Bar]:
        end = min(end, settled_end(datetime.now(UTC)))
        bars = []
        moment = start.replace(second=0, microsecond=0)
        while moment < end:
            if moment >= start:
                close = Decimal(100 + (moment.minute % 7))
                bars.append(Bar(ticker, "1m", moment, close, close, close, close, 1))
            moment += MINUTE
        return bars

    def get_calendar(self, start: date, end: date) -> MarketCalendar | CalendarUnavailable:
        return CalendarUnavailable("not needed")


def test_overdue_count_rises_while_the_worker_is_stopped_and_returns_to_zero_after_catch_up(
    client: TestClient, db_session: Session
) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    for minutes_ago in (40, 90, 300):  # all well over 10 minutes past their result_due_at
        _prediction(
            db_session,
            pressed=now - timedelta(minutes=minutes_ago + 30),
            start_price=None if minutes_ago == 300 else Decimal("100"),
        )
    assert client.get("/health").json()["overdue_count"] == 3  # the worker is stopped

    worker_starts = catch_up(_factory(db_session), _LiveProvider())
    db_session.expire_all()

    assert worker_starts.scored == 3
    assert client.get("/health").json()["overdue_count"] == 0
