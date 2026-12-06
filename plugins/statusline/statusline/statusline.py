"""Claude Code statusline — main bottom bar.

Claude Code pipes status JSON on stdin and reads the rendered bar from stdout.
Layout, left to right:

    <model> [<agent>] ⚡<effort> 🧠  [<ctx bar>] <used%>  <in>/<size>  ♻️ <cache>  ⑂ <worktree>  ⎇ <branch>  [<vim mode>]  ⏰ <rate%>  💳 <cost>
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys

from shared import (
    GREEN,
    ORANGE,
    RED,
    RST,
    YELLOW,
    _num_str,
    bar,
    fmt,
    get,
    get_cost,
    get_session_cost,
    model_rates,
    round_half_up,
    s,
)


def total_budget():
    """Parse ``CLAUDE_CODE_TOTAL_BUDGET`` (US dollars); ``None`` when unset or
    non-numeric."""
    try:
        value = float(os.environ.get("CLAUDE_CODE_TOTAL_BUDGET", ""))
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def render(data):
    """Build the full statusline string from the parsed status JSON."""
    model = s(get(data, "model", "display_name")) or "unknown"
    used = get(data, "context_window", "used_percentage")
    total_in = get(data, "context_window", "total_input_tokens")
    ctx_size = get(data, "context_window", "context_window_size")
    cache_read = float(
        get(data, "context_window", "current_usage", "cache_read_input_tokens") or 0
    )
    effort = s(get(data, "effort", "level"))
    thinking_en = get(data, "thinking", "enabled") is True
    worktree_name = s(get(data, "workspace", "git_worktree"))
    vim_mode = s(get(data, "vim", "mode"))
    rate_5h = get(data, "rate_limits", "five_hour", "used_percentage")
    rate_1m = get(data, "rate_limits", "one_minute", "used_percentage")
    agent_name = s(get(data, "agent", "name"))
    session_cost = get(data, "cost", "total_cost_usd")
    model_id = s(get(data, "model", "id")).lower()
    is_deepseek = model_id.startswith("deepseek") or "deepseek" in model.lower()

    # Context window bar — color follows absolute token usage, fill follows %.
    if used is not None:
        in_str = fmt(total_in)
        size_str = fmt(ctx_size) if ctx_size else "--"
        cache_str = fmt(cache_read) if cache_read > 0 else ""
        used_tokens = (
            total_in
            if isinstance(total_in, (int, float))
            else (float(used) * ctx_size / 100 if ctx_size else 0)
        )
        ctx_part = (
            f"{bar(used, 16, used_tokens, deepseek=is_deepseek)}  {in_str}/{size_str}"
        )
        if cache_str:
            ctx_part += f"  ♻️ {cache_str}"
    else:
        ctx_part = "[░░░░░░░░░░░░░░░] --%  --/--"

    # Model + modifiers
    model_part = model
    if agent_name:
        model_part += f" [{agent_name}]"
    if effort:
        model_part += f" ⚡{effort}"
    if thinking_en:
        model_part += " 🧠"

    # Git branch (--no-optional-locks avoids stale lock contention)
    git_branch = ""
    cwd_path = s(get(data, "workspace", "current_dir") or get(data, "cwd"))
    if cwd_path:
        try:
            git_branch = subprocess.run(
                ["git", "--no-optional-locks", "branch", "--show-current"],
                capture_output=True,
                text=True,
                cwd=cwd_path,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            git_branch = ""
    branch_part = f"  ⎇  {git_branch}" if git_branch else ""

    # Git worktree
    wt_part = f"  ⑂ {worktree_name}" if worktree_name else ""

    # Vim mode
    vim_part = f"  [{vim_mode}]" if vim_mode else ""

    # Rate limit warnings — 5h sustained (≥70%), 1m burst (≥90%)
    rate_part = ""
    if rate_5h is not None:
        rate_int = round_half_up(float(rate_5h))
        if rate_int >= 70:
            rate_part = f"  ⏰ {rate_int}%"
    if rate_1m is not None:
        rate_1m_int = round_half_up(float(rate_1m))
        if rate_1m_int >= 90:
            rate_part += f"  ⏱ {rate_1m_int}%"

    # Cost — DeepSeek recomputes its session spend from its own JSONL log
    # instead of trusting data.cost.total_cost_usd (harness falls back to
    # Anthropic pricing for unrecognized models).
    def deepseek_ceiling():
        if not is_deepseek or not ctx_size:
            return ""
        r = model_rates(model_id)
        ceiling = (ctx_size * r["in"] + 50000 * r["out"]) / 1e6
        return f" ⇧${ceiling:.2f}"

    budget = total_budget()
    session_id = s(get(data, "session_id"))
    session_cost_num = (
        get_session_cost(session_id)
        if is_deepseek and session_id
        else (session_cost or 0)
    )
    scanned_cost = get_cost()
    display_cost = (
        scanned_cost + session_cost_num
        if scanned_cost < session_cost_num
        else scanned_cost
    )

    session_str = f"${session_cost_num:.2f}"
    cost_part = f"  💳 {session_str} | ${display_cost:.2f}"
    if budget is not None:
        left_pct = max(0, round_half_up(((budget - display_cost) / budget) * 100))
        # Colors show budget *remaining*: ≤10% red (≥90% spent), ≤25% orange,
        # ≤50% yellow.
        if left_pct <= 10:
            b_clr = RED
        elif left_pct <= 25:
            b_clr = ORANGE
        elif left_pct <= 50:
            b_clr = YELLOW
        else:
            b_clr = GREEN
        cost_part += f" / ${_num_str(budget)} · {b_clr}{left_pct}%{RST}"
    if is_deepseek:
        cost_part += deepseek_ceiling()

    return (
        f"{model_part}  {ctx_part}{wt_part}{branch_part}{vim_part}"
        f"{rate_part}{cost_part}"
    )


def main():
    try:
        data = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, OSError):
        data = {}
    sys.stdout.write(render(data))


if __name__ == "__main__":
    main()
