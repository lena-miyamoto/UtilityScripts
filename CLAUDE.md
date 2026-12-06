# CLAUDE.md

## Confidential data — hard rule

Never write confidential data to any version-controlled file: credit card numbers, bank/giro account numbers (e.g. `AT44…` IBANs), credentials, API keys, other secrets. Repo is public on GitHub — leaks are dangerous, **MUST NOT HAPPEN UNDER ANY CIRCUMSTANCES**.

Never send such data directly to the AI model. CLI tools or Python scripts processing it must redact, mask, or omit so it never reaches model context — do not print, paste, or pass it through.

Before committing, verify no confidential values were added to tracked files.

## Global configs — hard rule

- Never edit any file anywhere under `$CLAUDE_CONFIG_DIR` (default `~/.claude`) — CLAUDE.md, settings.json, skills, agents.
- Deployment is always the user's action, never the agent's — do not install or copy changes into `$CLAUDE_CONFIG_DIR`.
- Exception: run a deployment skill's installer only when the user explicitly invokes that skill.
- Global templates live in `agent-templates/*-global/`; edit them in this repo like any other file.
- When the same skill or rule exists both globally and locally, the local one is canonical — point at it, never edit the deployed copy under `$CLAUDE_CONFIG_DIR`.

## Shared

- Smallest local change that works; stale patch context → re-read exact snippet, retry.
- Re-read current script before every edit; trust file state, not memory; validate immediately after each change.
- Preserve existing CLI shape unless user explicitly asks to redesign — flags, env vars, prompts, exit behavior, default side effects are part of the interface.
- Prefer focused validation — `bash -n`, `shellcheck` if available, narrow `--help`/dry-run check — over broad install-script execution.
- Canonical test command after editing any `*.py` file: `.claude/scripts/bwrap-pytest.sh`, but only when `bwrap` is on PATH (`command -v bwrap`).
  - All Python tests live under `tests/` and run in the root project.
  - Execute the script directly — it has a working shebang; never call it through `sh`, `bash`, `uv run`, or any other program.
  - Without `bwrap`, fall back to `uv run test` from the repo root.
  - When the wrapper is available, never run bare `pytest` — it bypasses the read-only, network-isolated sandbox.
- Canonical test command after editing any `*.js` or `*.ts` file under `tests/`: `.claude/scripts/bwrap-vitest.sh`, but only when `bwrap` is on PATH (`command -v bwrap`).
  - Execute the script directly — it has a working shebang; never call it through `sh`, `bash`, `pnpm`, or any other program.
  - Without `bwrap`, fall back to `pnpm run test` from the repo root.
  - When the wrapper is available, never run bare `vitest` — it bypasses the read-only, network-isolated sandbox.
  - Plugin-folder tests such as `plugins/statusline/hooks/statusline.test.ts` are outside the vitest `tests/**` glob — run them with `claude plugin test <plugin>`.
- **Run both bwrap wrappers bare — this is the only sanctioned invocation.** The permission allow rule matches the wrapper as a single leaf command plus its arguments → the wrapper binary must start the command line, repo-relative (`.claude/scripts/…` or `./.claude/scripts/…`); its own arguments — `-C DIR`, pytest filters — are allowed.
  - Forbidden: pipe (`| tail`), chain (`&&`, `||`, `;`), shell or runner prefix (`sh`, `bash`, `uv run`, `pnpm`, …), absolute path, second command on the line.
  - Anything else adds an unallowed leaf command or an unmatched path → the hook prompts instead of running.
- **`ruff` and `rumdl` run only through `uv run`** — never the bare binaries, never as availability probes: `ruff --version`, `rumdl --help`, and directory-specific binary paths all trigger permission prompts.
  - Use `uv run lint`, `uv run lint-md`, `uv run ruff check …`, `uv run ruff format …`, or `uv run rumdl check …` / `uv run rumdl fmt …`.
- **Python floor is 3.13+.** `requires-python = ">=3.13"` and every documented Python requirement says 3.13+. Never raise the floor, bump `requires-python`, or update a documented Python version on your own — ask the user first.
- Do not run destructive scripts or commands without explicit user intent.
- Shell scripts: keep current style and existing helper abstractions; don't inline one-off logic.
- German prose or user-facing text: standard German orthography with umlauts and `ß` unless user explicitly asks for ASCII.
- File names use kebab-case (`csv-converter.py`), not snake_case. Hyphenated Python scripts are loaded via `importlib`/`runpy`, never `import`ed by name.

## Setup Scripts

- Prefer editing existing helper functions and feature-specific installers over ad hoc logic in the top-level main flow.
- Keep setup actions idempotent — don't regress safe re-runs.
- Preserve the general-setup vs Lena-specific-opt-in split unless user explicitly asks to redesign.
- Download-and-run flows: keep checksum verification; don't weaken integrity checks or silently swap for trust-on-first-use.
- Podman-managed services: preserve the existing safety pattern unless user explicitly asks to expose services.
- Preserve backup/append-only reconfiguration behavior unless user asked for reset.

## Plugins

- **Version bump is mandatory after every change under `plugins/`.** Any plugin edit must bump its version, kept in sync, before the change is complete:
  - `plugins/<plugin>/.claude-plugin/plugin.json` → `version`
  - `.claude-plugin/marketplace.json` → the matching `plugins[]` entry → `version`
  - the plugin's `pyproject.toml` → `version` (only when the plugin bundles a Python project)

## Standalone Utilities

- Keep standalone scripts single-purpose, lightweight — avoid large framework dependencies when standard shell or small scripting-library solutions suffice.
- Preserve safety prompts and obviousness for destructive or privacy-related scripts.
- Converters, scrapers, text-processing utilities: prefer deterministic input/output over cleverness.
- Utility with narrow platform assumption baked in → don't silently broaden or change it without user request.
