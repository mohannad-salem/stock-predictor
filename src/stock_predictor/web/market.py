"""The header's market readout: Market / Now / Next (docs/design.md, criterion 9, D-026).

Reads the cached calendar only (D-052). When the calendar can't answer it says so instead of
guessing.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from stock_predictor.prices.interface import (
    NEW_YORK,
    CalendarUnavailable,
    PriceProvider,
)
from stock_predictor.web import display

log = logging.getLogger("stock_predictor.web")

# Far enough ahead to always find the next open day (the longest closure is a few days).
LOOK_AHEAD = timedelta(days=10)


@dataclass(frozen=True)
class MarketReadout:
    state: str  # "open", "closed" or "unknown"
    market: str
    now: str
    next: str


def unknown_readout(now: datetime) -> MarketReadout:
    return MarketReadout(
        "unknown", "Market hours unknown", display.now_text(now), "the calendar didn't load"
    )


def market_readout(provider: PriceProvider, now: datetime) -> MarketReadout:
    """Never raises: a header that can't read the calendar shows "Market hours unknown"."""
    try:
        return _readout(provider, now)
    except Exception:  # the header must never take a page down
        log.exception("Could not read the market calendar for the header.")
        return unknown_readout(now)


def _readout(provider: PriceProvider, now: datetime) -> MarketReadout:
    today = now.astimezone(NEW_YORK).date()
    calendar = provider.get_calendar(today - timedelta(days=1), today + LOOK_AHEAD)
    if isinstance(calendar, CalendarUnavailable):
        return unknown_readout(now)
    now_text = display.now_text(now)
    session = calendar.session_at(now)
    if session is not None:
        return MarketReadout(
            "open", "Market open", now_text, f"closes {display.clock(session.close_time)}"
        )
    upcoming = [d for d in calendar.days if d.open_time > now]
    if not upcoming:
        return unknown_readout(now)
    opens = upcoming[0].open_time
    local = opens.astimezone(NEW_YORK)
    return MarketReadout(
        "closed", "Market closed", now_text, f"opens {local:%a} {display.clock(opens)}"
    )
