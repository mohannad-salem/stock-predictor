"""Criterion 21 (every state of /p/<id>), criterion 20 and 20b (the notice and the gauge, D-060),
and the header and footer every page has (D-019, D-026). The clock is moved, never waited for."""

# ruff: noqa: F811, F401
# (`web` is a fixture: imported to register it, then taken as an argument.)

import html as html_lib
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from stock_predictor.db.tables import ModelAccuracy, ModelVersion
from stock_predictor.web import prediction as prediction_module
from tests.web_support import (
    NOW,
    WebHarness,
    add_prediction,
    add_scored,
    ensure_stand_in,
    missing_id,
    web,
)


def _page(web: WebHarness, prediction_id: object) -> tuple[int, str]:
    response = web.client.get(f"/p/{prediction_id}")
    return response.status_code, response.text


# ---- the states ----


def test_pending_with_start_price_pending(web: WebHarness) -> None:
    p = add_prediction(web.session)
    status, html = _page(web, p.id)
    assert status == 200
    assert "Start price pending" in html
    assert "Filled in about 15 minutes after the prediction was made." in html
    assert "pending until <b>15:27 ET today</b>" in html
    assert "Pending" in html
    assert "AAPL" in html and "Apple Inc." in html and "1 hour" in html
    assert "Made Tue 3 Dec, 14:12 ET" in html
    assert "This page checks for the result by itself while it's open." in html
    assert "The result is late" not in html


def test_pending_with_start_price_known(web: WebHarness) -> None:
    p = add_prediction(
        web.session,
        start_price=Decimal("231.40"),
        start_price_time=NOW - timedelta(minutes=9),
    )
    _, html = _page(web, p.id)
    assert "$231.40" in html
    assert "at 14:11 ET" in html
    assert "Start price pending" not in html
    assert "pending until <b>15:27 ET today</b>" in html


def test_late_keeps_pending_and_says_so_without_an_error(web: WebHarness) -> None:
    p = add_prediction(web.session)
    web.now = NOW + timedelta(hours=2)  # past the 15:27 ET due time
    _, html = _page(web, p.id)
    assert "The result is late. It appears as soon as scoring catches up." in html
    assert "Pending" in html
    assert 'class="error' not in html and "error-soft" not in html
    assert "hx-get" in html  # still checking


def test_yes(web: WebHarness) -> None:
    p = add_scored(web.session, "yes", "231.88")
    _, html = _page(web, p.id)
    assert "Yes" in html and "No change" not in html
    assert (
        "It said <b>UP</b>. The price went from $231.40 at 13:19 ET to $231.88 at 14:15 ET." in html
    )
    assert "Checked 14:20 ET" in html or "Checked Tue 3 Dec, 14:20 ET" in html
    assert "hx-get" not in html
    assert "checks for the result by itself" not in html


def test_no(web: WebHarness) -> None:
    p = add_scored(web.session, "no", "230.95")
    _, html = _page(web, p.id)
    assert ">No<" in html.replace("</svg>", "<").replace("<div", "<") or "No</div>" in html
    assert "The price went from $231.40 at 13:19 ET to $230.95 at 14:15 ET." in html
    assert "hx-get" not in html


def test_no_change(web: WebHarness) -> None:
    p = add_scored(web.session, "no_change", "231.40")
    _, html = _page(web, p.id)
    assert "No change" in html
    assert (
        "The price ended exactly where it started, so this result doesn't count towards accuracy."
        in html
    )
    assert "hx-get" not in html


def test_each_result_has_its_own_mark_and_word(web: WebHarness) -> None:
    """Shape plus word, never colour alone (docs/design.md)."""
    marks = {}
    for outcome, end in (("yes", "231.88"), ("no", "230.95"), ("no_change", "231.40")):
        p = add_scored(web.session, outcome, end)
        _, html = _page(web, p.id)
        marks[outcome] = html.split('<div class="v res">')[1].split("</div>")[0]
    assert len(set(marks.values())) == 3
    assert "Yes" in marks["yes"] and "No change" in marks["no_change"]
    assert marks["no"].endswith("No")


def test_not_found_unknown_and_malformed_ids(web: WebHarness) -> None:
    for bad in (missing_id(), "not-an-id", "123"):
        status, html = _page(web, bad)
        assert status == 404
        assert "No prediction at this link" in html
        assert "Check the link, or make a new prediction." in html
        assert 'href="/"' in html
        assert "Not financial advice." in html  # the normal footer
        assert "Stock<br>Predictor" in html  # the normal header


def test_server_error_is_500_with_header_footer_and_no_raw_text(
    web: WebHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    p = add_prediction(web.session)

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("secret internal detail 0xDEADBEEF")

    monkeypatch.setattr(prediction_module, "prediction_view", boom)
    status, html = _page(web, p.id)
    assert status == 500
    assert "Something went wrong on our side. Try reloading in a minute." in html
    assert "secret internal detail" not in html and "0xDEADBEEF" not in html
    assert "Traceback" not in html
    assert "Not financial advice." in html
    assert "Stock<br>Predictor" in html


def test_works_for_anyone_with_the_link(web: WebHarness) -> None:
    p = add_prediction(web.session)
    response = web.client.get(f"/p/{p.id}", headers={"cookie": ""})
    assert response.status_code == 200
    assert "set-cookie" not in response.headers  # no identity, nothing added to anyone's list
    assert "requester" not in response.text and "hash" not in response.text.lower()


# ---- the 60-second status check (D-047, D-053) ----


def test_pending_page_polls_every_60_seconds_while_visible(web: WebHarness) -> None:
    p = add_prediction(web.session)
    _, html = _page(web, p.id)
    assert f'hx-get="/p/{p.id}/status"' in html
    assert "every 60s [document.visibilityState === 'visible']" in html
    assert 'hx-swap="outerHTML"' in html
    assert '<script src="/static/htmx.min.js"' in html


def test_status_fragment_swaps_in_the_new_state_then_stops(web: WebHarness) -> None:
    p = add_prediction(web.session)
    fragment = web.client.get(f"/p/{p.id}/status")
    assert fragment.status_code == 200
    assert "<html" not in fragment.text and "Stock<br>Predictor" not in fragment.text
    assert "hx-get" in fragment.text and "Start price pending" in fragment.text

    p.start_price = Decimal("231.40")
    p.start_price_time = NOW - timedelta(minutes=9)
    web.session.flush()
    assert "$231.40" in web.client.get(f"/p/{p.id}/status").text

    p.status, p.outcome = "scored", "yes"
    p.end_price, p.end_price_time, p.scored_at = Decimal("231.88"), NOW, NOW
    web.session.flush()
    done = web.client.get(f"/p/{p.id}/status")
    assert "It said <b>UP</b>" in done.text
    assert "hx-get" not in done.text  # polling stops once scored


def test_status_for_unknown_id_is_404(web: WebHarness) -> None:
    assert web.client.get(f"/p/{missing_id()}/status").status_code == 404
    assert web.client.get("/p/nope/status").status_code == 404


def test_status_check_makes_no_price_calls(web: WebHarness) -> None:
    """It only reads our database (D-047): the fragment never asks the provider for bars."""
    p = add_prediction(web.session)

    def no_bars(*args: object, **kwargs: object) -> None:
        raise AssertionError("the status check asked for prices")

    web.provider.get_bars = no_bars  # type: ignore[method-assign]
    assert web.client.get(f"/p/{p.id}/status").status_code == 200
    assert web.client.get(f"/p/{p.id}").status_code == 200


# ---- the notice and the gauge (criteria 20, 20b, D-060) ----


def test_notice_is_looked_up_by_version_and_timeframe_and_says_test_data(
    web: WebHarness,
) -> None:
    p = add_prediction(web.session, timeframe="1h")
    _, html = _page(web, p.id)
    assert (
        "Experimental model, not financial advice. Tested accuracy for 1 hour: 54% "
        "(coin flip is 50%). Measured on test data, not real prices." in html
    )
    p4 = add_prediction(web.session, timeframe="4h")
    _, html4 = _page(web, p4.id)
    assert "Tested accuracy for 4 hours: 63% (coin flip is 50%)." in html4


def test_notice_leaves_out_test_data_when_accuracy_is_from_real_data(
    web: WebHarness,
) -> None:
    ensure_stand_in(web.session)
    web.session.add(
        ModelVersion(id="real-1", kind="logistic", trained_at=NOW, accuracy_source="real_data")
    )
    web.session.flush()
    web.session.add(
        ModelAccuracy(model_version_id="real-1", timeframe="1h", accuracy=0.57, sample_size=900)
    )
    web.session.flush()
    p = add_prediction(web.session, model_version_id="real-1")
    _, html = _page(web, p.id)
    assert "Tested accuracy for 1 hour: 57% (coin flip is 50%)." in html
    assert "Measured on test data" not in html


def test_sample_size_zero_shows_no_test_data_and_no_accuracy_bar(web: WebHarness) -> None:
    """D-060: the stored 0.5 for stand-in-1's 1mo is ignored and never shown."""
    p = add_prediction(web.session, timeframe="1mo", probability=0.5)
    _, html = _page(web, p.id)
    assert (
        "Experimental model, not financial advice. Tested accuracy for 1 month: "
        "no test data yet (coin flip is 50%)." in html
    )
    assert "Measured on test data" not in html
    assert 'data-gauge="accuracy"' not in html  # no Tested accuracy bar
    assert "Tested accuracy</span>" not in html
    assert "This call" in html  # the call bar stays
    assert "g-coin" in html and "Coin flip 50" in html  # and so does the 50% line


def test_gauge_has_both_bars_when_there_is_test_data(web: WebHarness) -> None:
    p = add_prediction(web.session, timeframe="1w")
    _, html = _page(web, p.id)
    assert 'data-gauge="accuracy"' in html
    assert "width:66%" in html  # tested accuracy bar
    assert "width:50%" in html  # this call bar
    assert html.count("g-coin") >= 2


def test_notice_in_every_state(web: WebHarness) -> None:
    pending = add_prediction(web.session)
    done = add_scored(web.session, "yes", "231.88")
    for p in (pending, done):
        _, html = _page(web, p.id)
        assert "Tested accuracy for 1 hour: 54%" in html


# ---- the header: market readout (criterion 9, D-026) ----


def _market(html: str) -> list[str]:
    block = html.split('class="mkt"')[1].split("</dl>")[0]
    return [html_lib.unescape(part.split("</dd>")[0]) for part in block.split("<dd>")[1:]]


def test_header_market_open(web: WebHarness) -> None:
    _, html = _page(web, missing_id())
    assert _market(html) == ["Market open", "Tue 3 Dec · 14:20 ET", "closes 16:00 ET"]


def test_header_market_open_on_a_half_day(web: WebHarness) -> None:
    web.now = datetime(2024, 11, 29, 17, 0, tzinfo=UTC)  # 12:00 ET, close 13:00
    _, html = _page(web, missing_id())
    assert _market(html) == ["Market open", "Fri 29 Nov · 12:00 ET", "closes 13:00 ET"]


def test_header_market_closed_at_the_weekend_and_after_hours(web: WebHarness) -> None:
    web.now = datetime(2024, 11, 30, 17, 0, tzinfo=UTC)  # Saturday
    _, html = _page(web, missing_id())
    assert _market(html) == ["Market closed", "Sat 30 Nov · 12:00 ET", "opens Mon 09:30 ET"]
    web.now = datetime(2024, 12, 3, 22, 0, tzinfo=UTC)  # Tuesday 17:00 ET
    _, html = _page(web, missing_id())
    assert _market(html) == ["Market closed", "Tue 3 Dec · 17:00 ET", "opens Wed 09:30 ET"]


def test_header_market_on_a_holiday_opens_the_next_trading_day(web: WebHarness) -> None:
    web.now = datetime(2024, 11, 28, 17, 0, tzinfo=UTC)  # Thanksgiving
    _, html = _page(web, missing_id())
    assert _market(html) == ["Market closed", "Thu 28 Nov · 12:00 ET", "opens Fri 09:30 ET"]


def test_header_when_the_calendar_is_unavailable(web: WebHarness) -> None:
    web.provider.calendar_available = False
    _, html = _page(web, missing_id())
    assert _market(html) == [
        "Market hours unknown",
        "Tue 3 Dec · 14:20 ET",
        "the calendar didn't load",
    ]


def test_header_when_the_calendar_does_not_cover_today(web: WebHarness) -> None:
    web.now = datetime(2026, 12, 3, 19, 20, tzinfo=UTC)
    _, html = _page(web, missing_id())
    assert _market(html)[0] == "Market hours unknown"


def test_header_never_takes_a_page_down(web: WebHarness) -> None:
    p = add_prediction(web.session)

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("calendar read failed")

    web.provider.get_calendar = broken  # type: ignore[method-assign]
    status, html = _page(web, p.id)
    assert status == 200
    assert "Market hours unknown" in html


# ---- the footer on every page (D-019) ----


def test_footer_and_wordmark_on_every_page(
    web: WebHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = add_prediction(web.session)
    pages = [_page(web, p.id), _page(web, missing_id())]
    monkeypatch.setattr(prediction_module, "prediction_view", lambda *a, **k: 1 / 0)
    pages.append(_page(web, p.id))
    assert [status for status, _ in pages] == [200, 404, 500]
    for _, html in pages:
        assert "<strong>Not financial advice.</strong> An experiment with a simple model." in html
        assert "Don't trade on it." in html
        assert 'href="https://github.com/mohannad-salem/stock-predictor"' in html
        assert '<a class="wordmark" href="/">' in html
