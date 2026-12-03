"""The FastAPI app. Later threads add their routers to ROUTERS."""

import logging

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from stock_predictor.prices.interface import utc_now
from stock_predictor.web import health, home, predict, prediction
from stock_predictor.web.pages import STATIC_DIR, Page, get_price_provider

log = logging.getLogger("stock_predictor.web")

# One router per module under web/. Register a new router by adding it to this list.
ROUTERS: list[APIRouter] = [
    health.router,
    home.router,
    prediction.router,
    predict.router,
]


async def server_error(request: Request, exc: Exception) -> HTMLResponse:
    """HTTP 500 with the normal header and footer. Never shows raw error text (docs/design.md)."""
    log.error("Unhandled error on %s", request.url.path, exc_info=exc)
    try:
        provider = get_price_provider()
    except Exception:  # the error page must come up even when the provider can't be built
        provider = None
    return Page(request, provider, utc_now()).render(
        "error.html",
        status_code=500,
        code="500",
        heading="Something went wrong",
        message="Something went wrong on our side. Try reloading in a minute.",
        link_text="Go to the home page →",
    )


def create_app() -> FastAPI:
    app = FastAPI(title="Stock Predictor")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    for router in ROUTERS:
        app.include_router(router)
    app.add_exception_handler(Exception, server_error)
    return app


app = create_app()
