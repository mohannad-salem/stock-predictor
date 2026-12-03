"""Shared fixtures. Tests run against a real PostgreSQL and never need an Alpaca key (D-023).

Settings default to .env.example, so a bare `uv run pytest` works once the database is up
(`docker compose up -d db`). Variables already in the environment win.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parent.parent


def _load_env_example() -> None:
    for line in (ROOT / ".env.example").read_text().splitlines():
        if line.strip() and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key, value)
    # Tests never talk to Alpaca, whatever the developer's shell has set (D-023).
    os.environ["ALPACA_API_KEY_ID"] = ""
    os.environ["ALPACA_API_SECRET_KEY"] = ""


_load_env_example()

from stock_predictor.db.session import get_session  # noqa: E402
from stock_predictor.db.tables import Base  # noqa: E402
from stock_predictor.web.app import create_app  # noqa: E402


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    """An engine on a database migrated to head."""
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(config, "head")
    engine = create_engine(os.environ["DATABASE_URL"])
    yield engine
    engine.dispose()


@pytest.fixture
def clean_tables(engine: Engine) -> None:
    """Empty every table. For tests that must commit (for example concurrent scoring passes)."""
    names = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture
def db_session(engine: Engine) -> Iterator[Session]:
    """A session whose changes, commits included, are rolled back after the test."""
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    """The web app, using the test's rolled-back session."""
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as test_client:
        yield test_client
