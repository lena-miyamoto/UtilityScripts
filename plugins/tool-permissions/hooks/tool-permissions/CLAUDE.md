# tool-permissions hook

PreToolUse permission hook (`main.py`, Python + rable).

## Working here

- Tests live in `tests/plugins/tool-permissions/hooks/tool-permissions/`.
- This directory is its own uv project for the hook's runtime. After changing `pyproject.toml` →
  re-sync with `uv sync --group dev` (ask-listed, will prompt).
- Bump the plugin version on any change: `plugins/tool-permissions/.claude-plugin/plugin.json`
  (`version`), the matching `plugins` entry in `.claude-plugin/marketplace.json`, and
  `version` in `plugins/tool-permissions/hooks/tool-permissions/pyproject.toml`.
