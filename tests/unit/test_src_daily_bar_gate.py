"""운영 코드(``src/daytrade_it``)가 오염된 일봉을 그대로 읽지 못하게 막는다.

2026-09-14(``AFTERMARKET_FROM``) 부터 ``daily_bars``·``daily_bars_adjusted`` 의 고가·저가·종가·거래량에 KRX
애프터마켓(16:00~20:00)이 섞였다(시가만 정상). MCP ``backtest``·야간 ``backtest_smoke`` 가 이 일봉으로 지정가·체결·
자산·거래량 진입을 셌다(감사 A-16). ``tests/unit/scripts/test_research_price_gate.py`` 는 ``scripts/`` 만 본다.

규칙: ``src/daytrade_it`` 의 모듈이 ``get_adjusted_daily_bars`` 를 참조(호출·함수 전달)하거나 SQL 문자열로
``FROM daily_bars[_adjusted]`` 를 읽으면 위반이다. 예외는 :data:`ALLOWED` 에 이유와 함께 적힌 파일뿐이다.
독스트링은 보지 않는다(AST). 메서드 정의(``def get_adjusted_daily_bars``, 리플레이 대역)는 읽기가 아니다.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "daytrade_it"

#: src 기준 경로 → 예외 이유. 새 코드는 여기 넣지 말고 정규장 값(분봉)을 쓴다.
ALLOWED = {
    "infrastructure/external/quant_airflow_db_client.py": (
        "일봉 테이블을 읽는 클라이언트 자신. AdjustedDailyBar 독스트링에 오염을 적었다."
    ),
    "application/signals/entry_filter.py": (
        "no-chase(R17) 전일 종가. 정규장 종가(get_regular_session_close)가 우선이고, 분봉이 없거나 더 오래된 "
        "종목만 일봉 종가로 돌아가며 prev_close_source=daily_fallback 을 남긴다."
    ),
    "application/handlers/backtest.py": (
        "patch_regular_session 을 거쳐서만 쓴다: AFTERMARKET_FROM 이후 행은 분봉 정규장 집계로 바꾸고 "
        "집계가 없으면 버린다(test_backtest_goes_through_the_regular_session_patch)."
    ),
}

_DAILY_SQL = re.compile(r"\bfrom\s+daily_bars(_adjusted)?\b", re.IGNORECASE)
_DAILY_CALL = "get_adjusted_daily_bars"


def _docstrings(tree: ast.AST) -> set[int]:
    out: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                out.add(id(body[0].value))
    return out


def violations(src: str) -> list[int]:
    """일봉을 직접 읽는 줄 번호(``get_adjusted_daily_bars`` 참조 또는 ``FROM daily_bars`` SQL)."""
    tree = ast.parse(src)
    docs = _docstrings(tree)
    lines: set[int] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and node.attr == _DAILY_CALL) or (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docs
            and _DAILY_SQL.search(node.value)
        ):
            lines.add(node.lineno)
    return sorted(lines)


def _src_files() -> dict[str, Path]:
    return {p.relative_to(SRC).as_posix(): p for p in sorted(SRC.rglob("*.py"))}


def test_src_does_not_read_contaminated_daily_bars_outside_the_allowlist() -> None:
    bad = {
        rel: v
        for rel, p in _src_files().items()
        if rel not in ALLOWED and (v := violations(p.read_text(encoding="utf-8")))
    }
    assert not bad, f"일봉 직접 읽기(애프터마켓 오염, AFTERMARKET_FROM 이후): {bad}"


def test_allowlist_is_live() -> None:
    """예외 목록의 파일이 사라졌거나 더는 규칙에 걸리지 않으면 목록에서 뺀다(죽은 예외 금지)."""
    files = _src_files()
    for rel, why in ALLOWED.items():
        assert why.strip()
        assert rel in files, f"{rel} 가 없다 — ALLOWED 에서 뺀다"
        text = files[rel].read_text(encoding="utf-8")
        assert violations(text), f"{rel} 는 이제 규칙에 안 걸린다 — 뺀다"


def test_backtest_goes_through_the_regular_session_patch() -> None:
    """backtest.py 의 예외 조건: 분봉 정규장 집계를 읽고 patch_regular_session 을 부른다."""
    path = SRC / "application" / "handlers" / "backtest.py"
    nodes = list(ast.walk(ast.parse(path.read_text(encoding="utf-8"))))
    attrs = {n.attr for n in nodes if isinstance(n, ast.Attribute)}
    calls = {n.func.id for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "get_regular_session_daily_bars" in attrs
    assert "patch_regular_session" in calls


# -- 위반 주입: 규칙이 죽으면 이 테스트들이 빨개진다 -----------------------------------------


def test_flags_client_reference_and_call() -> None:
    called = "def f(db, t):\n    return db.get_adjusted_daily_bars(t)[-1].close\n"
    passed = "async def f(db, t):\n    return await to_thread(db.get_adjusted_daily_bars, t)\n"
    assert violations(called) == [2]
    assert violations(passed) == [2]


def test_flags_raw_sql_reads() -> None:
    src = 'Q = (\n    "SELECT close "\n    "FROM daily_bars_adjusted WHERE code = %s"\n)\n'
    assert violations(src) == [2]  # implicit concatenation: first line
    assert violations('Q = "select close from daily_bars"\n') == [1]


def test_docstrings_definitions_and_other_tables_pass() -> None:
    src = (
        '"""Reads FROM daily_bars_adjusted via get_adjusted_daily_bars."""\n'
        "class Frozen:\n"
        "    def get_adjusted_daily_bars(self, ticker):\n"
        '        """Serves rows FROM daily_bars_adjusted."""\n'
        "        return []\n"
        'Q = "SELECT close FROM minute_bars"\n'
        'R = "SELECT code FROM daily_bars_meta"\n'
    )
    assert violations(src) == []
