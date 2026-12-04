---
name: review-changeset
description: >
             Review the current changeset for logical inconsistencies, obvious flaws, stale
             cross-file references in instruction files, repo-contract violations in changed
             source code, broken well-known config files, plugin version drift, and
             confidential data. Auto-detects scope: staged changes if present, otherwise
             unstaged, splits the changeset into up to six independent review areas, and fans out
             one parallel haiku sub-agent per area before merging the reports. Produces a
             structured findings report with a verdict, a change summary, and a proposed commit
             subject; when issues warrant fixes, asks the user to approve the plan and invokes
             `dev-utils:apply-fixes` in the same session.
model: opus
effort: high
---

# Review Changeset

Diff-driven review of current changeset. Auto-detect scope, partition changed files into cohesive
review areas, fan out one sub-agent per area, merge reports into one. Instruction files:
inconsistencies, stale references, contradictions causing wrong behavior. Python and shell:
correctness, repo-contract, modern-idiom violations, using repo's own checks as evidence. Other
source and config files: entries that are wrong, inert, or contradict their consumer, using the
file's own parser and the diff as evidence. Fix-worthy findings → fix plan as text, an approval
question to the user, and a `dev-utils:apply-fixes` invocation in the same session once approved.

## Scope Boundary

Repository files only. Resolve `$CLAUDE_CONFIG_DIR` (unset → `~/.claude`) and treat that whole subtree
as out of scope: global `CLAUDE.md`, `settings.json`, `agents/`, `skills/`, `plugins/`, project state,
everything under it.

- Never read, diff, review, audit, or cite a file under it, even when named directly or present in
  the changeset. The one exception: this plugin's own `${CLAUDE_PLUGIN_ROOT}` files, read only to
  load this procedure and its references. Resolve symlinks first — a repo path that resolves into
  the config dir is still out of scope. Skip such paths and list them as excluded.
- Never use the user's global configuration as evidence. Model wiring, permissions, hooks, installed
  plugins, and rules in a global `CLAUDE.md` say nothing about this repo's changeset. Resolving
  aliases against the session's service (step 10) is not an exception: use the service the session
  is pointed at, never a file in the config dir.
- A repo-local `.claude/` directory is project configuration committed in this repo; it stays in
  scope. Only the `$CLAUDE_CONFIG_DIR` subtree is excluded.

## When to Use

- After editing `CLAUDE.md`, `AGENTS.md`, `README.md`, skill, or agent-template `.md` files, before
  committing.
- After editing source code in any language (`*.py`, `*.sh`, `*.ts`, `*.js`, …), a well-known config
  file (`*.json`, `*.toml`, `*.yaml`, `.editorconfig`, `Makefile`, …), or plugin manifests
  (`plugin.json`, `marketplace.json`, `pyproject.toml`), before committing.
- When refactoring a behavioral rule spanning files (e.g., plugin versioning, setup-script split).
- When unsure whether a change in one file breaks references or assumptions in another.
- After renames, moves, or file splits that may leave stale paths.

## Procedure

### 1. Determine Diff Scope

Orient first — recent renames and moves matter:

```bash
git status --short
git log --oneline -8
```

Auto-detect changeset — no argument. Resolve `$CLAUDE_CONFIG_DIR` (unset → `~/.claude`) first, then
build the file list and drop every path that resolves into it or into an excluded class from step 2:

```bash
git diff --cached --name-only
```

Unfiltered staged list non-empty → review **staged changes only**. Pass the filtered list explicitly:

```bash
git diff --cached -M --stat -- <list>
git diff --cached -M -- <list>
```

Empty → fall back to **unstaged changes**, same filter:

```bash
git diff --name-only
git ls-files --others --exclude-standard
```

Then pass the filtered list:

```bash
git diff -M --stat -- <list>
git diff -M -- <list>
```

Untracked files have no diff — read each after the filter. A path that resolves into the config dir
or an excluded class is dropped, never read. One scope only — never merge staged and unstaged. State
which scope was used: what the user is about to commit (staged) or still working on (unstaged). A
filtered list that comes out empty → report "No reviewable files in changeset" and stop without
running the diff.

This snapshot is the whole split input. Never re-detect scope later.

### 2. Filter to Reviewable Files

Keep every well-known config file and source file, whatever its project or directory. Classes:

- **Instruction and doc files** — every `.md` file in the repo.
- **Source code** — any file with a known programming-language extension: `.py`, `.js`, `.mjs`,
  `.cjs`, `.jsx`, `.ts`, `.tsx`, `.go`, `.rs`, `.java`, `.kt`, `.kts`, `.rb`, `.pl`, `.pm`, `.lua`,
  `.c`, `.h`, `.cc`, `.cpp`, `.hpp`, `.cs`, `.php`, `.swift`, `.scala`, `.sql`, `.vue`, `.svelte`;
  plus any extensionless file whose first line is a `#!` shebang (`manjaro-setup`, `srttools`,
  `webp2gif`, `webp2png`, `keystore-backup`). An unknown extension is not skipped on sight — read
  its first lines and keep it when it is source.
- **Shell scripts** — `.sh`, `.bash`, `.zsh`, and extensionless files whose shebang interpreter is
  a POSIX shell (`sh`, `bash`, `dash`, `zsh`, `ksh`). Extensionless Python shebang scripts
  (`srttools`, `webp2gif`, `webp2png`) are source code reviewed by step 14; `.bat` and `.ps1` are
  other source reviewed by step 16.
- **Config files** — well-known names and extensions: `*.json`, `*.jsonc`, `*.toml`, `*.yaml`,
  `*.yml`, `*.ini`, `*.cfg`, `*.conf`, `*.properties`, `*.xml`, `.editorconfig`, `.gitignore`,
  `.gitattributes`, `.env.example`, `Makefile`, `Dockerfile`, `docker-compose*.yml`, `*.service`,
  `*.desktop`, `.python-version`, `requirements*.txt`.
- **Plugin manifests** — `plugins/**/.claude-plugin/plugin.json`, `plugins/**/pyproject.toml`,
  `.claude-plugin/marketplace.json`. They also count as config; step 9 checks their versions.

Exclude generated and vendored paths — `.venv/`, `__pycache__/`, `*.egg-info/`, `.pytest_cache/`,
`.ruff_cache/`, `node_modules/`, `dist/`, `build/`, `vendor/` — lockfiles (`*.lock`,
`pnpm-lock.yaml`, `package-lock.json`, `bun.lock*`), binary assets (images, fonts, archives,
PDFs), prose that is neither doc nor config (`LICENSE`, `LICENSE.*`), any `.env` file other than
`.env.example`, every path under `$CLAUDE_CONFIG_DIR` (unset → `~/.claude`), and every path
excluded by `.gitignore` — especially `finance-tools/*.csv`, `tmp/`, `*-db/`, and `restored/`.
Never read an ignored path and never review an excluded one.

Nothing remains → report "No reviewable files in changeset" and stop. Steps 6–13 are the common
checks; step 14 adds Python checks, step 15 shell checks, step 16 other source and config checks,
and step 9 also covers plugin manifests. A changeset with several file classes runs each matching
step.

### 3. Partition Into Review Areas

Split reviewable files into **areas** — bundles one agent can hold in context, coupled enough to
review alone. Do this before any review runs.

- One file belongs to exactly one area. No file dropped, none reviewed twice.
- **Coupling beats balance.** Keep together: a plugin's manifests, `README.md`, skills and reference
  files; a skill and the reference files it loads; root `CLAUDE.md` and the
  `agent-templates/claude-global/CLAUDE.md` rules it owns; any changed pair where one file references
  the other. Splitting a coupled pair across agents loses this skill's highest-value comparison.
- Split along natural seams: changed file class, plugin boundary, setup script versus plugin.
- **Cap at 6 areas.** More candidates → merge the most related or the smallest into a neighbouring
  area. Never dispatch more than 6 agents.
- **Never split to reach the cap.** A small changeset stays at 2–3 areas. Six areas is for a large
  multi-file changeset, where each area still holds one coherent unit; a coupled bundle is never
  split just to fill the fan-out.
- **One area → no fan-out.** Run steps 6–16 inline over the whole changeset, continue at step 17.
  Single-area changesets gain nothing from an agent and pay context twice.
- State the split in the final report.

### 4. Fan Out Area Reviews

Dispatch one agent per area (2–6 areas). Send **all** `Agent` calls in one message so they run
concurrently; wait for every one to return.

- `subagent_type: general-purpose`.
- `model: haiku`, `effort: high` — fixed for every area. Never raise or lower them per area, never
  omit them: an agent left on defaults does not match this skill's fan-out settings. The coordinator
  keeps this file's `opus` frontmatter model; that setting does not carry over to the area agents.
- The `haiku` choice is a deliberate cost step below the Selection Guide's `opus` row and below the
  `opus` coordinator, not a capability claim: on the default DeepSeek wiring `haiku`/`sonnet`
  resolve to `deepseek-flash` while `opus`/`fable` resolve to `deepseek-v4-pro`, so area agents run
  cheaper than the coordinator; on Anthropic `haiku` is the weakest tier. Up to 6 haiku agents
  run at once per review, buying breadth cheaply. Step 5's boundary-pair and coverage audit pass
  exists to catch what the cheaper per-area read misses — the coordinator re-checks those
  comparisons itself.
- `effort: high` is the normal agentic level, not a reasoning tier — under the default DeepSeek
  wiring the reasoning tier is reached only through `opus` or `fable`.
- One call per area, never more than 6.

Briefs are self-contained — a fresh agent sees only the brief. Include exactly this, filled in:

```text
Review area: <short name>
Scope: <staged|unstaged>. The files below are the complete scope — do not review anything else.
Diff: staged → `git diff --cached -M -- <path>`; unstaged → `git diff -M -- <path>`, and untracked
      files have no diff, so read them in full.
Files: <one line per file: status + path>
Related files outside this area: <paths, or "none">

Read ${CLAUDE_PLUGIN_ROOT}/skills/review-changeset/SKILL.md and apply steps 6–16 to your files only.
Do not partition, do not spawn sub-agents, do not write, edit, or fix anything — read-only.

Report every finding you can establish, in one pass. Do not stop after the first Error, and do not
rank findings by how easy they are to fix: a flaw found after an earlier one is not less important.

Return exactly:
Area: <name>
Files reviewed: <paths>
Findings: one block per finding —
  Severity: Error | Warning | Info
  Location: file:line
  Description: what is wrong and why it matters
  Related files: <paths or "none">
  Evidence: tool output, or the reference file section the finding rests on
Changes: one bullet per change in this area, for the changeset summary
```

Dispatch rules:

- Wait for every dispatched agent before continuing. Partial results never get assembled: a missing
  report is a blind spot the fan-out exists to remove.
- Agent fails, returns nothing usable, or skips files → re-dispatch that area once. Still nothing →
  review that area inline with steps 6–16 yourself and say so in the final report. Never fabricate
  findings, never fill a gap from another area's report.
- A finding in one area does not cancel a review of another. All areas are reviewed, always.

### 5. Merge Area Reports

Before assembling the report:

- Concatenate findings. Dedupe identical ones (same file, line, issue); different severities keep
  the higher.
- Agents contradicting each other about the same line → re-read the file, decide yourself.
- **Boundary pairs.** For every changed file, list related files from step 9 that changed in a
  *different* area; run step 9's pair checks on those pairs yourself. The split hides exactly these
  comparisons.
- **Coverage audit.** Confirm each area report covers its steps 6 and 7 duties, plus the class step
  its files belong to (14, 15, or 16), for every file it owns. A report that skipped the
  confidential-data scan leaves those files unscanned → run step 7 yourself over them. A report
  that skipped its parser check leaves the config unvalidated → run the matching class step over
  it. Any file named in no report and not excluded by step 2 → review it inline; an excluded path
  stays skipped, never pulled into a review.
- Nothing is re-reviewed during the merge. Findings from all areas feed step 17 as-is.

### 6. Read Each Changed File

Read every file from step 2 in full — current on-disk version. For code files, read the diff hunk
too. For each **instruction** file, extract:

- **Explicit file references** — any path in backticks, plus references introduced by `Read`, `See`,
  `Follow`, `per`, `defined in`, `owned by`, `source of truth`.
- **Cross-file behavioral rules** — rules restated or referenced across files. Identify by shared
  topics: confidential-data handling, setup-script idempotency, plugin version bump, German
  orthography, file naming, destructive-command safety, marketplace install instructions.
- **Frontmatter fields** — note presence/absence of `name`, `description`, `user-invocable`,
  `argument-hint`, `disable-model-invocation`, `model`, `effort`, `context`, `background` (for
  skills); `name`, `description`, `tools`, `model` (for agents).

### 7. Confidential Data Check

The repo is public. Scan the full diff — not just instruction files — for:

- Secrets: credit card numbers, bank/giro account numbers (`AT44…` IBANs), API keys, credentials.
- The user's real name in prose, comments, docs, or config beyond the existing published
  attribution (`Lena M.` in `plugin.json` author fields and the marketplace `owner`).
- Absolute local paths embedding a username — `/home/<user>/…`, `/Users/<user>/…`, `C:\Users\…`.

Any match → **Error**, and the overall verdict is `BLOCKED`. Never quote the value or name it —
report `file:line` and type only. Never reproduce it in the fix plan.

### 8. Stale-Reference Check

For every reference from step 6, resolve against repo root; verify the target exists on disk with
`test -f <path>`. Flag every missing path as:

- **Error** — target referenced in a procedure step or mandatory file load. Missing it breaks
  execution.
- **Warning** — target mentioned in prose or as a non-critical reference.

Also flag references that no longer match repo structure — e.g., a skill pointing at
`.claude/reference/foo.md` when the file now lives in the plugin's `references/`, or a plugin README
pointing at a moved module.

Beyond paths, cross-check names against repo state:

- Files renamed, moved, or deleted (use `-M` rename detection) that are still referenced elsewhere —
  `Grep` the old name repo-wide.
- Function, class, CLI-flag, env-var, or schema-field names referenced but no longer defined.
- Model IDs or model names no longer current.
- URLs or anchors that moved or 404.
- Plugin, agent, skill, or directory names that were renamed.

Confirm before flagging: stale only when the target truly no longer exists — `Grep` or `Read` to
verify. Skip references this changeset already fixes; flag stragglers.

### 9. Cross-File Consistency Check

For each changed file, identify its **related files** — other instruction files it references, plus
files that reference it. Known related sets in this repo:

- `CLAUDE.md` ↔ `AGENTS.md` (AGENTS.md only points at CLAUDE.md) and ↔ every skill or template it
  routes to.
- Plugin README ↔ `plugins/<name>/.claude-plugin/plugin.json` ↔ `.claude-plugin/marketplace.json`.
- Skill `SKILL.md` ↔ the reference files it loads from `references/`.
- `agent-templates/claude-global/CLAUDE.md` ↔ root `CLAUDE.md`: template rules must not contradict
  repo rules they are derived from.

For each related pair where at least one file is in the diff, read both and check:

- **Behavioral contradiction** — does file A's new instruction contradict file B's existing rule?
- **Orphaned reference** — does the changed file reference a section heading, step number, or list
  item that no longer exists in the target file?
- **Divergent restatement** — is the same rule stated differently across files in ways that could
  produce different behavior?

**Plugin version sync** — for any plugin under `plugins/<name>/` touched by the diff, verify every
version field it carries matches: `.claude-plugin/plugin.json` → `version`, the entry in
`.claude-plugin/marketplace.json` → `version`, and `pyproject.toml` → `version` when the plugin
bundles a Python project. A mismatch is an **Error**; a touched plugin with no version bump at all is
an **Error**.

### 10. Model & Effort Appropriateness

For every changed skill or agent file with `model` and/or `effort`, read
`${CLAUDE_PLUGIN_ROOT}/references/model-capabilities.md` and resolve the value there before judging.
Resolve aliases against the session's service — never the Claude model of the same alias name, and
never by reading the user's `$CLAUDE_CONFIG_DIR` settings.
Default DeepSeek wiring: `haiku`/`sonnet` → `deepseek-flash`, `opus`/`fable` → `deepseek-v4-pro`; on
Anthropic the aliases map to the Claude models of those names. Flag:

- **Error** — skill `model` is not one of `haiku`, `sonnet`, `opus`, `fable`, `best`, `opusplan`,
  `default`, `inherit`, or a full `claude-*` / `deepseek-*` model ID; or `effort` is not one of
  `low`, `medium`, `high`, `xhigh`, `max`.
- **Error** — agent `model` is not one of `sonnet`, `opus`, `haiku`, `fable`, `inherit`, or a full
  model ID. `best`, `opusplan`, and `default` are skill values only; agent frontmatter rejects them.
- **Warning** — the `(model, effort)` pair mismatches the work the file's body and description say
  it does, per the Selection Guide.
- **Info** — `effort` is `medium` or `xhigh`: on the DeepSeek wiring both collapse to `high`, adding
  no capability over `high`. Flag only when the file's prose implies they do.
- **Info** — `model` is `fable`: on the DeepSeek wiring it resolves to the same model as `opus`.

Cite `${CLAUDE_PLUGIN_ROOT}/references/model-capabilities.md` in every finding from this step. This
step never edits frontmatter — corrections go into the fix plan like any other finding.

### 11. Internal Consistency

Within each changed file, flag:

- **Contradictory rules** — opposing instructions within the same file.
- **Mismatched counts** — prose says "three components" but the list has 2 or 4 items; heading says
  "five elements" but only 4 are enumerated.
- **Broken placeholders** — `<placeholder>` syntax used but never defined in the file or its
  documented inputs.
- **Lost emphasis** — a rule previously marked `CRITICAL`, `IMPORTANT`, `YOU MUST`, or `NEVER` lost
  its emphasis marker in the new version. Check the diff: if a line containing these keywords was
  removed, verify the rule is still enforced elsewhere or flag it.
- **Missing steps** — numbered procedure steps where a number is skipped (1, 2, 4 — missing 3).

### 12. Instruction Guidance Check

For every changed instruction or config file, compare its claims against current Anthropic guidance:
CLAUDE.md conventions, skill frontmatter and layout, plugin schema, hooks, settings keys, model
names. Flag deprecated flags, old schema fields, outdated model names, and renamed features.

When unsure what is current, ask the `claude-code-guide` agent or WebFetch the official docs
(`code.claude.com/docs`). Never assert "current" without a source: cite the doc URL or the agent's
finding in every such finding. A repo claim no cited source supports is a **Warning** — the repo's
reference files drive audits and must not carry unsourced rules. Never read the user's global
configuration as a standard or a counterexample.

### 13. Token Efficiency

Flag verbosity, duplicated restatements, and padding that cost context on every load — never at the
cost of meaning. Meaning includes emphasis keywords, obligation words, temporal framing, enumerated
counts, identity claims, and consequence statements. A rule that survives only as a pointer is
cheaper than a copied paragraph; a copied paragraph is only acceptable when no owner file exists.

### 14. Python Review

Skip this step when no `.py` files or extensionless Python shebang scripts remain after step 2.

Read `${CLAUDE_PLUGIN_ROOT}/references/python-review.md` — owns evidence order, repo-contract,
correctness and modern-idiom, test rules, severity mapping, and the valid-patterns list that prevents
false positives. For every changed `.py` file or extensionless Python shebang script:

1. Read the diff hunk **and** the full current file. The hunk alone hides the contract it sits in.
2. If the file belongs to a uv project (a `pyproject.toml` that covers it — see Repo shape in the
   rulebook), run the root suite through the repo wrapper: `.claude/scripts/bwrap-pytest.sh` when
   `bwrap` is on PATH (`command -v bwrap`), else `uv run test` from the repo root; execute the
   wrapper directly. All Python tests live under `tests/`. If the project configures a linter, run
   it read-only. Scripts outside a covering project are standalone: no project tests, but
   `uv run ruff check <file>` is available read-only.
3. Report each lint violation verbatim with its rule ID, and each failing test with its output. A
   Python finding cites real tool output or a rulebook section — never a guess, never a remembered
   rule.
4. Apply the judgment rules for what the tools cannot see: contract violations, docstring/behavior
   mismatches, untrusted-input handling, confidential-data persistence, and test quality.
5. Suppress every pattern on the rulebook's valid-patterns list. `print()` to stdout/stderr, absent
   type annotations in root scripts, and heavy boundary mocking in plugin tests are repo norms, not
   findings.

Cite `${CLAUDE_PLUGIN_ROOT}/references/python-review.md` in every finding from this step. Like step
10, this step never edits code — corrections go into the fix plan.

### 15. Shell Review

Skip this step when no shell scripts remain after step 2. Shell scripts are `.sh`, `.bash`, and
`.zsh` files and extensionless files whose shebang interpreter is a POSIX shell; `.bat` and `.ps1`
are reviewed by step 16, and extensionless Python shebang scripts by step 14.

- Run `bash -n <path>` on every changed shell script. A syntax error is an **Error** with the
  verbatim message.
- Run `shellcheck <path>` when `command -v shellcheck` succeeds. Report each finding with its `SC`
  code and message. Severity `error` → Error; `warning` → Warning; `info`/`style` → Info. Do not
  restate shellcheck's advice from memory.
- Check by reading what shellcheck cannot see:
  - **Error** — a destructive command (`rm -rf`, `dd`, `mkfs`, `shred`) without a confirmation
    prompt or a guard, in any script the README presents as safe to run.
  - **Error** — download-and-run flow with checksum verification removed or weakened.
  - **Error** — credentials, tokens, or account numbers in the script.
  - **Warning** — a setup action that is no longer idempotent on re-run.
  - **Warning** — the general-setup vs Lena-specific-opt-in split collapsed or bypassed.
- Preserve CLI shape: flags, env vars, prompts, exit behavior, and default side effects are part of
  the interface. A silently changed flag or default is an **Error**.

### 16. Other Source and Config Review

Skip the files steps 14 and 15 already own. For every other source or config file, tools first,
judgment second.

1. Run the file's own parser read-only when it is installed: strict JSON → `jq empty <path>`.
   `jq` is not a JSONC parser — for `*.jsonc`, validate with the project's own parser or re-read
   the file, and never report a `jq` failure on `.jsonc` as a syntax error. Validate YAML with
   `yq` and TOML with `taplo`, each only when `command -v` succeeds, otherwise skip; never validate
   TOML with `yq`. A project with a configured typechecker, linter, or test runner for the file
   type → run it from its project root, never with a fix flag, and only when it is read-only: a
   checker that writes files or uses the network is not a read-only check — skip it and say why.
   Report each failure verbatim; a parse or type error is an **Error**.
2. Read the diff hunk and the full current file. Flag:
   - **Error** — a config entry that cannot take effect or contradicts another: duplicate keys with
     different values, a setting shadowed by a later entry when the shadowing is unintended, a
     referenced path or command that does not resolve, a value no parser or consumer accepts.
     Later-entry override is intentional in INI, gitconfig, systemd, and dotenv files — require
     evidence the shadowing is unintended before classifying it an Error.
   - **Error** — a diff that removes a guard the file documents or the repo relies on: a dropped
     verification step, a weakened check, a destructive command added without a prompt.
   - **Warning** — config and consumer drifted apart: a key no code reads, code reading a key the
     config no longer defines, a comment or docstring contradicted by the changed code.
   - **Warning** — source logic that is plainly wrong in the changed hunk: an unreachable branch,
     an inverted condition, an off-by-one, an error swallowed before it can surface.
3. Validate Claude Code config keys (`.claude/settings.json`, `.claude/permissions.json`, plugin and
   marketplace manifests) against the file's own `$schema` when it is a URL or a repo path — never
   follow a `$schema` into `$CLAUDE_CONFIG_DIR` — or against official docs or the `claude-code-guide`
   agent as step 12 requires. Cite that source in every finding.
4. No style findings — formatting, naming, and preference are out of scope. With no tool result and
   no concrete contradiction, there is no finding.

### 17. Assemble Findings Report

Produce a report organized by file from the merged area reports plus your own boundary and coverage
checks. For each finding, include:

- **Severity**: `Error` (will cause wrong or undefined behavior), `Warning` (potential issue, needs
  judgment), `Info` (noted, no action required).
- **Location**: file path and section/line reference.
- **Description**: what the issue is, why it matters.
- **Related files**: if the issue spans multiple files, list all involved.

No findings → report "No issues found in `N` reviewable files." Include a summary line listing which
files were reviewed. Stop here — no handoff needed.

### 18. Get Approval and Invoke Apply-Fixes (When Findings Warrant It)

If the report contains any **Error** or **Warning** findings, append the fix plan to the message
that carries the findings, immediately before the approval question, as text — do **not** write a
file. The plan must:

- **Summarize each finding** — one bullet per finding with severity, file, and a one-line
  description.
- **Propose a fix** for each Error and Warning. Info findings are listed but fixes are optional.
- **Name the mutation for every test-quality fix.** A fix that makes a test able to fail states the
  exact branch whose removal breaks it and the fixture change that defeats the maskers on the path —
  see the masker list in `${CLAUDE_PLUGIN_ROOT}/references/python-review.md`. A proposed fixture you
  cannot show would fail under that mutation is not a fix: rework it before handing off, do not hand
  off a guess for `dev-utils:apply-fixes` to discover.
- **Be concise** — a fix checklist, not a restatement of the review report.

Then ask for approval and continue in this session. Never end the turn with a note addressed to a
"caller" — this skill runs inside the assistant that issued the report, and no other agent reads
that note, so the handoff never happens:

1. Call `AskUserQuestion` with one question: apply all fixes (Errors and Warnings), apply Error
   fixes only, or skip fixes. Never apply anything before an answer arrives.
2. An apply choice → call the `Skill` tool with `skill: dev-utils:apply-fixes` in the same turn.
   Set `args` to the review summary, this fix plan, and a line `User approval: <chosen option>`.
   On `Apply Error fixes only`, pass a plan with the Warning items removed. `apply-fixes` is
   `user-invocable: false`; the `Skill` tool call is its only entry point, so waiting for the user
   to invoke it manually means the handoff never happens.
3. Skip, or the question is dismissed → stop. No plan file, no retry, no fix applied.

Do not apply any fix here. `dev-utils:apply-fixes` owns applying approved fixes, runs forked, and
is not user-invocable — invoking it after approval is mandatory.

Nested context: when this skill runs in a sub-agent with no direct user interaction, return the
report, the plan, and the approval request to your caller instead of calling `AskUserQuestion` or
`Skill`. Never invent an approval answer.

No Errors or Warnings → state that and stop — no plan, no handoff.

## Writing Rules

- Read-only. Writes no files, no plan file. Review summary and fix plan return as text in this
  session.
- Never touch `$CLAUDE_CONFIG_DIR` (unset → `~/.claude`). It is the user's machine configuration,
  never review input: do not read, list, diff, or cite it — see Scope Boundary. This plugin's own
  `${CLAUDE_PLUGIN_ROOT}` files are the only exception.
- Never edit, move, or delete a reviewed file. Beyond step 1 git scope checks, the diff reads steps 6
  and 11 require, and step 8 `test -f` checks, this skill runs only these read-only checks:
  `bash -n`, `shellcheck`, `.claude/scripts/bwrap-pytest.sh` (or `uv run test` when `bwrap` is
  absent), `jq empty`, `yq`/`taplo`, and a project's configured linter, typechecker, or test runner.
  Never `--fix`, never a formatter, never any fix-up script. Only the Python runner is sandboxed: a
  project checker that writes files or uses the network is not a read-only check — skip it and say
  why. The remaining checks are text-only and side-effect-free.
- Never edit files or apply fixes. After approval, invoke `dev-utils:apply-fixes`; it owns the
  edits.
- Never reproduce a confidential value. Report `file:line` and type only.
- Never dispatch more than 6 area agents, never dispatch them one at a time, and never narrow a brief
  to a "quick pass". An area agent that skips checks creates the blind spot the fan-out is for.
- Coordinator owns the final report. Never pass an area report through unmerged; never drop a finding
  because another area covers similar ground.
- Python findings go through step 14 and `${CLAUDE_PLUGIN_ROOT}/references/python-review.md`.
  Suppress every pattern on that file's valid-patterns list before reporting — a false positive on
  repo idiom costs more than a missed nit.
- Treat `.gitignore` boundaries as out of scope. Skip any file excluded by `.gitignore`; the
  confidential-data check applies to tracked content only.
- Every flagged issue must cite the specific contradiction or missing reference. No vague findings.
- Cross-file consistency checks are the highest-value part of this skill — prioritize them over
  exhaustive internal checks when time is limited.
- Model/effort findings must cite `${CLAUDE_PLUGIN_ROOT}/references/model-capabilities.md` and name
  the model the alias resolves to under the session's wiring — never call a value wrong based on the
  Claude model of the same alias name.
- Guidance findings must cite the doc URL or the `claude-code-guide` finding they rest on. A claim no
  source supports is not a finding against the file — it is a finding against the claim.

## Validation

1. Diff scope auto-detected correctly — staged if present, otherwise unstaged; stated in the report;
   staged and unstaged never mixed.
2. Every reviewable file assigned to exactly one area, none dropped, area count ≤ 6, split stated in
   the report.
3. All area agents dispatched in one message with `model: haiku` and `effort: high`; every
   dispatched agent returned before assembly; any failed agent is named and its area was reviewed
   inline.
4. Every changed reviewable file read in full by its area agent or by you when reviewing inline; for
   code files, the diff hunk as well.
5. Area reports merged: duplicates reconciled, contradictions re-checked, cross-area boundary pairs
   compared, and every area's steps 6 and 7 coverage plus the class step (14, 15, or 16) its files
   belong to confirmed.
6. Every extracted file reference verified against disk.
7. Cross-file checks completed for all related-file pairs where at least one side changed.
8. Every touched plugin has matching versions in `plugin.json` and `marketplace.json`, and
   `pyproject.toml` too when it bundles a Python project.
9. Internal consistency checked for every changed file.
10. Report includes severity, location, and description for every finding. "No issues found" is an
    acceptable result when the changeset is clean.
11. Every changed file carrying `model` or `effort` was checked against
    `${CLAUDE_PLUGIN_ROOT}/references/model-capabilities.md`, and each such finding names the model
    the alias resolves to under the session's wiring.
12. If Errors, Warnings, or a confidential-data match were found: a fix plan was returned as text
    with concrete fixes, `AskUserQuestion` asked for approval, and an apply answer led to a `Skill`
    call for `dev-utils:apply-fixes` with the plan and approval in `args` — or, in a sub-agent
    without `AskUserQuestion`, the plan and approval request were returned to the caller. No plan
    file was written, and no confidential value was reproduced.
13. If `.py` files were in scope: `${CLAUDE_PLUGIN_ROOT}/references/python-review.md` was read, the
    owning project's tests were run where they exist, and each Python finding quotes tool output or
    cites a rulebook section.
14. If shell scripts were in scope: `bash -n` ran on each, `shellcheck` ran where installed, and each
    shell finding quotes tool output or names the exact destructive step or broken guarantee.
15. If other source or config files were in scope: step 16 ran over each, every available parser or
    project checker was invoked read-only, and each finding quotes tool output, a `$schema`, or a
    concrete contradiction.
16. Every Python finding was checked against the rulebook's valid-patterns list, and no command that
    rewrites a source file was run.
17. Every test-quality fix names the branch whose removal breaks the test and the masker the fixture
    defeats — no fixture was handed off that would still pass under its own mutation.
18. Every changed instruction file was compared against current Anthropic guidance, and each
    guidance finding cites a doc URL or a `claude-code-guide` result.
19. The token-efficiency pass ran over every changed instruction file, with no meaning dropped.
20. No path under `$CLAUDE_CONFIG_DIR` (unset → `~/.claude`) was read, diffed, reviewed, or cited;
    any such path in the changeset was listed as excluded.

## Output (fixed order)

1. **Verdict** — one line: `PASS` / `CHANGES NEEDED` / `BLOCKED`.
2. **Findings** — grouped by file, severity labels (Error / Warning / Info), each with `file:line`
   and the tool rule ID or output where a tool produced it. No findings → say so.
3. **Changes** — brief bullets, one per change in the changeset, merged from the area reports.
4. **Proposed commit message** — Conventional Commits subject, ≤80 chars; body only when the why is
   not obvious from the diff; no trailer by default, add only when explicitly asked.
5. **Excluded** — each path skipped as out of scope, with the reason (e.g. resolves into
   `$CLAUDE_CONFIG_DIR` or an excluded class). Omit when nothing was excluded.
6. **Fix plan** — only when Errors or Warnings exist: the plan from step 18, the approval
   question, and the `dev-utils:apply-fixes` invocation or its result.
7. **Clean result** — no findings: confirmation the changeset is clean; no fix plan, no handoff.

Summary line: number of files reviewed by class, number of findings by severity, and the review
areas used with the agent that covered each.
