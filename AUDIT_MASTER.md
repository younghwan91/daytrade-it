# AUDIT_MASTER — 정적 코드 감사

> 기준 커밋 `a5f240c` (2026-12-06). 방법: 코드 읽기와 grep 만. 인터프리터·테스트·린터는 실행하지 않았다 —
> 아래 diff 는 **실행 검증 전 제안**이다. 실제 반영은 별도 PR 에서 CI 로 검증한다.
> 범위: `src/daytrade_it/**`, `scripts/*.py|*.sh`, `scripts/eval/*.py`(가볍게), `deploy/`, `docker/`, 설정 파일.
> 구조는 [`ARCHITECTURE.md`](ARCHITECTURE.md), 작업 규칙은 [`AGENTS.md`](AGENTS.md).

의도된 동작이라 결함으로 세지 않은 것: 시장가 주문 거부, `data/live_STOP` 킬스위치, `--paper` 모드, `minute_bars.ts`
시간대 없는 KST, `flu_rt` ×100 단위, krx-quant-core 얇은 재수출(`risk_gate.py`·`cost_model.py`·`tick_size.py`·
`dart_disclosure_db.py`·`shared/runtime_host.py`), application·infrastructure·interfaces 의 mypy `ignore_errors`,
청산 주문이 킬스위치·`RiskManager` 를 거치지 않는 것(정지 중에도 청산은 해야 한다).

## 요약

| 등급 | 건수 | ID |
|---|---|---|
| Critical | 0 | — |
| High | 8 | A-01, A-02(+A-08), A-03, A-04, A-16, A-17, A-18, A-19 |
| Medium | 12 | A-05, A-06, A-07, B-01, B-02, B-03, B-04, B-06, B-08, B-11, B-12, O-01 |
| Low | 17 | A-08~A-15, B-05, B-07, B-09, B-10, B-13, O-02, D-01~D-03 |

실매매는 2026-09-17 부터 정지 상태라 A-02 의 실손 위험은 재개 전까지 잠재적이다. 지금 돌고 있는 `--paper`
데몬에는 A-03·A-04 가 직접 걸린다(전진 게이트 입력 오염). A-16~A-19 는 파일별 심층 리뷰(`docs/code_reviews/`) 중 발견했다. 심층 리뷰의 Medium 70건·Low 348건은
각 파일 문서의 "심층 리뷰" 표에 있다(색인 `docs/code_reviews/README.md`).

### 처리 현황

| PR | 처리한 항목 |
|---|---|
| #12 `fix/audit-critical-high` | A-01, A-02(+A-08), A-03, A-04, A-16, A-17, A-18 |
| #14 `refactor/type-hints-and-docstrings` | A-19·B-11(데드 코드 삭제. FastAPI·`gptq` CLI 는 남김), B-06(`external/__init__` 즉시 import 제거), B-12(`tenacity`·`redis`·`python-dotenv` 외 전부 삭제, `scipy`·`pyarrow` 선언) |
| #29~#38 (이슈 #17~#23, #25, #26) | A-05, A-06, A-07, A-09, A-10, A-11, A-12, A-15 의 게이트 부분, B-01, B-02, B-03, B-05, B-07, B-08 |
| `docs/match-current-behaviour` | O-01, O-02(CI `permissions` 는 이미 반영돼 있었다) |
| `fix/runtime-robustness` | A-13, A-14, A-15 의 프리오픈 부분, D-02, D-03 |

열려 있는 항목은 B-04, B-09, B-10, B-13, D-01 이다. 본문의 `path:line`·diff 는 기준 커밋 기준이다.

신뢰도: **확인** = 코드 경로를 끝까지 읽어 확인, **추정** = 경로는 확인했으나 트리거 조건이 운영 환경에 달림.

---

## 1. 치명적 버그·엣지 케이스

### [High] A-01 킬스위치·장부·DART 경로가 작업 디렉터리 기준이다 (확인)

- `scripts/news_signal_poller.py:106,109,117-119,128-129`, `src/daytrade_it/interfaces/mcp/tools.py:866,872`
- 락 파일은 레포 루트에 고정했는데(`:122-127`) `data/live_STOP`·`data/paper_STOP`·장부·판정 디렉터리·
  `../scalp-it/data/dart.db` 는 상대 경로다. 다른 디렉터리에서 poller 를 띄우면 `live_STOP` 이 있어도 보지 못하고,
  빈 장부로 시작해 기준 보유(baseline)를 잃고 같은 종목에 다시 진입한다. `../scalp-it/data/dart.db` 는 형제 레포
  어디서든 풀리므로 DART 게이트는 통과한다.

```diff
--- a/scripts/news_signal_poller.py
-KILL_SWITCH_PATH = Path("data/live_STOP")
+REPO_ROOT = Path(__file__).resolve().parents[1]
+KILL_SWITCH_PATH = REPO_ROOT / "data" / "live_STOP"
-PAPER_KILL_SWITCH_PATH = Path("data/paper_STOP")
+PAPER_KILL_SWITCH_PATH = REPO_ROOT / "data" / "paper_STOP"
-LEDGER_DIR = Path("data/auto_trader")
+LEDGER_DIR = REPO_ROOT / "data" / "auto_trader"
 # PAPER_LEDGER_DIR, JUDGMENT_DIR(_PAPER), DETAIL_ARCHIVE_DIR 도 같은 방식
@@ _run_locked
+    tools._KILL_SWITCH_PATH = PAPER_KILL_SWITCH_PATH if paper else KILL_SWITCH_PATH
+    tools._DART_DB_PATH = REPO_ROOT.parent / "scalp-it" / "data" / "dart.db"
```

`tools.py` 기본값은 그대로 둔다(비 editable 설치에서 `__file__` 기준 고정이 깨지고, `scripts/preopen_check.sh:92` 가
기본값이 `data/live_STOP` 으로 끝나는지 확인한다). 유일한 라이브 진입점인 poller 가 절대 경로를 박는다.

### [High] A-02 청산이 트레이더가 사지 않은 주식을 팔 수 있다 (추정, 실매매 모드만)

- `src/daytrade_it/application/trading/auto_trader.py:904-920` (`_own_holdings`), `:950-961` (`_exit_or_retry`)
- `_own_holdings` 는 `min(보유 − 기준 보유, cap)` 이고 기준 보유는 그날 첫 주문 전에 한 번만 찍는다. 계좌는
  scalp-it·사용자와 공유한다. 트레이더가 X 1주를 사서 판 뒤 scalp-it 이나 사용자가 X 를 사면 `보유 − 기준 > 0` 이
  다시 성립해, 15:30 까지 1분마다(`_exit_or_retry`) 남의 주식을 1주씩 판다. 종이 모드는 `CorePaperBroker` 포지션이
  종이 체결만 담으므로 해당 없다.
- 관련 A-08: `_exit_or_retry` 가 `cancel_order` 의 반환값(False = 취소 불가, `kiwoom_broker.py:309-333`)을 무시해
  취소 실패 뒤에도 두 번째 매도를 낸다.

```diff
--- a/src/daytrade_it/application/trading/auto_trader.py
 @dataclass
 class _DayState:
     open_exit_orders: dict[str, dict[str, Any]] = field(default_factory=dict)
+    #: 이 트레이더가 오늘 정리를 끝낸 종목 — 다시 팔지 않는다.
+    flat: set[str] = field(default_factory=set)
@@ def _apply
         elif ev == "exit_resolved":
             s.open_exit_orders.pop(row["order_id"], None)
+            s.flat.add(row["ticker"])
+        elif ev == "exit_cancelled":
+            s.open_exit_orders.pop(row["order_id"], None)
@@ def _own_holdings
-            if ticker in self._state.never_filled:
+            if ticker in self._state.never_filled or ticker in self._state.flat:
                 continue
@@ def _exit_or_retry
             if prior.get("order_id"):
                 try:
-                    self._broker.cancel_order(prior["order_id"])
+                    cancelled = self._broker.cancel_order(prior["order_id"])
                 except Exception:
                     logger.exception("auto_trader: stale exit cancel failed", ticker=ticker)
+                    return
+                if not cancelled:
+                    return  # 체결됐거나 취소 불가 — 다음 tick 에 다시 본다
+                self._record("exit_cancelled", order_id=prior["order_id"], ticker=ticker)
         self._sell(ticker, quantity)
```

실패 방향을 "남의 주식을 팔지 않음"으로 잡는다. 남은 1주는 `report_leftovers` 가 `overnight_positions` 로 남긴다.

### [High] A-03 Toss 본문 응답이 JSON 이 아니면 폴링 루프가 죽고 저장된 매수 후보를 잃는다 (확인)

- `src/daytrade_it/infrastructure/external/toss_news_client.py:245`, `scripts/news_signal_poller.py:824-842`
- `resp.json()` 이 `httpx.HTTPError` 만 잡는 `try` 밖에 있다. 200 + HTML(WAF) 본문이면 `JSONDecodeError` 가
  `process_article`(감싸지 않음)을 지나 `_run_locked` 를 빠져나가고 재시작 루프가 돈다. 실매매 모드에서는 이미
  DB 에 저장된 `pending` 매수 후보가 재시작 후 중복 검사에 걸려 영영 진입하지 못한다. 같은 기사가 대시보드에 남아
  있으면 재시작마다(키움 로그인 포함) 다시 죽는다.

```diff
--- a/src/daytrade_it/infrastructure/external/toss_news_client.py
     if not resp.is_success:
         return None
-    detail = ((resp.json() or {}).get("result") or {}).get("kr")
-    return {"news_id": news_id, **detail} if detail else None
+    try:
+        detail = ((resp.json() or {}).get("result") or {}).get("kr")
+    except ValueError as exc:
+        logger.warning("Toss news detail not JSON", news_id=news_id, error=str(exc))
+        return None
+    return {"news_id": news_id, **detail} if isinstance(detail, dict) and detail else None
--- a/scripts/news_signal_poller.py
                     for article in new_articles:
-                        await process_article(article, ...)
+                        try:
+                            await process_article(article, ...)
+                        except Exception:
+                            logger.exception("news_signal_poller: article failed", article_id=str(article.id))
```

### [High] A-04 종이 데몬 재시작 시 주문번호가 겹쳐 전진 게이트 입력이 오염된다 (확인)

- `src/daytrade_it/infrastructure/brokers/core_paper_broker.py:88-91,154-162,186-189,225`;
  근본 원인은 core `execution/paper.py:78,102` 의 `P{n:06d}` 가 프로세스마다 1 부터 시작하는 것.
- 재시작 후 새 주문이 `P000001…` 을 다시 쓴다. 복원된 미체결 `P000003`(종목 A)을 `_poll_fills` 가 조회하면 새
  `P000003`(종목 C)을 읽어 A 의 체결을 C 가격으로 적는다. `forward_gate.ledger_trades` 는 `order_id` 로 키를 잡아
  앞 행을 덮는다. `promote=` 판정이 이 장부에서 나온다. 종이 보유·현금도 재시작 때 사라져 복원된 진입은 청산되지
  않고, 게이트는 `exit_submitted` 가 있는 거래만 세므로 조용히 빠진다(`application/research/forward_gate.py:59-66`).

```diff
--- a/src/daytrade_it/infrastructure/brokers/core_paper_broker.py
         self._orders: dict[str, _Tracked] = {}
+        #: core PaperBroker 는 프로세스마다 P000001 부터 다시 센다 — 프로세스별 접두사로 구분한다.
+        self._run = f"{self._clock():%H%M%S}{os.getpid()}"
@@ def place_order
-        self._orders[result.ord_no] = _Tracked(...)
-        return OrderResult(order_id=result.ord_no, ...)
+        order_id = f"{self._run}-{result.ord_no}"
+        self._orders[order_id] = _Tracked(...)
+        return OrderResult(order_id=order_id, ...)
 # cancel_order / _record_fill 은 접두사를 벗겨 core 에 넘긴다
```

재시작 후 종이 보유를 장부의 `fill` 행으로 복원하는 것은 별도 과제다(core 에 상태 저장이 필요).

### [High] A-16 백테스트가 애프터마켓이 섞인 일봉을 그대로 쓴다 (확인)

- `src/daytrade_it/application/handlers/backtest.py:195-203` — `get_adjusted_daily_bars`(`daily_bars_adjusted`)를 바로 읽는다.
  2026-09-14(`domain/services/krx_session.AFTERMARKET_FROM`)부터 이 테이블의 고가·저가·종가·거래량에 KRX 애프터마켓
  체결이 섞였다(시가만 정상). 백테스트는 이 종가로 지정가·체결·평가를, 거래량으로 진입을 판단한다. 사용처는 MCP
  `backtest` 도구와 18:30 nightly `scripts/research/backtest_smoke.py`(최근 20거래일 — 전 구간 오염).
- 가드 `tests/unit/scripts/test_research_price_gate.py` 는 `scripts/` 만 보므로 `src/` 의 이 경로를 잡지 못한다.
- 수정 방향: 연구 정문 `scripts/eval/krx_session.regular_daily`(2026-10-12 검산)와 같은 규칙으로, 컷오프 이후 행의
  고가·저가·종가·거래량을 `minute_bars` 정규장(`REGULAR_OPEN <= ts < REGULAR_END`) 집계로 바꾸고 집계가 없으면 그 행을
  버린다(오염된 값으로 되돌아가지 않는다). `src/` 에서 `get_adjusted_daily_bars` 호출을 허용 목록으로 묶는 AST 가드를 둔다.

```diff
--- a/src/daytrade_it/application/handlers/backtest.py
             bars = await asyncio.to_thread(
                 self._market_data.get_adjusted_daily_bars, Ticker(value=ticker), start=..., end=...,
             )
+            regular = await asyncio.to_thread(
+                self._market_data.get_regular_session_daily_aggregates, Ticker(value=ticker), start=..., end=...,
+            )
+            bars = apply_regular_session(bars, regular)  # 컷오프 이후: 정규장 집계로 교체, 없으면 버림
             price_data[ticker] = [b for b in bars if b.close is not None]
```

### [High] A-17 stdio MCP 서버가 로그를 stdout(JSON-RPC 채널)에 섞는다 (확인)

- `src/daytrade_it/shared/logging/logger.py:174-178,229-230`, `src/daytrade_it/interfaces/mcp/mcp_server.py:36,165,441,475`
- `get_logger` 는 처음 불릴 때 `configure_logging()` 을 자동 호출하고, 이것이 루트 로거에
  `StreamHandler(sys.stdout)` 을 단다. stdio MCP 서버는 stdout 을 JSON-RPC 응답 전용으로 쓰므로(`mcp_server.py:172-184`)
  로그 줄이 응답 사이에 섞여 프로토콜을 어긴다. README 가 안내하는 AI 에이전트용 인터페이스가 깨진다.
  poller·크론은 stdout 을 로그 파일로 받으므로 기본값은 stdout 으로 둔다.

```diff
--- a/src/daytrade_it/shared/logging/logger.py
 def configure_logging(
     ...
+    stream: TextIO | None = None,
 ) -> None:
@@
-    console_handler = logging.StreamHandler(sys.stdout)
+    console_handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
--- a/src/daytrade_it/interfaces/mcp/mcp_server.py
 def main() -> None:
+    configure_logging(stream=sys.stderr)  # stdout 은 JSON-RPC 전용
```

### [High] A-19 ML 예측기와 학습기의 클래스 라벨이 반대다 (확인 — 미사용 코드)

- `src/daytrade_it/application/ml/predictor.py:97-99,209-215` 는 인덱스를 0=BUY, 1=SELL, 2=HOLD 로 읽고
  `application/ml/trainer.py:37-39` 는 SELL=0, HOLD=1, BUY=2 로 라벨링한다. 학습한 모델을 서빙하면 SELL 이 BUY 가 된다.
- `application/ml` 은 라이브·연구 호출자가 없다(B-11). 수정 대신 패키지 삭제로 처리한다(타입 힌트·docstring PR).

### [High] A-18 `logger.exception` 의 트레이스백이 로그에서 사라진다 (확인 — 운영 로그로 실측)

- `src/daytrade_it/shared/logging/logger.py:132-142,161-165` — `structlog.configure` 의 체인(`_get_shared_processors`)과
  `ProcessorFormatter` 의 `processors=[remove_processors_meta, renderer]` 어디에도 `format_exc_info` 가 없다. 이것을 넣은
  `_get_json_processors`(`:65-72`)는 호출되지 않는다. JSON 렌더러는 `exc_info` 를 `true` 로만 찍는다.
- 실측: 런타임 `data/news_signal_daemon.log` 에 `"exc_info": true` 105건, `Traceback` 0건. 그중 101건이
  `news_signal_poller: scoring failed` — 판정 실패 원인을 로그로 알 수 없다(A-06 진단도 불가).

```diff
--- a/src/daytrade_it/shared/logging/logger.py
     formatter = structlog.stdlib.ProcessorFormatter(
         ...
         processors=[
             structlog.stdlib.ProcessorFormatter.remove_processors_meta,
+            *([structlog.processors.format_exc_info] if format == "json" else []),
             renderer,
         ],
     )
```
(콘솔 렌더러는 예외를 직접 그리므로 JSON 일 때만 넣는다.)

### [Medium] A-05 진입 5분 TTL 시점의 일시 API 오류가 매수 주문을 호가창에 남긴다 (확인)

- `src/daytrade_it/application/trading/auto_trader.py:878-884` (같은 패턴 `_cancel_add_on` `:852-856`)
- `KiwoomBroker.get_order_status` 는 "없음"과 일시 오류 모두 `BrokerError` 를 던진다(`kiwoom_broker.py:339-348`).
  `_cancel_entry` 는 모든 예외를 "해결됨"으로 기록해 주문을 취소하지 않고, `max_open_positions` 계산에서도 빠지며,
  `flatten` 도 취소하지 않는다.

```diff
         try:
             status = self._broker.get_order_status(order_id)
         except Exception:
-            self._record("entry_resolved", order_id=order_id, ticker=ticker, reason=reason)
-            return
+            # 없음 또는 일시 오류 — 어느 쪽이든 취소를 시도한다(이미 없으면 cancel_order 가 False).
+            try:
+                cancelled = self._broker.cancel_order(order_id)
+            except Exception:
+                logger.exception("auto_trader: cancel failed", order_id=order_id, ticker=ticker)
+                return
+            self._record("entry_cancelled" if cancelled else "entry_resolved",
+                         order_id=order_id, ticker=ticker, reason=reason)
+            return
```

### [Medium] A-06 Anthropic 호출에 429/529/5xx·네트워크 재시도가 없다 (확인)

- `src/daytrade_it/infrastructure/external/anthropic_client.py:341-352` (재시도는 `SchemaError` 만, `:378-388`),
  `scripts/news_signal_poller.py:390`
- 529·429 한 번이면 그 쌍은 이 프로세스에서 다시 판정되지 않는다(Toss seen-cache 가 메모리). 장 시작 백로그에서
  10번 연속이면 실매매 모드에서 `data/live_STOP` 을 써 그날 진입이 멈춘다.

```diff
+_HTTP_RETRIES = 3
+_RETRY_STATUS = {429, 500, 502, 503, 504, 529}
     async def _complete(self, system: str, user: str) -> str:
-        response = await self._client.post(...)
-        response.raise_for_status()
-        return response_text(response.json())
+        for attempt in range(_HTTP_RETRIES + 1):
+            try:
+                response = await self._client.post(...)
+            except httpx.TransportError:
+                if attempt == _HTTP_RETRIES:
+                    raise
+                await asyncio.sleep(2**attempt)
+                continue
+            if response.status_code in _RETRY_STATUS and attempt < _HTTP_RETRIES:
+                await asyncio.sleep(float(response.headers.get("retry-after", 2**attempt)))
+                continue
+            response.raise_for_status()
+            return response_text(response.json())
+        raise AssertionError("unreachable")
```

### [Medium] A-07 JSONL 한 줄이 깨지면 하루 종일 기동 실패하거나 일부 상태만 복원된다 (추정)

- `scripts/news_signal_poller.py:269-271` (`JudgmentLog.__init__`), `src/daytrade_it/application/trading/auto_trader.py:474-478` (`_ensure_day`)
- 디스크 부족·쓰기 중 kill 로 줄이 깨지면 `JudgmentLog` 는 매 재시작(5초마다, 15:30 까지)마다 키움 로그인 후 죽는다.
  `_ensure_day` 는 파싱 전에 `self._day = today` 를 세워, 한 번 예외가 난 뒤에는 깨진 줄 앞까지의 상태만 가진다
  (중복 매수, 미청산 위험).

```diff
             for line in path.open():
-                self._apply(json.loads(line))
+                try:
+                    row = json.loads(line)
+                except json.JSONDecodeError:
+                    logger.error("auto_trader: corrupt ledger line skipped", path=str(path))
+                    continue
+                self._apply(row)
```
(`JudgmentLog` 도 같은 방식으로 `json.JSONDecodeError`, `KeyError` 를 건너뛴다.)

### [Low] D-01~D-03 도메인 엔티티·값 객체 경계 (추정 — 정적 테스트 작성 중 발견, 라이브 경로 아님)

- D-01 `src/daytrade_it/domain/entities/position.py` `reduce_position` — `self.quantity -= quantity` 가 0 이 되면 대입 시
  재검증("quantity must not be zero")에 걸려 전량 청산이 `ValidationError` 를 낸다.
- D-02 `src/daytrade_it/domain/entities/signal.py` `is_high_confidence` — float `0.7` 과 `Decimal("0.7")` 을 비교해 정확히
  0.7 에서 False 다. `Decimal(str(x))` 로 비교한다.
- D-03 `src/daytrade_it/domain/value_objects/ticker.py` — 정규식 `^\d{6}$` 를 `re.match` 로 써 `"005930\n"` 을 받는다.
  `re.fullmatch` 로 바꾼다.

### [Low~Medium] A-08 청산 재시도가 취소 실패를 무시하고 두 번째 매도를 낸다 (확인)

A-02 의 수정에 포함한다(`auto_trader.py:956-961`).

### [Low] A-10 일봉 DB 오류가 그 쌍을 버린다 (확인)

- `src/daytrade_it/application/signals/entry_filter.py:118-120` — 분봉 읽기만 보호되고 `get_adjusted_daily_bars` 의
  `DatabaseError`(30초 statement timeout 등)는 전파되어 쌍이 버려진다. 판정은 이미 기록돼 재시도되지 않는다.

```diff
-    bars = db_client.get_adjusted_daily_bars(ticker, start=..., end=...)
+    try:
+        bars = db_client.get_adjusted_daily_bars(ticker, start=..., end=...)
+    except DatabaseError as exc:
+        logger.warning("entry_filter: daily bars read failed", ticker=ticker.value, error=str(exc))
+        bars = []
```

### [Low] A-11 주문 전 브로커 읽기 오류가 `entry_unknown` 으로 기록된다 (확인)

- `src/daytrade_it/interfaces/mcp/tools.py:950,1005-1006` — `get_quote`·`get_account`·`get_positions` 의 `BrokerError` 는
  `ValueError` 가 아니라 `AutoTrader.enter`(`auto_trader.py:584-589`)가 "주문이 살아 있을 수 있음"으로 기록하고 그 종목을
  하루 막는다. 주문은 나가지 않았다.

```diff
-    quote = ctx.broker.get_quote(signal.ticker.value)
+    try:
+        quote = ctx.broker.get_quote(signal.ticker.value)
+    except Exception as exc:
+        raise ValueError(f"Quote unavailable (fail-closed): {exc}") from exc
```

### [Low] A-12 판정 실패 자동 정지가 프로세스당 한 번만 걸린다 (확인)

- `scripts/news_signal_poller.py:390` — `==` 비교라 사람이 stop 파일을 지운 뒤 실패가 이어져도 다시 걸리지 않는다.

```diff
-        if _scoring_failures == SCORING_FAILURE_LIMIT:
+        if _scoring_failures >= SCORING_FAILURE_LIMIT and not stop_path.exists():
```

### [Low] A-13 scalp-it 핀 파일을 제자리에서 다시 쓴다 (확인)

- `scripts/news_signal_poller.py:206-212,230-236` — `write_text` 는 비운 뒤 쓴다. 60초마다 읽는 scalp-it 이 그 사이에
  빈 목록을 볼 수 있다. 임시 파일에 쓰고 `replace` 한다.

```diff
-            TICK_PIN_PATH.write_text(header + body)
+            tmp = TICK_PIN_PATH.with_suffix(".tmp")
+            tmp.write_text(header + body)
+            tmp.replace(TICK_PIN_PATH)
```

### [Low] A-14 poller 가 kr_quant 연결을 닫지 않는다 (확인)

- `scripts/news_signal_poller.py:853-854`

```diff
         broker.disconnect()
+        db_client.close()
         await db.engine.dispose()
```

### [Low] A-15 프리오픈이 pytest 수집 오류를 세지 않고, 게이트 크론에 연결 타임아웃이 없다 (확인)

- `scripts/preopen_check.sh:108` — `N failed` 만 센다("3 passed, 40 errors" 가 OK).
- `scripts/eval/forward_gate.py:192` — `psycopg2.connect(_dsn())` 에 `connect_timeout` 이 없어 15:50 크론이 멈출 수 있다.
- `scripts/eval/forward_gate.py:108,134` — 깨진 줄 하나가 게이트 보고 전체를 멈춘다.

```diff
-FAILED_COUNT=$(echo "$TEST_OUT" | grep -oE '[0-9]+ failed' | grep -oE '[0-9]+' || echo 0)
+FAILED_COUNT=$(echo "$TEST_OUT" | grep -oE '[0-9]+ (failed|errors?)' | grep -oE '^[0-9]+' | paste -sd+ | bc 2>/dev/null || echo 0)
-    conn = psycopg2.connect(_dsn())
+    conn = psycopg2.connect(_dsn(), connect_timeout=10)
```

## 2. 성능·리소스

### [Medium] B-01 아무것도 사지 않은 날에도 30초마다 키움 잔고를 조회한다 (확인)

- `src/daytrade_it/application/trading/auto_trader.py:904`, `scripts/news_signal_poller.py:788`
- poller 가 tick 마다 `trader._own_holdings()` 를 불러 하루 약 780회 `get_positions()` REST 호출을 한다. scalp-it 실주문과
  appkey·호출 한도를 공유한다. 종이 모드는 대기 주문마다 `get_quote` 를 추가로 부른다.

```diff
     def _own_holdings(self) -> dict[str, int] | None:
+        if not self._state.entries:
+            return {}  # 오늘 산 게 없으면 브로커를 부를 필요가 없다
         try:
```

### [Medium] B-02 프롬프트 평가가 Batch API 가 아니라 동기 Messages API 를 쓴다 (확인)

- `scripts/eval/eval_news_prompts.py:300-321` — CLAUDE.md 는 평가에 Batch API 를 의무로 둔다(비용 절반).
  참고 구현 quant-airflow `collectors/news_judge.py`(배치 원장, `create` 재시도 금지).

```diff
-        await asyncio.gather(*(one(r) for r in rows))
+        todo = [r for r in rows if key_of(r) not in cache]
+        reqs = [{"custom_id": key_of(r), "params": request_payload(model, system, user_of(r))} for r in todo]
+        for key, body in (await run_message_batch(client, reqs)).items():
+            cache[key] = extract_json(response_text(body))
```

### [Medium] B-03 리플레이 재판정이 쌍마다 동기 호출을 순차로 기다린다 (확인)

- `scripts/eval/build_replay_events.py:143-169` — 동시성 없음, 배치 아님. `httpx.HTTPStatusError` 를 잡지 않아 429 한 번에
  전체 실행이 죽는다. B-02 와 같은 배치 경로로 바꾼다.

### [Medium] B-04 판정을 기사·쌍마다 순차로 기다려 첫 폴링의 모든 진입이 늦는다 (추정)

- `scripts/news_signal_poller.py:823-842` — 09:00:30 첫 폴링에 전날 밤 백로그(하루 12~23종목)가 몰린다. 진입은
  `enter_batch` 가 전체 판정 후에 하므로 모든 진입이 지연 합만큼 늦다. 동시성 4 정도의 `asyncio.Semaphore` 로 줄일 수
  있으나 `day_replay` 는 순차 판정이므로 **리플레이 정합(`replay_parity.py`)을 먼저 확인**해야 한다.

```diff
-                    for article in new_articles:
-                        await process_article(article, ...)
+                    sem = asyncio.Semaphore(4)
+                    async def _one(article: NewsArticle) -> None:
+                        async with sem:
+                            await process_article(article, ...)
+                    await asyncio.gather(*(_one(a) for a in new_articles))
```

### [Medium] B-06 클라이언트 모듈 하나만 import 해도 레거시 미국 코드 약 2.5천 줄이 라이브 데몬에 올라온다 (확인)

- `src/daytrade_it/infrastructure/external/__init__.py:3-115` — 패키지 `__init__` 이 `polygon_client`(978줄)·
  `tiingo_client`(677)·`openai_client`(544, `tenacity`)·`prompts`·`news_poller` 를 즉시 import 한다. 패키지 수준 이름을
  쓰는 곳은 없다(테스트 3곳은 하위 모듈 import). 기동이 느려지고 레거시 결함이 라이브 import 를 죽일 수 있다.

```diff
 """External API Clients."""
-
-from daytrade_it.infrastructure.external.dart_client import (
-    ...
-]
```

### [Medium] B-08 15:50 게이트가 (종목, 날짜)마다 `minute_bars` 를 한 번씩 조회한다 (추정)

- `scripts/eval/forward_gate.py:69-76,111-112` — 시작일부터 전체 구간을 매일 다시 계산하므로 조회 수가 기록 일수에
  비례해 는다. 날짜별로 `code = any(%s)` 한 번에 미리 읽는다.

```diff
+    def prefetch(self, day: dt.date, codes) -> None:
+        need = sorted({c for c in codes if (c, day) not in self.cache})
+        if not need:
+            return
+        self.cur.execute(
+            "select code, ts, open, close from minute_bars where code = any(%s) and ts>=%s and ts<%s order by code, ts",
+            (need, day, day + dt.timedelta(days=1)),
+        )
+        ...
```

### [Low] B-05 중복 확인 전에 기사 본문을 받는다 (확인)

- `scripts/news_signal_poller.py:553-564` — 재시작 후 대시보드의 모든 기사를 다시 받고 `data/toss_detail/…json` 을 다시
  쓴 다음에야 `JudgmentLog` 에서 걸러진다. 모든 쌍이 이미 판정됐으면 본문을 받지 않는다.

### [Low] B-09 추격 금지 판단의 현재가를 느린 DB 조회 두 번 전에 읽는다 (추정)

- `src/daytrade_it/application/signals/entry_filter.py:111-131` — 콜드 읽기면 15~30초 묵은 호가로 "+3% 초과"를 판단한다.
  DB 를 먼저 읽고 호가를 마지막에 읽는다(리플레이는 시계가 고정돼 영향 없음).

### [Low] B-10 리플레이가 하루마다 `git rev-parse` 를 띄운다 (확인)

- `src/daytrade_it/application/trading/auto_trader.py:209` — `@functools.cache` 를 붙인다.

## 3. 운영 안정성·보안

### [Medium] O-01 `.env.example` 이 미국 시스템 시절 값으로 남아 있다 (확인)

- `.env.example:23-26,52-60,78-81` — OpenAI 판정, Alpaca, "Eastern Time" 09:30–16:00 이 남아 있다. `GPTQ_MAX_DAILY_LOSS`,
  `GPTQ_MAX_POSITION_SIZE`, `GPTQ_MIN_RISK_REWARD_RATIO`, `GPTQ_MIN_SENTIMENT_SCORE`, `GPTQ_MIN_SIGNAL_CONFIDENCE`,
  `GPTQ_POSITION_RISK_PERCENT` 는 `TRADING_` 접두사가 빠져 설정에 반영되지 않는다(`shared/config/settings.py:346-364`,
  `MIN_RISK_REWARD_RATIO` 는 필드명 `min_risk_reward` 와도 다르다). 라이브가 실제로 읽는 `ANTHROPIC_API_KEY`,
  `KIWOOM_APP_KEY`, `KIWOOM_APP_SECRET`, `KR_QUANT_DB`, `DAYTRADE_NEWS_PREFILTER*` 는 없다.

```diff
-# OpenAI - Sentiment analysis
-GPTQ_OPENAI_API_KEY=your_openai_api_key_here
+# Anthropic - news judge (claude-haiku-5-5)
+ANTHROPIC_API_KEY=your_anthropic_api_key_here
+# Kiwoom (poller reads the unprefixed names)
+KIWOOM_APP_KEY=your_kiwoom_app_key_here
+KIWOOM_APP_SECRET=your_kiwoom_app_secret_here
-# Trading window (Eastern Time)
-GPTQ_TRADING_WINDOW_START=09:30
-GPTQ_TRADING_WINDOW_END=16:00
+# Trading window (KST)
+GPTQ_TRADING_WINDOW_START=09:00
+GPTQ_TRADING_WINDOW_END=15:30
-GPTQ_MAX_DAILY_LOSS=1000
+GPTQ_TRADING_MAX_DAILY_LOSS=1000
```

### [Low] A-09 데몬이 환경 변수 전체(키움 키 포함)를 로그에 찍을 수 있다 (확인)

- `scripts/news_signal_daemon.sh:29-30` — `grep` 이 아무것도 못 찾으면 `export $(…)` 가 인자 없는 `export` 가 되어 모든
  export 변수를 `data/news_signal_daemon.log` 에 출력한다. `ANTHROPIC_API_KEY` 가 빠지면 바로 앞 줄에서 export 한
  `KIWOOM_APP_KEY/SECRET` 이 찍힌다.

```diff
-export $(grep -E '^KIWOOM_APP_(KEY|SECRET)=' ../quant-airflow/.env | xargs)
-export $(grep -E '^ANTHROPIC_API_KEY=' ../quant-airflow/.env | xargs)
+_kv=$(grep -E '^(KIWOOM_APP_(KEY|SECRET)|ANTHROPIC_API_KEY)=' ../quant-airflow/.env | xargs)
+[ -n "$_kv" ] && export $_kv
+unset _kv
```

### [Low] O-02 `.gitignore`·기본 자격증명·CI 권한

- `.gitignore:101-103` 은 `.env`, `.env.local`, `.env.*.local` 만 막는다. `.env.*` + `!.env.example` 로 넓힌다.
  `mlruns.db`(`.env.example` 의 `sqlite:///mlruns.db`), `*.sqlite`, `token*.json` 도 추가한다.
- 기본값 자격증명: `shared/config/settings.py:94`·`alembic.ini:11`(`gptquant:gptquant@localhost`),
  `settings.py:682` `secret_key="change-me-in-production"`, `docker/docker-compose.yml:39` 빈 Redis 비밀번호. <!-- pragma: allowlist secret -->
  라이브 poller 는 `os.environ["GPTQ_DATABASE_URL"]` 로 읽어 영향이 없다.
- `.github/workflows/ci.yml` 에 `permissions:` 블록이 없다(`commit-identity.yml:19` 는 `contents: read`).

```diff
--- a/.github/workflows/ci.yml
 on:
   ...
+permissions:
+  contents: read
```

### 하드코딩된 비밀값

추적 파일에서 발견 없음. `quant_airflow_db_client.py` 의 f-string SQL 조각은 모두 상수이고 값은 바인딩한다.

### 외부 호출 타임아웃·재시도

| 호출 | 타임아웃 | 재시도·백오프 | 판정 |
|---|---|---|---|
| Anthropic | 30초 (`anthropic_client.py:330`) | 스키마 오류만 3회 | A-06 |
| Toss 목록 | 라이브러리 내부 | 다음 간격에 재시도 | 수용 |
| Toss 본문 | 15초 (poller `:762`) | 없음, None | 수용(A-03 수정 후) |
| 키움 REST | kiwoom-client 내부 | — | 미확인 |
| kr_quant | connect 5초, statement 30초(poller) | 없음 | 수용; 게이트 크론은 A-15 |
| gptquant (asyncpg) | `POOL_TIMEOUT` 30 | 없음 | 수용 |

### 표준 로거 대신 쓰인 `print`

`src/daytrade_it/**` 와 `scripts/news_signal_poller.py` 에는 실행되는 `print` 가 없다(독스트링 예시만:
`toss_news_client.py:113`, `news_poller.py:61`, `settings.py:18-19`). `scripts/eval/forward_gate.py:195,200-201` 의 `print`
는 크론이 `cron.log` 로 받는 보고 출력이라 의도된 것이다. 연구 스크립트(`scripts/eval/*`)의 `print` 는 결과 출력이다.

## 4. 데드 코드·의존성

### [Medium] B-11 미국 시스템(gpt-quant-v2) 유래 데드 코드 약 9천 줄 (확인)

| 경로 | 근거 |
|---|---|
| `src/daytrade_it/application/{base,bus,middleware}.py` (517줄) | 서로만 import 한다 |
| `src/daytrade_it/application/container.py` (177) | `tools.py:28` `TYPE_CHECKING` 과 호출자 없는 `from_container`(`tools.py:416`)뿐 |
| `src/daytrade_it/application/handlers/{news_analysis,signal_generation,trade_execution}.py` (1,119) | 공개 이름 9개가 `handlers/` 밖에서 안 쓰인다. 없는 모듈(`application.cqrs.bus`, `messaging.redis_pubsub`)을 import 한다 |
| `src/daytrade_it/application/ml/*` (2,483) | 죽은 `signal_generation.py:27`(`TYPE_CHECKING`)과 `tests/unit/application/ml/test_feature_engineer.py` 만 |
| `src/daytrade_it/infrastructure/messaging/*` (1,543) | 죽은 핸들러만 |
| `src/daytrade_it/interfaces/websocket/*` (1,193) | 패키지 밖 import 없음, `api/main.py:366-369` 에 마운트 안 됨 |
| `src/daytrade_it/interfaces/api/routers/models.py` (395) | `routers/__init__.py:17` 에서 import 만, `include_router` 없음 |
| `src/daytrade_it/infrastructure/external/polygon_client.py` (978) | `external/__init__` 재수출과 죽은 핸들러뿐 |
| `src/daytrade_it/infrastructure/external/tiingo_client.py` (677) | 같음. `ctx.tiingo_client` 를 설정하는 곳이 없어 `tools.py:529,553` 분기는 실행 불가 |
| `src/daytrade_it/infrastructure/external/news_poller.py` (221) | `external/__init__`, 독스트링, 자기 테스트뿐 |
| `src/daytrade_it/domain/services/trading_strategy.py` (151) | 재수출과 자기 테스트뿐 |
| `src/daytrade_it/infrastructure/brokers/factory.py:30` `create_broker` | `tests/unit/shared/test_settings.py:60` 뿐 |
| `src/daytrade_it/interfaces/mcp/tools.py:415-450` `MCPToolContext.from_container` | 정의만 있다 |
| `src/daytrade_it/domain/events/*` | 죽은 핸들러·messaging 과 자기 테스트뿐 |

삭제 시 함께 지울 테스트: `tests/unit/application/ml/test_feature_engineer.py`, `tests/unit/infrastructure/test_news_poller.py`,
`tests/unit/domain/test_trading_strategy.py`(`domain/events` 를 지우면 `tests/unit/domain/test_events.py` 도).
FastAPI·CLI 를 남길지(README 가 설치 절차로 안내한다)는 사용자 결정이 필요해 이 감사에서는 목록만 둔다.

### [Low] B-07 백테스트 import 가 깨진 핸들러 3개를 함께 불러온다 (확인)

- `src/daytrade_it/application/handlers/__init__.py:3-5,15-115,128-139` — `_optional_import` 로 위 3개 모듈을 시도한다.
  `Backtest*` 5개 이름만 남기고 나머지를 지운다.

### [Low] B-13 MCP 서버가 OpenAI 판정기를 만들 수 있다 (확인)

- `src/daytrade_it/interfaces/mcp/mcp_server.py:553-563` — `OPENAI_API_KEY` 가 있으면 `OpenAIClient` 를 만들고
  `tools.py:572,1463` 이 감성 판정에 쓴다. CLAUDE.md 는 뉴스 판정 모델을 Haiku 5.5 로 한정한다.

### [Medium] B-12 사용하지 않거나 데드 코드만 쓰는 의존성 (확인)

| 패키지 | 근거 | 조치 |
|---|---|---|
| `polygon-api-client` | `import polygon` 없음(`polygon_client.py` 는 httpx) | 삭제 |
| `aiohttp` | import 없음 | 삭제 |
| `websockets` | import 없음(`uvicorn[standard]` 가 이미 설치) | 삭제 |
| `orjson` | import 없음 | 삭제 |
| `hypothesis` (dev), `testcontainers` (dev) | import 없음 | 삭제 |
| `mlflow`, `optuna`, `xgboost`, `scikit-learn` | 죽은 `application/ml/*` 만 | B-11 과 함께 삭제 |
| `tenacity` | 레거시 `openai_client.py` 만 | B-13 과 함께 삭제 |
| `python-dotenv` | `settings.py:748` `env_file` 이 필요 | 유지 |
| `redis` | `interfaces/api/main.py:66` 지연 import | API 를 남기면 유지 |
| *누락* `scipy`, `pyarrow` | `scripts/eval/eval_news_prompts.py:39`, `scripts/research/build_hourly_dataset.py:30` 이 import 하지만 선언 안 됨(ML 패키지를 통해 딸려 옴) | 위 삭제 전에 추가 |

```diff
--- a/pyproject.toml
-    "websockets>=12.0",
-    "aiohttp>=3.9.0",
-    "polygon-api-client>=1.14.0",
-    "orjson>=3.9.0",
+    "scipy>=1.11",
+    "pyarrow>=15",
```

## 5. 패치 로드맵

| 순서 | 등급 | ID | 파일 | 비고 |
|---|---|---|---|---|
| 1 | High | A-01 | `scripts/news_signal_poller.py`, `interfaces/mcp/tools.py`(주석) | 회귀 테스트: 경로가 절대 경로인지 |
| 2 | High | A-03 | `infrastructure/external/toss_news_client.py`, `scripts/news_signal_poller.py` | 회귀 테스트: 비 JSON 응답 |
| 3 | High | A-04 | `infrastructure/brokers/core_paper_broker.py` | 회귀 테스트: 두 인스턴스 주문번호 비충돌. 근본 수정은 krx-quant-core |
| 4 | High | A-02, A-08 | `application/trading/auto_trader.py` | 회귀 테스트: 남이 산 같은 종목을 팔지 않음 |
| 4b | High | A-16 | `application/handlers/backtest.py`, `infrastructure/external/quant_airflow_db_client.py` | 회귀 가드: `src/` 의 일봉 직접 읽기 허용 목록 |
| 4c | High | A-17 | `shared/logging/logger.py`, `interfaces/mcp/mcp_server.py` | 회귀 테스트: stdio 진입점 로그가 stderr 로 |
| 4d | High | A-18 | `shared/logging/logger.py` | 회귀 테스트: JSON 로그에 트레이스백 포함 |
| 4e | High | A-19 | `application/ml/` | 미사용 패키지 삭제(B-11 과 함께) |
| 5 | Medium | A-05, A-07, A-06 | `auto_trader.py`, poller, `anthropic_client.py` | 실매매 재개 전 |
| 6 | Medium | B-01, B-06 | `auto_trader.py`, `external/__init__.py` | 저위험 |
| 7 | Medium | O-01 | `.env.example` | 문서성 |
| 8 | Medium | B-02, B-03 | 평가 스크립트 | 다음 재판정 전 |
| 9 | Medium | B-04, B-08 | poller, 게이트 | B-04 는 리플레이 정합 확인 필수 |
| 10 | Medium | B-11, B-12 | 데드 코드·의존성 | FastAPI·CLI 존치 여부 결정 후 |
| 11 | Low | 나머지 | — | 기회가 될 때 |

A-04 의 근본 원인(core `PaperBroker` 주문번호)과 재시작 후 종이 보유 복원은 krx-quant-core 에서 고친다.
