# shellcheck shell=bash
# 이 파일은 source 해서 쓴다(실행하지 않는다): preopen_check.sh. 호출자가 ok/bad 를 정의한다.
#
# pytest_summary_check SUMMARY -- pytest 마지막 요약줄로 ok/bad 하나를 낸다.
#
# failed 뿐 아니라 error(수집·픽스처 오류)도 bad 다 -- 전에는 failed 만 세어
# "3 passed, 40 errors" 가 통과였다(A-15).
pytest_summary_check() {
    local summary=$1
    if grep -qE '[0-9]+ (failed|errors?)' <<< "$summary"; then
        bad "테스트 실패 또는 수집 오류: ${summary}"
    elif grep -qE '[0-9]+ passed' <<< "$summary"; then
        ok "단위·통합 테스트 통과: ${summary}"
    else
        # 요약줄이 아예 없으면(pytest 가 안 돌았으면) "실패 0건"이 아니라 점검 불가다.
        bad "pytest 요약을 읽지 못함 -- 테스트가 실행되지 않았다: ${summary}"
    fi
}
