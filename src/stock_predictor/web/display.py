"""How things are written on the pages: times in ET (D-034), prices, percentages, the notice.

Shared by every page (prediction page now, home page later). Pure functions, no database.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from stock_predictor.db.tables import ModelAccuracy, ModelVersion
from stock_predictor.prices.interface import NEW_YORK

TIMEFRAME_NAMES = {
    "15m": "15 minutes",
    "1h": "1 hour",
    "4h": "4 hours",
    "1d": "1 day",
    "1w": "1 week",
    "1mo": "1 month",
}


def timeframe_name(timeframe: str) -> str:
    return TIMEFRAME_NAMES.get(timeframe, timeframe)


def percent(value: float) -> int:
    """A 0 to 1 probability or accuracy as a whole percent, rounding half up (0.5 is 50)."""
    return int(value * 100 + 0.5)


def _et(moment: datetime) -> datetime:
    return moment.astimezone(NEW_YORK)


def clock(moment: datetime) -> str:
    """For example "15:27 ET"."""
    return f"{_et(moment):%H:%M} ET"


def day(moment: datetime) -> str:
    """For example "Thu 3 Dec"."""
    local = _et(moment)
    return f"{local:%a} {local.day} {local:%b}"


def day_and_clock(moment: datetime) -> str:
    """For example "Thu 3 Dec, 14:12 ET"."""
    return f"{day(moment)}, {clock(moment)}"


def now_text(now: datetime) -> str:
    """The header's Now value, for example "Thu 3 Dec · 14:20 ET"."""
    return f"{day(now)} · {clock(now)}"


def when(moment: datetime, now: datetime) -> str:
    """The clock time alone when it is today in New York, else with the day."""
    if _et(moment).date() == _et(now).date():
        return clock(moment)
    return day_and_clock(moment)


def when_today(moment: datetime, now: datetime) -> str:
    """Like `when`, but says "today": "15:27 ET today" or "Fri 4 Dec, 15:27 ET"."""
    if _et(moment).date() == _et(now).date():
        return f"{clock(moment)} today"
    return day_and_clock(moment)


def price(value: Decimal) -> str:
    """A price as stored, with at least 2 decimals: $231.40, $1,234.5678."""
    exact = value.normalize()
    if exact.as_tuple().exponent > -2:  # type: ignore[operator]
        exact = exact.quantize(Decimal("0.01"))
    return f"${exact:,f}"


@dataclass(frozen=True)
class TestedAccuracy:
    """A model version's tested accuracy for one timeframe (D-019, D-031, D-060).

    `percent` is None when there is no usable test data: the row has sample size 0 (its stored
    accuracy value is ignored and never shown) or there is no row at all.
    """

    __test__ = False  # not a pytest class, despite the name

    percent: int | None
    from_sample: bool  # the accuracy was measured on the generated sample


def tested_accuracy(session: Session, model_version_id: str, timeframe: str) -> TestedAccuracy:
    """Looked up by model version and timeframe."""
    row = session.get(ModelAccuracy, (model_version_id, timeframe))
    if row is None or row.sample_size == 0:
        return TestedAccuracy(None, False)
    source = session.scalar(
        select(ModelVersion.accuracy_source).where(ModelVersion.id == model_version_id)
    )
    return TestedAccuracy(percent(row.accuracy), source == "generated_sample")


def notice_text(timeframe: str, accuracy: TestedAccuracy) -> str:
    """The notice shown with every prediction and result (criteria 20 and 20b)."""
    head = "Experimental model, not financial advice."
    name = timeframe_name(timeframe)
    if accuracy.percent is None:
        return f"{head} Tested accuracy for {name}: no test data yet (coin flip is 50%)."
    text = f"{head} Tested accuracy for {name}: {accuracy.percent}% (coin flip is 50%)."
    if accuracy.from_sample:
        text += " Measured on test data, not real prices."
    return text
