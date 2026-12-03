"""Scoring: fill start prices and score due predictions (D-017, D-020, D-022, D-039).

Other modules use only these names: `run_pass` (one pass, used by the worker's loop), `catch_up`
(what the worker does on start) and `outcome_for` (the yes/no/no-change rule).
"""

from stock_predictor.scoring.core import PassResult, catch_up, outcome_for, run_pass

__all__ = ["PassResult", "catch_up", "outcome_for", "run_pass"]
