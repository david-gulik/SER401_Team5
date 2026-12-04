"""Every download logs what it saved and why it failed.

Each download operation runs from the Download page and from the CLI against
the fake course in ``download_fakes``: once with working services, and once
for each kind of error a failed request raises. A front end covers an
operation when the working run logs the outcome of the download and each
failed run logs a warning or an error that carries the reason. Download All
is seven downloads, and each of the seven has to pass. The target is a
download logging coverage of 100%.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from GAVEL.app.usecases.canvas_download_course import DownloadCourseDataUseCase
from GAVEL.cli import main as cli_main
from GAVEL.cli.commands import gradescope_download
from GAVEL.pages.download import viewmodel as download_viewmodel
from GAVEL.pages.download.viewmodel import DownloadViewModel
from GAVEL.services.logger import AppLogger
from tests.pages.download.test_viewmodel_roster import wait_for_workers
from tests.quality.download_fakes import (
    COURSE,
    CourseCanvasClient,
    FakeGradescope,
    course_roster_client,
    gradescope_use_case,
)
from tests.quality.download_operations import OPERATIONS, Command, Operation
from tests.quality.test_gui_cli_download_equivalence import Services

FAILURE = "simulated service failure"
# The real clients raise their own RuntimeError, and requests raises HTTPError
# for a failed response.
SERVICE_ERRORS = (RuntimeError, requests.HTTPError)
# A record that says what was saved or filed, or gives a batch's final counts.
OUTCOME = re.compile(r"saved to|Filed submissions|done:")
DOWNLOAD_ALL_STEP = re.compile(r"Download All Step \d+ of \d+: (.+)")

# The records of one download, under the name the failure message gives it.
Logged = dict[str, list[logging.LogRecord]]


@pytest.fixture
def new_services(monkeypatch: pytest.MonkeyPatch) -> Callable[[], Services]:
    """Makes a fresh set of fake services, so one run's broken services do not reach the next."""

    def build() -> Services:
        services = Services(CourseCanvasClient(), course_roster_client(), FakeGradescope())
        # Each front end builds the Gradescope use case itself, so hand both the fake scraper.
        for module in (download_viewmodel, gradescope_download):
            monkeypatch.setattr(
                module,
                "DownloadGradescopeSubmissionsUseCase",
                gradescope_use_case(services.gradescope),
            )
        return services

    return build


@pytest.fixture(scope="module")
def coverage(quality_metrics) -> Iterator[dict[tuple[str, str], bool]]:
    """Whether each front end covered each operation, reported as one rate at the end."""
    covered: dict[tuple[str, str], bool] = {}
    yield covered
    if covered:
        count = sum(covered.values())
        quality_metrics(
            f"Download logging coverage: {count} of {len(covered)} download operations logged "
            f"the outcome of a download and the reason for a failed one "
            f"({100.0 * count / len(covered):.1f}%)"
        )


def break_services(services: Services, error: type[Exception]) -> None:
    """Every request that brings a file back now raises ``error``."""

    def fail(*args, **kwargs):  # noqa: ANN002, ANN003
        raise error(FAILURE)

    for name in (
        "fetch_gradebook_csv",
        "fetch_quiz_student_analysis",
        "fetch_rubric_assessments",
        "list_assignment_submissions",
    ):
        setattr(services.canvas, name, fail)
    services.roster.fetch_roster = fail
    services.gradescope.download_all_assignments = fail


def logs_outcome(records: list[logging.LogRecord]) -> bool:
    return any(OUTCOME.search(record.getMessage()) for record in records)


def logs_failure(records: list[logging.LogRecord]) -> bool:
    return any(
        record.levelno >= logging.WARNING and FAILURE in record.getMessage() for record in records
    )


def by_step(records: list[logging.LogRecord]) -> Logged:
    """The page's Download All records, split at the record that announces each step."""
    steps: Logged = {}
    current: list[logging.LogRecord] | None = None
    for record in records:
        announced = DOWNLOAD_ALL_STEP.match(record.getMessage())
        if announced:
            current = steps.setdefault(announced.group(1), [])
        elif current is not None:
            current.append(record)
    return steps


def download_from_the_page(
    qapp,
    caplog: pytest.LogCaptureFixture,
    services: Services,
    workspace_root: Path,
    operation: Operation,
    error: type[Exception] | None,
) -> Logged:
    """Press ``operation``'s button on the Download page and return what the download logged."""
    vm = DownloadViewModel(
        roster_client=services.roster,
        canvas_client=services.canvas,
        default_output_dir=workspace_root,
        logger=AppLogger("test"),
        roster_configured=True,
    )
    vm.load_courses()
    wait_for_workers(qapp)
    vm.set_course_id(str(COURSE.id))
    vm.load_course_lists(str(COURSE.id))
    wait_for_workers(qapp)
    operation.select(vm)

    # The services fail only once the page is ready, so only the download meets the failure.
    if error is not None:
        break_services(services, error)
    caplog.clear()
    getattr(vm, operation.view_model_method)()
    wait_for_workers(qapp)

    records = list(caplog.records)
    if operation.view_model_method != "download_all":
        return {operation.name: records}
    steps = by_step(records)
    assert len(steps) == len(operation.cli_commands), f"Download All ran {list(steps)}"
    return steps


def download_from_the_cli(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    services: Services,
    workspace_root: Path,
    operation: Operation,
    error: type[Exception] | None,
) -> Logged:
    """Run ``operation``'s commands through the CLI entry point and return what they logged."""
    context = SimpleNamespace(
        services=SimpleNamespace(
            canvas_client=services.canvas,
            roster_client=services.roster,
            download_course_data_uc=DownloadCourseDataUseCase(services.canvas),
            asu_browser=None,
        ),
        logger=AppLogger("test"),
    )
    monkeypatch.setattr(cli_main, "_build_app_context", lambda: context)
    if error is not None:
        break_services(services, error)

    def run(command: Command) -> list[logging.LogRecord]:
        caplog.clear()
        cli_main.main([*command, "--workspace", str(workspace_root)])
        return list(caplog.records)

    if operation.view_model_method == "download_all":
        # One command for each step of the page's Download All.
        return {" ".join(command[:2]): run(command) for command in operation.cli_commands}
    return {
        operation.name: [record for command in operation.cli_commands for record in run(command)]
    }


def messages(records: list[logging.LogRecord]) -> str:
    return (
        "\n".join(f"  {record.levelname} {record.getMessage()}" for record in records) or "  (none)"
    )


@pytest.mark.parametrize("front_end", ["page", "CLI"])
@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda operation: operation.name)
def test_download_logs_its_outcome_and_its_failures(
    operation: Operation,
    front_end: str,
    qapp,
    caplog: pytest.LogCaptureFixture,
    new_services: Callable[[], Services],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    coverage: dict[tuple[str, str], bool],
) -> None:
    # The app logs at INFO; pytest would otherwise keep warnings and errors only.
    caplog.set_level(logging.INFO)
    coverage[front_end, operation.name] = False

    def download(folder: str, error: type[Exception] | None) -> Logged:
        services, workspace_root = new_services(), tmp_path / folder
        if front_end == "page":
            return download_from_the_page(qapp, caplog, services, workspace_root, operation, error)
        return download_from_the_cli(
            monkeypatch, caplog, services, workspace_root, operation, error
        )

    for name, records in download("works", None).items():
        assert logs_outcome(records), (
            f"{name} from the {front_end} logged no outcome:\n{messages(records)}"
        )
    for error in SERVICE_ERRORS:
        for name, records in download(error.__name__, error).items():
            assert logs_failure(records), (
                f"{name} from the {front_end} did not log the {error.__name__}:\n"
                f"{messages(records)}"
            )
    coverage[front_end, operation.name] = True
