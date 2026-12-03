"""Engine and session helpers. The engine is built on first use, so importing is free."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from stock_predictor.config import load_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(load_settings().database_url, pool_pre_ping=True)


def get_session() -> Iterator[Session]:
    """A session for one unit of work (also used as a FastAPI dependency)."""
    with Session(get_engine()) as session:
        yield session
