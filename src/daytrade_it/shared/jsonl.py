"""Line-tolerant reading and newline-safe appending of the per-day JSONL files.

The trading ledger (``data/auto_trader[_paper]/<date>.jsonl``), the judgment log
(``data/news_judgments[_paper]/<date>.jsonl``) and the forward gate keep one JSON object
per line. A full disk or a kill in the middle of a write can leave one line truncated.
Before #19 a single such line made every reader raise: the trader restored only the rows
before it, the poller died on every restart, and the 15:50 gate wrote no report.

- :func:`read_jsonl` skips a line that is not a JSON object and reports its 1-based line
  number (one WARNING per file, never the line content -- rows hold account data). The
  caller decides what a skipped line means; ``AutoTrader`` refuses new entries for the day.
- :func:`append_jsonl_line` first ends a last line that has no trailing newline, so the
  next row is not glued onto a truncated one (which would lose the new row too).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from daytrade_it.shared.logging import get_logger

__all__ = [
    "MAX_LOGGED_LINE_NUMBERS",
    "JsonlRead",
    "append_jsonl_line",
    "log_bad_lines",
    "read_jsonl",
]

logger = get_logger(__name__)

#: At most this many bad line numbers go into one log record; the count is always exact.
MAX_LOGGED_LINE_NUMBERS = 20

_NEWLINE = b"\n"


@dataclass(frozen=True)
class JsonlRead:
    """The readable rows of a JSONL file and the lines that were skipped.

    Attributes:
        numbered_rows: ``(1-based line number, row)`` for every JSON object, in file order.
        bad_lines: 1-based numbers of non-blank lines that were skipped: invalid UTF-8,
            invalid JSON, a JSON value that is not an object, or an object missing a
            required key.
    """

    numbered_rows: list[tuple[int, dict[str, Any]]] = field(default_factory=list)
    bad_lines: list[int] = field(default_factory=list)

    @property
    def rows(self) -> list[dict[str, Any]]:
        """The readable rows without their line numbers.

        Returns:
            Rows in file order.
        """
        return [row for _, row in self.numbered_rows]


def log_bad_lines(path: Path, bad_lines: list[int], *, what: str = "unreadable") -> None:
    """Log skipped lines of a JSONL file: path, count and line numbers, no content.

    Args:
        path: The file.
        bad_lines: 1-based numbers of the skipped lines (non-empty).
        what: Short description of why they were skipped.
    """
    logger.warning(
        "jsonl: skipped lines",
        path=str(path),
        reason=what,
        count=len(bad_lines),
        lines=bad_lines[:MAX_LOGGED_LINE_NUMBERS],
    )


def read_jsonl(path: Path, *, required_keys: tuple[str, ...] = ()) -> JsonlRead:
    """Read a JSONL file, skipping (and logging) lines that are not a usable JSON object.

    Blank lines are ignored without counting. The file is read as bytes and each line is
    decoded on its own, so a truncated multi-byte character spoils only its line.

    Args:
        path: File to read. It must exist.
        required_keys: Keys every row must have; a row missing one counts as a bad line.

    Returns:
        The readable rows with their line numbers, and the skipped line numbers.

    Raises:
        OSError: If the file cannot be read.
    """
    numbered: list[tuple[int, dict[str, Any]]] = []
    bad: list[int] = []
    for number, raw in enumerate(path.read_bytes().split(_NEWLINE), start=1):
        if not raw.strip():
            continue
        try:
            # UnicodeDecodeError and json.JSONDecodeError are both ValueError.
            value = json.loads(raw.decode("utf-8"))
        except ValueError:
            bad.append(number)
            continue
        if not isinstance(value, dict) or any(k not in value for k in required_keys):
            bad.append(number)
            continue
        numbered.append((number, value))
    if bad:
        log_bad_lines(path, bad)
    return JsonlRead(numbered_rows=numbered, bad_lines=bad)


def append_jsonl_line(path: Path, line: str) -> None:
    """Append one serialized row, ending a truncated last line first.

    When the file's last byte is not a newline (a crash cut the previous row), a newline is
    written in front so the broken row stays alone on its line and the new row stays readable.

    A write that fails partway is taken back: a caller that retries the row would otherwise
    leave the fragment as an unreadable line, which suspends exits after a restart.

    Args:
        path: File to append to; created if missing (its directory must exist).
        line: One JSON object serialized without the trailing newline. A lone surrogate
            (undecodable bytes in a broker message) is written as its JSON escape.

    Raises:
        OSError: If the row could not be written whole.
    """
    data = line.encode("utf-8", "backslashreplace") + _NEWLINE
    # Unbuffered: a buffered file would try the failed bytes again when it is closed.
    with path.open("a+b", buffering=0) as f:
        size = f.seek(0, os.SEEK_END)
        if size:
            f.seek(size - 1)
            if f.read(1) != _NEWLINE:
                data = _NEWLINE + data
        written = 0
        try:
            while written < len(data):
                written += f.write(data[written:])
        except OSError:
            # Only our own bytes: leave the file alone if something else was appended.
            if written and f.seek(0, os.SEEK_END) == size + written:
                f.truncate(size)
            raise
