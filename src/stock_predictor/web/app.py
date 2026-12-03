"""The FastAPI app. Later threads add their routers to ROUTERS."""

from fastapi import APIRouter, FastAPI

from stock_predictor.web import health

# One router per module under web/. Register a new router by adding it to this list.
ROUTERS: list[APIRouter] = [
    health.router,
]


def create_app() -> FastAPI:
    app = FastAPI(title="Stock Predictor")
    for router in ROUTERS:
        app.include_router(router)
    return app


app = create_app()
