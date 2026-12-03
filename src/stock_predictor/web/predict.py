"""POST /predict: make one prediction (criteria 13, 14, 15; D-027, D-033, D-039).

Request: JSON `{"ticker": "AAPL", "timeframe": "1h"}`.

Success, 201, JSON the home page can show as it is (criteria 19 and 20):
    id, url, ticker, timeframe, direction ("up" or "down"), confidence_percent, result_due_at
    (UTC, ISO 8601), result_due_text ("15:27 ET today"), accuracy_percent (None when there is no
    test data yet, D-060), accuracy_from_sample, notice.

Failure, JSON `{"error": <code>, "message": <words to show as they are>}`; never raw error text:
    400 invalid_request      the body isn't a ticker and a timeframe
    422 invalid_stock        the ticker isn't in data/sp500.csv
    409 timeframe_not_allowed the timeframe isn't allowed right now; the picker should be rebuilt
    503 calendar_unavailable the market calendar can't answer: "try again" (criterion 9)
    503 prices_unavailable   prices couldn't be fetched for the model: try again
    429 busy                 over the per-IP or global limit

The prediction is saved with `start_price` and `start_price_time` empty; the worker fills them
(D-039). Only successful predictions count towards the limits.
"""

import logging
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from stock_predictor import model, timeframes
from stock_predictor.config import Settings, load_settings
from stock_predictor.db.session import get_session
from stock_predictor.db.tables import Prediction
from stock_predictor.prices.interface import (
    CalendarUnavailable,
    PriceDataUnavailable,
    PriceProvider,
)
from stock_predictor.web import display
from stock_predictor.web.client_ip import client_ip, hash_ip
from stock_predictor.web.pages import get_now, get_price_provider
from stock_predictor.web.prediction import company_names

log = logging.getLogger("stock_predictor.web")

router = APIRouter()

WINDOW = timedelta(hours=1)

# Held only for the final count and insert, so two Predicts can't both slip under a limit.
_LIMIT_LOCK_KEY = 6_102_027

REJECTED = "That timeframe isn't available any more. The choices have been updated."

# The design's server-error text; it has no separate wording for these cases.
SERVER_ERROR = "Couldn't reach Stock Predictor. Check your connection and press Predict again."

MESSAGES = {
    "invalid_request": SERVER_ERROR,
    # The design's one text for "the server rejected the stock or timeframe" (criterion 13).
    "invalid_stock": REJECTED,
    "timeframe_not_allowed": REJECTED,
    "calendar_unavailable": (
        "Can't check market hours right now, so no timeframe can be offered yet."
    ),
    "prices_unavailable": SERVER_ERROR,
    "busy": "Busy right now: too many predictions this hour. Try again later.",
}


class PredictRequest(BaseModel):
    ticker: str
    timeframe: str


def _error(code: str, status_code: int) -> JSONResponse:
    return JSONResponse({"error": code, "message": MESSAGES[code]}, status_code=status_code)


def _over_limit(session: Session, ip_hash: str, now: datetime, settings: Settings) -> bool:
    since = now - WINDOW
    overall = session.scalar(
        select(func.count()).select_from(Prediction).where(Prediction.created_at > since)
    )
    if (overall or 0) >= settings.rate_limit_global_per_hour:
        return True
    from_ip = session.scalar(
        select(func.count())
        .select_from(Prediction)
        .where(Prediction.requester_ip_hash == ip_hash, Prediction.created_at > since)
    )
    return (from_ip or 0) >= settings.rate_limit_per_ip_per_hour


def _body(prediction: Prediction, session: Session, now: datetime) -> dict[str, Any]:
    accuracy = display.tested_accuracy(session, prediction.model_version_id, prediction.timeframe)
    return {
        "id": str(prediction.id),
        "url": f"/p/{prediction.id}",
        "ticker": prediction.ticker,
        "timeframe": prediction.timeframe,
        "direction": prediction.direction,
        "confidence_percent": display.percent(prediction.probability),
        "result_due_at": prediction.result_due_at.isoformat(),
        "result_due_text": display.when_today(prediction.result_due_at, now),
        "accuracy_percent": accuracy.percent,
        "accuracy_from_sample": accuracy.from_sample,
        "notice": display.notice_text(prediction.timeframe, accuracy),
    }


@router.post("/predict")
async def predict(
    request: Request,
    session: Session = Depends(get_session),  # noqa: B008
    provider: PriceProvider = Depends(get_price_provider),  # noqa: B008
    now: datetime = Depends(get_now),  # noqa: B008
) -> JSONResponse:
    try:
        payload = PredictRequest.model_validate_json(await request.body())
    except ValidationError:
        return _error("invalid_request", 400)
    return await run_in_threadpool(_make_prediction, request, session, provider, now, payload)


def _make_prediction(
    request: Request,
    session: Session,
    provider: PriceProvider,
    now: datetime,
    payload: PredictRequest,
) -> JSONResponse:
    # Criterion 13: re-check criteria 10 to 12, whatever the page offered.
    if payload.ticker not in company_names():
        return _error("invalid_stock", 422)
    if not timeframes.is_timeframe(payload.timeframe):
        return _error("timeframe_not_allowed", 409)
    first, last = timeframes.calendar_range(now)
    calendar = provider.get_calendar(first, last)
    if isinstance(calendar, CalendarUnavailable):
        return _error("calendar_unavailable", 503)
    try:
        allowed = timeframes.is_allowed(payload.timeframe, now, calendar)
    except timeframes.CalendarDoesNotCover:
        return _error("calendar_unavailable", 503)
    if not allowed:
        return _error("timeframe_not_allowed", 409)

    # Criterion 15, first look: refuse early, without a lock, so a refused request makes no fetch.
    settings = load_settings()
    ip_hash = hash_ip(client_ip(request, settings.trust_forwarded_ip), settings.ip_hash_salt)
    over = _over_limit(session, ip_hash, now, settings)
    session.commit()  # release the connection before the slow part
    if over:
        return _error("busy", 429)

    # The model's only entry point (D-030, D-040): bars that ended 15+ minutes before `now`.
    # No transaction lock is held here: the fetch can wait on the Alpaca rate limiter.
    try:
        bars = model.bars_for_prediction(provider, payload.ticker, now)
    except PriceDataUnavailable:
        return _error("prices_unavailable", 503)
    timeframe = payload.timeframe
    output = model.predict(payload.ticker, timeframe, now, bars)

    # Count again under the lock and insert, so concurrent requests can't both slip under.
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LIMIT_LOCK_KEY})
    if _over_limit(session, ip_hash, now, settings):
        session.commit()  # nothing written; releases the lock
        return _error("busy", 429)

    # Criterion 14: saved with the start price empty; the worker fills it (D-039).
    prediction = Prediction(
        ticker=payload.ticker,
        timeframe=timeframe,
        created_at=now,
        end_time=timeframes.end_time(timeframe, now),  # type: ignore[arg-type]
        result_due_at=timeframes.result_due_at(timeframe, now),  # type: ignore[arg-type]
        direction=output.direction,
        probability=output.probability,
        model_version_id=output.model_version,
        requester_ip_hash=ip_hash,
    )
    session.add(prediction)
    session.commit()
    return JSONResponse(_body(prediction, session, now), status_code=201)
