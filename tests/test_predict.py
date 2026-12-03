"""Criteria 13, 14 and 15: POST /predict re-checks the rules, saves the prediction with an empty
start price, and enforces the per-IP and global limits. The clock is moved, never waited for."""

# ruff: noqa: F811, F401
# (`web` is a fixture: imported to register it, then taken as an argument.)

import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from stock_predictor.db.tables import Prediction
from stock_predictor.prices.interface import PriceDataUnavailable
from stock_predictor.web.app import create_app
from stock_predictor.web.client_ip import hash_ip
from stock_predictor.web.pages import get_now, get_price_provider
from tests.web_support import (
    NOW,
    SampleCalendarProvider,
    WebHarness,
    add_prediction,
    ensure_stand_in,
    web,
)

FRIDAY_AFTER_CLOSE = datetime(2024, 12, 6, 22, 0, tzinfo=UTC)  # 17:00 ET, market closed


@pytest.fixture(autouse=True)
def _stand_in(web: WebHarness) -> None:
    ensure_stand_in(web.session)


def _post(web: WebHarness, ticker: str = "AAPL", timeframe: str = "1h", **kwargs: Any) -> Any:
    return web.client.post("/predict", json={"ticker": ticker, "timeframe": timeframe}, **kwargs)


def _count(web: WebHarness) -> int:
    return web.session.scalar(select(func.count()).select_from(Prediction)) or 0


# ---- criterion 14: what is saved, and what the caller gets ----


def test_saves_with_empty_start_price_and_the_times_from_timeframes(web: WebHarness) -> None:
    response = _post(web, "AAPL", "1h")
    assert response.status_code == 201
    row = web.session.get(Prediction, response.json()["id"])
    assert row is not None
    assert row.start_price is None and row.start_price_time is None
    assert row.created_at == NOW
    assert row.end_time == NOW + timedelta(hours=1)
    assert row.result_due_at == NOW + timedelta(hours=1, minutes=15)
    assert (row.status, row.outcome) == ("pending", None)
    assert (row.direction, row.probability, row.model_version_id) == ("up", 0.5, "stand-in-1")


def test_a_daily_prediction_ends_at_the_same_new_york_time_the_next_day(web: WebHarness) -> None:
    response = _post(web, "MSFT", "1d")
    assert response.status_code == 201
    row = web.session.get(Prediction, response.json()["id"])
    assert row is not None
    assert row.end_time == NOW + timedelta(days=1)  # no clock change in early December
    assert row.result_due_at == row.end_time + timedelta(minutes=15)


def test_the_response_has_what_the_home_page_shows(web: WebHarness) -> None:
    response = _post(web, "AAPL", "1h")
    body = response.json()
    assert body == {
        "id": body["id"],
        "url": f"/p/{body['id']}",
        "ticker": "AAPL",
        "timeframe": "1h",
        "direction": "up",
        "confidence_percent": 50,
        "result_due_at": "2024-12-03T20:35:00+00:00",
        "result_due_text": "15:35 ET today",
        "accuracy_percent": 54,
        "accuracy_from_sample": True,
        "notice": (
            "Experimental model, not financial advice. Tested accuracy for 1 hour: 54% "
            "(coin flip is 50%). Measured on test data, not real prices."
        ),
    }
    assert web.client.get(body["url"]).status_code == 200  # the link works


# ---- criterion 13: the server re-checks ----


def test_a_stock_not_in_the_list_is_rejected(web: WebHarness) -> None:
    response = _post(web, "ZZZZ", "1h")
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_stock"
    assert response.json()["message"] == (
        "That timeframe isn't available any more. The choices have been updated."
    )
    assert _count(web) == 0


@pytest.mark.parametrize("timeframe", ["2h", "", "1H", "15 minutes"])
def test_a_timeframe_that_is_not_one_of_the_six_is_rejected(
    web: WebHarness, timeframe: str
) -> None:
    response = _post(web, "AAPL", timeframe)
    assert response.status_code == 409
    assert response.json()["error"] == "timeframe_not_allowed"
    assert _count(web) == 0


def test_an_intraday_timeframe_that_would_end_after_the_close_is_rejected(web: WebHarness) -> None:
    # 14:20 ET: 1h ends 15:20 (fine), 4h would end 18:20, after the 16:00 close.
    assert _post(web, "AAPL", "1h").status_code == 201
    response = _post(web, "AAPL", "4h")
    assert response.status_code == 409
    assert response.json()["error"] == "timeframe_not_allowed"
    assert response.json()["message"] == (
        "That timeframe isn't available any more. The choices have been updated."
    )
    assert _count(web) == 1


def test_an_intraday_timeframe_is_rejected_when_the_market_is_closed(web: WebHarness) -> None:
    web.now = FRIDAY_AFTER_CLOSE
    response = _post(web, "AAPL", "15m")
    assert response.status_code == 409
    assert _count(web) == 0


def test_a_timeframe_that_ends_exactly_at_the_close_is_accepted(web: WebHarness) -> None:
    web.now = datetime(2024, 12, 3, 20, 0, tzinfo=UTC)  # 15:00 ET; 15:00 + 1h = 16:00 close
    assert _post(web, "AAPL", "1h").status_code == 201


# ---- criterion 9, as Predict meets it ----


def test_a_calendar_that_did_not_load_asks_to_try_again(web: WebHarness) -> None:
    web.provider.calendar_available = False
    response = _post(web, "AAPL", "1d")
    assert response.status_code == 503
    assert response.json()["error"] == "calendar_unavailable"
    assert "Can't check market hours right now" in response.json()["message"]
    assert _count(web) == 0


def test_a_calendar_that_does_not_reach_the_end_date_asks_to_try_again(web: WebHarness) -> None:
    # The sample calendar stops on 6 Dec, so a 1-month end can't be checked: never guess.
    response = _post(web, "AAPL", "1mo")
    assert response.status_code == 503
    assert response.json()["error"] == "calendar_unavailable"
    assert _count(web) == 0


# ---- the request itself ----


@pytest.mark.parametrize(
    "body", [b"", b"not json", b"{}", b'{"ticker": "AAPL"}', b'{"ticker": 1, "timeframe": "1h"}']
)
def test_a_malformed_body_is_a_clear_error(web: WebHarness, body: bytes) -> None:
    response = web.client.post("/predict", content=body)
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"
    assert _count(web) == 0


def test_prices_that_cannot_be_fetched_save_nothing(
    web: WebHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: Any, **kwargs: Any) -> Any:
        raise PriceDataUnavailable("no key")

    monkeypatch.setattr(web.provider, "get_bars", fail)
    response = _post(web)
    assert response.status_code == 503
    assert response.json()["error"] == "prices_unavailable"
    assert response.json()["message"] == (
        "Couldn't reach Stock Predictor. Check your connection and press Predict again."
    )
    assert _count(web) == 0


def test_the_model_only_gets_bars_that_ended_15_minutes_before_the_press(
    web: WebHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []
    real = web.provider.get_bars

    def spy(ticker: str, resolution: str, start: datetime, end: datetime) -> Any:
        seen.append(end)
        return real(ticker, resolution, start, end)  # type: ignore[arg-type]

    monkeypatch.setattr(web.provider, "get_bars", spy)
    assert _post(web).status_code == 201
    assert seen and all(end <= NOW - timedelta(minutes=15) for end in seen)


# ---- criterion 15: the limits ----


def test_over_the_per_ip_limit_says_busy(web: WebHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_PER_IP_PER_HOUR", "2")
    assert _post(web).status_code == 201
    assert _post(web).status_code == 201
    response = _post(web)
    assert response.status_code == 429
    assert response.json()["error"] == "busy"
    assert response.json()["message"] == (
        "Busy right now: too many predictions this hour. Try again later."
    )
    assert _count(web) == 2


def test_the_default_per_ip_limit_is_30(web: WebHarness) -> None:
    for _ in range(30):
        add_prediction(
            web.session,
            requester_ip_hash=hash_ip("testclient", "dev-only-salt"),
            created_at=NOW - timedelta(minutes=5),
        )
    assert _post(web).status_code == 429


def test_the_per_ip_limit_is_per_ip_and_only_trusts_the_header_when_told_to(
    web: WebHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RATE_LIMIT_PER_IP_PER_HOUR", "1")
    assert _post(web, headers={"X-Forwarded-For": "203.0.113.7"}).status_code == 201
    # TRUST_FORWARDED_IP is off: the header is ignored, so this is the same caller.
    assert _post(web, headers={"X-Forwarded-For": "203.0.113.8"}).status_code == 429
    monkeypatch.setenv("TRUST_FORWARDED_IP", "true")
    assert _post(web, headers={"X-Forwarded-For": "203.0.113.8"}).status_code == 201
    assert _post(web, headers={"X-Forwarded-For": "203.0.113.8"}).status_code == 429


def test_over_the_global_limit_says_busy_for_everyone(
    web: WebHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RATE_LIMIT_GLOBAL_PER_HOUR", "2")
    monkeypatch.setenv("TRUST_FORWARDED_IP", "true")
    assert _post(web, headers={"X-Forwarded-For": "203.0.113.1"}).status_code == 201
    assert _post(web, headers={"X-Forwarded-For": "203.0.113.2"}).status_code == 201
    response = _post(web, headers={"X-Forwarded-For": "203.0.113.3"})
    assert response.status_code == 429
    assert response.json()["error"] == "busy"


def test_predictions_older_than_an_hour_do_not_count(
    web: WebHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RATE_LIMIT_PER_IP_PER_HOUR", "1")
    assert _post(web, timeframe="1d").status_code == 201
    assert _post(web, timeframe="1d").status_code == 429
    web.now = NOW + timedelta(minutes=61)  # 15:21 ET, still in the session
    assert _post(web, timeframe="1d").status_code == 201


def test_a_refused_request_never_asks_for_prices(
    web: WebHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RATE_LIMIT_PER_IP_PER_HOUR", "1")
    assert _post(web).status_code == 201
    calls: list[Any] = []
    monkeypatch.setattr(web.provider, "get_bars", lambda *a, **k: calls.append(a) or [])
    assert _post(web).status_code == 429
    assert calls == []


def test_only_the_salted_hash_is_stored(web: WebHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRUST_FORWARDED_IP", "true")
    monkeypatch.setenv("IP_HASH_SALT", "salt-one")
    response = _post(web, headers={"X-Forwarded-For": "198.51.100.23"})
    row = web.session.get(Prediction, response.json()["id"])
    assert row is not None
    assert row.requester_ip_hash == hash_ip("198.51.100.23", "salt-one")
    assert "198.51.100.23" not in row.requester_ip_hash
    assert row.requester_ip_hash != hash_ip("198.51.100.23", "salt-two")
