"""Generate the made-up bar sample in tests/data/ (criterion 4, D-023, D-024).

Run from the repo root:

    uv run python scripts/generate_sample.py

The output is a pure function of SEED, so two runs give byte-identical files. The prices are
invented: no real provider data goes in the repo. Everything is integer arithmetic until the
final formatting, so the output doesn't depend on the platform's floating-point behaviour.

Files written (all UTF-8, LF line endings):

- bars_1m.csv: 1-minute bars, columns ticker,bar_start,open,high,low,close,volume.
- bars_1d.csv: 1-day bars built from the minute bars, same columns.
- calendar.csv: one row per trading day, columns date,open_time,close_time. Days not listed are
  closed, like MarketDay in docs/data-model.md.
- manifest.json: the facts a test needs (tickers, the weekend gap, the holiday, the half-day,
  the missing minute bars) so nobody has to rediscover them from the CSVs.

Times in the files are UTC ("2024-11-18T14:30:00Z", D-034). All sample days fall in US standard
time (New York is UTC-5), so 09:30 ET is 14:30Z, 16:00 ET is 21:00Z and 13:00 ET is 18:00Z.
A 1-day bar starts at midnight New York time (05:00Z), as Alpaca's daily bars do.
"""

import csv
import json
import random
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

SEED = 20241203

OUT_DIR = Path(__file__).resolve().parent.parent / "tests" / "data"

TICKERS = ("AAPL", "MSFT", "JPM")
# Start price in cents, and the largest one-minute move in cents.
START_CENTS = {"AAPL": 22800, "MSFT": 41500, "JPM": 24600}
MAX_STEP_CENTS = {"AAPL": 14, "MSFT": 22, "JPM": 12}

FIRST_DAY = date(2024, 11, 18)  # a Monday
LAST_DAY = date(2024, 12, 6)  # a Friday
HOLIDAY = date(2024, 11, 28)  # Thanksgiving
HOLIDAY_NAME = "Thanksgiving Day"
HALF_DAY = date(2024, 11, 29)  # early close, 13:00 ET

ET_OFFSET = timedelta(hours=-5)  # every sample day is in standard time
OPEN_ET = (9, 30)
CLOSE_ET = (16, 0)
HALF_DAY_CLOSE_ET = (13, 0)

MISSING_PER_TICKER = 3  # one pair of neighbouring minutes plus single minutes

Bar = tuple[str, datetime, int, int, int, int, int]  # ticker, start, o, h, l, c, volume


def _utc(day: date, hm: tuple[int, int]) -> datetime:
    """A New York wall-clock time on `day`, as a UTC datetime."""
    local = datetime(day.year, day.month, day.day, hm[0], hm[1])
    return (local - ET_OFFSET).replace(tzinfo=UTC)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _cents(value: int) -> str:
    return f"{value // 100}.{value % 100:02d}"


def trading_days() -> list[date]:
    days = []
    day = FIRST_DAY
    while day <= LAST_DAY:
        if day.weekday() < 5 and day != HOLIDAY:
            days.append(day)
        day += timedelta(days=1)
    return days


def weekend_days() -> list[date]:
    days = []
    day = FIRST_DAY
    while day <= LAST_DAY:
        if day.weekday() >= 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def session(day: date) -> tuple[datetime, datetime]:
    """Open and close of `day`'s market session, in UTC."""
    close = HALF_DAY_CLOSE_ET if day == HALF_DAY else CLOSE_ET
    return _utc(day, OPEN_ET), _utc(day, close)


def _minute_starts(day: date) -> list[datetime]:
    opens, closes = session(day)
    count = int((closes - opens).total_seconds() // 60)
    return [opens + timedelta(minutes=i) for i in range(count)]


def _full_minute_bars(rng: random.Random) -> list[Bar]:
    """Every minute bar of every trading day, before any are dropped."""
    bars: list[Bar] = []
    for ticker in TICKERS:
        price = START_CENTS[ticker]
        step = MAX_STEP_CENTS[ticker]
        base_volume = 2000 + 700 * len(ticker)
        for day in trading_days():
            price += rng.randint(-5 * step, 5 * step)  # overnight gap
            for start in _minute_starts(day):
                open_ = price
                close = max(100, open_ + rng.randint(-step, step))
                high = max(open_, close) + rng.randint(0, step // 2)
                low = max(1, min(open_, close) - rng.randint(0, step // 2))
                volume = base_volume + rng.randint(0, base_volume)
                bars.append((ticker, start, open_, high, low, close, volume))
                price = close
    return bars


def _drop_missing(
    bars: list[Bar], rng: random.Random
) -> tuple[list[Bar], list[tuple[str, datetime]]]:
    """Remove a few minute bars per ticker; return the kept bars and what was removed.

    Never the first or last 10 minutes of a day, so the open and the close are always there and
    a "last bar before" lookup always has a neighbour on each side.
    """
    days = trading_days()
    dropped: list[tuple[str, datetime]] = []
    for ticker in TICKERS:
        # Two neighbouring minutes on one day, then single minutes on other days; the last one
        # on the half-day so that day is covered too.
        picks = [(rng.choice(days[:-1]), 2)]
        picks.append((rng.choice([d for d in days if d not in (picks[0][0], HALF_DAY)]), 1))
        picks.append((HALF_DAY, 1))
        for day, length in picks[:MISSING_PER_TICKER]:
            starts = _minute_starts(day)
            first = rng.randint(10, len(starts) - 10 - length)
            for start in starts[first : first + length]:
                dropped.append((ticker, start))
    gone = set(dropped)
    kept = [bar for bar in bars if (bar[0], bar[1]) not in gone]
    return kept, sorted(dropped, key=lambda item: (item[0], item[1]))


def _daily_bars(minute_bars: Sequence[Bar]) -> list[Bar]:
    daily: list[Bar] = []
    for ticker in TICKERS:
        for day in trading_days():
            rows = [b for b in minute_bars if b[0] == ticker and b[1].date() == day]
            rows.sort(key=lambda b: b[1])
            midnight_et = _utc(day, (0, 0))
            daily.append(
                (
                    ticker,
                    midnight_et,
                    rows[0][2],
                    max(b[3] for b in rows),
                    min(b[4] for b in rows),
                    rows[-1][5],
                    sum(b[6] for b in rows),
                )
            )
    return daily


def _write_bars(path: Path, bars: Sequence[Bar]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["ticker", "bar_start", "open", "high", "low", "close", "volume"])
        for ticker, start, open_, high, low, close, volume in bars:
            writer.writerow(
                [ticker, _iso(start), _cents(open_), _cents(high), _cents(low), _cents(close)]
                + [volume]
            )


def generate(out_dir: Path = OUT_DIR) -> None:
    """Write the whole sample into `out_dir`."""
    rng = random.Random(SEED)
    out_dir.mkdir(parents=True, exist_ok=True)
    minute_bars, dropped = _drop_missing(_full_minute_bars(rng), rng)
    minute_bars.sort(key=lambda b: (b[0], b[1]))
    _write_bars(out_dir / "bars_1m.csv", minute_bars)
    _write_bars(out_dir / "bars_1d.csv", _daily_bars(minute_bars))

    with (out_dir / "calendar.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["date", "open_time", "close_time"])
        for day in trading_days():
            opens, closes = session(day)
            writer.writerow([day.isoformat(), _iso(opens), _iso(closes)])

    manifest = {
        "seed": SEED,
        "tickers": list(TICKERS),
        "first_day": FIRST_DAY.isoformat(),
        "last_day": LAST_DAY.isoformat(),
        "trading_days": [d.isoformat() for d in trading_days()],
        "weekend_days": [d.isoformat() for d in weekend_days()],
        "holiday": {"date": HOLIDAY.isoformat(), "name": HOLIDAY_NAME},
        "half_day": {
            "date": HALF_DAY.isoformat(),
            "close_et": "13:00",
            "close_time": _iso(_utc(HALF_DAY, HALF_DAY_CLOSE_ET)),
        },
        "regular_close_et": "16:00",
        "utc_offset_hours": ET_OFFSET.total_seconds() / 3600,
        "missing_minute_bars": [
            {"ticker": ticker, "bar_start": _iso(start)} for ticker, start in dropped
        ],
    }
    with (out_dir / "manifest.json").open("w", newline="", encoding="utf-8") as handle:
        handle.write(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT_DIR
    generate(target)
    print(f"Wrote sample to {target}")
