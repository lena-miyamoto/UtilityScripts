"""Smoke tests for the .claude/scripts CLI stack.

Give the ``uv run test`` entry point (and the pre-commit pytest hook)
something to collect, and assert the modules load and wire together.
"""

import importlib
import sys
import types

import entrypoints
import pytest
import utils


@pytest.mark.parametrize(
    "name",
    ["lint_md", "lint", "format", "test", "statusline", "csv_tool"],
)
def test_entry_point_callables(name):
    assert callable(getattr(entrypoints, name))


@pytest.mark.parametrize("name", ["run_cli", "atomic_write", "lint_source_md"])
def test_utils_callables(name):
    assert callable(getattr(utils, name))


def test_import_from_wires_plugin_dir(monkeypatch):
    # The root pytest `pythonpath` already exposes every plugin source dir, so
    # strip the statusline dir first. Deleting the `sys.path.insert` in
    # `entrypoints._import_from` makes this test fail.
    target = "plugins/statusline/statusline"
    monkeypatch.setattr(sys, "path", [p for p in sys.path if target not in p])
    monkeypatch.delitem(sys.modules, "statusline", raising=False)

    entrypoints._import_from(target)

    assert any(target in p for p in sys.path)
    assert importlib.import_module("statusline") is not None


@pytest.mark.parametrize(
    ("entry_name", "target", "module_name"),
    [
        ("statusline", "plugins/statusline/statusline", "statusline"),
        ("csv_tool", "plugins/dev-utils/skills/csv-tool/scripts", "csvtool"),
    ],
)
def test_entry_point_wires_plugin_dir_and_calls_main(entry_name, target, module_name, monkeypatch):
    # The root pytest `pythonpath` exposes every plugin source dir, which would
    # mask a deleted `_import_from` call. Strip it first, drop any cached module,
    # and install a sentinel so `from <module> import main` returns the fake.
    monkeypatch.setattr(sys, "path", [p for p in sys.path if target not in p])
    monkeypatch.delitem(sys.modules, module_name, raising=False)

    calls = []
    fake = types.ModuleType(module_name)
    fake.main = lambda: calls.append(module_name) or 0
    monkeypatch.setitem(sys.modules, module_name, fake)

    assert getattr(entrypoints, entry_name)() == 0
    assert any(target in p for p in sys.path)
    assert calls == [module_name]
