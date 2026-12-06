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

Requires Python 3.13+ and `uv`. The main bar is a console script of the repo
root uv project; that virtualenv must be synced once — the installer does it —
and the wired command then runs with `--no-sync`.
The marketplace plugin ships the scripts, but the bar runs from the repository
checkout — a plugin-cache copy is not a standalone uv project.

## Wiring

Claude Code plugins cannot enable the main `statusLine` declaratively, so wire
that one bar into the global `settings.json` (`$CLAUDE_CONFIG_DIR`, default
`~/.claude`):

```json
{
  "statusLine": {
    "type": "command",
    "command": "uv run --no-sync --project ~/github/lena-miyamoto/UtilityScripts statusline"
  }
}
```

The subagent rows need no wiring: enabling the plugin loads `hooks/register.ts`
and its `AgentRow` hook takes over the subagent panel automatically. `AgentRow`
requires Claude Code 2.1.326 or later and renders only in the terminal and VS
Code's Focus view. If you previously pinned 2.1.322 (setting
`DISABLE_AUTOUPDATER=1` to follow the old subagent instructions), remove that
setting and update to >= 2.1.326 — the installer no longer wires
`subagentStatusLine`, and `AgentRow` does not exist on 2.1.322.

The `install-statusline` skill automates the `statusLine` wire (venv sync +
settings merge); prefer it over manual editing. Run it from the repository
checkout: the installer targets the repo root project, so a marketplace-cached
copy cannot provision the venv. `--no-sync` skips the per-tick sync check, so
run `uv sync` in the repository once first (the installer does this for you).
