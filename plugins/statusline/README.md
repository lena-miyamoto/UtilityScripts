# statusline (plugin)

A Claude Code statusline mod. It has no external command and needs no Python
or `uv`:

- `hooks/register.ts` draws the main bar from the `ui.render` site
  `{ component: 'StatusLine' }`.
- The same module keeps the subagent panel's row body via
  `{ component: 'AgentRow' }`.

Requires Claude Code 2.1.337 or later.

## Install

```bash
claude plugin marketplace add lena-miyamoto/UtilityScripts
claude plugin install statusline@lena-miyamoto
```

The plugin draws the bar by itself. A `statusLine` command in the global
settings is no longer needed and, if one is still set, the engine keeps
running it and draws its output above the hook's tree.

## Migrating from 0.6 and earlier

Version 0.6 wired a Python `statusLine` command into
`$CLAUDE_CONFIG_DIR/settings.json` (default `~/.claude/settings.json`). That
script is gone. Delete the `statusLine` key from the settings file by hand
(open it in an editor; it also holds the provider credentials). If the file
also has a legacy `subagentStatusLine` key, delete that too: the plugin now
draws the subagent rows itself. Running the repository's
`deploy-claude-config.sh` also replaces the settings file with the template,
which has neither key.

The old `all-time-cost.json` cache file is no longer read; the mod keeps its
cache in the plugin's own `$.store`.

## Main bar

Two rows, each cut at the status line's `columns`. The second row is drawn
when the surface leaves room for it (`maxRows >= 2`).

Row 1:

```text
<state> <model> [<agent>] ⚡<effort> 🧠  [<ctx bar>] <used%>  <in>/<size>  ♻️ <cache>  ⑂ <worktree>  ⎇ <branch>  ⏰ <rate>%  💳 $session | $all-time [/ $budget · <left>%] [⇧$ceil]
```

Row 2:

```text
🤖 <running>/<total> [$agents] · ⏱ <duration> · 🔄 <turns> turns · 💾 cache <warm|cold> ... · ⏰ 5h <pct>% (reset <in>) · 📅 7d <pct>% (reset <in>) · ⏸ <waitingFor>
```

- `state` — `✳` while a turn runs, `⏸` while the session waits on the
  person, `∘` when idle.
- `[agent]` — the session's `--agent` type.
- `⚡effort` — the last main-loop request's resolved reasoning effort.
- `🧠` — the current turn has streamed a thinking chunk. Claude Code does not
  expose a "thinking enabled" flag to mods, so this is an observation, not
  the setting.
- `[ctx bar]` — 16 cells, filled by used percent and colored by absolute
  tokens. Claude: green ≤100k, blue ≤150k, yellow ≤250k, orange ≤300k, red
  over 300k. DeepSeek: green ≤128k, blue ≤150k, yellow ≤200k, orange ≤350k,
  red over 350k. At ≥90% the bar is red regardless of token count.
- `♻️ cache` — the latest response's cache-read input tokens.
- `⑂ worktree` — the worktree's directory name; `⎇ branch` — the checked-out
  branch. Both come from `$.vcs.detect()`.
- `⏰`/`📅`/`💵` — rate-limit windows (`five_hour`, `seven_day`,
  `spend_limit`); row 1 shows a window at its warning threshold (5-hour at
  70%, the rest at 90%), row 2 shows every window with its reset.
- `💳` — session spend and the larger of session or all-time spend. With
  `CLAUDE_CODE_TOTAL_BUDGET` set to a positive number of US dollars, the bar
  adds `/ $budget · <left>%`, colored by the percentage left (≤10% red, ≤25%
  orange, ≤50% yellow, else green). DeepSeek adds `⇧$ceil`, the worst case if
  the session fills its context window.
- `🤖` — live subagents: running / total and their cost.
- `⏱` — wall-clock time since the session started.
- `💾` — prompt-cache state, its remaining TTL or the latest miss cause.

Vim mode is not exposed to mods and is not shown.

## Where the figures come from

- `session.measure` carries the context window, rate limits, cost and prompt
  cache; it is the hot path and costs one state write.
- `session.state` carries `busy` / `waiting` / `idle`.
- `turn.step` supplies the resolved model and effort; its thinking chunks
  light `🧠`.
- `turn.complete` supplies the cache-read count and refreshes agents/turns.
- `$.session.usage()`, `$.session.model()`, `$.session.turns()`,
  `$.session.info()`, `$.agent.list()` and `$.vcs.detect()` fill the slower
  fields on a 30 s timer.
- `session.start` seeds the snapshot and starts the timers. A headless run
  starts none; a terminal that attaches later starts them.

The render hook only calls `$.state.get` and `$.ui.resolve`; it makes no async
`$` call, so it stays inside the 30 s render budget.

## Cost

`pricing.ts` carries the per-million-token rates for the Claude families and
DeepSeek (peak 01:00–04:00 and 06:00–10:00 UTC, Mon–Fri, at double the
off-peak rate). Cache writes are billed at the input rate for DeepSeek.

For a DeepSeek session the displayed session cost is recomputed from the
transcript's usage lines rather than the engine's `cost.usd`, which prices
unrecognized gateway models at Anthropic rates. Every other model uses the
engine figure. All-time spend scans
`<configDir>/projects/**/*.jsonl`, deduplicating by request id, and caches the
result in the plugin's `$.store` for two minutes. The scan runs in the
background.

The scanner reads only `timestamp`, `requestId`, `message.id`,
`message.model` and `message.usage`, plus the top-level `usage` and `model`
fallbacks. It never logs, stores or transmits prompt or response text. The
cache holds `{ usd, at }` alone.

All of these figures are estimates, not billing data.

## Files

- `hooks/register.ts` — hook registration and the `$`-to-`StatuslineApi`
  closure.
- `hooks/snapshot.ts` — the session snapshot, timers and cost cache.
- `hooks/bar.ts` — pure segment builders and the `StatusLine` tree.
- `hooks/agent-row.ts` — the `AgentRow` body (pre-0.7 behavior preserved).
- `hooks/pricing.ts` — model rates, DeepSeek peak, context and budget colors.
- `hooks/transcript.ts` — ranged JSONL readers.
- `types/index.d.ts` — the `PluginState` contract for `statusline.snapshot`.

## Tests

```bash
claude plugin test plugins/statusline      # render hook, against the engine's kit
.claude/scripts/bwrap-vitest.sh            # pure bar/pricing/transcript tests
```
