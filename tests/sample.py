"""Helpers for reading the generated sample in tests/data/ (made by scripts/generate_sample.py).

Prices come back as strings-to-Decimal, times as timezone-aware UTC datetimes.
"""

import csv
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"


@dataclass(frozen=True)
class SampleBar:
    ticker: str
    bar_start: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int


@dataclass(frozen=True)
class SampleDay:
    date: date
    open_time: datetime
    close_time: datetime


def parse_time(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def load_bars(resolution: str = "1m", data_dir: Path = DATA_DIR) -> list[SampleBar]:
    """`resolution` is "1m" or "1d". Sorted by ticker, then time."""
    with (data_dir / f"bars_{resolution}.csv").open(newline="", encoding="utf-8") as handle:
        return [
            SampleBar(
                row["ticker"],
                parse_time(row["bar_start"]),
                Decimal(row["open"]),
                Decimal(row["high"]),
                Decimal(row["low"]),
                Decimal(row["close"]),
                int(row["volume"]),
            )
            for row in csv.DictReader(handle)
        ]


def load_calendar(data_dir: Path = DATA_DIR) -> list[SampleDay]:
    """The trading days only; any other date is closed."""
    with (data_dir / "calendar.csv").open(newline="", encoding="utf-8") as handle:
        return [
            SampleDay(
                date.fromisoformat(row["date"]),
                parse_time(row["open_time"]),
                parse_time(row["close_time"]),
            )
            for row in csv.DictReader(handle)
        ]


def load_manifest(data_dir: Path = DATA_DIR) -> dict[str, Any]:
    result: dict[str, Any] = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    return result
