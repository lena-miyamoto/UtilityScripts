"""pytest suite for the statusline.

Imports the real ``statusline`` and ``shared`` modules — no re-pasted copies.
Cost functions are monkeypatched in ``render`` tests so no filesystem scan runs.
"""

import importlib.util
import json
import os
import pathlib
import shlex
import time
from datetime import UTC, datetime

import pytest
import shared
import statusline

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
STATUSLINE_DIR = REPO_ROOT / "plugins" / "statusline" / "statusline"


def _load_installer():
    """Import ``install-statusline.py`` (hyphenated filename, not importable by name)."""
    spec = importlib.util.spec_from_file_location(
        "install_statusline",
        STATUSLINE_DIR / "install-statusline.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


install = _load_installer()

# Deterministic peak/off-peak instants: 2026-09-15 is a Tuesday (UTC).
OFFPEAK_MS = int(datetime(2026, 9, 15, 12, 0, tzinfo=UTC).timestamp() * 1000)
PEAK_MS = int(datetime(2026, 9, 15, 2, 0, tzinfo=UTC).timestamp() * 1000)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def render(data, session_cost=0.0, total_cost=1.23, budget=None, monkeypatch=None):
    """Render ``data`` with cost functions stubbed to fixed values."""
    if monkeypatch is not None:
        if budget is None:
            monkeypatch.delenv("CLAUDE_CODE_TOTAL_BUDGET", raising=False)
        else:
            monkeypatch.setenv("CLAUDE_CODE_TOTAL_BUDGET", str(budget))
        monkeypatch.setattr(statusline, "get_session_cost", lambda sid: session_cost)
        monkeypatch.setattr(statusline, "get_cost", lambda: total_cost)
    return statusline.render(data)


# ---------------------------------------------------------------------------
# fmt / round_half_up / _num_str
# ---------------------------------------------------------------------------


def test_fmt():
    assert shared.fmt("") == "--"
    assert shared.fmt(None) == "--"
    assert shared.fmt("abc") == "--"
    assert shared.fmt(999) == "999"
    assert shared.fmt(1000) == "1k"
    assert shared.fmt(1500) == "2k"
    assert shared.fmt(120_000) == "120k"
    assert shared.fmt(1_000_000) == "1.0M"
    assert shared.fmt(1_500_000) == "1.5M"


def test_round_half_up():
    assert shared.round_half_up(0.5) == 1
    assert shared.round_half_up(1.4) == 1
    assert shared.round_half_up(2.5) == 3


def test_num_str():
    assert shared._num_str(200.0) == "200"
    assert shared._num_str(200.5) == "200.5"


def test_context_color_token_thresholds():
    assert shared.context_color(0) == shared.GREEN
    assert shared.context_color(100_000) == shared.GREEN
    assert shared.context_color(100_001) == shared.BLUE
    assert shared.context_color(150_000) == shared.BLUE
    assert shared.context_color(150_001) == shared.YELLOW
    assert shared.context_color(250_000) == shared.YELLOW
    assert shared.context_color(250_001) == shared.ORANGE
    assert shared.context_color(300_000) == shared.ORANGE
    assert shared.context_color(300_001) == shared.RED
    assert shared.context_color(None) == shared.GREEN


def test_context_color_deepseek_token_thresholds():
    assert shared.context_color(0, deepseek=True) == shared.GREEN
    assert shared.context_color(128_000, deepseek=True) == shared.GREEN
    assert shared.context_color(128_001, deepseek=True) == shared.BLUE
    assert shared.context_color(150_000, deepseek=True) == shared.BLUE
    assert shared.context_color(150_001, deepseek=True) == shared.YELLOW
    assert shared.context_color(200_000, deepseek=True) == shared.YELLOW
    assert shared.context_color(200_001, deepseek=True) == shared.ORANGE
    assert shared.context_color(350_000, deepseek=True) == shared.ORANGE
    assert shared.context_color(350_001, deepseek=True) == shared.RED
    assert shared.context_color(None, deepseek=True) == shared.GREEN


def test_context_color_thresholds_differ_by_model_family():
    assert shared.context_color(110_000) == shared.BLUE
    assert shared.context_color(110_000, deepseek=True) == shared.GREEN
    assert shared.context_color(220_000) == shared.YELLOW
    assert shared.context_color(220_000, deepseek=True) == shared.ORANGE


def test_bar_colors_by_tokens_not_percent():
    # 25% used but 320k tokens: red, with the fill still at a quarter.
    out = shared.bar(25, 16, 320_000)
    assert shared.RED in out
    assert out.count("█") == 4
    assert "25%" in out


# ---------------------------------------------------------------------------
# model_rates
# ---------------------------------------------------------------------------


def test_model_rates_synthetic_and_unknown():
    assert shared.model_rates("")["in"] == 0
    assert shared.model_rates("<synthetic>")["in"] == 0
    assert shared.model_rates("gpt-whatever")["in"] == 3  # SONNET4 fallback


def test_model_rates_known():
    assert shared.model_rates("claude-sonnet-4") == {
        "in": 3,
        "out": 15,
        "cw": 3.75,
        "cr": 0.3,
    }
    assert shared.model_rates("claude-haiku-4")["out"] == 5
    assert shared.model_rates("claude-sonnet-5")["in"] == 2
    assert shared.model_rates("claude-opus-5")["in"] == 5
    assert shared.model_rates("claude-fable-5")["cr"] == 1
    assert shared.model_rates("claude-fable-5.1")["cr"] == 0.25
    assert shared.model_rates("claude-opus-4")["in"] == 15  # retired
    assert shared.model_rates("claude-opus-4-20250514")["in"] == 15  # retired, date-suffixed


def test_deepseek_peak_offpeak():
    assert shared.model_rates("deepseek-v4-pro", OFFPEAK_MS) == {
        "in": 0.66,
        "out": 1.98,
        "cw": 0.66,
        "cr": 0.022,
    }
    assert shared.model_rates("deepseek-v4-pro", PEAK_MS) == {
        "in": 1.32,
        "out": 3.96,
        "cw": 1.32,
        "cr": 0.044,
    }
    assert shared.model_rates("deepseek-flash", OFFPEAK_MS) == {
        "in": 0.15,
        "out": 0.6,
        "cw": 0.15,
        "cr": 0.003,
    }
    assert shared.model_rates("deepseek-flash", PEAK_MS) == {
        "in": 0.3,
        "out": 1.2,
        "cw": 0.3,
        "cr": 0.006,
    }


def test_deepseek_legacy_aliases():
    # legacy aliases resolve to v4-flash rates
    assert shared.model_rates("deepseek-chat", OFFPEAK_MS) == shared.model_rates(
        "deepseek-flash", OFFPEAK_MS
    )
    assert shared.model_rates("deepseek-reasoner", OFFPEAK_MS) == shared.model_rates(
        "deepseek-flash", OFFPEAK_MS
    )


def test_model_rates_case_insensitive():
    assert shared.model_rates("Claude-Opus-5")["in"] == 5


# ---------------------------------------------------------------------------
# is_deepseek_peak
# ---------------------------------------------------------------------------


def _peak_at(hour, weekday):
    """Peak/off-peak at ``hour`` UTC on ``weekday`` (Mon=0) of a fixed week."""
    # 2026-09-14 is a Monday.
    day = 14 + weekday
    ts = int(datetime(2026, 9, day, hour, 0, tzinfo=UTC).timestamp() * 1000)
    return shared.is_deepseek_peak(ts)


def test_is_deepseek_peak():
    # Weekday windows: 01:00–04:00 and 06:00–10:00 UTC.
    assert _peak_at(2, 0) is True  # Mon 02:00
    assert _peak_at(8, 0) is True  # Mon 08:00
    assert _peak_at(12, 0) is False  # Mon 12:00
    assert _peak_at(4, 0) is False  # boundary, not < 4
    assert _peak_at(10, 0) is False  # boundary, not < 10
    # Weekend is always off-peak.
    assert _peak_at(2, 5) is False  # Sat 02:00
    assert _peak_at(8, 6) is False  # Sun 08:00


# ---------------------------------------------------------------------------
# line_cost
# ---------------------------------------------------------------------------


def _line(model="claude-sonnet-4", usage=None, rid="abc", ts="2026-09-18T00:00:00Z"):
    return json.dumps(
        {
            "timestamp": ts,
            "requestId": rid,
            "message": {"model": model, "usage": usage or {}},
        }
    )


def test_line_cost_arithmetic():
    line = _line(usage={"input_tokens": 1000, "output_tokens": 100})
    # (1000*3 + 100*15) / 1e6 = 0.0045
    assert abs(shared.line_cost(line, set()) - 0.0045) < 1e-12


def test_line_cost_cache_tokens():
    line = _line(
        usage={
            "input_tokens": 0,
            "cache_creation_input_tokens": 1000,
            "cache_read_input_tokens": 2000,
        }
    )
    # (1000*3.75 + 2000*0.3) / 1e6 = 0.00435
    assert abs(shared.line_cost(line, set()) - 0.00435) < 1e-12


def test_line_cost_counts_all_months():
    line = _line(usage={"input_tokens": 1000}, ts="2020-01-01T00:00:00Z")
    assert shared.line_cost(line, set()) > 0.0


def test_line_cost_request_id_dedup():
    line = _line(usage={"input_tokens": 1000})
    seen = set()
    assert shared.line_cost(line, seen) > 0.0
    assert shared.line_cost(line, seen) == 0.0


def test_line_cost_malformed():
    assert shared.line_cost("not json", set()) == 0.0
    assert shared.line_cost("", set()) == 0.0


# ---------------------------------------------------------------------------
# get_cost — CONFIG_DIR cache + writer lock
# ---------------------------------------------------------------------------


def _patch_cache(monkeypatch, tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    cache = config / "all-time-cost.json"
    monkeypatch.setattr(shared, "CONFIG_DIR", str(config))
    monkeypatch.setattr(shared, "TOTAL_COST_CACHE", str(cache))
    monkeypatch.setattr(shared, "CACHE_LOCK", str(cache) + ".lock")
    monkeypatch.setattr(shared, "LOCK_TIMEOUT_S", 0.2)
    return config, cache


def test_get_cost_writes_cache_in_config_dir(monkeypatch, tmp_path):
    _, cache = _patch_cache(monkeypatch, tmp_path)
    assert shared.get_cost() == 0.0
    assert cache.read_text(encoding="utf-8") == json.dumps({"cost": 0.0})
    assert not pathlib.Path(f"{cache}.lock").exists()  # lock released


def test_get_cost_uses_fresh_cache(monkeypatch, tmp_path):
    _, cache = _patch_cache(monkeypatch, tmp_path)
    cache.write_text(json.dumps({"cost": 5.5}), encoding="utf-8")
    monkeypatch.setattr(shared, "walk_jsonl", lambda *a, **k: pytest.fail("scanned on fresh cache"))
    monkeypatch.setattr(shared, "_acquire_lock", lambda: pytest.fail("locked on cache hit"))
    assert shared.get_cost() == 5.5


def test_get_cost_skips_write_when_locked(monkeypatch, tmp_path):
    _, cache = _patch_cache(monkeypatch, tmp_path)
    lock = pathlib.Path(f"{cache}.lock")
    lock.write_text("another-process", encoding="utf-8")
    assert shared.get_cost() == 0.0  # still answers without the lock
    assert not cache.exists()  # but never writes alongside the lock holder
    assert lock.exists()  # and never breaks another owner's lock


def test_get_cost_reclaims_stale_lock(monkeypatch, tmp_path):
    _, cache = _patch_cache(monkeypatch, tmp_path)
    lock = pathlib.Path(f"{cache}.lock")
    lock.write_text("dead-process", encoding="utf-8")
    old = time.time() - shared.LOCK_STALE_S - 1
    os.utime(lock, (old, old))
    assert shared.get_cost() == 0.0
    assert cache.exists()
    assert not lock.exists()


def _write_jsonl_fixture(config):
    """Write one 2020-dated line worth exactly $0.0045 (Sonnet 4 rates)."""
    project = config / "projects" / "p"
    project.mkdir(parents=True)
    line = json.dumps(
        {
            "timestamp": "2020-01-01T00:00:00Z",
            "requestId": "r1",
            "message": {
                "model": "claude-sonnet-4",
                "usage": {"input_tokens": 1000, "output_tokens": 100},
            },
        }
    )
    (project / "h.jsonl").write_text(line + "\n", encoding="utf-8")


def test_get_cost_scans_jsonl_and_writes_cache(monkeypatch, tmp_path):
    config, cache = _patch_cache(monkeypatch, tmp_path)
    _write_jsonl_fixture(config)
    assert shared.get_cost() == pytest.approx(0.0045)
    assert json.loads(cache.read_text(encoding="utf-8")) == {"cost": pytest.approx(0.0045)}


def test_get_cost_recomputes_expired_cache(monkeypatch, tmp_path):
    config, cache = _patch_cache(monkeypatch, tmp_path)
    _write_jsonl_fixture(config)
    cache.write_text(json.dumps({"cost": 5.5}), encoding="utf-8")
    old = time.time() - shared.COST_TTL_MS / 1000 - 1
    os.utime(cache, (old, old))
    assert shared.get_cost() == pytest.approx(0.0045)


def test_release_lock_keeps_foreign_lock(monkeypatch, tmp_path):
    _, cache = _patch_cache(monkeypatch, tmp_path)
    lock = pathlib.Path(f"{cache}.lock")
    assert shared._acquire_lock() is True
    lock.write_text("foreign-process", encoding="utf-8")
    shared._release_lock()
    assert lock.exists()


def test_get_cost_rechecks_cache_after_lock(monkeypatch, tmp_path):
    _, cache = _patch_cache(monkeypatch, tmp_path)

    def acquire_with_fresh_cache():
        cache.write_text(json.dumps({"cost": 9.9}), encoding="utf-8")
        return True

    monkeypatch.setattr(shared, "_acquire_lock", acquire_with_fresh_cache)
    monkeypatch.setattr(shared, "walk_jsonl", lambda *a, **k: pytest.fail("scanned after lock"))
    assert shared.get_cost() == 9.9


# ---------------------------------------------------------------------------
# render
# ---------------------------------------------------------------------------


def _data(**overrides):
    base = {
        "model": {"display_name": "Opus 5", "id": "claude-opus-5"},
        "context_window": {
            "used_percentage": 42,
            "total_input_tokens": 80_000,
            "context_window_size": 200_000,
            "current_usage": {"cache_read_input_tokens": 5_000},
        },
        "session_id": "sess123",
        "cost": {"total_cost_usd": 0.05},
    }
    base.update(overrides)
    return base


def test_render_model_and_context(monkeypatch):
    out = render(_data(), monkeypatch=monkeypatch)
    assert out.startswith("Opus 5  [")
    assert "42%" in out
    assert "80k/200k" in out
    assert "♻️ 5k" in out
    assert "💳 $0.05 | $1.23" in out
    assert "/ $" not in out
    assert f"[{shared.GREEN}" in out  # 80k tokens


def test_render_bar_color_uses_total_input_tokens(monkeypatch):
    # 10% of the window (→ 64k via the fallback) but 320k tokens: red, not the
    # percentage's color.
    out = render(
        _data(
            context_window={
                "used_percentage": 10,
                "total_input_tokens": 320_000,
                "context_window_size": 640_000,
                "current_usage": {},
            }
        ),
        monkeypatch=monkeypatch,
    )
    assert f"[{shared.RED}" in out


def test_render_bar_color_falls_back_to_percent(monkeypatch):
    # No total_input_tokens: 50% of 640k still means 320k tokens.
    out = render(
        _data(
            context_window={
                "used_percentage": 50,
                "context_window_size": 640_000,
            }
        ),
        monkeypatch=monkeypatch,
    )
    assert f"[{shared.RED}" in out


def test_render_deepseek_bar_uses_deepseek_thresholds(monkeypatch):
    # 110k tokens: green under DeepSeek limits.
    out = render(
        _data(
            model={"display_name": "deepseek-flash", "id": "deepseek-flash"},
            context_window={
                "used_percentage": 27,
                "total_input_tokens": 110_000,
                "context_window_size": 400_000,
                "current_usage": {},
            },
        ),
        monkeypatch=monkeypatch,
    )
    assert f"[{shared.GREEN}" in out


def test_render_claude_bar_uses_claude_thresholds(monkeypatch):
    # The same 110k tokens is blue under Claude limits.
    out = render(
        _data(
            context_window={
                "used_percentage": 27,
                "total_input_tokens": 110_000,
                "context_window_size": 400_000,
                "current_usage": {},
            },
        ),
        monkeypatch=monkeypatch,
    )
    assert f"[{shared.BLUE}" in out


def test_render_empty_context(monkeypatch):
    out = render(_data(context_window={}), monkeypatch=monkeypatch)
    assert "[░░░░░░░░░░░░░░░] --%  --/--" in out


def test_render_modifiers(monkeypatch):
    out = render(
        _data(
            agent={"name": "explorer"},
            effort={"level": "high"},
            thinking={"enabled": True},
        ),
        monkeypatch=monkeypatch,
    )
    assert out.startswith("Opus 5 [explorer] ⚡high 🧠")


def test_render_worktree_and_vim(monkeypatch):
    out = render(
        _data(
            workspace={"git_worktree": "wt-main", "current_dir": None},
            vim={"mode": "NORMAL"},
        ),
        monkeypatch=monkeypatch,
    )
    assert "⑂ wt-main" in out
    assert "[NORMAL]" in out


def test_render_rate_limits(monkeypatch):
    out = render(
        _data(
            rate_limits={
                "five_hour": {"used_percentage": 75},
                "one_minute": {"used_percentage": 95},
            }
        ),
        monkeypatch=monkeypatch,
    )
    assert "⏰ 75%" in out
    assert "⏱ 95%" in out


def test_render_rate_limits_below_threshold(monkeypatch):
    out = render(
        _data(
            rate_limits={
                "five_hour": {"used_percentage": 60},
                "one_minute": {"used_percentage": 80},
            }
        ),
        monkeypatch=monkeypatch,
    )
    assert "⏰" not in out
    assert "⏱" not in out


def test_render_deepseek_ceiling(monkeypatch):
    monkeypatch.setattr(
        statusline,
        "model_rates",
        lambda model, ts_ms=None: {"in": 0.66, "out": 1.98, "cw": 0.66, "cr": 0.022},
    )
    out = render(
        _data(model={"display_name": "deepseek-v4-pro", "id": "deepseek-v4-pro"}),
        session_cost=0.5,
        monkeypatch=monkeypatch,
    )
    # ctx 200k * 0.66 + 50000 * 1.98 = 231000 / 1e6 = $0.231 ceiling
    assert "⇧$0.23" in out
    assert "$0.50" in out


def test_render_budget_left_pct(monkeypatch):
    out = render(_data(), total_cost=40.0, budget="100", monkeypatch=monkeypatch)
    # (100 - 40) / 100 = 60% left
    assert "$40.00 / $100" in out
    assert "60%" in out


def test_render_budget_float(monkeypatch):
    out = render(_data(), total_cost=40.0, budget="100.5", monkeypatch=monkeypatch)
    assert "$40.00 / $100.5" in out


def test_render_budget_unset_hidden(monkeypatch):
    out = render(_data(), total_cost=40.0, monkeypatch=monkeypatch)
    assert "💳 $0.05 | $40.00" in out
    assert "/ $" not in out


def test_render_budget_non_numeric_hidden(monkeypatch):
    out = render(_data(), total_cost=40.0, budget="abc", monkeypatch=monkeypatch)
    assert "💳 $0.05 | $40.00" in out
    assert "/ $" not in out


def test_render_budget_non_positive_hidden(monkeypatch):
    for raw in ("0", "-5"):
        out = render(_data(), total_cost=40.0, budget=raw, monkeypatch=monkeypatch)
        assert "💳 $0.05 | $40.00" in out
        assert "/ $" not in out


def test_render_deepseek_with_budget(monkeypatch):
    monkeypatch.setattr(
        statusline,
        "model_rates",
        lambda model, ts_ms=None: {"in": 0.66, "out": 1.98, "cw": 0.66, "cr": 0.022},
    )
    out = render(
        _data(model={"display_name": "deepseek-v4-pro", "id": "deepseek-v4-pro"}),
        session_cost=0.5,
        total_cost=1.23,
        budget="100",
        monkeypatch=monkeypatch,
    )
    assert "$1.23 / $100" in out
    assert "⇧$0.23" in out


def test_render_missing_model(monkeypatch):
    out = render({}, monkeypatch=monkeypatch)
    assert out.startswith("unknown  ")


# ---------------------------------------------------------------------------
# install-statusline
# ---------------------------------------------------------------------------


def test_main_removes_stale_subagent_statusline(monkeypatch, tmp_path):
    install_dir = tmp_path / "dir with space"
    install_dir.mkdir()
    install_script = install_dir / "install-statusline.py"
    install_script.write_text("", encoding="utf-8")
    statusline_script = install_dir / "statusline.py"
    statusline_script.write_text("", encoding="utf-8")
    monkeypatch.setattr(install, "__file__", str(install_script))

    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps(
            {
                "subagentStatusLine": {
                    "type": "command",
                    "command": "uv run --no-sync --project /x subagent-statusline",
                },
                "env": {"STATUSLINE_TEST": "1"},
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(install, "SETTINGS", settings_path)

    assert install.main() == 0

    result = json.loads(settings_path.read_text(encoding="utf-8"))
    assert "subagentStatusLine" not in result
    assert result["env"] == {"STATUSLINE_TEST": "1"}
    script = shlex.quote(str(statusline_script.resolve()))
    assert result["statusLine"]["command"] == f"uv run --no-project --python 3.13 {script}"


def test_main_rejects_missing_statusline_script(monkeypatch, tmp_path):
    # Without statusline.py beside it the installer must refuse before touching
    # settings. Deleting the `return 1` guard makes `main` return 0 and write
    # the settings file.
    fake = tmp_path / "install-statusline.py"
    fake.write_text("", encoding="utf-8")
    monkeypatch.setattr(install, "__file__", str(fake))
    settings_path = tmp_path / "settings.json"
    monkeypatch.setattr(install, "SETTINGS", settings_path)

    assert install.main() == 1
    assert not settings_path.exists()
