"""Wiring: source -> rate limiter -> cache. One place builds the real thing."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from stock_predictor.config import load_settings
from stock_predictor.db.session import get_engine
from stock_predictor.prices.alpaca_source import build_source
from stock_predictor.prices.cache import CachedPriceProvider
from stock_predictor.prices.interface import Clock, MarketDataSource, SessionFactory, utc_now
from stock_predictor.prices.ratelimit import RateLimitedSource, RateLimiter


def _session_factory() -> SessionFactory:
    engine = get_engine()
    return lambda: Session(engine)


@dataclass(frozen=True)
class PriceTools:
    """The real provider, plus the pieces the worker also uses directly for its startup calls."""

    provider: CachedPriceProvider
    source: MarketDataSource
    session_factory: SessionFactory
    clock: Clock = utc_now


def build_price_tools() -> PriceTools:
    sessions = _session_factory()
    source = RateLimitedSource(build_source(load_settings()), RateLimiter(sessions))
    return PriceTools(CachedPriceProvider(sessions, source), source, sessions)


def build_price_provider() -> CachedPriceProvider:
    """The provider for the web app: cache plus (rate-limited) Alpaca for missing bars."""
    return build_price_tools().provider
