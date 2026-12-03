"""The model module: the one place that turns prices into a prediction (D-011, D-030, D-040).

Everything else calls `predict` and `bars_for_prediction`. Milestone 2 swaps what is inside this
folder (the stand-in becomes a logistic regression) without changing these two names.
"""

from stock_predictor.model.inputs import (
    MODEL_INPUT_GAP,
    LookAheadError,
    bar_end,
    bars_for_prediction,
    check_no_look_ahead,
)
from stock_predictor.model.predict import (
    STAND_IN_VERSION,
    ModelOutput,
    predict,
)

__all__ = [
    "MODEL_INPUT_GAP",
    "STAND_IN_VERSION",
    "LookAheadError",
    "ModelOutput",
    "bar_end",
    "bars_for_prediction",
    "check_no_look_ahead",
    "predict",
]
