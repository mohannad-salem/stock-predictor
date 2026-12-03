"""GET /p/<id> and GET /p/<id>/status: one prediction's page (criterion 21, D-012, D-037, D-047).

Anyone with the link can open it. Opening it never adds it to the visitor's own list; only Predict
does that. The page is built on the server. While the prediction is pending it re-checks itself
every 60 seconds with htmx, through `/p/<id>/status`, which only reads our database (D-053).
"""

import functools
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from stock_predictor.db.session import get_session
from stock_predictor.db.tables import Prediction
from stock_predictor.prices import load_stock_list
from stock_predictor.web import display
from stock_predictor.web.pages import Page, get_page

router = APIRouter()

_OUTCOME_STATES = {"yes": "yes", "no": "no", "no_change": "nochange"}
_WORDS = {"yes": "Yes", "no": "No", "nochange": "No change"}


@functools.cache
def company_names() -> dict[str, str]:
    return {stock.ticker: stock.name for stock in load_stock_list()}


def _find(session: Session, prediction_id: str) -> Prediction | None:
    try:
        key = uuid.UUID(prediction_id)
    except ValueError:
        return None
    return session.get(Prediction, key)


def prediction_view(session: Session, prediction: Prediction, now: datetime) -> dict[str, Any]:
    """Everything the template shows, already worded. The state is one of pending, late, yes, no
    or nochange."""
    outcome = (
        _OUTCOME_STATES.get(prediction.outcome or "") if prediction.status == "scored" else None
    )
    if outcome is not None:
        state = outcome
    elif now > prediction.result_due_at:
        state = "late"
    else:
        state = "pending"
    accuracy = display.tested_accuracy(session, prediction.model_version_id, prediction.timeframe)
    started = prediction.start_price is not None and prediction.start_price_time is not None
    ended = prediction.end_price is not None and prediction.end_price_time is not None
    return {
        "id": str(prediction.id),
        "ticker": prediction.ticker,
        "company": company_names().get(prediction.ticker, ""),
        "timeframe": prediction.timeframe,
        "timeframe_name": display.timeframe_name(prediction.timeframe),
        "made": display.day_and_clock(prediction.created_at),
        "direction": prediction.direction,
        "confidence": display.percent(prediction.probability),
        "state": state,
        "pending": outcome is None,
        "word": _WORDS.get(state, ""),
        "due": display.when_today(prediction.result_due_at, now),
        "start_price": display.price(prediction.start_price)
        if started and prediction.start_price is not None
        else "",
        "start_time": display.when(prediction.start_price_time, now)
        if started and prediction.start_price_time is not None
        else "",
        "end_price": display.price(prediction.end_price)
        if ended and prediction.end_price is not None
        else "",
        "end_time": display.when(prediction.end_price_time, now)
        if ended and prediction.end_price_time is not None
        else "",
        "checked": display.day_and_clock(prediction.scored_at) if prediction.scored_at else "",
        "accuracy": accuracy.percent,
        "notice": display.notice_text(prediction.timeframe, accuracy),
    }


def not_found_page(page: Page) -> HTMLResponse:
    return page.render(
        "error.html",
        status_code=404,
        code="404",
        heading="No prediction at this link",
        message="Check the link, or make a new prediction.",
        link_text="Make a prediction →",
    )


@router.get("/p/{prediction_id}", response_class=HTMLResponse)
def prediction_page(
    prediction_id: str,
    page: Page = Depends(get_page),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> Response:
    prediction = _find(session, prediction_id)
    if prediction is None:
        return not_found_page(page)
    view = prediction_view(session, prediction, page.now)
    return page.render("prediction.html", v=view)


@router.get("/p/{prediction_id}/status", response_class=HTMLResponse)
def prediction_status(
    prediction_id: str,
    page: Page = Depends(get_page),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> Response:
    """The changing part of the page, for htmx (D-053). Only reads our database."""
    prediction = _find(session, prediction_id)
    if prediction is None:
        return Response(status_code=404)
    view = prediction_view(session, prediction, page.now)
    return page.render_fragment("_prediction_state.html", v=view)
