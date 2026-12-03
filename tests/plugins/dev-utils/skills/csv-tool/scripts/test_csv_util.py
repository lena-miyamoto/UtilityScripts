"""Smoke tests for the csv-util.py standalone script.

The script is run directly with the current interpreter — no console entry
point or uv install is involved.
"""

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[6]
CSV_UTIL = REPO_ROOT / "plugins/dev-utils/skills/csv-tool/scripts/csv-util.py"


def _run(*args):
    return subprocess.run([sys.executable, str(CSV_UTIL), *args], capture_output=True, text=True)


def test_check_missing_file_exits_1(tmp_path):
    result = _run("check", str(tmp_path / "missing.csv"))
    assert result.returncode == 1, result.stderr
    assert "error:" in result.stderr
    assert "Traceback" not in result.stderr


def test_help_exits_0():
    result = _run("--help")
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
    assert "csv-tool" in result.stdout
    assert "stats" in result.stdout
