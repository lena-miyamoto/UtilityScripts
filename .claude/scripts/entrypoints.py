import subprocess
import sys
from pathlib import Path

import utils

REPO_ROOT = Path(__file__).resolve().parents[2]


def _import_from(relative_dir):
    """Prepend a plugin's source directory so its module can be imported."""
    directory = str(REPO_ROOT / relative_dir)
    if directory not in sys.path:
        sys.path.insert(0, directory)


def statusline():
    """Run the statusline plugin's main bar (the root project's console script)."""
    _import_from("plugins/statusline/statusline")
    from statusline import main

    return main()


def csv_tool():
    """Run the csv-tool plugin's CLI (the root project's console script)."""
    _import_from("plugins/dev-utils/skills/csv-tool/scripts")
    from csvtool import main

    return main()


def lint_md():
    """Run rumdl on repo markdown files.

    Delegates to utils.lint_source_md when --check-source-md or --fix-source-md
    is passed.  Otherwise scans README.md, CLAUDE.md, and .claude by
    default.  Pass --fix to auto-fix violations.  rumdl reads
    its rule set from .rumdl.toml.
    """
    args = list(sys.argv[1:])
    source_md_result = utils.lint_source_md(args)
    if source_md_result != -1:
        return source_md_result

    fix_mode = False
    if "--fix" in args:
        fix_mode = True
        args = [a for a in args if a != "--fix"]

    if not args:
        args = [
            "README.md",
            "CLAUDE.md",
            ".claude",
        ]

    if fix_mode:
        subprocess.run(["rumdl", "fmt", *args], check=False)

    # Always check afterward so remaining violations are visible even when
    # --fix rewrote files: `check` reports them and sets the exit code.
    return subprocess.run(["rumdl", "check", *args], check=False).returncode


def test():
    try:
        from pytest import main as pytest_main
    except ModuleNotFoundError:
        print(
            "pytest is not installed; run 'uv sync' to install the dev dependencies",
            file=sys.stderr,
        )
        return 1

    args = sys.argv[1:] or ["tests", "-v"]
    return pytest_main(args)


def lint():
    """Run ruff check and ruff format --check on repo Python code.

    Targets .claude/scripts and tests by default.  Pass --fix to apply
    safe autofixes before checking, or pass explicit paths to override
    the defaults.
    """
    args = list(sys.argv[1:])
    fix_mode = "--fix" in args
    if fix_mode:
        args = [a for a in args if a != "--fix"]

    targets = [a for a in args if not a.startswith("-")] or [".claude/scripts", "tests"]

    if fix_mode:
        subprocess.run(["ruff", "check", "--fix", *targets], check=False)

    status = 0
    status |= subprocess.run(["ruff", "check", *targets], check=False).returncode
    status |= subprocess.run(["ruff", "format", "--check", *targets], check=False).returncode
    return status


def format():
    """Format repo Python code with ruff format.

    Targets .claude/scripts and tests by default; pass paths to override.
    """
    args = sys.argv[1:]
    flags = [a for a in args if a.startswith("-")]
    targets = [a for a in args if not a.startswith("-")] or [".claude/scripts", "tests"]
    return subprocess.run(["ruff", "format", *flags, *targets], check=False).returncode
