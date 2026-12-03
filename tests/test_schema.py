from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect

from stock_predictor.db.tables import Base

EXPECTED_TABLES = {
    "prediction",
    "model_version",
    "model_accuracy",
    "price_bar",
    "market_day",
    "alpaca_call",
}


def test_migration_creates_every_table_in_the_data_model(engine: Engine) -> None:
    assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())


def test_migrations_match_the_table_definitions(engine: Engine) -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(connection)
        assert compare_metadata(context, Base.metadata) == []
