# statusline

Claude Code main statusline (`statusline.py` — Python, stdlib only). Subagent
rows are the plugin's `AgentRow` hook (`../hooks/register.ts`, TypeScript).

## Working here

- Test with `.claude/scripts/bwrap-pytest.sh -C plugins/statusline/statusline` from the repo root; without `bwrap`, fall back to `uv run pytest -q` from this directory.
- `pytest` is a dev dependency. After changing `pyproject.toml`, re-sync with
  `uv sync --group dev`.
- Bump the plugin version on any change: `plugins/statusline/.claude-plugin/plugin.json`
  (`version`), the matching entry in `.claude-plugin/marketplace.json`, and
  `version` in `plugins/statusline/statusline/pyproject.toml`.
