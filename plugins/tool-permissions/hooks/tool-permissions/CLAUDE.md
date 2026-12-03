# tool-permissions hook

PreToolUse permission hook (`main.py`, Python + rable).

## Working here

- Tests live in `tests/plugins/tool-permissions/hooks/tool-permissions/`. Run
  `.claude/scripts/bwrap-pytest.sh` from the repo root; without `bwrap`, fall back to
  `uv run test` from the repo root.
- This directory is still its own uv project for the hook's runtime. After changing
  `pyproject.toml`, re-sync with `uv sync --group dev` — it's ask-listed, so it will prompt.
- Bump the plugin version on any change: `plugins/tool-permissions/.claude-plugin/plugin.json`
  (`version`), the matching `plugins` entry in `.claude-plugin/marketplace.json`, and
  `version` in `plugins/tool-permissions/hooks/tool-permissions/pyproject.toml`.
