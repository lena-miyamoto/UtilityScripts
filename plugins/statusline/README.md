# statusline (plugin)

Custom Claude Code statusline, packaged as a marketplace plugin. Two parts:

- `statusline` — the main bottom bar (model, context bar, git branch/worktree,
  vim mode, rate limits, cost). Stdlib-only Python run through `uv`.
- `hooks/register.ts` — per-row body for the subagent panel via the `AgentRow`
  render hook, showing name, type, status, label, model, effort, context usage
  and cost. Runs on the engine's own refresh cadence; every value comes from the
  row's props, so the module reads no transcript and needs no `$.fs`. DeepSeek
  agents are re-priced from the row's `usage` counts with DeepSeek rates rather
  than the engine's Anthropic fallback.

See [`statusline/README.md`](statusline/README.md) for the main bar's script
contract and layout.

## Install

```bash
claude plugin marketplace add lena-miyamoto/UtilityScripts
claude plugin install statusline@lena-miyamoto
```

Requires Python 3.13+ and `uv`. The main bar is stdlib-only and runs straight
from the plugin's install directory through `uv run --no-project`, which picks
a 3.13 interpreter — no virtualenv, no repository checkout, no `uv sync`.

## Wiring

Claude Code plugins cannot enable the main `statusLine` declaratively, so wire
that one bar into the global `settings.json` (`$CLAUDE_CONFIG_DIR`, default
`~/.claude`):

```json
{
  "statusLine": {
    "type": "command",
    "command": "uv run --no-project --python 3.13 \"${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache/lena-miyamoto/statusline/<version>/statusline/statusline.py\""
  }
}
```

List the installed versions with `ls "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache/lena-miyamoto/statusline"`.

The subagent rows need no wiring: enabling the plugin loads `hooks/register.ts`
and its `AgentRow` hook takes over the subagent panel automatically. `AgentRow`
requires Claude Code 2.1.326 or later and renders only in the terminal and VS
Code's Focus view. If you previously pinned 2.1.322 (setting
`DISABLE_AUTOUPDATER=1` to follow the old subagent instructions), remove that
setting and update to >= 2.1.326 — the installer no longer wires
`subagentStatusLine`, and `AgentRow` does not exist on 2.1.322.

The `install-statusline` skill automates the `statusLine` wire (settings
merge); prefer it over manual editing. The statusline runs from the deployed
plugin directory, so no repository checkout is needed. Re-run the skill after a
plugin update: the wired command points into the versioned install directory.
