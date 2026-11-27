#!/bin/bash
set -eu
here=$(cd -- "$(dirname -- "$0")" && pwd)
export PYTHONDONTWRITEBYTECODE=1
exec python3 "$here/accept_table.py" "$@"
