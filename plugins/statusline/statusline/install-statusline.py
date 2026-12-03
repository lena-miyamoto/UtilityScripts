"""Install the statusline script into the global ``settings.json``.

Deterministic, stdlib-only, idempotent. Run directly:

    python3 <this file>

Provisions the ``uv`` virtualenv (``uv sync``), then merges ``statusLine``
into the global settings file (under ``$CLAUDE_CONFIG_DIR``, defaulting to
``~/.claude``), preserving every other key. It also removes a
``subagentStatusLine`` key written by an earlier version of this installer
(whose command referenced the removed ``subagent-statusline`` console script),
leaving any other ``subagentStatusLine`` value untouched.

Subagent rows are customized by the plugin's ``AgentRow`` hooks module
(``hooks/register.ts``), not by a statusline command; this installer wires only
the main ``statusLine`` bar.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HOME = Path(os.path.expanduser("~"))
SETTINGS = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude") / "settings.json"

STATUSLINE_CMD = "uv run --no-sync --project {dir} statusline"


def main() -> int:
    # The statusline is a console script of the repository's root uv project.
    # For plugins/statusline/statusline/install-statusline.py, parents[3] is the
    # checkout root; a marketplace copy has no root project beside it.
    project_dir = Path(__file__).resolve().parents[3]
    if not (project_dir / "pyproject.toml").is_file():
        print(
            f"error: {project_dir} has no pyproject.toml; run this installer "
            "from the repository checkout, not a marketplace-cached copy",
            file=sys.stderr,
        )
        return 1

    # Provision the venv so the wired --no-sync command works.
    try:
        sync = subprocess.run(["uv", "sync", "--project", str(project_dir)], check=False)
    except FileNotFoundError:
        print("warning: `uv` not found on PATH; statusline may not run", file=sys.stderr)
    else:
        if sync.returncode != 0:
            print(
                f"warning: `uv sync` failed (exit {sync.returncode}); the wired "
                "--no-sync command will not run until the venv is provisioned",
                file=sys.stderr,
            )

    if SETTINGS.exists():
        try:
            settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            print(f"error: cannot parse {SETTINGS}: {exc}", file=sys.stderr)
            return 1
    else:
        settings = {}

    # Remove the subagentStatusLine key an earlier version of this installer
    # wrote: its command pointed at the removed `subagent-statusline` console
    # script. Only drop the key this installer authored — a user's own
    # subagentStatusLine value is left untouched.
    subagent = settings.get("subagentStatusLine")
    if (
        isinstance(subagent, dict)
        and isinstance(subagent.get("command"), str)
        and "subagent-statusline" in subagent["command"]
    ):
        del settings["subagentStatusLine"]

    settings["statusLine"] = {
        "type": "command",
        "command": STATUSLINE_CMD.format(dir=project_dir),
    }

    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_name(SETTINGS.name + ".tmp")
    tmp.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, SETTINGS)
    print(f"statusline wired to {project_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
