---
name: install-statusline
description: "Install and wire the Claude Code main statusline into the global settings.json. Runs a stdlib-only Python installer that provisions the uv venv and sets statusLine. Invoke when the statusline needs installing or its wiring is missing or stale."
disable-model-invocation: true
user-invocable: true
---

# install-statusline

Run this from a repository checkout: the statusline is a console script of the
repo root `uv` project, so the installer needs the checkout root with its
`pyproject.toml`. A marketplace-cached copy has none, and the installer exits 1.

Run the installer bundled with this plugin. Claude Code substitutes
`${CLAUDE_PLUGIN_ROOT}` with the plugin's install directory:

    python3 "${CLAUDE_PLUGIN_ROOT}/statusline/install-statusline.py"

This path works only when `${CLAUDE_PLUGIN_ROOT}` resolves inside a repository
checkout. It syncs the repository's root `uv` project, then merges `statusLine`
into the global `settings.json` (`$CLAUDE_CONFIG_DIR`, default `~/.claude`),
preserving every other key. Idempotent — safe to re-run.

The statusline is a console script of the repo root project, so the installer
must run from the repository checkout. A marketplace-cached copy (the path
`${CLAUDE_PLUGIN_ROOT}` resolves to after `claude plugin install`) has no root
`pyproject.toml`; instead run the installer from the checkout, for example
`python3 <your-checkout>/plugins/statusline/statusline/install-statusline.py`.

Subagent rows need no wiring: enabling the plugin loads its `AgentRow` hook
(`hooks/register.ts`), which takes over the subagent panel automatically.
`AgentRow` requires Claude Code 2.1.326 or later.
