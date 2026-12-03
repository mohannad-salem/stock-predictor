"""The home page `/` and what it asks the server for (criteria 9, 10, 11, 12, 19, 22).

- `GET /`: the whole page. The timeframe picker is built here, on the server, from
  `timeframes.allowed_timeframes`, so the page never offers what Predict would reject.
- `GET /picker`: the picker alone, for htmx. Used by "Try again" (criterion 9) and after Predict
  says the choices changed. It also refreshes the header's market readout.
- `GET /predictions/status?ids=a,b,c`: one read-only request for "Your predictions" (D-047, D-053).
  It returns one `<li>` per ID, in the order asked, for at most 50 IDs. It only reads our database,
  never calls Alpaca, and is not counted towards the Predict limit. An ID the server doesn't know
  (or that isn't an ID at all) comes back as a "Not found" row marked `data-missing` (D-049), and
  the page then drops it from browser storage.

The stock chooser filters in the browser from the list embedded in the page, which is
`data/sp500.csv` and nothing else (criterion 10). The browser keeps the newest 50 IDs (D-048).
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from stock_predictor import timeframes
from stock_predictor.db.session import get_session
from stock_predictor.db.tables import Prediction
from stock_predictor.prices import load_stock_list
from stock_predictor.prices.interface import CalendarUnavailable, MarketCalendar, PriceProvider
from stock_predictor.web import display
from stock_predictor.web.pages import Page, get_page
from stock_predictor.web.predict import SERVER_ERROR
from stock_predictor.web.prediction import company_names

log = logging.getLogger("stock_predictor.web")

router = APIRouter()

# D-048: the most IDs the browser keeps, and so the most one status request answers.
MAX_SAVED = 50
POLL_SECONDS = 60

_OUTCOME_STATES = {"yes": "yes", "no": "no", "no_change": "nochange"}
_WORDS = {"pending": "Pending", "yes": "Yes", "no": "No", "nochange": "No change"}

CLOSED_HINT = (
    "15 minutes, 1 hour and 4 hours are offered only while the market is open, "
    "and only if they'd end by the close."
)
SAME_CLOSE_HINT = "1 day isn't offered right now: it would start and end on the same closing price."


@dataclass(frozen=True)
class Key:
    code: str
    name: str


@dataclass(frozen=True)
class Picker:
    unavailable: bool  # the calendar can't answer: no keys at all (criterion 9)
    keys: tuple[Key, ...]
    hint: str


def _join(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _hint(now: datetime, calendar: MarketCalendar) -> str:
    """One line saying why some keys are hidden (D-043). Empty when nothing is hidden."""
    reasons = {t: timeframes.unavailable_reason(t, now, calendar) for t in timeframes.TIMEFRAMES}
    parts: list[str] = []
    if any(reason == "market_closed" for reason in reasons.values()):
        parts.append(CLOSED_HINT)
    else:
        late = [
            display.timeframe_name(t)
            for t, reason in reasons.items()
            if reason == "ends_after_close"
        ]
        session = calendar.session_at(now)
        if late and session is not None:
            close = display.clock(session.close_time)
            if len(late) == 1:
                parts.append(
                    f"{late[0]} isn't offered right now: it would end after today's {close} close."
                )
            else:
                parts.append(
                    f"{_join(late)} aren't offered right now: "
                    f"they would end after today's {close} close."
                )
    if reasons["1d"] == "same_close":
        parts.append(SAME_CLOSE_HINT)
    return " ".join(parts)


def build_picker(provider: PriceProvider | None, now: datetime) -> Picker:
    """The keys to offer at `now`. If the calendar can't answer, none (criterion 9): never guess."""
    unavailable = Picker(True, (), "")
    if provider is None:
        return unavailable
    try:
        first, last = timeframes.calendar_range(now)
        calendar = provider.get_calendar(first, last)
        if isinstance(calendar, CalendarUnavailable):
            return unavailable
        allowed = timeframes.allowed_timeframes(now, calendar)
        keys = tuple(Key(t, display.timeframe_name(t)) for t in allowed)
        return Picker(False, keys, _hint(now, calendar))
    except timeframes.CalendarDoesNotCover:
        return unavailable
    except Exception:  # the home page must come up even when the calendar can't be read
        log.exception("Could not build the timeframe picker.")
        return unavailable


@router.get("/", response_class=HTMLResponse)
def home(page: Page = Depends(get_page)) -> HTMLResponse:  # noqa: B008
    stocks = [[stock.ticker, stock.name] for stock in load_stock_list()]
    config = {
        "stocks": stocks,
        "timeframeNames": display.TIMEFRAME_NAMES,
        "serverError": SERVER_ERROR,
        "maxSaved": MAX_SAVED,
        "pollSeconds": POLL_SECONDS,
    }
    return page.render("home.html", picker=build_picker(page.provider, page.now), config=config)


@router.get("/picker", response_class=HTMLResponse)
def picker(page: Page = Depends(get_page)) -> HTMLResponse:  # noqa: B008
    return page.render_fragment(
        "_picker.html", picker=build_picker(page.provider, page.now), market=page.market(), oob=True
    )


def _row(prediction: Prediction | None, saved_id: str, now: datetime) -> dict[str, object]:
    if prediction is None:
        return {"id": saved_id, "missing": True}
    outcome = (
        _OUTCOME_STATES.get(prediction.outcome or "") if prediction.status == "scored" else None
    )
    state = outcome or "pending"
    sub = ""
    if state == "pending":
        sub = f"result ~{display.when_today(prediction.result_due_at, now)}"
    elif prediction.start_price is not None and prediction.end_price is not None:
        sub = f"{display.price(prediction.start_price)} → {display.price(prediction.end_price)}"
    return {
        "id": str(prediction.id),
        "missing": False,
        "ticker": prediction.ticker,
        "company": company_names().get(prediction.ticker, ""),
        "timeframe": prediction.timeframe,
        "direction": prediction.direction.upper(),
        "confidence": display.percent(prediction.probability),
        "made": display.day_and_clock(prediction.created_at),
        "state": state,
        "word": _WORDS[state],
        "sub": sub,
    }


def prediction_rows(
    session: Session, saved_ids: list[str], now: datetime
) -> list[dict[str, object]]:
    """One row per saved ID, in the order given, at most MAX_SAVED, without repeats."""
    unique = list(dict.fromkeys(saved_ids))[:MAX_SAVED]
    keys: dict[str, uuid.UUID] = {}
    for saved in unique:
        try:
            keys[saved] = uuid.UUID(saved)
        except ValueError:
            continue
    found = {
        str(p.id): p
        for p in session.scalars(select(Prediction).where(Prediction.id.in_(keys.values())))
    }
    return [_row(found.get(str(keys[s])) if s in keys else None, s, now) for s in unique]


@router.get("/predictions/status", response_class=HTMLResponse)
def predictions_status(
    ids: str = Query(default=""),
    page: Page = Depends(get_page),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> HTMLResponse:
    saved = [part.strip() for part in ids.split(",") if part.strip()]
    rows = prediction_rows(session, saved, page.now)
    return page.render_fragment("_prediction_rows.html", rows=rows)
