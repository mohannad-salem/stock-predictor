"""Criterion 6 on the real tree: `ruff check` finds no Alpaca import outside prices/ (D-056).

Uses `--isolated` off (the project's pyproject rule applies) and selects only the banned-import
rule, so it fails for exactly this reason and no other.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_no_module_outside_prices_imports_the_alpaca_client() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--no-cache",
            "--select",
            "TID251",
            "src",
            "scripts",
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert result.returncode == 0, result.stdout


def test_the_client_is_imported_only_in_prices() -> None:
    importers = sorted(
        str(path.relative_to(ROOT))
        for path in (ROOT / "src").rglob("*.py")
        if any(
            line.startswith(("import alpaca", "from alpaca"))
            for line in path.read_text(encoding="utf-8").splitlines()
        )
    )
    assert importers == ["src/stock_predictor/prices/alpaca_source.py"]
