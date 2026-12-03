"""Criterion 4: the committed generator makes the committed sample, the same way every time."""

import importlib.util
from datetime import date, timedelta
from pathlib import Path

import pytest

from tests.sample import DATA_DIR, load_bars, load_calendar, load_manifest

ROOT = Path(__file__).resolve().parent.parent
FILES = ["bars_1m.csv", "bars_1d.csv", "calendar.csv", "manifest.json"]


def _generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "generate_sample", ROOT / "scripts" / "generate_sample.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_two_runs_give_identical_output(tmp_path: Path) -> None:
    generator = _generator()
    generator.generate(tmp_path / "a")
    generator.generate(tmp_path / "b")
    for name in FILES:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_committed_sample_is_what_the_script_writes(tmp_path: Path) -> None:
    _generator().generate(tmp_path)
    for name in FILES:
        assert (tmp_path / name).read_bytes() == (DATA_DIR / name).read_bytes(), (
            f"tests/data/{name} is stale: run `uv run python scripts/generate_sample.py`"
        )


def test_files_use_lf_line_endings() -> None:
    for name in FILES:
        assert b"\r" not in (DATA_DIR / name).read_bytes()


def test_weekend_has_no_bars_and_is_not_in_the_calendar() -> None:
    manifest = load_manifest()
    weekend = {date.fromisoformat(d) for d in manifest["weekend_days"]}
    assert len(weekend) >= 4  # two full weekends in the range
    assert all(d.weekday() >= 5 for d in weekend)
    assert not weekend & {day.date for day in load_calendar()}
    for resolution in ("1m", "1d"):
        assert not weekend & {bar.bar_start.date() for bar in load_bars(resolution)}


def test_holiday_has_no_bars_and_is_not_in_the_calendar() -> None:
    holiday = date.fromisoformat(load_manifest()["holiday"]["date"])
    assert holiday.weekday() < 5  # a weekday, so only the holiday explains the gap
    assert holiday not in {day.date for day in load_calendar()}
    assert holiday not in {bar.bar_start.date() for bar in load_bars("1m")}


def test_half_day_closes_at_13_00_et() -> None:
    manifest = load_manifest()
    half = date.fromisoformat(manifest["half_day"]["date"])
    entry = next(day for day in load_calendar() if day.date == half)
    assert entry.close_time.hour == 18  # 13:00 ET is 18:00 UTC in standard time
    assert entry.close_time.minute == 0
    last = max(bar.bar_start for bar in load_bars("1m") if bar.bar_start.date() == half)
    assert last == entry.close_time - timedelta(minutes=1)
    # Every other day closes at 16:00 ET.
    for day in load_calendar():
        if day.date != half:
            assert day.close_time.hour == 21 and day.close_time.minute == 0


def test_a_few_minute_bars_are_missing_and_nothing_else_is() -> None:
    manifest = load_manifest()
    missing = {(m["ticker"], m["bar_start"]) for m in manifest["missing_minute_bars"]}
    assert 3 <= len(missing) <= 30
    bars = load_bars("1m")
    present = {(b.ticker, b.bar_start.strftime("%Y-%m-%dT%H:%M:%SZ")) for b in bars}
    assert not missing & present
    expected = 0
    for day in load_calendar():
        expected += int((day.close_time - day.open_time).total_seconds() // 60)
    assert len(bars) == expected * len(manifest["tickers"]) - len(missing)
    # Opens and closes are never the missing ones.
    for day in load_calendar():
        for ticker in manifest["tickers"]:
            starts = {
                b.bar_start for b in bars if b.ticker == ticker and b.bar_start.date() == day.date
            }
            assert day.open_time in starts
            assert day.close_time - timedelta(minutes=1) in starts


def test_bars_are_well_formed() -> None:
    for resolution in ("1m", "1d"):
        for bar in load_bars(resolution):
            assert bar.low <= min(bar.open, bar.close)
            assert bar.high >= max(bar.open, bar.close)
            assert bar.low > 0 and bar.volume > 0
    minutes = load_bars("1m")
    assert minutes == sorted(minutes, key=lambda b: (b.ticker, b.bar_start))
    assert len({(b.ticker, b.bar_start) for b in minutes}) == len(minutes)


def test_daily_bars_match_the_minute_bars() -> None:
    minutes = load_bars("1m")
    for daily in load_bars("1d"):
        rows = [
            b
            for b in minutes
            if b.ticker == daily.ticker and b.bar_start.date() == daily.bar_start.date()
        ]
        assert rows
        assert daily.open == rows[0].open
        assert daily.close == rows[-1].close
        assert daily.high == max(b.high for b in rows)
        assert daily.low == min(b.low for b in rows)
        assert daily.volume == sum(b.volume for b in rows)


def test_manifest_matches_the_calendar() -> None:
    manifest = load_manifest()
    assert manifest["trading_days"] == [day.date.isoformat() for day in load_calendar()]
    assert {bar.ticker for bar in load_bars("1m")} == set(manifest["tickers"])


@pytest.mark.parametrize("name", FILES)
def test_sample_is_small(name: str) -> None:
    assert (DATA_DIR / name).stat().st_size < 2_000_000
