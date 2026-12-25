"""shared.jsonl: skip unreadable JSONL lines, never glue a new row onto a truncated one (#19)."""

import json
import resource
import signal
from pathlib import Path

import pytest

from daytrade_it.shared.jsonl import append_jsonl_line, read_jsonl


def test_read_skips_bad_lines_and_keeps_rows_before_and_after(tmp_path: Path) -> None:
    path = tmp_path / "day.jsonl"
    path.write_bytes(
        b'{"event": "a"}\n'
        b'{"event": "b", "ti\n'  # cut mid-write
        b"\n"  # blank: ignored, not counted
        b'"just a string"\n'  # valid JSON, not an object
        b'{"event": "\xea\xb0"}\n'  # truncated UTF-8 character
        b"\x00\x00\x00\n"  # NUL tail after a crash
        b'{"event": "c", "reason": "\xec\xa7\x84\xec\x9e\x85"}\n'
        b'{"event": "d"'  # truncated last line, no newline
    )
    read = read_jsonl(path)
    assert [r["event"] for r in read.rows] == ["a", "c"]
    assert read.rows[1]["reason"] == "진입"
    assert [n for n, _ in read.numbered_rows] == [1, 7]
    assert read.bad_lines == [2, 4, 5, 6, 8]


def test_read_counts_rows_missing_a_required_key(tmp_path: Path) -> None:
    path = tmp_path / "day.jsonl"
    path.write_text('{"key": "x"}\n{"other": 1}\n{"key": "y"}\n', encoding="utf-8")
    read = read_jsonl(path, required_keys=("key",))
    assert [r["key"] for r in read.rows] == ["x", "y"]
    assert read.bad_lines == [2]


def test_read_clean_file_has_no_bad_lines(tmp_path: Path) -> None:
    path = tmp_path / "day.jsonl"
    path.write_text('{"event": "a"}\n{"event": "b"}\n', encoding="utf-8")
    read = read_jsonl(path)
    assert read.bad_lines == []
    assert read.rows == [{"event": "a"}, {"event": "b"}]


def test_append_creates_the_file_and_adds_one_line_per_row(tmp_path: Path) -> None:
    path = tmp_path / "day.jsonl"
    append_jsonl_line(path, '{"event": "a"}')
    append_jsonl_line(path, '{"event": "b", "reason": "진입"}')
    expected = '{"event": "a"}\n{"event": "b", "reason": "진입"}\n'
    assert path.read_text(encoding="utf-8") == expected


def test_append_after_truncated_last_line_starts_a_new_line(tmp_path: Path) -> None:
    path = tmp_path / "day.jsonl"
    # crash cut the last row
    path.write_text('{"event": "a"}\n{"event": "b", "ti', encoding="utf-8")
    append_jsonl_line(path, '{"event": "c"}')
    assert (
        path.read_text(encoding="utf-8") == '{"event": "a"}\n{"event": "b", "ti\n{"event": "c"}\n'
    )
    read = read_jsonl(path)
    assert [r["event"] for r in read.rows] == ["a", "c"]
    assert read.bad_lines == [2]


def test_append_after_complete_row_without_newline_keeps_both_rows(tmp_path: Path) -> None:
    path = tmp_path / "day.jsonl"
    path.write_text('{"event": "a"}', encoding="utf-8")  # the row made it, its newline did not
    append_jsonl_line(path, '{"event": "b"}')
    read = read_jsonl(path)
    assert [r["event"] for r in read.rows] == ["a", "b"]
    assert read.bad_lines == []


def test_failed_partial_write_leaves_no_fragment(tmp_path: Path) -> None:
    """A retried row left its first half behind as an unreadable line."""
    path = tmp_path / "ledger.jsonl"
    append_jsonl_line(path, '{"a": 1}')
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    previous = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    try:
        resource.setrlimit(resource.RLIMIT_FSIZE, (path.stat().st_size + 5, hard))
        with pytest.raises(OSError):
            append_jsonl_line(path, '{"b": 2, "c": 3}')
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        signal.signal(signal.SIGXFSZ, previous)
    append_jsonl_line(path, '{"b": 2, "c": 3}')
    read = read_jsonl(path)
    assert (read.bad_lines, read.rows) == (
        [],
        [{"a": 1}, {"b": 2, "c": 3}],
    )


def test_undecodable_text_is_written_as_a_json_escape(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    append_jsonl_line(path, json.dumps({"error": "x\udc80"}, ensure_ascii=False))
    assert read_jsonl(path).numbered_rows == [(1, {"error": "x\udc80"})]
