"""preopen section 4: pytest errors are not "all passed" (A-15)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
LIB = REPO / "scripts" / "shlib" / "pytest_summary_check.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")


@pytest.mark.parametrize(
    ("summary", "verdict"),
    [
        ("===== 1403 passed, 13 skipped in 56.66s =====", "OK"),
        ("===== 31 failed, 1403 passed in 60s =====", "WARN"),
        ("===== 32 failed, 1403 passed in 60s =====", "FAIL"),
        ("===== 3 passed, 40 errors in 2s =====", "FAIL"),
        ("===== 31 failed, 1403 passed, 1 error in 60s =====", "FAIL"),
        ("===== 2 errors in 0.5s =====", "FAIL"),
        ("error: Failed to spawn: `pytest`", "FAIL"),
        ("", "FAIL"),
    ],
)
def test_summary_verdict(summary: str, verdict: str) -> None:
    script = (
        "set -uo pipefail\n"
        "ok() { echo OK; }\nwarn() { echo WARN; }\nbad() { echo FAIL; }\n"
        f'. "{LIB}"\npytest_summary_check "$1" 31\n'
    )
    done = subprocess.run(
        [str(BASH), "-c", script, "bash", summary], capture_output=True, text=True, check=True
    )
    assert (done.stdout.strip(), done.stderr) == (verdict, "")
