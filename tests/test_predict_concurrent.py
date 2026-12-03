"""Criterion 15 under concurrency: two Predicts at once can't both slip under a limit.

Its own file because it commits real rows (`clean_tables`), which can't share a test with the
rolled-back `web` fixture's open transaction.
"""

import threading
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from stock_predictor.web.app import create_app
from stock_predictor.web.pages import get_now, get_price_provider
from tests.web_support import NOW, SampleCalendarProvider, ensure_stand_in


def test_two_predicts_at_once_cannot_both_slip_under_the_limit(
    engine: Engine, clean_tables: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both requests pass the first look (0 predictions), then wait inside the price fetch until
    the other is there too; only the count under the lock keeps one of them out."""
    monkeypatch.setenv("RATE_LIMIT_PER_IP_PER_HOUR", "1")
    with Session(engine) as setup:
        ensure_stand_in(setup)
        setup.commit()
    provider = SampleCalendarProvider()
    real_get_bars = provider.get_bars
    both_fetching = threading.Barrier(2, timeout=20)

    def slow_get_bars(*args: Any, **kwargs: Any) -> Any:
        both_fetching.wait()
        return real_get_bars(*args, **kwargs)

    provider.get_bars = slow_get_bars  # type: ignore[method-assign]
    app = create_app()
    app.dependency_overrides[get_price_provider] = lambda: provider
    app.dependency_overrides[get_now] = lambda: NOW
    statuses: list[int] = []

    def press(client: TestClient) -> None:
        statuses.append(_post_to(client).status_code)

    with TestClient(app) as one, TestClient(app) as two:
        threads = [threading.Thread(target=press, args=(c,)) for c in (one, two)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
    with engine.begin() as connection:
        saved = connection.execute(text("SELECT count(*) FROM prediction")).scalar()
        # Leave nothing committed behind for the tests that count predictions.
        connection.execute(text("TRUNCATE prediction"))
    assert sorted(statuses) == [201, 429]
    assert saved == 1


def _post_to(client: TestClient) -> Any:
    return client.post("/predict", json={"ticker": "AAPL", "timeframe": "1d"})
