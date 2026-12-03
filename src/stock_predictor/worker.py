"""The worker process.

It runs the startup checks, catches up on predictions left unscored while it was stopped, then
loops: refresh the calendar when due, fill start prices and score what is due (D-017, D-029,
D-039, D-052).
"""

import logging
import signal
import threading

from stock_predictor.prices import build_price_tools
from stock_predictor.prices.factory import PriceTools
from stock_predictor.prices.market_calendar import refresh_calendar
from stock_predictor.prices.stocks import check_stock_list
from stock_predictor.scoring import catch_up, run_pass

log = logging.getLogger("stock_predictor.worker")

HEARTBEAT_SECONDS = 60


def refresh_market_calendar(tools: PriceTools) -> None:
    """Refresh the calendar if it is more than a day old. A failure is logged, never raised."""
    try:
        refresh_calendar(tools.session_factory, tools.source, tools.clock)
    except Exception:
        log.exception("Market calendar refresh crashed; will try again later")


def run_startup_checks(tools: PriceTools) -> None:
    """Only the worker does these (D-052). Neither can stop the worker from starting."""
    try:
        check_stock_list(tools.source)
    except Exception:
        log.exception("Stock list check crashed; carrying on")
    refresh_market_calendar(tools)


def score_pending(tools: PriceTools, *, starting: bool = False) -> None:
    """Fill start prices and score what is due. A failure is logged, never raised: the worker
    must keep running and try again on the next beat."""
    try:
        (catch_up if starting else run_pass)(tools.session_factory, tools.provider, tools.clock)
    except Exception:
        log.exception("Scoring pass crashed; will try again later")


def run(stop: threading.Event, tools: PriceTools | None = None) -> None:
    log.info("worker started")
    tools = tools or build_price_tools()
    run_startup_checks(tools)
    score_pending(tools, starting=True)
    while not stop.wait(HEARTBEAT_SECONDS):
        log.info("worker alive")
        refresh_market_calendar(tools)
        score_pending(tools)
    log.info("worker stopped")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    run(stop)


if __name__ == "__main__":
    main()
