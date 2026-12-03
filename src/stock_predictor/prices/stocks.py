"""The stock list (`data/sp500.csv`) and the startup check against Alpaca's asset list (D-028)."""

import csv
import logging
from dataclasses import dataclass
from pathlib import Path

from stock_predictor.prices.interface import MarketDataSource, PriceDataUnavailable

log = logging.getLogger("stock_predictor.prices")

STOCK_LIST_PATH = Path(__file__).resolve().parents[3] / "data" / "sp500.csv"


@dataclass(frozen=True)
class Stock:
    ticker: str  # in Alpaca's symbol format, for example BRK.B
    name: str


def load_stock_list(path: Path = STOCK_LIST_PATH) -> list[Stock]:
    """The stocks in file order (alphabetical by ticker)."""
    with path.open(newline="", encoding="utf-8") as handle:
        return [Stock(row["ticker"], row["name"]) for row in csv.DictReader(handle)]


def check_stock_list(source: MarketDataSource, stocks: list[Stock] | None = None) -> list[str]:
    """Warn, never fail, about listed tickers that aren't tradable on Alpaca.

    Makes one call to the asset list. Skipped with a log line when no key is set, and a failed
    call only logs. Returns the tickers it warned about.
    """
    if not source.configured:
        log.info("Stock list check skipped: no Alpaca key is set.")
        return []
    listed = load_stock_list() if stocks is None else stocks
    try:
        tradable = source.fetch_tradable_symbols()
    except PriceDataUnavailable as error:
        log.warning("Stock list check failed, so the list is unchecked: %s", error)
        return []
    problems = [stock.ticker for stock in listed if stock.ticker not in tradable]
    for ticker in problems:
        log.warning("Stock list: %s is not a tradable Alpaca asset.", ticker)
    log.info(
        "Stock list checked: %d of %d tickers tradable.", len(listed) - len(problems), len(listed)
    )
    return problems
