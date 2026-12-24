#!/bin/sh
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  echo "未找到 Python 3，请先安装 https://www.python.org/downloads/"
  exit 1
fi
"$PY" -m panelguard.quickstart "$@"
