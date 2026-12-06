"""Smoke tests for the .claude/scripts CLI stack.

Give the ``uv run test`` entry point (and the pre-commit pytest hook)
something to collect, and assert that the entry-point callables exist.
"""

import entrypoints
import pytest
import utils


@pytest.mark.parametrize(
    "name",
    ["lint_md", "lint", "format", "test"],
)
def test_entry_point_callables(name):
    assert callable(getattr(entrypoints, name))


@pytest.mark.parametrize("name", ["run_cli", "atomic_write", "lint_source_md"])
def test_utils_callables(name):
    assert callable(getattr(utils, name))
