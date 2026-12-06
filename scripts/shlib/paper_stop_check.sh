# shellcheck shell=bash
# 이 파일은 source 해서 쓴다(실행하지 않는다): preopen_check.sh. 호출자가 ok/bad 를 정의한다.
#
# paper_stop_check RUN_LINE STOP_FILE -- 데몬 실행줄이 종이매매(--paper)인데 STOP_FILE
# (data/paper_STOP)이 있으면 bad(FAIL)와 함께 파일 앞부분(정지 시각·마지막 오류)을 출력한다.
#
# 판정 연속 실패로 poller 가 paper_STOP 을 쓰면 종이 데몬은 뉴스 폴링부터 멈추고, 파일은
# 사람이 지울 때까지 다음 날에도 남는다 -- 전진 게이트의 유일한 입력인 종이 장부가 경보 없이
# 며칠씩 끊긴다(#17). 읽기만 한다: 정지 파일을 만들거나 지우지 않는다.
paper_stop_check() {
    local run_line=$1 stop_file=$2
    if [[ $run_line != *--paper* || $run_line == *--confirm-real* ]]; then
        ok "데몬이 종이매매(--paper)가 아님 -- $stop_file 점검 생략"
        return 0
    fi
    if [ -e "$stop_file" ]; then
        bad "종이 정지 파일 있음($stop_file) -- 종이 데몬이 뉴스 폴링·판정·종이 진입을 멈춰 전진 게이트 기록이 끊긴다. 원인을 고친 뒤 사람이 지운다"
        head -n 5 "$stop_file" 2>/dev/null | sed 's/^/         | /' || true
    else
        ok "종이 정지 파일 없음($stop_file)"
    fi
}
