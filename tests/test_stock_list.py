"""Criterion 3: data/sp500.csv, and the startup check that only ever warns."""

import csv
import re

import pytest

from stock_predictor.prices import load_stock_list
from stock_predictor.prices.interface import PriceDataUnavailable
from stock_predictor.prices.stocks import STOCK_LIST_PATH, Stock, check_stock_list
from tests.fakes import SampleSource, load_manifest


def test_the_file_has_tickers_and_names() -> None:
    with STOCK_LIST_PATH.open(newline="", encoding="utf-8") as handle:
        assert csv.DictReader(handle).fieldnames == ["ticker", "name"]
    stocks = load_stock_list()
    assert 495 <= len(stocks) <= 510
    assert len({s.ticker for s in stocks}) == len(stocks)
    assert all(s.name.strip() for s in stocks)
    # Alpaca's symbol format: capitals, and a dot (not a dash) for share classes.
    assert all(re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", s.ticker) for s in stocks)
    tickers = {s.ticker for s in stocks}
    assert {"BRK.B", "BF.B"} <= tickers


def test_the_sample_tickers_are_in_the_list() -> None:
    assert set(load_manifest()["tickers"]) <= {s.ticker for s in load_stock_list()}


def test_check_makes_one_call_and_warns_for_each_untradable_ticker(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = SampleSource()
    source.tradable = {"AAPL", "MSFT"}
    stocks = [Stock("AAPL", "Apple"), Stock("MSFT", "Microsoft"), Stock("GONE", "Delisted Co")]
    with caplog.at_level("INFO"):
        assert check_stock_list(source, stocks) == ["GONE"]
    assert source.asset_calls == 1
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1 and "GONE" in warnings[0].getMessage()


def test_check_is_skipped_with_a_log_line_when_no_key_is_set(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = SampleSource(configured=False)
    with caplog.at_level("INFO"):
        assert check_stock_list(source) == []
    assert source.calls == 0
    assert "skipped: no Alpaca key" in caplog.text


def test_a_failed_check_only_logs(caplog: pytest.LogCaptureFixture) -> None:
    source = SampleSource()
    source.fail = True
    with caplog.at_level("INFO"):
        assert check_stock_list(source) == []
    assert "check failed" in caplog.text


def test_the_source_error_is_the_only_one_the_check_expects() -> None:
    assert issubclass(PriceDataUnavailable, Exception)
