# shellcheck shell=bash
# 이 파일은 source 해서 쓴다(실행하지 않는다): news_signal_daemon.sh, preopen_check.sh.
#
# load_env_keys FILE KEY... -- FILE 에서 KEY=value 줄을 찾아 KEY 를 export 한다.
#
# 값은 어떤 경우에도 출력하지 않는다. 예전 `export $(grep ... | xargs)` 는 grep 이 아무것도
# 못 찾으면 인자 없는 `export` 가 되어 export 된 변수 전부(앞 줄의 키움 키 포함)를 데몬 로그에
# 찍었다(#22). 여기서는 키마다 따로 읽고 `export "KEY=value"` 로만 내보낸다.
#
# - 값 양끝의 짝 맞는 " 또는 ' 는 벗긴다(.env 값이 따옴표로 싸여 있다 -- 예전 xargs 와 같은 결과).
#   줄 끝 CR·공백도 지운다.
# - 키가 없거나 값이 비면 그 키의 **이름만** stderr 에 적고, 모든 키를 본 뒤 1 을 돌려준다.
#   이미 있던 같은 이름의 환경변수는 그때 건드리지 않는다.
# - `set -euo pipefail` 아래에서도 안전하다(grep 의 "못 찾음" 종료코드 1 을 삼킨다).
load_env_keys() {
    local file=$1
    shift
    local key line value missing=0
    for key in "$@"; do
        line=""
        if [ -r "$file" ]; then
            line=$(grep -m 1 -E "^${key}=" "$file") || line=""
        fi
        value=${line#*=}
        value=${value%$'\r'}
        value=${value%"${value##*[![:space:]]}"}
        if [ "${#value}" -ge 2 ]; then
            case $value in
                \"*\") value=${value:1:${#value}-2} ;;
                \'*\') value=${value:1:${#value}-2} ;;
            esac
        fi
        if [ -z "$line" ] || [ -z "$value" ]; then
            printf '필수 키 없음: %s (%s)\n' "$key" "$file" >&2
            missing=1
            continue
        fi
        export "$key=$value"
    done
    return "$missing"
}
