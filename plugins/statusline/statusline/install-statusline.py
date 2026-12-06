"""Install the statusline script into the global ``settings.json``.

Deterministic, stdlib-only, idempotent. Run directly:

    python3 <this file>

The statusline itself is stdlib-only, so it runs straight from this directory:
no virtualenv, no repository checkout, no ``uv sync``. The installer only
merges ``statusLine`` into the global settings file (under
``$CLAUDE_CONFIG_DIR``, defaulting to ``~/.claude``), preserving every other
key. It also removes a ``subagentStatusLine`` key written by an earlier version
of this installer (whose command referenced the removed ``subagent-statusline``
console script), leaving any other ``subagentStatusLine`` value untouched.

Subagent rows are customized by the plugin's ``AgentRow`` hooks module
(``hooks/register.ts``), not by a statusline command; this installer wires only
the main ``statusLine`` bar.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
from pathlib import Path

HOME = Path(os.path.expanduser("~"))
SETTINGS = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude") / "settings.json"

STATUSLINE_CMD = "uv run --no-project --python 3.13 {script}"


def main() -> int:
    # The bar is stdlib-only, so run the script beside this installer directly.
    # No project or venv to provision -- a marketplace-cached copy works as-is.
    script = Path(__file__).resolve().parent / "statusline.py"
    if not script.is_file():
        print(f"error: {script} is missing; reinstall the statusline plugin", file=sys.stderr)
        return 1

    if shutil.which("uv") is None:
        print(
            "warning: `uv` not found on PATH; the wired statusline command will not run",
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
        "command": STATUSLINE_CMD.format(script=shlex.quote(str(script))),
    }

    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_name(SETTINGS.name + ".tmp")
    tmp.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, SETTINGS)
    print(f"statusline wired to {script}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
