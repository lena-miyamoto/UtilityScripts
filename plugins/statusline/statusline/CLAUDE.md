# statusline

Claude Code main statusline (`statusline.py` — Python, stdlib only). Subagent
rows are the plugin's `AgentRow` hook (`../hooks/register.ts`, TypeScript).

## Working here

- The statusline is stdlib-only and runs from this directory via
  `uv run --no-project --python 3.13 statusline.py`. The repo root project also
  exposes a `statusline` console script for development; after changing root
  dependencies, re-sync with `uv sync` from the repo root.
- Tests live in `tests/plugins/statusline/statusline/`. Run
  `.claude/scripts/bwrap-pytest.sh` from the repo root.
- Bump the plugin version on any change: `plugins/statusline/.claude-plugin/plugin.json`
  (`version`) and the matching entry in `.claude-plugin/marketplace.json`.
