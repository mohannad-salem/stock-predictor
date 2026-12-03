"""The model's single entry point (D-030, D-040) and the milestone 1 stand-in (D-036)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from stock_predictor.model.inputs import check_no_look_ahead
from stock_predictor.prices.interface import Bar

Direction = Literal["up", "down"]

STAND_IN_VERSION = "stand-in-1"
TIMEFRAMES = ("15m", "1h", "4h", "1d", "1w", "1mo")


@dataclass(frozen=True)
class ModelOutput:
    direction: Direction
    probability: float  # the model's confidence in `direction`
    model_version: str


def predict(ticker: str, timeframe: str, start_time: datetime, bars: Sequence[Bar]) -> ModelOutput:
    """Predict the direction of `ticker` over `timeframe` from `start_time`.

    `bars` must be full-market bars that ended at least 15 minutes before `start_time`; anything
    else raises LookAheadError (D-040). The stand-in ignores the prices and always says up at 0.50.
    """
    if timeframe not in TIMEFRAMES:
        raise ValueError(f"unknown timeframe {timeframe!r}")
    check_no_look_ahead(bars, start_time)
    return ModelOutput("up", 0.50, STAND_IN_VERSION)
