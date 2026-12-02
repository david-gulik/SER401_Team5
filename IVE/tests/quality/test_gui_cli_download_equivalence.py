"""GUI and CLI downloads leave the same course folder.

Each download operation runs twice against the fake course in
``download_fakes``: once through the Download page's view model into one
workspace and once through the CLI into another. The two course folders must
then hold the same files with the same contents, and manifests that match
once the times they were written are removed. The target is a front-end
parity rate of 100%.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from GAVEL.app.usecases.canvas_download_course import DownloadCourseDataUseCase
from GAVEL.app.usecases.download_gradebook import (
    DownloadGradebookRequest,
    DownloadGradebookUseCase,
)
from GAVEL.app.usecases.download_gradescope_submissions import (
    DownloadGradescopeSubmissionsRequest,
)
from GAVEL.app.usecases.download_roster import DownloadRosterRequest, DownloadRosterUseCase
from GAVEL.app.workspace.layout import CourseFolder, Workspace
from GAVEL.cli import main as cli_main
from GAVEL.cli.commands import gradescope_download
from GAVEL.pages.download import viewmodel as download_viewmodel
from GAVEL.pages.download.viewmodel import (
    AskOverwrite,
    DownloadViewModel,
    FocusCourseFolder,
    ShowError,
    ShowInfo,
)
from GAVEL.services.logger import AppLogger
from tests.pages.download.fakes import FakeRosterClient
from tests.pages.download.test_viewmodel_roster import wait_for_workers
from tests.quality.download_fakes import (
    CLASS_NUMBER,
    COURSE,
    COURSE_KEY,
    TERM_CODE,
    CourseCanvasClient,
    FakeGradescope,
    course_roster_client,
    gradescope_use_case,
)
from tests.quality.download_operations import OPERATIONS, Operation
from tests.quality.folder_compare import compare_course_folders, main

GRADEBOOK = "original/gradebook.csv"
ROSTER = "original/roster.csv"
AUTOGRADER = "autograders/ser402/SER402Module3Autograder.zip"


@dataclass(frozen=True)
class Services:
    canvas: CourseCanvasClient
    roster: FakeRosterClient
    gradescope: FakeGradescope


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> Services:
    """One set of fake services, used by both front ends."""
    services = Services(CourseCanvasClient(), course_roster_client(), FakeGradescope())
    # Each front end builds the Gradescope use case itself, so hand both the fake scraper.
    for module in (download_viewmodel, gradescope_download):
        monkeypatch.setattr(
            module, "DownloadGradescopeSubmissionsUseCase", gradescope_use_case(services.gradescope)
        )
    return services


@pytest.fixture(scope="module")
def parity(quality_metrics) -> Iterator[dict[str, bool]]:
    """Whether each operation matched, reported as one rate when the module is done."""
    matched: dict[str, bool] = {}
    yield matched
    if matched:
        same = sum(matched.values())
        quality_metrics(
            f"Front-end parity rate: {same} of {len(matched)} download operations wrote the "
            f"same course folder from the GUI and the CLI ({100.0 * same / len(matched):.1f}%)"
        )


def download_from_the_page(
    qapp, services: Services, workspace_root: Path, operation: Operation
) -> None:
    """Run ``operation`` the way the Download page does, into ``workspace_root``."""
    vm = DownloadViewModel(
        roster_client=services.roster,
        canvas_client=services.canvas,
        default_output_dir=workspace_root,
        logger=AppLogger("test"),
        roster_configured=True,
    )
    events: list[object] = []
    vm.event_raised.connect(events.append)

    # Picking a course from the loaded list also loads its quizzes and assignments.
    vm.load_courses()
    wait_for_workers(qapp)
    vm.set_course_id(str(COURSE.id))
    vm.load_course_lists(str(COURSE.id))
    wait_for_workers(qapp)

    operation.select(vm)
    getattr(vm, operation.view_model_method)()
    wait_for_workers(qapp)

    stopped = [e for e in events if isinstance(e, ShowError | AskOverwrite | FocusCourseFolder)]
    assert not stopped, f"the page did not finish {operation.name}: {stopped}"
    assert any(isinstance(e, ShowInfo) for e in events), f"the page never ran {operation.name}"


def download_from_the_cli(
    monkeypatch: pytest.MonkeyPatch, services: Services, workspace_root: Path, operation: Operation
) -> None:
    """Run ``operation``'s commands through the CLI entry point, into ``workspace_root``."""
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
    for command in operation.cli_commands:
        exit_code = cli_main.main([*command, "--workspace", str(workspace_root)])
        assert exit_code == 0, f"{' '.join(command)} exited with {exit_code}"


@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda operation: operation.name)
def test_page_and_cli_write_the_same_course_folder(
    operation: Operation,
    qapp,
    services: Services,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    parity: dict[str, bool],
) -> None:
    from_page = Workspace(tmp_path / "gui").course(COURSE_KEY)
    from_cli = Workspace(tmp_path / "cli").course(COURSE_KEY)
    parity[operation.name] = False

    download_from_the_page(qapp, services, from_page.workspace_root, operation)
    download_from_the_cli(monkeypatch, services, from_cli.workspace_root, operation)

    comparison = compare_course_folders(from_page, from_cli)
    parity[operation.name] = comparison.ok and comparison.files_compared > 0
    assert comparison.files_compared > 0, "neither front end wrote a file into the course folder"
    assert comparison.ok, "\n".join(comparison.problems())


class TestFolderComparison:
    """``compare_course_folders`` reports each way two course folders can differ."""

    @staticmethod
    def download(services: Services, workspace_root: Path) -> CourseFolder:
        folder = Workspace(workspace_root).course(COURSE_KEY)
        DownloadRosterUseCase(services.roster).execute(
            DownloadRosterRequest(term=TERM_CODE, class_number=CLASS_NUMBER, folder=folder)
        )
        DownloadGradebookUseCase(services.canvas).execute(
            DownloadGradebookRequest(course_id=COURSE.id, folder=folder)
        )
        gradescope_use_case(services.gradescope)(services.canvas).execute(
            DownloadGradescopeSubmissionsRequest(course_id=COURSE.id, folder=folder)
        )
        return folder

    @pytest.fixture
    def first(self, services: Services, tmp_path: Path) -> CourseFolder:
        return self.download(services, tmp_path / "first")

    @pytest.fixture
    def second(self, services: Services, tmp_path: Path) -> CourseFolder:
        return self.download(services, tmp_path / "second")

    def test_two_downloads_of_the_same_course_match(
        self, first: CourseFolder, second: CourseFolder
    ) -> None:
        comparison = compare_course_folders(first, second)

        assert comparison.ok, "\n".join(comparison.problems())
        assert comparison.files_matching == comparison.files_compared
        # Counted: the files in the course folder and the autograder beside courses/.
        assert {ROSTER, GRADEBOOK, AUTOGRADER} <= set(comparison.files)
        assert "manifest.json" not in comparison.files

    def test_the_time_of_the_download_is_ignored(
        self, first: CourseFolder, second: CourseFolder
    ) -> None:
        data = json.loads(second.manifest_path.read_text(encoding="utf-8"))
        data["created_at"] = data["updated_at"] = "2020-01-01T00:00:00+00:00"
        for artifact in data["artifacts"]:
            artifact["downloaded_at"] = "2020-01-01T00:00:00+00:00"
        second.manifest_path.write_text(json.dumps(data), encoding="utf-8")

        assert compare_course_folders(first, second).ok

    def test_a_file_with_different_contents(
        self, first: CourseFolder, second: CourseFolder
    ) -> None:
        second.original.gradebook_csv.write_bytes(b"Student,ID\n")

        comparison = compare_course_folders(first, second)

        assert not comparison.ok
        assert comparison.different == (GRADEBOOK,)
        assert comparison.files_matching == comparison.files_compared - 1
        assert f"{GRADEBOOK}: contents differ" in comparison.problems()

    def test_a_file_in_only_one_folder(self, first: CourseFolder, second: CourseFolder) -> None:
        second.original.roster_csv.unlink()
        (second.original.root / "notes.txt").write_text("extra", encoding="utf-8")

        comparison = compare_course_folders(first, second)

        assert comparison.only_in_first == (ROSTER,)
        assert comparison.only_in_second == ("original/notes.txt",)
        assert comparison.problems() == [
            f"{ROSTER}: only in {first.path}",
            f"original/notes.txt: only in {second.path}",
        ]

    def test_a_different_autograder_beside_the_course_folders(
        self, first: CourseFolder, second: CourseFolder
    ) -> None:
        (second.workspace_root / AUTOGRADER).write_bytes(b"another autograder")

        assert compare_course_folders(first, second).different == (AUTOGRADER,)

    def test_a_manifest_that_recorded_something_else(
        self, first: CourseFolder, second: CourseFolder
    ) -> None:
        data = json.loads(second.manifest_path.read_text(encoding="utf-8"))
        data["course"]["term_code"] = "2261"
        next(a for a in data["artifacts"] if a["path"] == GRADEBOOK)["source_id"] = 7
        second.manifest_path.write_text(json.dumps(data), encoding="utf-8")

        comparison = compare_course_folders(first, second)

        # The files themselves still match; only what the manifest says differs.
        assert comparison.files_matching == comparison.files_compared
        assert comparison.manifest_differences == (
            f"artifacts[{GRADEBOOK}].source_id: None in the first folder, 7 in the second",
            "course.term_code: '2267' in the first folder, '2261' in the second",
        )
        assert not comparison.ok

    def test_a_manifest_entry_in_only_one_folder(
        self, first: CourseFolder, second: CourseFolder
    ) -> None:
        data = json.loads(second.manifest_path.read_text(encoding="utf-8"))
        data["artifacts"] = [a for a in data["artifacts"] if a["path"] != ROSTER]
        second.manifest_path.write_text(json.dumps(data), encoding="utf-8")

        differences = compare_course_folders(first, second).manifest_differences

        assert differences
        assert all(line.startswith(f"artifacts[{ROSTER}].") for line in differences)

    def test_a_folder_without_a_manifest(self, first: CourseFolder, second: CourseFolder) -> None:
        second.manifest_path.unlink()

        comparison = compare_course_folders(first, second)

        assert comparison.manifest_differences == (f"only in {first.path}",)

    def test_the_command_prints_the_counts_for_matching_folders(
        self, first: CourseFolder, second: CourseFolder, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main([str(first.path), str(second.path)]) == 0

        assert capsys.readouterr().out.splitlines() == [
            f"Course folder comparison: {first.path.resolve()} and {second.path.resolve()}",
            "  Files compared: 11",
            "  Files that match: 11",
            "  Files with different contents: 0",
            "  Files only in the first folder: 0",
            "  Files only in the second folder: 0",
            "  Manifest differences (timestamps ignored): 0",
        ]

    def test_the_command_lists_the_differences_and_fails(
        self, first: CourseFolder, second: CourseFolder, capsys: pytest.CaptureFixture[str]
    ) -> None:
        second.original.gradebook_csv.write_bytes(b"Student,ID\n")

        assert main([str(first.path), str(second.path)]) == 1

        out = capsys.readouterr().out
        assert "  Files with different contents: 1" in out
        assert f"  Difference: {GRADEBOOK}: contents differ" in out

    def test_the_command_rejects_a_path_that_is_not_a_course_folder(
        self, first: CourseFolder, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main([str(first.path), str(tmp_path / "not_a_course")]) == 2
        assert "not a valid course folder name" in capsys.readouterr().err

    def test_the_command_rejects_a_course_folder_that_does_not_exist(
        self, first: CourseFolder, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        missing = Workspace(tmp_path / "third").course(COURSE_KEY)

        assert main([str(first.path), str(missing.path)]) == 2
        assert "is not a folder" in capsys.readouterr().err
