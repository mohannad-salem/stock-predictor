"""The one place the client IP is worked out (criterion 15, D-027, D-033)."""

import pytest
from starlette.requests import Request

from stock_predictor.web.client_ip import client_ip, hash_ip


def request(host: str | None, forwarded: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded is not None else []
    scope = {
        "type": "http",
        "headers": headers,
        "client": (host, 50000) if host is not None else None,
    }
    return Request(scope)


def test_the_connection_address_is_used_by_default() -> None:
    assert client_ip(request("192.0.2.10", "203.0.113.9"), trust_forwarded_ip=False) == "192.0.2.10"


def test_the_last_forwarded_entry_is_used_when_trusted() -> None:
    # Earlier entries are whatever the client claimed; the proxy appended the last one.
    forwarded = "1.1.1.1, 203.0.113.9"
    assert client_ip(request("10.0.0.2", forwarded), trust_forwarded_ip=True) == "203.0.113.9"


@pytest.mark.parametrize("forwarded", [None, "", "not-an-address", "1.2.3.4,"])
def test_a_missing_or_bad_header_falls_back_to_the_connection(forwarded: str | None) -> None:
    assert client_ip(request("10.0.0.2", forwarded), trust_forwarded_ip=True) == "10.0.0.2"


def test_ipv6_is_normalised() -> None:
    assert (
        client_ip(request("10.0.0.2", "2001:DB8:0:0::1"), trust_forwarded_ip=True) == "2001:db8::1"
    )


def test_no_client_at_all_is_one_unknown_caller() -> None:
    assert client_ip(request(None), trust_forwarded_ip=False) == "unknown"


def test_the_hash_is_salted_and_stable() -> None:
    assert hash_ip("192.0.2.10", "a") == hash_ip("192.0.2.10", "a")
    assert hash_ip("192.0.2.10", "a") != hash_ip("192.0.2.10", "b")
    assert "192.0.2.10" not in hash_ip("192.0.2.10", "a")


def test_hashing_without_a_salt_fails_loudly() -> None:
    with pytest.raises(RuntimeError):
        hash_ip("192.0.2.10", None)
