"""What every page needs: the templates, the shared header and footer, and the page renderer.

A route asks for `page: Page = Depends(get_page)` and calls `page.render("x.html", ...)`. The
renderer adds the header's market readout and the footer's link, so home (T9), Predict (T6) and
prediction pages all share one base layout. Tests replace `get_price_provider` and `get_now`.
"""

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from stock_predictor.prices import build_price_provider
from stock_predictor.prices.interface import PriceProvider, utc_now
from stock_predictor.web import display
from stock_predictor.web.market import MarketReadout, market_readout, unknown_readout

PACKAGE_DIR = Path(__file__).resolve().parents[1]
TEMPLATES_DIR = PACKAGE_DIR / "templates"
STATIC_DIR = PACKAGE_DIR / "static"
GITHUB_URL = "https://github.com/mohannad-salem/stock-predictor"

templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.globals["github_url"] = GITHUB_URL


@lru_cache(maxsize=1)
def get_price_provider() -> PriceProvider:
    """The price provider for the web app; only its cached calendar is read for pages."""
    return build_price_provider()


def get_now() -> datetime:
    return utc_now()


class Page:
    """Renders a template inside the base layout, with the header's market readout."""

    def __init__(self, request: Request, provider: PriceProvider | None, now: datetime) -> None:
        self.request = request
        self.provider = provider
        self.now = now

    def market(self) -> MarketReadout:
        if self.provider is None:
            return unknown_readout(self.now)
        return market_readout(self.provider, self.now)

    def render(self, name: str, status_code: int = 200, **context: Any) -> HTMLResponse:
        context.setdefault("market", self.market())
        context.setdefault("d", display)
        return templates.TemplateResponse(self.request, name, context, status_code=status_code)

    def render_fragment(self, name: str, status_code: int = 200, **context: Any) -> HTMLResponse:
        """A partial for htmx to swap in: no header or footer, no calendar read."""
        context.setdefault("d", display)
        return templates.TemplateResponse(self.request, name, context, status_code=status_code)


def get_page(
    request: Request,
    provider: PriceProvider = Depends(get_price_provider),  # noqa: B008
    now: datetime = Depends(get_now),  # noqa: B008
) -> Page:
    return Page(request, provider, now)
