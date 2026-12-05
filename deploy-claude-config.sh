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
TOTAL_BUDGET=""
if [ -f ~/.claude/settings.json ]; then
  AUTH_TOKEN=$(jq -r '.env.ANTHROPIC_AUTH_TOKEN // empty' ~/.claude/settings.json 2>/dev/null) || AUTH_TOKEN=""
  TOTAL_BUDGET=$(jq -r '.env.CLAUDE_CODE_TOTAL_BUDGET // empty' ~/.claude/settings.json 2>/dev/null) || TOTAL_BUDGET=""
fi

jq --arg auth "$AUTH_TOKEN" --arg total_budget "$TOTAL_BUDGET" \
  'if $auth != "" then .env.ANTHROPIC_AUTH_TOKEN = $auth else . end
   | if $total_budget != "" then .env.CLAUDE_CODE_TOTAL_BUDGET = $total_budget else . end' \
  "$SCRIPT_DIR/agent-templates/claude-global/settings.json" >~/.claude/settings.json

if [ -z "$AUTH_TOKEN" ]; then
  echo "[UBUNTU SETUP] Set ANTHROPIC_AUTH_TOKEN manually in ~/.claude/settings.json (template leaves a placeholder)."
fi
if [ -z "$TOTAL_BUDGET" ]; then
  echo "[UBUNTU SETUP] Set CLAUDE_CODE_TOTAL_BUDGET (US dollars) manually in ~/.claude/settings.json (template leaves a placeholder)."
fi
cp -vf "$SCRIPT_DIR/agent-templates/claude-global/permissions.json" ~/.claude/permissions.json
cp -vf "$SCRIPT_DIR/agent-templates/claude-global/CLAUDE.md" ~/.claude/CLAUDE.md
mkdir -p ~/.claude/scripts
install -m 755 "$SCRIPT_DIR/agent-templates/claude-global/scripts/run-limited.sh" ~/.claude/scripts/run-limited.sh

claude plugin marketplace add lena-miyamoto/UtilityScripts
claude plugin marketplace update lena-miyamoto

claude plugin install dev-utils@lena-miyamoto
claude plugin update dev-utils@lena-miyamoto
claude plugin enable dev-utils@lena-miyamoto || true

claude plugin install tool-permissions@lena-miyamoto
claude plugin update tool-permissions@lena-miyamoto
claude plugin enable tool-permissions@lena-miyamoto || true

claude plugin install statusline@lena-miyamoto
claude plugin update statusline@lena-miyamoto
claude plugin enable statusline@lena-miyamoto || true

echo "Run skill /statusline:install-statusline manually"
