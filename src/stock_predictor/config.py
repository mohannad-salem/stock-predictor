"""Settings, read from environment variables only (D-035). Names are listed in .env.example."""

import os
from dataclasses import dataclass


def _text(name: str, default: str = "") -> str | None:
    """An environment variable, with empty meaning "not set"."""
    value = os.environ.get(name, "").strip()
    return value or (default or None)


def _flag(name: str, default: bool = False) -> bool:
    value = _text(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str
    alpaca_api_key_id: str | None
    alpaca_api_secret_key: str | None
    rate_limit_per_ip_per_hour: int
    rate_limit_global_per_hour: int
    trust_forwarded_ip: bool
    ip_hash_salt: str | None

    @property
    def alpaca_configured(self) -> bool:
        return bool(self.alpaca_api_key_id and self.alpaca_api_secret_key)


def load_settings() -> Settings:
    database_url = _text("DATABASE_URL")
    if database_url is None:
        raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and load it.")
    return Settings(
        database_url=database_url,
        alpaca_api_key_id=_text("ALPACA_API_KEY_ID"),
        alpaca_api_secret_key=_text("ALPACA_API_SECRET_KEY"),
        rate_limit_per_ip_per_hour=int(_text("RATE_LIMIT_PER_IP_PER_HOUR", "30") or 30),
        rate_limit_global_per_hour=int(_text("RATE_LIMIT_GLOBAL_PER_HOUR", "1000") or 1000),
        trust_forwarded_ip=_flag("TRUST_FORWARDED_IP"),
        ip_hash_salt=_text("IP_HASH_SALT"),
    )
