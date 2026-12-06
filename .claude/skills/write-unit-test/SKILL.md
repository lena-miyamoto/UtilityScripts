---
name: write-unit-test
description: >
  Write pytest tests for this repo. Prefer hermetic (mock seams: subprocess, disk, network);
  spawn a real binary only when it is the unit under test.
argument-hint: 'Provide the project, the module under test, and the behavior to cover.'
disable-model-invocation: false
user-invocable: true
---

# Write Unit Test

Source of truth for writing pytest tests in this repo.

## Repo layout

One root uv project collects every Python test; tests live under `tests/`, mirroring
the source tree:

- Root — `.claude/scripts/` (`entrypoints.py`, `utils.py`). Entry point `uv run test` →
  `pytest tests`.
- `tests/test_cli.py` — the root CLI stack.
- `tests/plugins/dev-utils/skills/csv-tool/scripts/test_csv_util.py` — `csv-util.py`.
- `tests/plugins/tool-permissions/hooks/tool-permissions/test_main.py` — `main.py`.

Project ownership (which `pyproject.toml` covers which file) is defined in
`plugins/dev-utils/references/python-review.md` → Repo shape. The
tool-permissions hook keeps its own `pyproject.toml` and `.venv` to run the
hook. The statusline plugin is TypeScript only; its tests live in the plugin
folder (`claude plugin test plugins/statusline`) and under
`tests/plugins/statusline/` for the pure modules.

## When to Use

- Adding a test or refactoring one in any of these suites.

## Contract

Prefer hermetic — mock the seam. Spawn a real binary only when it is the unit under test.

1. **Mock subprocess seams; spawn only the unit under test.** Do not run a helper binary
   to fabricate input you could make yourself: monkeypatch `subprocess.run`, or feed
   synthetic sources (tool-permissions). Two integration cases are legitimate because
   the process under test is the unit:
   - csv-tool smoke tests run `csv-util.py` directly with the interpreter.
   - tool-permissions `_git_paths_tracked` builds a real git repo in `tmp_path` — the hook
     shells out to `git`, so the repo must be real.
2. **No real disk outside `tmp_path`.** This repo has no pyfakefs — `tmp_path` is a real
   temp dir under `/tmp`. Every read/write a test makes goes through `tmp_path`; never
   open, stat, or write `~`, a repo-relative path, or a hard-coded absolute path — except
   the repository path of the script under test, which the test may execute.
3. **No network.** No test dials a host. Fake the fetch seam or use synthetic inputs; a
   `http(s)://` literal is fine only when handed to a mock.
4. **No implementation-text assertion.** Asserting a substring of a module's source is a
   snapshot test that breaks on every harmless refactor. Assert observed behavior — return
   values, captured calls, written output. Generated output (a file the code writes into
   `tmp_path`) is fair game.

## Repo conventions

- Tests import the module under test directly: the editable install exposes
  `.claude/scripts`, and the root `pyproject.toml` `pythonpath` adds each plugin source
  directory (`import main`).
- Hyphenated scripts are not importable by name. Load them with
  `importlib.util.spec_from_file_location` when a test must import one.
- tool-permissions tests build synthetic policy sources with the local `src()`/`ev()`
  helpers, or exercise the real `load_permissions()` against the repo's shipped template
  (`agent-templates/claude-global/permissions.json`) via a temp `CLAUDE_CONFIG_DIR` — never
  the live `~/.claude/permissions.json`.
- Canonical test command: `.claude/scripts/bwrap-pytest.sh`. Execute it directly — never
  through `sh`, `bash`, `uv run`, or another program (it has a working shebang). It runs
  `uv run --offline --no-sync test` inside a read-only, network-isolated bubblewrap sandbox.
  Only when `bwrap` is not on PATH (`command -v bwrap`), fall back to `uv run test` from
  the repo root. Never run bare `pytest` when `bwrap` is available.
- Canonical JS/TS test command after editing any `*.js` or `*.ts` file under `tests/`:
  `.claude/scripts/bwrap-vitest.sh`. Execute it directly — never through `sh`, `bash`,
  `pnpm`, or another program (it has a working shebang). It runs `pnpm run test`, whose
  `vitest.config.js` includes only `tests/**`, inside a read-only, network-isolated
  bubblewrap sandbox (`node_modules` gets a tmp overlay). Plugin-folder tests, such as
  `plugins/statusline/hooks/statusline.test.ts`, fall outside that glob; run them with
  `claude plugin test plugins/statusline`. Only when `bwrap` is not on PATH
  (`command -v bwrap`), fall back to `pnpm run test` from the repo root. Never run bare
  `vitest` when `bwrap` is available. `.claude/scripts/bwrap-pytest.sh` remains the command
  for Python changes.

## Procedure

1. Identify the project and the function/behavior to cover.
2. Find the seam (subprocess, disk, or network) and mock it — unless the binary under test
   is the unit (csv-tool, git-backed `_git_paths_tracked`).
3. Write the test under `tests/`, using `tmp_path`, `monkeypatch`, and the import style above.
4. Run the canonical root test command.

## Validation

1. The canonical command passes with no failures and no skips from missing real tools.
2. The test spawns a real binary only for the two integration cases above.
3. No test reads a module's source to assert on its text.
4. Root changes: `uv run lint` reports clean (ruff check + `ruff format --check`).
5. No network, and no filesystem touch outside `tmp_path` (the script under test and
   csv-tool's own input/output paths excepted).

## Output

- State the project, file, and test name added.
- State which seams were mocked, or why a real binary was spawned.
