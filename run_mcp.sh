#!/usr/bin/env bash
# Start the mcp_genimage server from the command line.
#
#   ./run_mcp.sh                     # use env.yaml defaults, auth on
#   ./run_mcp.sh --port 9099         # any dkv.genimage flag is passed through
#   ./run_mcp.sh --DANGER-disable-auth
#
# Uses the repo's .venv if present, otherwise the python on PATH.
set -euo pipefail

cd "$(dirname "$0")"

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

exec env PYTHONPATH=src "$PY" -m dkv.genimage "$@"
