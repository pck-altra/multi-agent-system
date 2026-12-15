#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -n "${CAMPUS_PYTHON:-}" ]; then exec "$CAMPUS_PYTHON" app.py; fi
for py in .venv/bin/python /opt/anaconda3/bin/python3 python3; do
    if "$py" -c 'import flask,psycopg2' >/dev/null 2>&1; then exec "$py" app.py; fi
done
echo '请先按 README.md 安装 requirements.txt 中的依赖。' >&2
exit 1
