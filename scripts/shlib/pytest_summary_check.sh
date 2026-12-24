# shellcheck shell=bash
# 이 파일은 source 해서 쓴다(실행하지 않는다): preopen_check.sh. 호출자가 ok/warn/bad 를 정의한다.
#
# pytest_summary_check SUMMARY KNOWN -- pytest 마지막 요약줄로 ok/warn/bad 하나를 낸다.
#
# KNOWN 은 알려진 기존 실패 수다. error(수집·픽스처 오류)는 돌지 못한 테스트라 기존 실패로 치지
# 않고 하나라도 있으면 bad 다 -- 전에는 failed 만 세어 "3 passed, 40 errors" 가 통과였다(A-15).
pytest_summary_check() {
    local summary=$1 known=$2 failed errors
    failed=$(grep -oE '[0-9]+ failed' <<< "$summary" | grep -oE '[0-9]+' || true)
    errors=$(grep -oE '[0-9]+ errors?' <<< "$summary" | grep -oE '[0-9]+' || true)
    failed=${failed:-0}
    errors=${errors:-0}
    if [ "$errors" -gt 0 ]; then
        bad "테스트 오류 ${errors}건(수집·픽스처) -- 돌지 못한 테스트가 있다: ${summary}"
    elif ! grep -qE '[0-9]+ passed' <<< "$summary"; then
        # 요약줄이 아예 없으면(pytest 가 안 돌았으면) "실패 0건"이 아니라 점검 불가다.
        bad "pytest 요약을 읽지 못함 -- 테스트가 실행되지 않았다: ${summary}"
    elif [ "$failed" -gt "$known" ]; then
        bad "테스트 실패 ${failed}건 > 알려진 베이스라인 ${known}건 -- 새 회귀 의심"
    elif [ "$failed" -gt 0 ]; then
        warn "테스트 실패 ${failed}건 (베이스라인 ${known}건 이하, 기존 e2e 의존성) -- 새 회귀 없음"
    else
        ok "전체 테스트 통과"
    fi
}
