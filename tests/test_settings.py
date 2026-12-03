from pathlib import Path

import pytest

from stock_predictor.config import load_settings

ROOT = Path(__file__).resolve().parent.parent
SETTING_NAMES = {
    "ALPACA_API_KEY_ID",
    "ALPACA_API_SECRET_KEY",
    "DATABASE_URL",
    "RATE_LIMIT_PER_IP_PER_HOUR",
    "RATE_LIMIT_GLOBAL_PER_HOUR",
    "TRUST_FORWARDED_IP",
    "IP_HASH_SALT",
}


def _env_example() -> dict[str, str]:
    pairs = {}
    for line in (ROOT / ".env.example").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            key, _, value = line.partition("=")
            pairs[key] = value
    return pairs


def test_env_example_lists_every_setting_and_ci_can_use_it_unchanged() -> None:
    pairs = _env_example()
    assert set(pairs) == SETTING_NAMES
    assert pairs["ALPACA_API_KEY_ID"] == ""
    assert pairs["ALPACA_API_SECRET_KEY"] == ""
    assert pairs["DATABASE_URL"].endswith("@localhost:5432/stock")
    assert not any(value[:1] in {'"', "'"} for value in pairs.values())


def test_env_file_is_git_ignored_but_the_example_is_not() -> None:
    lines = (ROOT / ".gitignore").read_text().splitlines()
    assert ".env" in lines
    assert "!.env.example" in lines


def test_empty_alpaca_keys_mean_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALPACA_API_KEY_ID", "")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "")
    settings = load_settings()
    assert settings.alpaca_api_key_id is None
    assert not settings.alpaca_configured


def test_defaults_and_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RATE_LIMIT_PER_IP_PER_HOUR")
    monkeypatch.setenv("TRUST_FORWARDED_IP", "true")
    settings = load_settings()
    assert settings.rate_limit_per_ip_per_hour == 30
    assert settings.rate_limit_global_per_hour == 1000
    assert settings.trust_forwarded_ip is True
