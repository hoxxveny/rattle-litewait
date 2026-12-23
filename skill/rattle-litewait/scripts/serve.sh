#!/usr/bin/env bash
# serve.sh mcp|lsp [WORD...]: starts a server of the installed Rattle Litewait, for the Claude Code plugin.
set -euo pipefail
# The proof checker works only in the project that Claude Code has open, unless a folder is named.
if [ "$*" = mcp ]; then set -- mcp "${CLAUDE_PROJECT_DIR:-$PWD}"; fi
for home in "${RATTLE_LITEWAIT_HOME:-}" "$HOME/.rattle-litewait"; do
  if [ -n "$home" ] && [ -x "$home/bin/rattle-litewait" ]; then exec "$home/bin/rattle-litewait" "$@"; fi
done
echo "Rattle Litewait isn't installed yet. Ask Claude to \"set up Rattle\", or run /rattle-litewait:setup. Then run /reload-plugins." >&2
exit 1
