#!/bin/bash
set -euo pipefail
shopt -s globstar nullglob

SCRIPT_DIR="$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")"
readonly SCRIPT_DIR

if ! command -v claude &>/dev/null; then
  echo "Claude Code is not installed. Abort."
  exit 1
fi

if ! [ -d ~/.claude ]; then
  mkdir ~/.claude
fi

AUTH_TOKEN=""
if [ -f ~/.claude/settings.json ]; then
  AUTH_TOKEN=$(jq -r '.env.ANTHROPIC_AUTH_TOKEN // empty' ~/.claude/settings.json 2>/dev/null) || AUTH_TOKEN=""
fi

if [ -n "$AUTH_TOKEN" ]; then
  jq --arg val "$AUTH_TOKEN" '.env.ANTHROPIC_AUTH_TOKEN = $val' "$SCRIPT_DIR/agent-templates/claude-global/settings.json" >~/.claude/settings.json
else
  cp -vf "$SCRIPT_DIR/agent-templates/claude-global/settings.json" ~/.claude/settings.json
  echo "[UBUNTU SETUP] Set ANTHROPIC_AUTH_TOKEN manually in ~/.claude/settings.json (template leaves a placeholder)."
fi
cp -vf "$SCRIPT_DIR/agent-templates/claude-global/permissions.json" ~/.claude/permissions.json
cp -vf "$SCRIPT_DIR/agent-templates/claude-global/CLAUDE.md" ~/.claude/CLAUDE.md

claude plugin marketplace add lena-miyamoto/UtilityScripts
claude plugin marketplace update lena-miyamoto

claude plugin install tool-permissions@lena-miyamoto
claude plugin update tool-permissions@lena-miyamoto
claude plugin enable tool-permissions@lena-miyamoto || true

claude plugin install statusline@lena-miyamoto
claude plugin update statusline@lena-miyamoto
claude plugin enable statusline@lena-miyamoto || true

echo "Run skill /statusline:install-statusline manually"
