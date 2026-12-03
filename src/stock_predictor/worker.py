"""The worker process. Stub for the scaffold: a long-running loop that does nothing yet.

Later threads replace it with the startup checks, catch-up and the scoring loop (D-052).
"""

import logging
import signal
import threading

log = logging.getLogger("stock_predictor.worker")

HEARTBEAT_SECONDS = 60


def run(stop: threading.Event) -> None:
    log.info("worker started (stub: nothing to do yet)")
    while not stop.wait(HEARTBEAT_SECONDS):
        log.info("worker alive")
    log.info("worker stopped")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    run(stop)


if __name__ == "__main__":
    main()
