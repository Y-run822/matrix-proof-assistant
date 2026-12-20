#!/bin/sh
set -eu
project="$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    printf '请先安装Python 3.9或以上版本，然后重新打开启动图标。\n'
    printf '按Enter键关闭窗口。'
    read -r ignored || true
    exit 1
fi
if [ "$#" -eq 0 ]; then
    set -- --launch
fi
exec python3 -X utf8 "$project/prove.py" "$@"
