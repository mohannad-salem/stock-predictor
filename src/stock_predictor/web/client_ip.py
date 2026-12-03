"""Who is asking: the one place that works out the client IP and hashes it (D-027, D-033).

Nothing else in the app reads an address from a request. The raw address is never stored or
logged; only `hash_ip` output is saved, as `requester_ip_hash`.
"""

import hashlib
import hmac
import ipaddress

from fastapi import Request

FORWARDED_HEADER = "x-forwarded-for"
UNKNOWN = "unknown"


def _valid(candidate: str) -> str | None:
    try:
        return str(ipaddress.ip_address(candidate.strip()))
    except ValueError:
        return None


def client_ip(request: Request, trust_forwarded_ip: bool) -> str:
    """The caller's IP address.

    With `trust_forwarded_ip` off (the default), it is the address of the connection itself and
    the forwarded header is ignored, because anyone can send that header. With it on, the host's
    proxy is trusted: the proxy appends the address it saw to the end of the header, so the last
    entry is the one to use (earlier entries were supplied by the client). If the header is
    missing or isn't an address, the connection's address is used.
    """
    if trust_forwarded_ip:
        header = request.headers.get(FORWARDED_HEADER, "")
        forwarded = _valid(header.rsplit(",", 1)[-1]) if header else None
        if forwarded is not None:
            return forwarded
    if request.client is None:
        return UNKNOWN
    return _valid(request.client.host) or request.client.host


def hash_ip(ip: str, salt: str | None) -> str:
    """A salted hash of the address (HMAC-SHA256, hex). The salt is IP_HASH_SALT."""
    if not salt:
        raise RuntimeError("IP_HASH_SALT is not set, so IP addresses can't be hashed.")
    return hmac.new(salt.encode(), ip.encode(), hashlib.sha256).hexdigest()
