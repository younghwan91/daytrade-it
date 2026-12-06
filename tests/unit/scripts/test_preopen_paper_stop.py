"""#17: the 08:45 preopen check must FAIL while `data/paper_STOP` is present in paper mode.

The scoring-failure auto-stop writes paper_STOP; the paper daemon then stops polling news
and the file survives into the next day, so the forward gate's only input (the paper
ledger) stopped without an alert -- preopen only looked at `data/live_STOP`. These tests
run the sourced check with bash against temp files (no data/, no network).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
PREOPEN = REPO / "scripts" / "preopen_check.sh"
DAEMON = REPO / "scripts" / "news_signal_daemon.sh"
LIB = REPO / "scripts" / "shlib" / "paper_stop_check.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")

PAPER_LINE = "uv run python scripts/news_signal_poller.py --execute --paper"
LIVE_LINE = "uv run python scripts/news_signal_poller.py --execute --confirm-real"


def _check(tmp_path: Path, run_line: str, stop_file: Path) -> subprocess.CompletedProcess[str]:
    script = (
        "set -uo pipefail\n"
        "FAIL=0\n"
        'ok() { printf "OK %s\\n" "$*"; }\n'
        'bad() { printf "FAIL %s\\n" "$*"; FAIL=$((FAIL + 1)); }\n'
        f'. "{LIB}"\n'
        'paper_stop_check "$1" "$2"\n'
        'echo "fails=$FAIL"\n'
    )
    return subprocess.run(
        [BASH or "bash", "-c", script, "check", run_line, str(stop_file)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        cwd=tmp_path,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        check=False,
    )


def _daemon_run_line() -> str:
    """The daemon's real poller line, extracted like preopen does (comments skipped)."""
    return next(
        line
        for line in DAEMON.read_text().splitlines()
        if not line.lstrip().startswith("#") and "news_signal_poller.py" in line
    )


def test_paper_stop_fails_and_shows_why(tmp_path: Path) -> None:
    stop = tmp_path / "paper_STOP"
    stop.write_text(
        "2026-12-07T09:12:00+09:00 판정 연속 실패 10 회로 신규 진입을 자동 중단한다.\n"
        "마지막 오류: RuntimeError: credit balance is too low\n"
    )
    proc = _check(tmp_path, PAPER_LINE, stop)
    assert proc.returncode == 0, proc.stderr
    assert "fails=1" in proc.stdout
    assert "FAIL 종이 정지 파일 있음" in proc.stdout
    assert "credit balance is too low" in proc.stdout  # last error printed
    assert "09:12:00" in proc.stdout  # stop time printed
    assert stop.exists()  # read-only: preopen never deletes a stop file


def test_no_paper_stop_is_ok(tmp_path: Path) -> None:
    proc = _check(tmp_path, PAPER_LINE, tmp_path / "paper_STOP")
    assert "fails=0" in proc.stdout
    assert "OK 종이 정지 파일 없음" in proc.stdout
    assert not (tmp_path / "paper_STOP").exists()  # and never creates one


def test_live_daemon_skips_the_paper_switch(tmp_path: Path) -> None:
    stop = tmp_path / "paper_STOP"
    stop.write_text("x\n")
    proc = _check(tmp_path, LIVE_LINE, stop)
    assert "fails=0" in proc.stdout


def test_current_daemon_line_is_paper_so_the_check_is_live(tmp_path: Path) -> None:
    """With today's cron exec line, a paper_STOP must turn preopen red."""
    stop = tmp_path / "paper_STOP"
    stop.write_text("x\n")
    run_line = _daemon_run_line()
    assert "--paper" in run_line
    assert "fails=1" in _check(tmp_path, run_line, stop).stdout


def test_preopen_wires_the_check_to_data_paper_stop() -> None:
    src = PREOPEN.read_text()
    assert ". scripts/shlib/paper_stop_check.sh" in src
    assert 'paper_stop_check "$DAEMON_RUN_LINE" data/paper_STOP' in src
    # The check runs after DAEMON_RUN_LINE is set.
    assert src.index("DAEMON_RUN_LINE=") < src.index("paper_stop_check ")
