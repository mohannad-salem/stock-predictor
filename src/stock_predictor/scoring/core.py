"""The plain scoring functions. No web code, no Alpaca client: prices come in through a
`PriceProvider` and the database through a session factory.

Rules:
- Start price (D-021, D-039): the close of the last full 1-minute bar before Predict was pressed
  (or the last close if the market was closed). Filled in once that bar is 15 minutes old.
- End price (D-010, D-020): the close of the last full 1-minute bar at or before `end_time`.
  Scored only once `result_due_at` (end time + 15 minutes) has passed.
- Outcome (D-009, D-022): yes, no, or no_change when the two prices are equal.
- A row is worked on only while its row lock is held (`FOR UPDATE SKIP LOCKED`), and its status is
  checked again under that lock, so two passes can never score the same prediction (D-017).

Everything is judged from the stored times and historical bars, never from the clock's idea of
"the latest price", so catching up after downtime gives the same answer as scoring on time.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from stock_predictor.db.tables import Prediction
from stock_predictor.prices import PriceDataUnavailable, PriceProvider
from stock_predictor.prices.interface import (
    BAR_DELAY,
    Bar,
    Clock,
    SessionFactory,
    minute_floor,
    utc_now,
)

log = logging.getLogger("stock_predictor.scoring")

BAR_LENGTH = timedelta(minutes=1)
# How far back to look for the last bar before a moment. The market can be shut for a long
# weekend plus a holiday, so widen the search in steps instead of always asking for a lot.
LOOKBACK_STEPS = (timedelta(days=1), timedelta(days=5), timedelta(days=12))


@dataclass(frozen=True)
class PassResult:
    """What one pass did."""

    filled: int = 0
    scored: int = 0
    skipped: int = 0  # due, but prices weren't available yet (or the row was busy); retried later


def outcome_for(direction: str, start_price: Decimal, end_price: Decimal) -> str:
    """ "yes" if the end price is on the predicted side of the start price, "no" if on the other
    side, "no_change" if equal (left out of accuracy, D-022)."""
    if end_price == start_price:
        return "no_change"
    went_up = end_price > start_price
    return "yes" if went_up == (direction == "up") else "no"


def last_full_bar_before(provider: PriceProvider, ticker: str, moment: datetime) -> Bar | None:
    """The last 1-minute bar that had finished by `moment`, or None if none was found.

    Raises PriceDataUnavailable when prices can't be fetched. Only call this once `moment` is at
    least 15 minutes old, or the answer could be an older bar than the real last one.
    """
    for lookback in LOOKBACK_STEPS:
        bars = provider.get_bars(ticker, "1m", moment - lookback, moment)
        full = [bar for bar in bars if bar.bar_start + BAR_LENGTH <= moment]
        if full:
            return max(full, key=lambda bar: bar.bar_start)
    return None


def _start_ready(prediction: Prediction, now: datetime) -> bool:
    """The start bar ended at the minute the button was pressed; it is final 15 minutes later."""
    return now >= minute_floor(prediction.created_at) + BAR_DELAY


def _fill_start(provider: PriceProvider, prediction: Prediction, now: datetime) -> bool:
    if prediction.start_price is not None or not _start_ready(prediction, now):
        return False
    bar = last_full_bar_before(provider, prediction.ticker, prediction.created_at)
    if bar is None:
        log.warning("No start bar found for prediction %s (%s)", prediction.id, prediction.ticker)
        return False
    prediction.start_price = bar.close
    prediction.start_price_time = bar.bar_start + BAR_LENGTH
    return True


def _score(provider: PriceProvider, prediction: Prediction, now: datetime) -> bool:
    if now < prediction.result_due_at:
        return False
    if prediction.start_price is None:
        _fill_start(provider, prediction, now)
        if prediction.start_price is None:
            return False
    bar = last_full_bar_before(provider, prediction.ticker, prediction.end_time)
    if bar is None:
        log.warning("No end bar found for prediction %s (%s)", prediction.id, prediction.ticker)
        return False
    prediction.end_price = bar.close
    prediction.end_price_time = bar.bar_start + BAR_LENGTH
    prediction.outcome = outcome_for(prediction.direction, prediction.start_price, bar.close)
    prediction.status = "scored"
    prediction.scored_at = now
    return True


def _locked(session: Session, prediction_id: object) -> Prediction | None:
    """The prediction, row-locked, if it is still pending and nobody else holds it."""
    return session.scalars(
        select(Prediction)
        .where(Prediction.id == prediction_id, Prediction.status == "pending")
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).first()


def _work_on(
    session_factory: SessionFactory,
    prediction_id: object,
    step: str,
    work: Callable[[Prediction], bool],
) -> bool | None:
    """Run `work` on one locked row in its own transaction. True: changed. False: nothing to do
    yet. None: the row was busy, already scored, or prices failed (logged)."""
    with session_factory() as session:
        try:
            prediction = _locked(session, prediction_id)
            if prediction is None:
                session.rollback()
                return None
            changed = work(prediction)
            session.commit()
            return changed
        except PriceDataUnavailable as error:
            session.rollback()
            log.warning("Prices unavailable while %s prediction %s: %s", step, prediction_id, error)
            return None


def run_pass(
    session_factory: SessionFactory, provider: PriceProvider, clock: Clock = utc_now
) -> PassResult:
    """Fill start prices that are ready, then score every prediction that is due (D-039)."""
    now = clock()
    filled = scored = skipped = 0

    with session_factory() as session:
        missing = list(
            session.scalars(
                select(Prediction.id)
                .where(Prediction.status == "pending", Prediction.start_price.is_(None))
                .order_by(Prediction.created_at)
            )
        )
    for prediction_id in missing:
        if _work_on(
            session_factory, prediction_id, "filling", lambda p: _fill_start(provider, p, now)
        ):
            filled += 1

    with session_factory() as session:
        due = list(
            session.scalars(
                select(Prediction.id)
                .where(Prediction.status == "pending", Prediction.result_due_at <= now)
                .order_by(Prediction.result_due_at)
            )
        )
    for prediction_id in due:
        if _work_on(session_factory, prediction_id, "scoring", lambda p: _score(provider, p, now)):
            scored += 1
        else:
            skipped += 1

    if filled or scored or skipped:
        log.info(
            "scoring pass: %d start prices filled, %d scored, %d waiting", filled, scored, skipped
        )
    return PassResult(filled, scored, skipped)


def catch_up(
    session_factory: SessionFactory, provider: PriceProvider, clock: Clock = utc_now
) -> PassResult:
    """What the worker does when it starts (D-029, criterion 26): fill missing start prices first,
    then score everything overdue from historical prices. This is one pass; a pass already does
    its two steps in that order, so the loop and the catch-up can't disagree."""
    return run_pass(session_factory, provider, clock)
