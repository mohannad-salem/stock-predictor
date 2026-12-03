"""Which bars the model may see (D-040): only full-market bars that ended at least 15 minutes
before the prediction's start time. The same gap is used in live predictions and in training."""

from collections.abc import Sequence
from datetime import datetime, timedelta

from stock_predictor.prices.interface import BAR_DELAY, DAY, Bar, PriceProvider

MODEL_INPUT_GAP = BAR_DELAY  # 15 minutes (D-010, D-040)
DEFAULT_LOOKBACK = timedelta(days=30)


class LookAheadError(ValueError):
    """The model was handed a bar that ended too close to (or after) the start time."""


def bar_end(bar: Bar) -> datetime:
    """When the bar ends: one minute after a minute bar starts, 24 hours after a day bar starts."""
    return bar.bar_start + (timedelta(days=1) if bar.resolution == DAY else timedelta(minutes=1))


def check_no_look_ahead(bars: Sequence[Bar], start_time: datetime) -> None:
    """Raise LookAheadError unless every bar ended at least 15 minutes before `start_time`."""
    if start_time.tzinfo is None:
        raise ValueError("start_time must be timezone-aware")
    latest_allowed = start_time - MODEL_INPUT_GAP
    for bar in bars:
        if bar_end(bar) > latest_allowed:
            raise LookAheadError(
                f"{bar.ticker} {bar.resolution} bar starting {bar.bar_start.isoformat()} ends "
                f"at {bar_end(bar).isoformat()}, after {latest_allowed.isoformat()} "
                f"(15 minutes before the start time)"
            )


def bars_for_prediction(
    provider: PriceProvider,
    ticker: str,
    start_time: datetime,
    lookback: timedelta = DEFAULT_LOOKBACK,
) -> list[Bar]:
    """The minute bars a prediction starting at `start_time` may use, oldest first.

    Only bars that ended at or before `start_time` minus 15 minutes are kept, even when the
    provider could return more (for example when scoring or catching up later).
    """
    latest_allowed = start_time - MODEL_INPUT_GAP
    fetched = provider.get_bars(ticker, "1m", start_time - lookback, latest_allowed)
    bars = [bar for bar in fetched if bar_end(bar) <= latest_allowed]
    check_no_look_ahead(bars, start_time)
    return bars
