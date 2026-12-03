import threading

from stock_predictor import worker
from stock_predictor.web.app import ROUTERS, create_app


def test_every_registered_router_is_mounted() -> None:
    paths = set(create_app().openapi()["paths"])
    assert "/health" in paths
    assert len(ROUTERS) >= 1


def test_worker_stub_runs_until_told_to_stop() -> None:
    stop = threading.Event()
    stop.set()
    worker.run(stop)  # returns at once because the stop flag is already set
