"""
Smoke tests for the pisen CLI.

pisen imported nothing for ``Path`` from April 2026 until 0.29.0, so every
command crashed with NameError. These tests run the commands that do not need
a deployed node.
"""

import subprocess
import sys
from pathlib import Path

import pytest

PISEN = Path(__file__).parent.parent / "bin" / "pisen"


@pytest.mark.parametrize("args", [["--version"], ["dashboard"], ["test"], ["--help"]])
def test_command_runs(args):
    result = subprocess.run([sys.executable, str(PISEN), *args], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stderr


def test_dashboard_mentions_login():
    result = subprocess.run([sys.executable, str(PISEN), "dashboard"], capture_output=True, text=True, timeout=30)
    assert "--set-password" in result.stdout
