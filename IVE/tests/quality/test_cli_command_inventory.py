"""Every download on the Download page has a CLI command.

The operations and their commands are listed in ``download_operations``. Each
command must exist in the CLI parser and take ``--workspace``,
``--course-folder`` and ``--overwrite``, so the CLI can put a download in the
same course folder the page would. The target is a CLI command coverage of
100%.
"""

from __future__ import annotations

import argparse

import pytest

from GAVEL.cli import main as cli_main
from GAVEL.pages.download.viewmodel import DownloadViewModel
from tests.quality.download_operations import OPERATIONS, Command

WORKSPACE = "some/workspace"
COURSE_FOLDER = "ser222_25sc_12345"


def parse(command: Command) -> argparse.Namespace | None:
    """What the CLI makes of ``command`` with the workspace options added, or None if it refuses."""
    arguments = [
        *command,
        "--workspace",
        WORKSPACE,
        "--course-folder",
        COURSE_FOLDER,
        "--overwrite",
    ]
    try:
        return cli_main._build_parser().parse_args(arguments)
    except SystemExit:
        return None


def takes_workspace_options(command: Command) -> bool:
    """Whether ``command`` is a CLI command that reads all three workspace options."""
    args = parse(command)
    return (
        args is not None
        and callable(getattr(args, "handler", None))
        and getattr(args, "workspace", None) == WORKSPACE
        and getattr(args, "course_folder", None) == COURSE_FOLDER
        and getattr(args, "overwrite", None) is True
    )


def page_downloads() -> set[str]:
    """The download actions the Download page offers: the view model's ``download_*`` methods."""
    return {
        name
        for name, member in vars(DownloadViewModel).items()
        if name.startswith("download_") and callable(member)
    }


def test_every_download_on_the_page_is_in_the_operations_table() -> None:
    listed = {operation.view_model_method for operation in OPERATIONS}

    assert page_downloads() == listed, (
        "The Download page and tests/quality/download_operations.py list different downloads. "
        "A new download needs a CLI command and a row in OPERATIONS."
    )


def test_every_download_operation_has_a_cli_command(
    quality_metrics, capsys: pytest.CaptureFixture[str]
) -> None:
    covered = [
        operation.name
        for operation in OPERATIONS
        if operation.cli_commands
        and all(takes_workspace_options(command) for command in operation.cli_commands)
    ]
    quality_metrics(
        f"CLI command coverage: {len(covered)} of {len(OPERATIONS)} download operations have "
        "a CLI command that takes --workspace, --course-folder and --overwrite "
        f"({100.0 * len(covered) / len(OPERATIONS):.1f}%)"
    )

    not_covered = [operation.name for operation in OPERATIONS if operation.name not in covered]
    assert not not_covered, f"no usable CLI command for: {', '.join(not_covered)}"


@pytest.mark.parametrize(
    "operation",
    [operation for operation in OPERATIONS if len(operation.cli_commands) == 1],
    ids=lambda operation: operation.name,
)
def test_overwrite_is_off_unless_asked_for(operation) -> None:  # noqa: ANN001
    (command,) = operation.cli_commands

    args = cli_main._build_parser().parse_args(list(command))

    assert args.overwrite is False


class TestTheCheckItself:
    """``takes_workspace_options`` turns down anything that is not a full download command."""

    def test_a_command_that_does_not_exist(self) -> None:
        assert not takes_workspace_options(("roster", "upload"))

    def test_a_command_without_the_workspace_options(self) -> None:
        # A real command, but not a download: it takes none of the three options.
        assert parse(("asu-login", "forget")) is None
        assert not takes_workspace_options(("asu-login", "forget"))

    def test_a_download_command_missing_a_required_argument(self) -> None:
        assert not takes_workspace_options(("rubric", "download", "--course-id", "1"))
