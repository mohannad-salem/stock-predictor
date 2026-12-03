"""The home page (T9): criterion 10 (the chooser lists only S&P 500 stocks), the picker and its
hint (criteria 9, 11, 12), the readout's wording (criterion 19) and "Your predictions"
(criterion 22: every state of the status rows, the 50-ID cap of D-048, Not found of D-049).

The behaviour that runs in the browser (typing, arrow keys, storage, the 60-second recheck) is
checked by hand in a real browser; what the server sends it is checked here. The clock is moved,
never waited for."""

# ruff: noqa: F811
# (`web` is a fixture: imported to register it, then taken as an argument.)

import html as html_lib
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text as sql

from stock_predictor.prices import load_stock_list
from stock_predictor.prices.interface import NEW_YORK, TradingDay
from stock_predictor.web import predict as predict_module
from tests.web_support import (
    NOW,
    WebHarness,
    add_prediction,
    add_scored,
    ensure_stand_in,
    missing_id,
    web,  # noqa: F401
)

TUESDAY_10_ET = datetime(2024, 12, 3, 15, 0, tzinfo=UTC)
HALF_DAY_NOON_ET = datetime(2024, 11, 29, 17, 0, tzinfo=UTC)
THANKSGIVING_11_ET = datetime(2024, 11, 28, 16, 0, tzinfo=UTC)
FRIDAY_AFTER_CLOSE = datetime(2024, 12, 6, 22, 0, tzinfo=UTC)
SATURDAY = datetime(2024, 12, 7, 15, 0, tzinfo=UTC)


def _extend_calendar(web: WebHarness) -> None:
    """The sample ends on 6 Dec. Add plain weekdays after it so a 1-month end can be checked,
    as the real cache (which covers 90 days ahead) would."""
    days = web.provider._days
    day = days[-1].date + timedelta(days=1)
    while day <= date(2025, 2, 14):
        if day.weekday() < 5:
            opens = datetime(day.year, day.month, day.day, 9, 30, tzinfo=NEW_YORK)
            closes = datetime(day.year, day.month, day.day, 16, 0, tzinfo=NEW_YORK)
            days.append(TradingDay(day, opens.astimezone(UTC), closes.astimezone(UTC)))
        day += timedelta(days=1)


def _text(markup: str) -> str:
    return html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup)))


def _keys(markup: str) -> list[str]:
    return re.findall(r'<input type="radio" name="tf" value="([^"]+)"', markup)


def _hint(markup: str) -> str:
    found = re.search(r'<p class="hint" id="tf-hint">(.*?)</p>', markup, re.S)
    return html_lib.unescape(found.group(1)) if found else ""


def _picker_at(web: WebHarness, moment: datetime) -> str:
    _extend_calendar(web)
    web.now = moment
    response = web.client.get("/")
    assert response.status_code == 200
    return response.text


# ---- the page ----


def test_home_page_has_the_form_the_readout_and_the_list(web: WebHarness) -> None:
    _extend_calendar(web)
    response = web.client.get("/")
    assert response.status_code == 200
    page = response.text
    for text in ("Stock", "Timeframe", "Predict", "Your predictions", "Not financial advice."):
        assert text in _text(page)
    assert 'id="predict-form"' in page and 'id="stock"' in page and 'role="combobox"' in page
    assert "S&amp;P 500 companies only." in page
    assert 'src="/static/home.js"' in page and 'src="/static/htmx.min.js"' in page
    # The empty readout (criterion 19's "before Predict").
    assert "No prediction yet. Choose a stock and a timeframe, then press Predict." in _text(page)
    assert web.client.get("/static/home.js").status_code == 200


def test_the_header_still_shows_the_market_readout(web: WebHarness) -> None:
    _extend_calendar(web)
    page = _text(web.client.get("/").text)
    assert "Market open" in page and "closes 16:00 ET" in page


def test_the_chooser_lists_only_stocks_from_the_csv(web: WebHarness) -> None:
    """Criterion 10: the list the browser filters is data/sp500.csv, in full and nothing else."""
    page = web.client.get("/").text
    config = json.loads(
        html_lib.unescape(
            re.search(
                r'<script type="application/json" id="home-config">(.*?)</script>', page, re.S
            ).group(1)  # type: ignore[union-attr]
        )
    )
    expected = [[s.ticker, s.name] for s in load_stock_list()]
    assert config["stocks"] == expected
    assert len(expected) > 400 and ["AAPL", "Apple Inc."] in expected
    assert config["maxSaved"] == 50  # D-048
    assert config["pollSeconds"] == 60  # D-047
    assert config["serverError"] == predict_module.SERVER_ERROR


def test_the_readout_template_says_what_criterion_19_asks(web: WebHarness) -> None:
    page = web.client.get("/").text
    template = re.search(r'<template id="readout-done">(.*?)</template>', page, re.S)
    assert template is not None
    words = _text(template.group(1))
    for text in (
        "Confidence",
        "Result due",
        "About 15 minutes after the timeframe ends.",
        "Tested accuracy",
        "Coin flip is 50%.",
        "Coin flip 50",
    ):
        assert text in words
    # The Tested accuracy bar is the second gauge row, marked so the page can drop it (D-060).
    assert template.group(1).count('class="g-row"') == 2
    assert template.group(1).count('data-gauge="accuracy"') == 1


def test_every_list_state_is_in_the_page(web: WebHarness) -> None:
    words = _text(web.client.get("/").text)
    for text in (
        "No predictions yet",
        "Predictions you make in this browser are listed here, with their results once checked.",
        "Loading your predictions…",
        "Couldn't load your predictions right now. They're still saved in this browser.",
        "This browser isn't saving predictions, so they can't be listed here. "
        "Keep each prediction's link to find it again.",
    ):
        assert text in words


# ---- the picker: criteria 9, 11, 12 ----


def test_open_market_hides_a_timeframe_that_would_end_after_the_close(web: WebHarness) -> None:
    page = _picker_at(web, NOW)  # Tuesday 14:20 ET
    assert _keys(page) == ["15m", "1h", "1d", "1w", "1mo"]
    assert (
        _hint(page) == "4 hours isn't offered right now: it would end after today's 16:00 ET close."
    )


def test_open_market_in_the_morning_offers_everything_without_a_hint(web: WebHarness) -> None:
    page = _picker_at(web, TUESDAY_10_ET)
    assert _keys(page) == ["15m", "1h", "4h", "1d", "1w", "1mo"]
    assert _hint(page) == ""


def test_half_day_uses_the_13_00_close_and_a_prediction_ending_at_it_is_offered(
    web: WebHarness,
) -> None:
    page = _picker_at(web, HALF_DAY_NOON_ET)  # 12:00 ET: 12:00 + 1h = 13:00 exactly
    assert "1h" in _keys(page) and "4h" not in _keys(page)
    assert (
        _hint(page) == "4 hours isn't offered right now: it would end after today's 13:00 ET close."
    )


def test_several_hidden_timeframes_share_one_hint_line(web: WebHarness) -> None:
    late = datetime(2024, 12, 3, 20, 30, tzinfo=UTC)  # 15:30 ET: only 15m fits
    page = _picker_at(web, late)
    assert _keys(page)[:1] == ["15m"] and "1h" not in _keys(page)
    assert (
        _hint(page) == "1 hour and 4 hours aren't offered right now: "
        "they would end after today's 16:00 ET close."
    )


def test_closed_market_offers_only_daily_or_longer_with_the_closed_hint(web: WebHarness) -> None:
    page = _picker_at(web, THANKSGIVING_11_ET)
    keys = _keys(page)
    assert not set(keys) & {"15m", "1h", "4h"}
    assert _hint(page).startswith(
        "15 minutes, 1 hour and 4 hours are offered only while the market is open, "
        "and only if they'd end by the close."
    )


@pytest.mark.parametrize("moment", [FRIDAY_AFTER_CLOSE, SATURDAY])
def test_one_day_is_hidden_when_start_and_end_use_the_same_close(
    web: WebHarness, moment: datetime
) -> None:
    page = _picker_at(web, moment)
    assert _keys(page) == ["1w", "1mo"]
    assert _hint(page) == (
        "15 minutes, 1 hour and 4 hours are offered only while the market is open, "
        "and only if they'd end by the close. "
        "1 day isn't offered right now: it would start and end on the same closing price."
    )


def test_one_day_is_offered_on_sunday_once_its_end_lands_while_monday_trades(
    web: WebHarness,
) -> None:
    sunday_noon = datetime(2024, 12, 8, 17, 0, tzinfo=UTC)  # ends Monday 12:00 ET: trading
    assert "1d" in _keys(_picker_at(web, sunday_noon))


def test_the_picker_offers_exactly_what_predict_accepts(web: WebHarness) -> None:
    ensure_stand_in(web.session)
    for moment in (NOW, TUESDAY_10_ET, FRIDAY_AFTER_CLOSE, HALF_DAY_NOON_ET):
        offered = _keys(_picker_at(web, moment))
        for timeframe in ("15m", "1h", "4h", "1d", "1w", "1mo"):
            if timeframe not in offered:
                response = web.client.post(
                    "/predict", json={"ticker": "AAPL", "timeframe": timeframe}
                )
                assert response.status_code == 409, (moment, timeframe)


def test_calendar_that_did_not_load_shows_try_again_and_no_keys(web: WebHarness) -> None:
    web.provider.calendar_available = False
    page = web.client.get("/").text
    assert _keys(page) == []
    words = _text(page)
    assert "Can't check market hours right now, so no timeframe can be offered yet." in words
    assert 'hx-get="/picker"' in page and "Try again" in words
    assert "Market hours unknown" in words


def test_calendar_that_does_not_reach_far_enough_also_asks_to_try_again(web: WebHarness) -> None:
    # The sample ends on 6 Dec, so a 1-month end can't be checked: never guess (criterion 9).
    page = web.client.get("/").text
    assert _keys(page) == []
    assert "Can't check market hours right now" in _text(page)


def test_picker_fragment_has_no_page_chrome_and_refreshes_the_header(web: WebHarness) -> None:
    _extend_calendar(web)
    response = web.client.get("/picker")
    assert response.status_code == 200
    assert "<html" not in response.text and "<footer" not in response.text
    assert _keys(response.text) == ["15m", "1h", "1d", "1w", "1mo"]
    assert 'hx-swap-oob="outerHTML"' in response.text and 'id="market"' in response.text
    assert "Market open" in response.text


def test_try_again_recovers_once_the_calendar_loads(web: WebHarness) -> None:
    _extend_calendar(web)
    web.provider.calendar_available = False
    broken = web.client.get("/picker").text
    assert _keys(broken) == [] and "Market hours unknown" in broken
    web.provider.calendar_available = True
    fixed = web.client.get("/picker").text
    assert _keys(fixed) == ["15m", "1h", "1d", "1w", "1mo"] and "Market open" in fixed


# ---- Your predictions: the status request (criterion 22) ----


def _rows(web: WebHarness, ids: list[object]) -> list[str]:
    response = web.client.get("/predictions/status", params={"ids": ",".join(str(i) for i in ids)})
    assert response.status_code == 200
    return re.findall(r"<li .*?</li>", response.text, re.S)


def test_a_pending_row(web: WebHarness) -> None:
    p = add_prediction(web.session)
    (row,) = _rows(web, [p.id])
    assert f'data-id="{p.id}"' in row and 'data-state="pending"' in row
    assert f'href="/p/{p.id}"' in row
    words = _text(row)
    assert "AAPL" in words and "Apple Inc." in words and "1h" in words
    assert "UP 50%" in words and "Tue 3 Dec, 14:12 ET" in words
    assert "Pending" in words and "result ~15:27 ET today" in words


@pytest.mark.parametrize(
    ("outcome", "state", "word", "end"),
    [
        ("yes", "yes", "Yes", "233.12"),
        ("no", "no", "No", "230.00"),
        ("no_change", "nochange", "No change", "231.40"),
    ],
)
def test_a_scored_row_shows_its_mark_word_and_prices(
    web: WebHarness, outcome: str, state: str, word: str, end: str
) -> None:
    p = add_scored(web.session, outcome, end)
    (row,) = _rows(web, [p.id])
    assert f'data-state="{state}"' in row
    words = _text(row)
    assert word in words and f"$231.40 → ${end}" in words
    assert "Pending" not in words and "<svg" in row


def test_an_unknown_id_is_not_found_and_marked_for_removal(web: WebHarness) -> None:
    ghost = missing_id()
    (row,) = _rows(web, [ghost])
    assert 'data-missing="1"' in row and f'data-id="{ghost}"' in row
    words = _text(row)
    assert "Not found" in words and "This prediction isn't on the server any more" in words
    assert "<svg" not in row and "href=" not in row  # no mark, nowhere to go


def test_a_malformed_id_is_also_not_found_and_never_echoed_as_markup(web: WebHarness) -> None:
    rows = _rows(web, ["not-an-id", "<b>x</b>"])
    assert len(rows) == 2 and all('data-missing="1"' in r for r in rows)
    assert "<b>x</b>" not in "".join(rows)


def test_rows_come_back_in_the_order_asked_and_repeats_are_dropped(web: WebHarness) -> None:
    older = add_prediction(web.session, ticker="MSFT")
    newer = add_prediction(web.session, ticker="NVDA")
    rows = _rows(web, [newer.id, missing_id(), older.id, newer.id])
    assert len(rows) == 3
    assert "NVDA" in rows[0] and 'data-missing="1"' in rows[1] and "MSFT" in rows[2]


def test_only_the_first_50_ids_are_answered(web: WebHarness) -> None:
    ids = [missing_id() for _ in range(60)]
    rows = _rows(web, ids)
    assert len(rows) == 50
    assert [re.search(r'data-id="([^"]+)"', r).group(1) for r in rows] == ids[:50]  # type: ignore[union-attr]


def test_no_ids_gives_no_rows(web: WebHarness) -> None:
    assert _rows(web, []) == []


def test_the_status_request_only_reads_and_never_touches_prices(web: WebHarness) -> None:
    p = add_prediction(web.session)
    before = web.session.execute(sql("select count(*) from prediction")).scalar()

    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("the status request must not ask the price provider for anything")

    web.provider.get_bars = boom  # type: ignore[method-assign]
    web.provider.get_calendar = boom  # type: ignore[method-assign]
    assert len(_rows(web, [p.id])) == 1
    after = web.session.execute(sql("select count(*) from prediction")).scalar()
    assert before == after


def test_a_scored_prediction_is_updated_in_place_on_the_next_check(web: WebHarness) -> None:
    p = add_prediction(web.session)
    assert 'data-state="pending"' in _rows(web, [p.id])[0]
    p.status, p.outcome = "scored", "yes"
    p.start_price, p.end_price = Decimal("100"), Decimal("101")
    web.session.flush()
    row = _rows(web, [p.id])[0]
    assert 'data-state="yes"' in row and "$100.00 → $101.00" in _text(row)


def test_predict_then_list_shows_the_new_prediction_as_pending(web: WebHarness) -> None:
    """The loop the page runs: Predict, then ask for that ID's row."""
    _extend_calendar(web)
    ensure_stand_in(web.session)
    made = web.client.post("/predict", json={"ticker": "AAPL", "timeframe": "1h"})
    assert made.status_code == 201
    body = made.json()
    assert body["confidence_percent"] == 50 and body["direction"] == "up"
    assert body["result_due_text"] == "15:35 ET today"
    (row,) = _rows(web, [body["id"]])
    assert 'data-state="pending"' in row and "AAPL" in row
