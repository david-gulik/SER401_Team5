"""Prints the Software Quality Plan numbers measured by the tests in this folder.

A test hands its result line to the ``quality_metrics`` fixture. The lines are
printed in their own section at the end of the run, so they can be copied into
the Software Quality Report from a local run or from the CI log.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

_LINES = pytest.StashKey[list[str]]()


@pytest.fixture(scope="session")
def quality_metrics(request: pytest.FixtureRequest) -> Callable[[str], None]:
    """Call with one line of text to add it to the metrics section.

    Session scoped so a fixture that adds up results over a whole module can use it.
    """
    return request.config.stash.setdefault(_LINES, []).append


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:  # noqa: ANN001
    lines = config.stash.get(_LINES, [])
    if not lines:
        return
    terminalreporter.section("Software Quality Plan metrics")
    for line in lines:
        terminalreporter.write_line(line)
