"""#22: the daemon's key loading must never print a value into the daemon log.

`export $(grep ... | xargs)` turned into a bare `export` when grep matched nothing, and
bare `export` prints every exported variable (`declare -x NAME="value"`) -- with
ANTHROPIC_API_KEY missing, the Kiwoom keys exported one line earlier went into
`data/news_signal_daemon.log`. These tests run the real script and loader with bash
against temp fixture files (no real .env, no data/, no network) and stop before the
poller launch: every case below exits at a missing-key or missing-KR_QUANT_DB check.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
DAEMON = REPO / "scripts" / "news_signal_daemon.sh"
PREOPEN = REPO / "scripts" / "preopen_check.sh"
LIB = REPO / "scripts" / "shlib" / "load_env_keys.sh"
NIGHTLY = REPO / "scripts" / "run_nightly.sh"
CRONTAB = REPO / "deploy" / "crontab.simnode"
BASH = shutil.which("bash")

#: Exported into the child's environment: a bare `export` would print it.
SENTINEL = "sentinel-must-not-leak-7f3a9c"
KIWOOM_KEY = "kiwoom-key-must-not-leak-1b2c"
KIWOOM_SECRET = "kiwoom-secret-must-not-leak-3d4e"  # pragma: allowlist secret
ANTHROPIC_KEY = "anthropic-key-must-not-leak-5f6a"

#: `NAME=value`, `declare -x NAME=...` or `export NAME=...` at the start of a line.
_KV_LINE = re.compile(r"^(?:declare -x |export )?[A-Za-z_][A-Za-z0-9_]*=", re.MULTILINE)
#: The loader's per-key message (`load_env_keys.sh`).
_MISSING_NAME = re.compile(r"필수 키 없음: (\S+)")

needs_bash = pytest.mark.skipif(BASH is None, reason="bash not available")


def _env(home: Path) -> dict[str, str]:
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home), "LEAK": SENTINEL}


def _fake_checkout(tmp_path: Path, airflow_env: str) -> Path:
    """`<tmp>/daytrade-it/scripts/...` next to `<tmp>/quant-airflow/.env`, like simnode."""
    repo = tmp_path / "daytrade-it"
    (repo / "scripts" / "shlib").mkdir(parents=True)
    shutil.copy(DAEMON, repo / "scripts" / DAEMON.name)
    shutil.copy(LIB, repo / "scripts" / "shlib" / LIB.name)
    (repo / ".env").write_text("")
    (tmp_path / "quant-airflow").mkdir()
    (tmp_path / "quant-airflow" / ".env").write_text(airflow_env)
    return repo


def _run_daemon(tmp_path: Path, airflow_env: str) -> subprocess.CompletedProcess[str]:
    repo = _fake_checkout(tmp_path, airflow_env)
    return subprocess.run(
        [BASH or "bash", str(repo / "scripts" / DAEMON.name)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        env=_env(tmp_path),
        check=False,
    )


def _assert_no_value_printed(out: str, *values: str) -> None:
    assert _KV_LINE.search(out) is None, out
    for value in (SENTINEL, *values):
        assert value not in out


@needs_bash
@pytest.mark.skipif(shutil.which("flock") is None, reason="flock not available")
class TestDaemonScript:
    def test_empty_env_file_prints_names_only_and_exits_before_launch(self, tmp_path: Path) -> None:
        proc = _run_daemon(tmp_path, "")
        out = proc.stdout + proc.stderr
        assert proc.returncode == 1
        _assert_no_value_printed(out)
        for name in ("KIWOOM_APP_KEY", "KIWOOM_APP_SECRET", "ANTHROPIC_API_KEY"):
            assert name in proc.stderr
        assert "데몬 시작 안 함" in proc.stderr
        assert "뉴스 신호 데몬 시작" not in out  # the poller loop never started

    def test_missing_anthropic_key_does_not_leak_the_kiwoom_keys(self, tmp_path: Path) -> None:
        """The issue's exact case: Kiwoom keys present, ANTHROPIC_API_KEY absent."""
        proc = _run_daemon(
            tmp_path, f'KIWOOM_APP_KEY="{KIWOOM_KEY}"\nKIWOOM_APP_SECRET="{KIWOOM_SECRET}"\n'
        )
        out = proc.stdout + proc.stderr
        assert proc.returncode == 1
        _assert_no_value_printed(out, KIWOOM_KEY, KIWOOM_SECRET)
        assert "ANTHROPIC_API_KEY" in proc.stderr
        assert "KIWOOM_APP_KEY" not in proc.stderr  # only the missing name is reported

    def test_all_keys_present_passes_the_key_check_silently(self, tmp_path: Path) -> None:
        """Keys load; the run then stops at the (absent) KR_QUANT_DB, before the poller."""
        proc = _run_daemon(
            tmp_path,
            f'KIWOOM_APP_KEY="{KIWOOM_KEY}"\nKIWOOM_APP_SECRET={KIWOOM_SECRET}\n'
            f"ANTHROPIC_API_KEY='{ANTHROPIC_KEY}'\n",
        )
        out = proc.stdout + proc.stderr
        assert proc.returncode == 1
        _assert_no_value_printed(out, KIWOOM_KEY, KIWOOM_SECRET, ANTHROPIC_KEY)
        assert "필수 키" not in proc.stderr
        assert "KR_QUANT_DB" in proc.stderr
        assert "뉴스 신호 데몬 시작" not in out


def _run_lib(tmp_path: Path, body: str) -> subprocess.CompletedProcess[str]:
    script = f'set -euo pipefail\n. "{LIB}"\n{body}\n'
    return subprocess.run(
        [BASH or "bash", "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        env=_env(tmp_path),
        cwd=tmp_path,
        check=False,
    )


@needs_bash
class TestLoadEnvKeys:
    def test_strips_quotes_cr_and_trailing_space_like_xargs_did(self, tmp_path: Path) -> None:
        (tmp_path / "e").write_text("A=\"dq\"\nB='sq'\nC=plain  \r\nA=second\n")
        proc = _run_lib(tmp_path, 'load_env_keys e A B C\nprintf "%s|%s|%s\\n" "$A" "$B" "$C"')
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout == "dq|sq|plain\n"  # first match wins
        assert proc.stderr == ""

    def test_exports_to_child_processes(self, tmp_path: Path) -> None:
        (tmp_path / "e").write_text("A=v\n")
        proc = _run_lib(tmp_path, 'load_env_keys e A\nbash -c \'printf "%s" "$A"\'')
        assert proc.stdout == "v"

    def test_missing_or_empty_keys_return_1_under_set_e_and_name_each(self, tmp_path: Path) -> None:
        """grep's exit 1 under pipefail must not kill the caller; every key is checked."""
        (tmp_path / "e").write_text('A=v\nEMPTY=""\n')
        proc = _run_lib(
            tmp_path,
            "if load_env_keys e MISSING A EMPTY; then echo loaded; else echo rc=$?; fi",
        )
        assert proc.stdout == "rc=1\n"
        assert _MISSING_NAME.findall(proc.stderr) == ["MISSING", "EMPTY"]
        assert "=" not in proc.stderr

    def test_unreadable_file_names_every_key(self, tmp_path: Path) -> None:
        proc = _run_lib(
            tmp_path, "if load_env_keys nope X Y; then echo loaded; else echo rc=$?; fi"
        )
        assert proc.stdout == "rc=1\n"
        assert _MISSING_NAME.findall(proc.stderr) == ["X", "Y"]


def test_no_shell_script_exports_a_command_substitution() -> None:
    """Guard: `export $(...)` with an empty result prints the whole environment.

    Covers the cron file too: its 18:30 nightly line used the same pattern.
    """
    pattern = re.compile(r"\bexport\s+\$\(")
    offenders = [
        f"{path.relative_to(REPO)}:{n}"
        for path in [*sorted((REPO / "scripts").rglob("*.sh")), CRONTAB]
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if not line.lstrip().startswith("#") and pattern.search(line)
    ]
    assert offenders == []


def test_daemon_and_preopen_use_the_loader() -> None:
    for script in (DAEMON, PREOPEN, NIGHTLY):
        assert ". scripts/shlib/load_env_keys.sh" in script.read_text()


def test_nightly_cron_line_runs_the_wrapper() -> None:
    nightly = [line for line in CRONTAB.read_text().splitlines() if "kqc nightly" in line]
    runs = [line for line in CRONTAB.read_text().splitlines() if "run_nightly.sh" in line]
    assert not [line for line in nightly if not line.lstrip().startswith("#")]
    assert [line for line in runs if not line.lstrip().startswith("#")]


@needs_bash
class TestExportEnvFile:
    def test_exports_every_key_without_printing_values(self, tmp_path: Path) -> None:
        env_file = tmp_path / "airflow.env"
        env_file.write_text(
            "# comment\n"
            "\n"
            f'KR_QUANT_DB="{SENTINEL}-dsn"\n'  # pragma: allowlist secret
            f"export KIWOOM_APP_KEY='{KIWOOM_KEY}'\r\n"  # pragma: allowlist secret
            f"PLAIN={ANTHROPIC_KEY}   \n"
            "not a kv line\n"
            "LAST=no-trailing-newline"
        )
        proc = _run_lib(
            tmp_path,
            f'export_env_file "{env_file}"\n'
            'printf "%s|%s|%s|%s\\n" "${#KR_QUANT_DB}" "${#KIWOOM_APP_KEY}" "${#PLAIN}" "$LAST"\n'
            'bash -c \'[ "$KIWOOM_APP_KEY" = "$0" ] && echo child-ok\' '
            f'"{KIWOOM_KEY}"',
        )
        assert proc.returncode == 0, proc.stderr
        lengths, child = proc.stdout.splitlines()
        assert lengths == (
            f"{len(SENTINEL) + 4}|{len(KIWOOM_KEY)}|{len(ANTHROPIC_KEY)}|no-trailing-newline"
        )
        assert child == "child-ok"
        assert proc.stderr == ""

    @pytest.mark.parametrize("content", [None, "", "# only a comment\n"])
    def test_missing_or_empty_file_fails_without_printing_env(
        self, tmp_path: Path, content: str | None
    ) -> None:
        env_file = tmp_path / "airflow.env"
        if content is not None:
            env_file.write_text(content)
        proc = _run_lib(
            tmp_path,
            f'if export_env_file "{env_file}"; then echo loaded; else echo rc=$?; fi',
        )
        assert proc.stdout == "rc=1\n"
        assert SENTINEL not in proc.stdout + proc.stderr
        assert not _KV_LINE.search(proc.stdout + proc.stderr)
