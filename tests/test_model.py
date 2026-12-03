"""Criteria 16 to 18: the model entry point, the stand-in and no look-ahead (D-030, D-040)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from stock_predictor.model import (
    MODEL_INPUT_GAP,
    STAND_IN_VERSION,
    LookAheadError,
    bar_end,
    bars_for_prediction,
    check_no_look_ahead,
    predict,
)
from stock_predictor.prices.interface import Bar, PriceProvider
from tests.fakes import AFTER_SAMPLE, FakePriceProvider, sample_bars

TIMEFRAMES = ("15m", "1h", "4h", "1d", "1w", "1mo")
START = datetime(2024, 12, 4, 17, 30, tzinfo=UTC)  # 12:30 ET, mid-session in the sample


class SpyProvider:
    """Wraps a provider and records every bar range the model code asks for."""

    def __init__(self, inner: FakePriceProvider) -> None:
        self.inner = inner
        self.requests: list[tuple[str, str, datetime, datetime]] = []

    def get_bars(self, ticker: str, resolution, start: datetime, end: datetime):  # type: ignore[no-untyped-def]
        self.requests.append((ticker, resolution, start, end))
        return self.inner.get_bars(ticker, resolution, start, end)

    def get_calendar(self, start, end):  # type: ignore[no-untyped-def]
        return self.inner.get_calendar(start, end)


def test_entry_point_returns_direction_probability_and_version() -> None:  # criterion 16
    bars = bars_for_prediction(FakePriceProvider(), "AAPL", START)
    result = predict("AAPL", "1h", START, bars)
    assert result.direction in ("up", "down")
    assert 0.0 <= result.probability <= 1.0
    assert result.model_version == STAND_IN_VERSION


@pytest.mark.parametrize("timeframe", TIMEFRAMES)
def test_stand_in_always_says_up_at_fifty_percent(timeframe: str) -> None:  # criterion 17
    bars = bars_for_prediction(FakePriceProvider(), "MSFT", START)
    for bars_in in (bars, []):
        result = predict("MSFT", timeframe, START, bars_in)
        assert (result.direction, result.probability, result.model_version) == (
            "up",
            0.50,
            "stand-in-1",
        )


def test_unknown_timeframe_is_rejected() -> None:
    with pytest.raises(ValueError, match="timeframe"):
        predict("AAPL", "5m", START, [])


def test_bars_passed_to_the_model_end_at_least_15_minutes_before_the_start() -> (
    None
):  # criterion 18
    # The provider's clock is long after the start, so it *could* hand over later bars.
    spy = SpyProvider(FakePriceProvider(now=AFTER_SAMPLE))
    bars = bars_for_prediction(spy, "AAPL", START)  # type: ignore[arg-type]
    assert bars
    latest_allowed = START - MODEL_INPUT_GAP
    assert all(bar_end(bar) <= latest_allowed for bar in bars)
    assert all(end <= latest_allowed for *_, end in spy.requests)
    # The newest bar returned is the one that ended exactly 15 minutes before the start.
    assert max(bar_end(bar) for bar in bars) == latest_allowed


def test_no_look_ahead_holds_for_every_start_minute_of_a_day() -> None:  # criterion 18
    provider = FakePriceProvider()
    start = datetime(2024, 12, 4, 14, 31, tzinfo=UTC)
    while start <= datetime(2024, 12, 4, 21, 0, tzinfo=UTC):
        bars = bars_for_prediction(provider, "JPM", start, lookback=timedelta(hours=2))
        assert all(bar_end(bar) <= start - MODEL_INPUT_GAP for bar in bars)
        start += timedelta(minutes=7)


def _bar(start: datetime) -> Bar:
    price = Decimal("100.00")
    return Bar("AAPL", "1m", start, price, price, price, price, 1)


def test_a_bar_that_ends_one_minute_too_late_is_refused() -> None:  # criterion 18
    latest_allowed = START - MODEL_INPUT_GAP
    on_time = _bar(latest_allowed - timedelta(minutes=1))  # ends exactly 15 minutes before
    too_late = _bar(latest_allowed)  # ends 14 minutes before
    check_no_look_ahead([on_time], START)
    for bad in (too_late, _bar(START), _bar(START + timedelta(hours=1))):
        with pytest.raises(LookAheadError):
            check_no_look_ahead([on_time, bad], START)
        with pytest.raises(LookAheadError):
            predict("AAPL", "1h", START, [on_time, bad])


def test_a_day_bar_counts_as_ending_a_day_later() -> None:  # criterion 18
    day_bar = sample_bars("1d")[0]
    assert bar_end(day_bar) == day_bar.bar_start + timedelta(days=1)
    with pytest.raises(LookAheadError):
        check_no_look_ahead([day_bar], day_bar.bar_start + timedelta(hours=12))
    check_no_look_ahead([day_bar], bar_end(day_bar) + MODEL_INPUT_GAP)


def test_start_time_must_have_a_timezone() -> None:
    with pytest.raises(ValueError, match="timezone"):
        check_no_look_ahead([], datetime(2024, 12, 4, 17, 30))


def test_spy_provider_is_a_price_provider() -> None:
    provider: PriceProvider = SpyProvider(FakePriceProvider())  # type: ignore[assignment]
    assert provider.get_bars("AAPL", "1m", START - timedelta(hours=1), START)
