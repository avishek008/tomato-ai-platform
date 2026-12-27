#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
v="$HOME/.local/share/tomato-mcp-19"
if [[ ! -x $v/bin/python ]]; then python3 -m venv "$v"; fi
if ! "$v/bin/python" -c 'from importlib.metadata import version;assert version("mcp")=="1.29.0"' 2>/dev/null; then
  "$v/bin/python" -m pip install -r experiments/requirements-mcp.txt
fi
unset TOMATO_ADMIN_TOKEN
"$v/bin/python" -B experiments/check_protocol.py "$@"
echo "MCP client command: $v/bin/python"
echo "MCP client argument: $PWD/experiments/mcp_server.py"
