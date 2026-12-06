# statusline (Claude Code)

Custom Claude Code main statusline. Claude Code pipes status JSON on stdin and
reads the rendered statusline text from stdout. Stdlib only — no runtime
dependencies.

Layout, left to right:

```text
<model> [<agent>] ⚡<effort> 🧠  [<ctx bar>] <used%>  <in>/<size>  ♻️ <cache>  ⑂ <worktree>  ⎇ <branch>  [<vim mode>]  ⏰ <rate%>  💳 <cost>
```

- `model` — display name of the active model, `unknown` if missing
- `[agent]` — sub-agent name, shown only inside a sub-agent
- `⚡effort` — reasoning effort level, shown only if set
- `🧠` — thinking mode is enabled
- `[bar]` — 16-char context-window usage bar, filled by used % and colored by
  absolute tokens. Claude: green ≤100k, blue ≤150k, yellow ≤250k, orange
  ≤300k, red over 300k. DeepSeek: green ≤128k, blue ≤150k, yellow ≤200k,
  orange ≤350k, red over 350k. At ≥90% used the bar is red regardless of token
  count, so a nearly full 200k window does not render yellow.
- `used%` — context window used, same color as the bar
- `in/size` — raw input tokens / context-window size, humanized (k/M)
- `♻️ cache` — cache-read input tokens this turn, shown only if > 0
- `⑂ worktree` — git worktree name, shown only inside a worktree
- `⎇ branch` — current git branch, omitted when not in a git repo
- `[mode]` — vim mode, shown only if vim mode is active
- `⏰ rate%` — 5-hour rate-limit usage (≥70%); `⏱` 1-minute burst limit (≥90%)
- `💳 cost` — session spend | all-time spend, or the session spend when larger,
  both in US dollars; when
  `CLAUDE_CODE_TOTAL_BUDGET` is set to a positive number of US dollars, also
  `/ total budget · % left`; DeepSeek appends `⇧$ceil` (worst case if the
  session fills the context window)

## Cost computation

All-time spend is computed by scanning
`<CLAUDE_CONFIG_DIR>/projects/**/*.jsonl`, cached for 2 min in
`<CLAUDE_CONFIG_DIR>/all-time-cost.json`. Writers take an exclusive
`all-time-cost.json.lock` (stale locks older than 60 s are reclaimed by rename)
so concurrent Claude Code sessions mostly share the cache; a narrow interleaving
can let two contenders both scan and write, but the cache write itself is atomic
(per-pid tmp + `os.replace`). Cache hits never lock. A miss waits up to 1 s for the lock. If the holder
crashed, the caller still scans read-only and returns an uncached result, so
each invocation pays one stalled wait plus a full scan until the stale lock is
reclaimed. Per-model rates live in `model_rates()` — see
<https://platform.claude.com/docs/en/about-claude/pricing> and
<https://api-docs.deepseek.com/quick_start/pricing>. DeepSeek rates are
time-of-day dependent: peak (01:00–04:00 and 06:00–10:00 UTC, Mon–Fri) is
double the off-peak rate, selected from each line's timestamp.

DeepSeek models recompute the current session's spend from its own JSONL log
instead of trusting the harness's `data.cost.total_cost_usd`, which falls back
to Anthropic pricing for unrecognized models (~7× overestimate).

`CLAUDE_CODE_TOTAL_BUDGET` sets the total (indefinite-period) budget ceiling in
US dollars. When it is unset, non-numeric, or not positive, no budget is shown.
It replaces the removed `CLAUDE_MONTHLY_BUDGET` (which defaulted to 200); set
`CLAUDE_CODE_TOTAL_BUDGET` to the all-time ceiling instead.
`CLAUDE_CONFIG_DIR` overrides config location.

## File layout

- `statusline.py` — the main bar: parse stdin JSON, render bar/model/git/vim/rate,
  compute cost.
- `shared.py` — shared helpers, per-model pricing (incl. DeepSeek peak/off-peak),
  cost computation.
- `install-statusline.py` — stdlib-only installer: wires `statusLine` into the
  global `settings.json` (`$CLAUDE_CONFIG_DIR`, default `~/.claude`). It needs
  no virtualenv or checkout: the wired command runs this directory's
  `statusline.py` directly through `uv run --no-project --python 3.13`.
- Tests live in `tests/plugins/statusline/statusline/test-statusline.py` and import
  the real modules. The repo root `pyproject.toml` also exposes a `statusline`
  console script for development; this directory has no `pyproject.toml` of its
  own.

Subagent rows are customized by the plugin's `hooks/register.ts` (`AgentRow`
render hook), which lives beside this directory, not here. They use the same
per-model token thresholds and re-price DeepSeek agents from the row's `usage`
counts with the same peak/off-peak rates; other models keep the engine's
`cost.usd`.
