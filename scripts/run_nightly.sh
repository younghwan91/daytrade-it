#!/usr/bin/env bash
# 18:30 크론(deploy/crontab.simnode): krx-quant-core `kqc nightly` 를 ../quant-airflow/.env 환경으로 돌린다.
# 실주문 없음. 예전에는 크론 줄이 `export $(grep -v "^#" ../quant-airflow/.env | xargs)` 로 env 를 읽어,
# 파일이 비면 인자 없는 `export` 가 환경 전부를 data/nightly.log 에 찍었다(#22). 값을 찍지 않는 로더를 쓴다.
set -u
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)" || exit 1
mkdir -p data

. scripts/shlib/load_env_keys.sh
export_env_file ../quant-airflow/.env || exit 1

exec "${UV:-$HOME/.local/bin/uv}" run kqc nightly .
