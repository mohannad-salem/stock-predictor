"""Criterion 17 and D-051: `stand-in-1` is registered by a migration, with its accuracy per
timeframe, and the stored numbers are the ones the generated sample gives."""

import importlib.util
import os
from datetime import UTC, datetime
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests.conftest import ROOT
from tests.sample_accuracy import TIMEFRAMES, end_time, measure_stand_in

MIGRATION = ROOT / "migrations" / "versions" / "0002_register_stand_in_1.py"


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("register_stand_in", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_numbers_match_the_generated_sample() -> None:  # D-051
    stored = {t: (a, n) for t, a, n in _migration().ACCURACY}
    measured = {t: (round(m.accuracy, 4), m.sample_size) for t, m in measure_stand_in().items()}
    assert stored == measured


@pytest.fixture
def fresh_database() -> Iterator[str]:
    """A new empty database, so other tests emptying tables can't hide the migration's rows."""
    url = make_url(os.environ["DATABASE_URL"])
    name = "stock_registration_test"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {name}"))
        connection.execute(text(f"CREATE DATABASE {name}"))
    try:
        yield url.set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        admin.dispose()


def test_alembic_upgrade_registers_stand_in_1(
    fresh_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:  # criterion 17
    monkeypatch.setenv("DATABASE_URL", fresh_database)
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(Path(ROOT) / "migrations"))
    command.upgrade(config, "head")
    engine = create_engine(fresh_database)
    with engine.connect() as connection:
        version = connection.execute(
            text("SELECT id, kind, accuracy_source, model_data FROM model_version")
        ).all()
        rows = connection.execute(
            text(
                "SELECT timeframe, accuracy, sample_size FROM model_accuracy "
                "WHERE model_version_id = 'stand-in-1'"
            )
        ).all()
    engine.dispose()
    assert version == [("stand-in-1", "stand-in", "generated_sample", None)]
    assert sorted(r[0] for r in rows) == sorted(TIMEFRAMES)
    measured = measure_stand_in()
    for timeframe, accuracy, sample_size in rows:
        assert accuracy == pytest.approx(round(measured[timeframe].accuracy, 4))
        assert sample_size == measured[timeframe].sample_size


def test_measurement_ends_1d_and_1w_at_the_same_new_york_clock_time() -> None:  # D-058, D-059
    # Saturday 12:00 ET before the March 2025 change: a 1d ends Sunday 12:00 EDT (23 hours later).
    march = datetime(2025, 3, 8, 17, 0, tzinfo=UTC)
    assert end_time("1d", march) == datetime(2025, 3, 9, 16, 0, tzinfo=UTC)
    # Saturday 12:00 ET before the November 2025 change: ends Sunday 12:00 EST (25 hours later).
    november = datetime(2025, 11, 1, 16, 0, tzinfo=UTC)
    assert end_time("1d", november) == datetime(2025, 11, 2, 17, 0, tzinfo=UTC)
    # A 1w across the March change keeps 12:00 ET.
    assert end_time("1w", march) == datetime(2025, 3, 15, 16, 0, tzinfo=UTC)
    # A clock time that doesn't exist moves forward: Saturday 02:30 ET -> Sunday 03:30 EDT.
    missing = datetime(2025, 3, 8, 7, 30, tzinfo=UTC)
    assert end_time("1d", missing) == datetime(2025, 3, 9, 7, 30, tzinfo=UTC)
    # A time that happens twice uses the first: Saturday 01:30 ET -> Sunday 01:30 EDT (05:30 UTC).
    twice = datetime(2025, 11, 1, 5, 30, tzinfo=UTC)
    assert end_time("1d", twice) == datetime(2025, 11, 2, 5, 30, tzinfo=UTC)
