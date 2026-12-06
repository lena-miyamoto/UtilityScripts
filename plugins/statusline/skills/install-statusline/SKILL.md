---
name: install-statusline
description: "Install and wire the Claude Code main statusline into the global settings.json. Runs a stdlib-only Python installer that sets statusLine. Invoke when the statusline needs installing or its wiring is missing or stale."
disable-model-invocation: true
user-invocable: true
---

# install-statusline

Run the installer bundled with this plugin:

    python3 "${CLAUDE_PLUGIN_ROOT}/statusline/install-statusline.py"

The statusline is stdlib-only, so the installer needs no repository checkout
and provisions no virtualenv. It merges `statusLine` into the global
`settings.json` (`$CLAUDE_CONFIG_DIR`, default `~/.claude`), preserving every
other key. Idempotent — safe to re-run.

The wired command points into the plugin's versioned install directory, so
re-run this installer after a plugin update.

Subagent rows need no wiring: enabling the plugin loads its `AgentRow` hook
(`hooks/register.ts`), which takes over the subagent panel automatically.
`AgentRow` requires Claude Code 2.1.326 or later.
