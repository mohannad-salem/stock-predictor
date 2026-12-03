"""Criterion 6 / D-056: only src/stock_predictor/prices/ may import the Alpaca client."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CODE = "from alpaca.data.historical import StockHistoricalDataClient\n\nprint(StockHistoricalDataClient)\n"  # noqa: E501


def _ruff(filename: str, code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--no-cache",
            "--select",
            "TID251",
            "--stdin-filename",
            filename,
            "-",
        ],
        input=code,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )


@pytest.mark.parametrize(
    "filename",
    ["src/stock_predictor/worker.py", "src/stock_predictor/web/routes.py", "tests/test_x.py"],
)
def test_alpaca_import_outside_prices_is_rejected(filename: str) -> None:
    result = _ruff(filename, CODE)
    assert result.returncode != 0
    assert "TID251" in result.stdout


def test_alpaca_import_inside_prices_is_allowed() -> None:
    result = _ruff("src/stock_predictor/prices/client.py", CODE)
    assert result.returncode == 0, result.stdout
