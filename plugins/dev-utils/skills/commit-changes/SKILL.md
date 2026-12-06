---
name: commit-changes
description: >
  Analyze the current changeset and commit it as atomic Conventional Commits. Uses staged
  changes when any exist, otherwise all unstaged changes including untracked files. Groups
  files by concern, splits a single file's hunks only when it mixes concerns, shows the
  planned commit sequence, and creates the commits after one confirmation. Never pushes.
argument-hint: 'Optional: scope restriction or commit-message preference'
user-invocable: true
disable-model-invocation: true
model: sonnet
effort: high
---

# Commit Changes

## Scope Boundary

- Current repository only — `git rev-parse --show-toplevel`. Not a work tree → stop.
- Run every command from the repository root; step 5 patch paths are root-relative.
- Requires at least one commit: `git rev-parse --verify HEAD` fails → stop and say the initial
  commit must be made manually.
- Stop instead of committing when a merge, rebase, cherry-pick, or revert is in progress, or the
  index has unmerged paths (`git ls-files -u` non-empty).
- Never push, fetch, pull, or touch a remote. Never rewrite existing history.
- Never read, diff, stage, or commit a path under `$CLAUDE_CONFIG_DIR` (unset → `~/.claude`).
  Resolve symlinks first; a repo path whose target lands there is out of scope → skip and list as
  excluded.
- Never commit secret-like paths; skip and list as excluded: `.env` and `.env.*` except
  `.env.example`, `credentials*`, `secrets*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`,
  `*.keystore`, `id_rsa*`, `id_ed25519*`, `.claude/settings.local.json`. Never quote their
  contents.

## When to Use

- User ran `/dev-utils:commit-changes` (or the unscoped skill name) to turn current work into a
  clean atomic history without hand-picking files.

## Input

- Optional argument: restrict scope to a path or state a message preference. It can only narrow
  the auto-detected scope, never widen it; never overrides the scope rules below.

## Procedure

### 1. Detect Scope

Orient first:

```bash
git status --short
git diff --cached --name-only
git rev-parse -q --verify MERGE_HEAD
git rev-parse -q --verify CHERRY_PICK_HEAD
git rev-parse -q --verify REVERT_HEAD
git ls-files -u
test -d "$(git rev-parse --git-path rebase-merge)"
test -d "$(git rev-parse --git-path rebase-apply)"
```

Output from any of the three `git rev-parse -q --verify` commands or from `git ls-files -u`, or exit
status 0 from either `test -d` → an operation is in progress or paths are unmerged; stop and report.
The `test -d` checks look for the real `rebase-merge`/`rebase-apply` directories: `git status
--short` stays empty for a cleanly stopped rebase and cannot detect it.

Staged list non-empty → scope **staged**; use only `git diff --cached`, unstaged changes out of
scope. Empty → scope **unstaged**: tracked modifications (`git diff --name-only`) plus untracked
files (`git ls-files --others --exclude-standard`). Ignored files never enter scope. Both empty →
report "Nothing to commit" and stop.

One scope only — never merge staged and unstaged. State the scope in the plan.

### 2. Read the Changeset

Staged: `git diff --cached -M --stat`, then `git diff --cached -M -- <path>` per file. Unstaged:
`git diff -M --stat`, then the same per-file diff; untracked files have no diff — read in full.
Read enough of each file to state in one line what changed and why.

### 3. Plan Atomic Commits

Write one line per file describing its change. Cluster files whose lines describe one logical
change. Rules:

- **One commit, one concern.** A commit must be understandable and revertible on its own.
- **Keep coupled files together** — implementation and its tests, a plugin's `plugin.json`,
  `marketplace.json` entry and README row, a config file and the code that reads it, docs describing
  the same change.
- **File level by default.** Split one file's hunks only when its diff holds two unrelated changes
  separated by unchanged context. Never split overlapping hunks, a rename, or a binary file.
- **One concern per commit**; a commit may hold several coupled files. A hunk-split file may appear
  in several commits.
- **Order by dependency** — mechanical, refactor, and build changes first; then behavioral changes;
  then docs and chores. No commit may depend on a later one.
- Every in-scope file lands in exactly one commit, in the planned hunk groups when its hunks are
  split, or in the excluded list. Nothing is dropped silently.
- Version bumps belong to the commit carrying the change they cover.

Message format — Conventional Commits:

- Header `<type>(<scope>)!: <subject>`; `!` only for a breaking change.
- `type`: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`,
  `revert`. `scope` lowercase, short, omit when it adds nothing.
- Subject imperative, lowercase after the colon, no trailing period, header ≤ 80 characters.
- Body only when the why is not obvious from the diff: blank line after the header, wrapped at 72
  characters. Never restate the diff.
- Breaking change → `BREAKING CHANGE: <what breaks>` footer.
- No `Co-Authored-By` or other attribution trailer unless the user explicitly asked for one.

### 4. Present the Plan and Confirm

Print, in order:

1. Scope used (staged or unstaged) and the files in it.
2. One block per commit: number, exact header, body if any, files.
3. Excluded paths with the reason (secret-like, config dir).
4. Warnings: detached HEAD, hunk split of a file, a commit that cannot stay atomic.

Then call `AskUserQuestion` once: create all commits (recommended), adjust the plan, or cancel. No
index or working-tree mutation before the answer. Adjust → stop, ask what to change, rebuild the
plan from the answer. Cancel → stop, index untouched.

### 5. Create the Commits

**Staged scope.** The index holds the scope; rewrite it into commits:

1. Snapshot the staged diff before touching the index (remove stale temp files first):
   `git diff --cached -M --binary > /tmp/commit-changes-staged.patch`. If the run stops early, this
   file still holds the original staged diff — never delete it on failure.
2. `git reset` — mixed reset, index back to HEAD, working tree untouched. Never `--hard`.
3. Per commit, in order:
   - Whole-file group:
     `git apply --cached --include='<path>' --include='<path>' /tmp/commit-changes-staged.patch`
     (quote each path).
   - Hunk group: copy the file's section from the snapshot into
     `/tmp/commit-changes-hunk.patch` — keep the `diff --git`, `---`, and `+++` header lines, any
     `old mode`, `new mode`, `similarity index`, `rename from`, and `rename to` lines present, and
     only the wanted `@@` hunks, never renumber them — then
     `git apply --cached /tmp/commit-changes-hunk.patch`.
   - Verify the staged set is exactly the commit's files: `git diff --cached --name-only`.
   - Write the message to `/tmp/commit-changes-msg.txt` and run
     `git commit -F /tmp/commit-changes-msg.txt`.
4. Restore staged state of excluded files that were staged:
   `git apply --cached --include='<path>' /tmp/commit-changes-staged.patch`. A path staged before
   the run stays staged after it.

**Unstaged scope.** The index already matches HEAD; excluded files are left alone.

1. Make untracked files visible to `git diff`: `git add -N -- <untracked paths>`.
2. Whole-file group: `git add -- <paths>` with explicit paths.
3. Hunk group: `git diff -- <path>`; keep the `diff --git`, `---`, and `+++` header lines, any
   `old mode`, `new mode`, `similarity index`, `rename from`, and `rename to` lines present, and
   only the wanted hunks in `/tmp/commit-changes-hunk.patch`; then
   `git apply --cached /tmp/commit-changes-hunk.patch`.
4. Verify the staged set, then `git commit -F /tmp/commit-changes-msg.txt` as above.

Rules for both scopes:

- Never `git add -A`, `git add .`, `git commit -a`, `--no-verify`, `--amend`, a force flag, or any
  history rewrite. Explicit paths only; `--no-verify` never acceptable, even when a hook fails.
- A failed `git apply`, a missing or extra staged file, or a failing hook → stop immediately,
  report the command output, and leave the rest of the plan unexecuted. Never force, never retry
  with weaker checks.
- A hook that modifies files makes the snapshot stale → stop and report; do not build more commits
  on the modified tree.
- Delete the `/tmp` patch and message files when done.

### 6. Verify and Report

After the last commit:

- `git log --oneline -<N>` — N commits created, in the planned order.
- `git status --short` — staged scope: only the originally unstaged changes plus restored excluded
  files remain; unstaged scope: only excluded files remain.
- `git diff --cached --name-only` — empty, except excluded files restored in staged scope.
- Every planned file appears in its planned commit, or in each planned hunk group when split,
  across the new commits (`git show --name-only --format= <sha>`).
- Report the exact commits, excluded files, and any deviation. Never claim success when a hook,
  apply, or verification failed.

## Writing Rules

- Read-only until step 4 is answered. The confirmation is the only permission to rewrite the index
  and create history.
- Never push, never touch a remote, never rewrite existing history — only add commits.
- Never quote a secret-like file's contents; report its path only.
- Never commit a file outside the detected scope, and never pull an unstaged change into a staged
  scope.
- Never invent the commit count or messages in the report — read them back from `git log`.
- Keep the message exact in the plan and in the commit; the user approved those strings.

## Validation

1. Scope detected correctly — staged if present, otherwise unstaged; stated in the plan; staged and
   unstaged never mixed.
2. Every in-scope file assigned to exactly one commit or its planned hunk groups, or listed as
   excluded; nothing dropped.
3. Every commit is one concern and its header matches Conventional Commits and the 80-character
   limit.
4. The plan was printed and confirmed before any index or commit mutation.
5. Every commit's staged set matched its planned files before the commit was created.
6. No `--no-verify`, `--amend`, force, `git add -A`, or `git add .` was used.
7. After the run, the index holds only restored excluded files (staged scope), and all remaining
   working-tree changes are accounted for.
8. Reported hashes and remaining changes match the real `git log` and `git status` output.

## Output

1. **Scope** — staged or unstaged, with the files.
2. **Plan** — one block per commit: header, body, files; then excluded paths and warnings.
3. **Confirmation** — the user's answer.
4. **Result** — created commit hashes in order, remaining working-tree changes, excluded paths, and
   any failure with its command output.
