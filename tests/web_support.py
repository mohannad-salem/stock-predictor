"""Helpers for tests of the web pages: an app with a sample-backed calendar and a movable clock.

`WebHarness.now` is the time the pages think it is; move it to play the clock forward. Tests that
need `stand-in-1` call `ensure_stand_in`, because the `clean_tables` fixture truncates
`model_version` for the rest of the test session and nothing puts it back.
"""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from stock_predictor.db.session import get_session
from stock_predictor.db.tables import ModelAccuracy, ModelVersion, Prediction
from stock_predictor.prices.interface import CalendarUnavailable, MarketCalendar
from stock_predictor.web.app import create_app
from stock_predictor.web.pages import get_now, get_price_provider
from tests.fakes import FakePriceProvider

# Tuesday 3 December 2024, 14:20 ET (19:20 UTC), inside a regular session of the sample.
NOW = datetime(2024, 12, 3, 19, 20, tzinfo=UTC)

# The accuracy rows the migration registers for stand-in-1 (D-051).
STAND_IN_ACCURACY = [
    ("15m", 0.5103, 15031),
    ("1h", 0.5360, 13238),
    ("4h", 0.6326, 5836),
    ("1d", 0.6224, 14614),
    ("1w", 0.6611, 9974),
    ("1mo", 0.5, 0),
]


class SampleCalendarProvider(FakePriceProvider):
    """Like the fake, but a request that runs past the sample is trimmed to it, as the real cache
    covers 90 days ahead and the header asks for a few days."""

    def get_calendar(self, start: date, end: date) -> MarketCalendar | CalendarUnavailable:
        first, last = self._days[0].date, self._days[-1].date
        return super().get_calendar(max(start, first), min(end, last))


@dataclass
class WebHarness:
    client: TestClient
    provider: SampleCalendarProvider
    session: Session
    now: datetime = NOW


@pytest.fixture
def web(db_session: Session) -> Iterator[WebHarness]:
    provider = SampleCalendarProvider()
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_price_provider] = lambda: provider
    with TestClient(app, raise_server_exceptions=False) as client:
        harness = WebHarness(client, provider, db_session)
        app.dependency_overrides[get_now] = lambda: harness.now
        yield harness


def ensure_stand_in(session: Session) -> None:
    """Make sure stand-in-1 and its accuracy rows exist in this test's transaction."""
    if session.get(ModelVersion, "stand-in-1") is None:
        session.add(
            ModelVersion(
                id="stand-in-1", kind="stand-in", trained_at=NOW, accuracy_source="generated_sample"
            )
        )
        session.flush()
    for timeframe, accuracy, size in STAND_IN_ACCURACY:
        if session.get(ModelAccuracy, ("stand-in-1", timeframe)) is None:
            session.add(
                ModelAccuracy(
                    model_version_id="stand-in-1",
                    timeframe=timeframe,
                    accuracy=accuracy,
                    sample_size=size,
                )
            )
    session.flush()


def add_prediction(session: Session, **fields: Any) -> Prediction:
    """A pending prediction made at 14:12 ET with stand-in-1, 1h; override any field."""
    ensure_stand_in(session)
    created = NOW - timedelta(minutes=8)
    values: dict[str, Any] = {
        "ticker": "AAPL",
        "timeframe": "1h",
        "created_at": created,
        "end_time": created + timedelta(hours=1),
        "result_due_at": created + timedelta(hours=1, minutes=15),
        "direction": "up",
        "probability": 0.5,
        "model_version_id": "stand-in-1",
        "requester_ip_hash": "hash",
    }
    values.update(fields)
    prediction = Prediction(**values)
    session.add(prediction)
    session.flush()
    return prediction


def add_scored(session: Session, outcome: str, end_price: str, **fields: Any) -> Prediction:
    """A scored prediction: started at 231.40 (14:11 ET), ended at 15:12 ET."""
    created = NOW - timedelta(hours=1)
    return add_prediction(
        session,
        created_at=created,
        end_time=NOW - timedelta(minutes=5),
        result_due_at=NOW + timedelta(minutes=10),
        start_price=Decimal("231.40"),
        start_price_time=created - timedelta(minutes=1),
        status="scored",
        outcome=outcome,
        end_price=Decimal(end_price),
        end_price_time=NOW - timedelta(minutes=5),
        scored_at=NOW,
        **fields,
    )


def missing_id() -> str:
    return str(uuid.uuid4())
