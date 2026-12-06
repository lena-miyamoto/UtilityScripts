"""Shared helpers for the statusline script.

Cost computation, per-model pricing (Anthropic + DeepSeek with peak/off-peak
rates), token/formatting helpers, and the context-bar renderer. Stdlib only.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import time
from datetime import datetime, timezone

CONFIG_DIR = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(
    os.path.expanduser("~"), ".claude"
)
TOTAL_COST_CACHE = os.path.join(CONFIG_DIR, "all-time-cost.json")
CACHE_LOCK = TOTAL_COST_CACHE + ".lock"
COST_TTL_MS = 120_000
LOCK_TIMEOUT_S = 1.0
LOCK_STALE_S = 60.0

RED = "\x1b[91m"
ORANGE = "\x1b[38;5;208m"
YELLOW = "\x1b[93m"
BLUE = "\x1b[94m"
GREEN = "\x1b[32m"
RST = "\x1b[0m"


def s(v):
    """``str(v)`` with ``None`` mapped to the empty string."""
    return "" if v is None else str(v)


def round_half_up(x):
    """``floor(x + 0.5)`` — half-away-from-zero rounding."""
    return math.floor(x + 0.5)


def get(data, *keys, default=None):
    """Optional chaining ``data?.a?.b`` with a default for any missing link."""
    cur = data
    for k in keys:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(k)
    return cur


def fmt(n):
    """Humanize a token count; ``''``/``None``/non-numeric become ``--``."""
    if n in ("", None):
        return "--"
    try:
        v = float(n)
    except (TypeError, ValueError):
        return "--"
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f}M"
    if v >= 1_000:
        return f"{round_half_up(v / 1_000)}k"
    if v == int(v):
        return str(int(v))
    return str(v)


def _num_str(v):
    """Render a number without a trailing ``.0``."""
    return str(int(v)) if v == int(v) else str(v)


# Context-usage color limits in tokens: each color covers usage up to its
# limit; usage beyond the last limit is red. DeepSeek models use their own
# limits; the color sequence is the same.
CLAUDE_CONTEXT_TOKEN_LIMITS = (
    (100_000, GREEN),
    (150_000, BLUE),
    (250_000, YELLOW),
    (300_000, ORANGE),
)
DEEPSEEK_CONTEXT_TOKEN_LIMITS = (
    (128_000, GREEN),
    (150_000, BLUE),
    (200_000, YELLOW),
    (350_000, ORANGE),
)


def context_color(tokens, deepseek=False):
    """Usage color by absolute token count; ``None``/unparseable counts as 0.

    ``NaN`` and ``inf`` compare false against every limit, so they render red.
    """
    try:
        n = float(tokens)
    except (TypeError, ValueError):
        n = 0.0
    limits = DEEPSEEK_CONTEXT_TOKEN_LIMITS if deepseek else CLAUDE_CONTEXT_TOKEN_LIMITS
    for limit, clr in limits:
        if n <= limit:
            return clr
    return RED


def bar(used, length, tokens, deepseek=False):
    """Render a ``length``-char context bar; colored by absolute ``tokens``.

    Fill reflects ``used`` percent; green→blue→yellow→orange→red follows the
    token thresholds for the active model family. Usage at or above 90% is red
    regardless of tokens, so a nearly full small window never renders yellow.
    """
    used_int = round_half_up(float(used))
    clr = RED if used_int >= 90 else context_color(tokens, deepseek)
    filled = round_half_up(used_int * length / 100)
    if filled > length:
        filled = length
    return f"[{clr}{'█' * filled}{RST}{'░' * (length - filled)}] {clr}{used_int}%{RST}"


# $ per million tokens: input, output, cache-write (5m tier = 1.25×in),
# cache-read (0.1×in; Fable/Mythos 5.1 = 0.025×in).
# Source: https://platform.claude.com/docs/en/about-claude/pricing
_FABLE5_1 = {"in": 10, "out": 50, "cw": 12.5, "cr": 0.25}
_FABLE5 = {"in": 10, "out": 50, "cw": 12.5, "cr": 1}
_OPUS5 = {"in": 5, "out": 25, "cw": 6.25, "cr": 0.5}
_OPUS4_LEGACY = {"in": 15, "out": 75, "cw": 18.75, "cr": 1.5}  # retired Opus 4 / 4.1
_SONNET5 = {"in": 2, "out": 10, "cw": 2.5, "cr": 0.2}
_SONNET4 = {"in": 3, "out": 15, "cw": 3.75, "cr": 0.3}
_HAIKU4 = {"in": 1, "out": 5, "cw": 1.25, "cr": 0.1}
_HAIKU3 = {"in": 0.8, "out": 4, "cw": 1, "cr": 0.08}


def is_deepseek_peak(ts_ms):
    """DeepSeek peak window: 01:00–04:00 and 06:00–10:00 UTC, Mon–Fri.

    Chinese public holidays are off-peak; they are not modeled here.
    """
    if ts_ms is None:
        ts_ms = time.time() * 1000
    dt = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
    if dt.weekday() >= 5:  # Sat/Sun
        return False
    h = dt.hour + dt.minute / 60 + dt.second / 3600
    return (1 <= h < 4) or (6 <= h < 10)


def _deepseek_rates(ts_ms, pro):
    """DeepSeek $/1M tokens; cache-write billed at cache-miss (input) price."""
    peak = is_deepseek_peak(ts_ms)
    if pro:
        in_, out, cr = (1.32, 3.96, 0.044) if peak else (0.66, 1.98, 0.022)
    else:
        in_, out, cr = (0.3, 1.2, 0.006) if peak else (0.15, 0.6, 0.003)
    return {"in": in_, "out": out, "cw": in_, "cr": cr}


def model_rates(raw_model, ts_ms=None):
    """Per-model $/1M-token rates. ``ts_ms`` selects DeepSeek peak vs off-peak."""
    model = (raw_model or "").lower()
    if not model or model == "<synthetic>":
        return {"in": 0, "out": 0, "cw": 0, "cr": 0}
    if model.startswith(("claude-fable-5.1", "claude-mythos-5.1")):
        return _FABLE5_1
    if model.startswith(("claude-fable-5", "claude-mythos-5")):
        return _FABLE5
    if model.startswith("claude-opus-5"):
        return _OPUS5
    # Retired Opus 4.0/4.1 — bare `claude-opus-4`, `claude-opus-4.1`/`4-1`, or
    # date-suffixed `claude-opus-4-20250514` (`4-2…` = year 20xx). Current
    # 4.5–4.8 use `4-5…`–`4-8…`, so they fall through to _OPUS5 below.
    if model == "claude-opus-4" or model.startswith(
        ("claude-opus-4.1", "claude-opus-4-1", "claude-opus-4-2")
    ):
        return _OPUS4_LEGACY
    if model.startswith("claude-opus-4"):
        return _OPUS5
    if model.startswith("claude-sonnet-5"):
        return _SONNET5
    if model.startswith("claude-sonnet-4"):
        return _SONNET4
    if model.startswith("claude-haiku-4"):
        return _HAIKU4
    if model.startswith("claude-haiku-3"):
        return _HAIKU3
    if model.startswith("deepseek-v4-pro"):
        return _deepseek_rates(ts_ms, pro=True)
    if model.startswith("deepseek"):
        return _deepseek_rates(ts_ms, pro=False)
    return _SONNET4


def _parse_ts_ms(ts):
    """Parse an ISO-8601 timestamp to epoch ms (UTC); ``None`` if unparseable."""
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def line_cost(line, seen):
    """Cost of one JSONL line."""
    if not line.strip():
        return 0.0
    try:
        obj = json.loads(line)
    except (json.JSONDecodeError, TypeError):
        return 0.0
    ts = obj.get("timestamp") or ""
    ts_ms = _parse_ts_ms(ts)
    usage = (obj.get("message") or {}).get("usage") or obj.get("usage")
    if not usage:
        return 0.0
    # same API call logged multiple times with different uuid but same requestId;
    # fall back to message id.
    rid = obj.get("requestId") or (obj.get("message") or {}).get("id") or ""
    if rid:
        if rid in seen:
            return 0.0
        seen.add(rid)
    raw_model = (obj.get("message") or {}).get("model") or obj.get("model") or ""
    r = model_rates(str(raw_model), ts_ms)
    return (
        (usage.get("input_tokens") or 0) * r["in"]
        + (usage.get("output_tokens") or 0) * r["out"]
        + (usage.get("cache_creation_input_tokens") or 0) * r["cw"]
        + (usage.get("cache_read_input_tokens") or 0) * r["cr"]
    ) * 1e-6


def walk_jsonl(directory, seen):
    cost = 0.0
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return cost
    for entry in entries:
        full = entry.path
        if entry.is_dir(follow_symlinks=False):
            cost += walk_jsonl(full, seen)
            continue
        if not entry.name.endswith(".jsonl"):
            continue
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    cost += line_cost(line, seen)
        except OSError:
            pass
    return cost


def find_session_file(directory, session_id):
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return None
    for entry in entries:
        full = entry.path
        if entry.is_dir(follow_symlinks=False):
            found = find_session_file(full, session_id)
            if found:
                return found
        elif entry.name == f"{session_id}.jsonl":
            return full
    return None


def get_session_cost(session_id):
    """Recompute a session's spend from its JSONL log using real per-model rates."""
    file = find_session_file(os.path.join(CONFIG_DIR, "projects"), session_id)
    if not file:
        return 0.0
    cost = 0.0
    seen = set()
    try:
        with open(file, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                cost += line_cost(line, seen)
    except OSError:
        pass
    return cost


_LOCK_TOKEN = f"{os.getpid()}-{time.time_ns()}"


def _scan_cost():
    return walk_jsonl(os.path.join(CONFIG_DIR, "projects"), set())


def _cached_cost():
    """Return the cached total if it is fresh, else ``None``."""
    try:
        st = os.stat(TOTAL_COST_CACHE)
        if time.time() * 1000 - st.st_mtime * 1000 < COST_TTL_MS:
            with open(TOTAL_COST_CACHE, encoding="utf-8") as f:
                cached = json.load(f)
            if isinstance(cached, dict) and isinstance(
                cached.get("cost"), (int, float)
            ):
                return cached["cost"]
    except (OSError, ValueError):
        pass  # cache missing/corrupt — recompute
    return None


def _acquire_lock():
    """Take the exclusive cache writer lock; ``False`` on timeout."""
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
    except OSError:
        return False
    deadline = time.monotonic() + LOCK_TIMEOUT_S
    while True:
        try:
            fd = os.open(CACHE_LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            try:
                os.write(fd, _LOCK_TOKEN.encode())
            finally:
                os.close(fd)
            return True
        except FileExistsError:
            try:
                if time.time() - os.stat(CACHE_LOCK).st_mtime > LOCK_STALE_S:
                    # Rename-based stale-lock reclaim. Two contenders can both
                    # see the stale mtime and both rename (the second moving the
                    # first's fresh lock aside), so both may scan and write. The
                    # cache write itself stays atomic: per-pid tmp + os.replace.
                    stale = f"{CACHE_LOCK}.{_LOCK_TOKEN}.reclaimed"
                    os.rename(CACHE_LOCK, stale)
                    with contextlib.suppress(OSError):
                        os.unlink(stale)
                    continue
            except OSError:
                pass  # lock vanished or was reclaimed — retry
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        except OSError:
            return False


def _release_lock():
    """Remove the lock file only if this process still owns it and no other
    process reclaimed or replaced it in the meantime."""
    try:
        fd = os.open(CACHE_LOCK, os.O_RDONLY)
    except OSError:
        return
    try:
        with os.fdopen(fd, encoding="utf-8") as f:
            if f.read() != _LOCK_TOKEN:
                return
            ino = os.fstat(f.fileno()).st_ino
        if os.stat(CACHE_LOCK).st_ino != ino:
            return
        os.unlink(CACHE_LOCK)
    except OSError:
        pass


def _write_cache(cost):
    tmp = f"{TOTAL_COST_CACHE}.{os.getpid()}.tmp"
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"cost": cost}, f)
        os.replace(tmp, TOTAL_COST_CACHE)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(tmp)  # best-effort


def get_cost():
    """Total spend across ``<CONFIG_DIR>/projects/**/*.jsonl``, cached 2 min.

    Cache hits never lock. A miss takes ``CACHE_LOCK`` so concurrent Claude Code
    sessions serialize the scan+write; after acquiring, the cache is re-checked
    in case a sibling just refreshed it. Waiting is bounded by
    ``LOCK_TIMEOUT_S``. If the lock cannot be taken — including when a crashed
    writer left a lock younger than ``LOCK_STALE_S`` — the scan still runs
    read-only and the result is returned without caching, so a crashed holder
    costs one stalled lock wait plus a full scan per invocation until the stale
    lock is reclaimed.
    """
    cached = _cached_cost()
    if cached is not None:
        return cached
    if _acquire_lock():
        try:
            cached = _cached_cost()
            if cached is not None:
                return cached
            cost = _scan_cost()
            _write_cache(cost)
            return cost
        finally:
            _release_lock()
    return _scan_cost()
