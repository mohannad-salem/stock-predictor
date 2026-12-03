"""The tables in docs/data-model.md. Change them only through Alembic migrations (D-015, D-055).

All times are timezone-aware UTC (D-034).
"""

import uuid
from datetime import date as Date_
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

TIMEFRAMES = ("15m", "1h", "4h", "1d", "1w", "1mo")

# Prices are exact decimals so "no change" (equal prices) is decided without float noise.
Price = Numeric(18, 6)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    pass


class ModelVersion(Base):
    __tablename__ = "model_version"
    __table_args__ = (
        CheckConstraint(_in("kind", ("stand-in", "logistic")), name="ck_model_version_kind"),
        CheckConstraint(
            _in("accuracy_source", ("generated_sample", "real_data")),
            name="ck_model_version_accuracy_source",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String)
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accuracy_source: Mapped[str] = mapped_column(String)
    model_data: Mapped[bytes | None] = mapped_column(LargeBinary)


class ModelAccuracy(Base):
    __tablename__ = "model_accuracy"
    __table_args__ = (
        CheckConstraint(_in("timeframe", TIMEFRAMES), name="ck_model_accuracy_timeframe"),
    )

    model_version_id: Mapped[str] = mapped_column(ForeignKey("model_version.id"), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String, primary_key=True)
    accuracy: Mapped[float]
    sample_size: Mapped[int] = mapped_column(Integer)


class Prediction(Base):
    __tablename__ = "prediction"
    __table_args__ = (
        CheckConstraint(_in("timeframe", TIMEFRAMES), name="ck_prediction_timeframe"),
        CheckConstraint(_in("direction", ("up", "down")), name="ck_prediction_direction"),
        CheckConstraint(_in("status", ("pending", "scored")), name="ck_prediction_status"),
        CheckConstraint(
            "outcome IS NULL OR " + _in("outcome", ("yes", "no", "no_change")),
            name="ck_prediction_outcome",
        ),
        # The scoring loop and /health look for pending predictions that are due.
        Index("ix_prediction_status_result_due_at", "status", "result_due_at"),
        # The per-IP limit counts recent predictions by requester.
        Index("ix_prediction_requester_ip_hash_created_at", "requester_ip_hash", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticker: Mapped[str] = mapped_column(String)
    timeframe: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Empty when saved; only the worker fills them (D-039).
    start_price: Mapped[Decimal | None] = mapped_column(Price)
    start_price_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    result_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    direction: Mapped[str] = mapped_column(String)
    probability: Mapped[float]
    model_version_id: Mapped[str] = mapped_column(ForeignKey("model_version.id"))
    status: Mapped[str] = mapped_column(String, server_default="pending")
    outcome: Mapped[str | None] = mapped_column(String)
    end_price: Mapped[Decimal | None] = mapped_column(Price)
    end_price_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A salted hash, never the raw IP (D-033).
    requester_ip_hash: Mapped[str] = mapped_column(String)


class PriceBar(Base):
    __tablename__ = "price_bar"
    __table_args__ = (
        CheckConstraint(_in("resolution", ("1m", "1d")), name="ck_price_bar_resolution"),
    )

    ticker: Mapped[str] = mapped_column(String, primary_key=True)
    resolution: Mapped[str] = mapped_column(String, primary_key=True)  # "1m" or "1d"
    bar_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    open: Mapped[Decimal] = mapped_column(Price)
    high: Mapped[Decimal] = mapped_column(Price)
    low: Mapped[Decimal] = mapped_column(Price)
    close: Mapped[Decimal] = mapped_column(Price)
    volume: Mapped[int] = mapped_column(BigInteger)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MarketDay(Base):
    __tablename__ = "market_day"

    date: Mapped[Date_] = mapped_column(Date, primary_key=True)
    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    close_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AlpacaCall(Base):
    """The shared rate limiter's call log: one row per Alpaca call (D-057)."""

    __tablename__ = "alpaca_call"
    __table_args__ = (Index("ix_alpaca_call_called_at", "called_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    called_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
