# shellcheck shell=bash
# 이 파일은 source 해서 쓴다(실행하지 않는다): news_signal_daemon.sh, preopen_check.sh, run_nightly.sh.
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

# export_env_file FILE -- FILE 의 `KEY=value`(앞에 `export ` 가 붙어도 됨) 줄을 모두 export 한다.
#
# 18:30 nightly 크론이 쓴다. 예전 줄 `export $(grep -v "^#" FILE | xargs)` 는 FILE 이 비면 인자 없는
# `export` 가 되어 환경 전부를 data/nightly.log 에 찍었다(#22 와 같은 결함). 값은 출력하지 않고,
# 값 정리(따옴표·CR·끝 공백)는 load_env_keys 와 같다. 주석·빈 줄·KEY= 꼴이 아닌 줄은 건너뛴다.
# FILE 을 못 읽거나 export 할 줄이 하나도 없으면 그 사실만 stderr 에 적고 1 을 돌려준다.
export_env_file() {
    local file=$1
    local line key value count=0
    if [ ! -r "$file" ]; then
        printf 'env 파일을 읽을 수 없음: %s\n' "$file" >&2
        return 1
    fi
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        line=${line#export }
        case $line in
            '' | '#'*) continue ;;
        esac
        key=${line%%=*}
        if [ "$key" = "$line" ] || ! [[ $key =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
            continue
        fi
        value=${line#*=}
        value=${value%"${value##*[![:space:]]}"}
        if [ "${#value}" -ge 2 ]; then
            case $value in
                \"*\") value=${value:1:${#value}-2} ;;
                \'*\') value=${value:1:${#value}-2} ;;
            esac
        fi
        export "$key=$value"
        count=$((count + 1))
    done < "$file"
    if [ "$count" -eq 0 ]; then
        printf 'env 파일에 KEY=value 줄이 없음: %s\n' "$file" >&2
        return 1
    fi
}
