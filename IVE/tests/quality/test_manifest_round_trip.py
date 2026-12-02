"""Manifest round trip: after a download, ``manifest.json`` agrees with the files on disk.

Each download runs against the fake course in ``download_fakes``, and
``check_manifest`` then hashes every file again. The targets are a checksum
match rate and a manifest completeness of 100%.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from GAVEL.app.usecases.download_all_assignment_submissions import (
    DownloadAllAssignmentSubmissionsRequest,
    DownloadAllAssignmentSubmissionsUseCase,
)
from GAVEL.app.usecases.download_all_quizzes import (
    DownloadAllQuizzesRequest,
    DownloadAllQuizzesUseCase,
)
from GAVEL.app.usecases.download_all_rubric_assessments import (
    DownloadAllRubricAssessmentsRequest,
    DownloadAllRubricAssessmentsUseCase,
)
from GAVEL.app.usecases.download_consent_form import (
    DownloadConsentFormRequest,
    DownloadConsentFormUseCase,
)
from GAVEL.app.usecases.download_gradebook import (
    DownloadGradebookRequest,
    DownloadGradebookUseCase,
)
from GAVEL.app.usecases.download_gradescope_submissions import (
    DownloadGradescopeSubmissionsRequest,
)
from GAVEL.app.usecases.download_roster import DownloadRosterRequest, DownloadRosterUseCase
from GAVEL.app.usecases.download_rubric_assessment import (
    DownloadRubricAssessmentRequest,
    DownloadRubricAssessmentUseCase,
)
from GAVEL.app.workspace.layout import ASSIGNMENT_SUBMISSIONS_JSON_FILE, CourseFolder, Workspace
from GAVEL.app.workspace.manifest import load_manifest
from GAVEL.core.status import Status
from GAVEL.pages.download import viewmodel as download_viewmodel
from GAVEL.pages.download.viewmodel import DownloadViewModel
from GAVEL.services.logger import AppLogger
from tests.pages.download.fakes import FakeRosterClient
from tests.pages.download.test_viewmodel_roster import wait_for_workers
from tests.quality.download_fakes import (
    ASSIGNMENTS,
    ASSIGNMENTS_WITH_RUBRIC,
    CAIRN,
    CLASS_NUMBER,
    CONSENT_QUIZ,
    COURSE,
    COURSE_KEY,
    GRADESCOPE_AUTOGRADERS,
    GRADESCOPE_EXPORTS,
    PROBLEM_SET,
    QUIZZES_WITH_REPORT,
    TERM_CODE,
    CourseCanvasClient,
    FakeGradescope,
    course_roster_client,
    gradescope_use_case,
)
from tests.quality.manifest_check import ManifestCheck, check_manifest, main

ROSTER = "original/roster.csv"
GRADEBOOK = "original/gradebook.csv"
MODULE_3_ZIP = "original/gradescope_submissions/m3/submissions.zip"
AUTOGRADER = "autograders/ser402/SER402Module3Autograder.zip"

# One definition and one assessments file per assignment, except the one with
# no definition on Canvas.
ALL_RUBRIC_FILES = 2 * len(ASSIGNMENTS_WITH_RUBRIC) - 1
EXPORT_ZIPS = len(GRADESCOPE_EXPORTS)
# Autograders are stored outside the course folder, so they are manifest
# entries but not files under original/.
AUTOGRADERS = len(GRADESCOPE_AUTOGRADERS)
# One submissions.zip per assignment that takes file uploads.
UPLOAD_ZIPS = sum(
    1 for a in ASSIGNMENTS if a.submission_types and "online_upload" in a.submission_types
)
# Roster, gradebook and consent form, then the batches.
DOWNLOAD_ALL_FILES = 3 + len(QUIZZES_WITH_REPORT) + ALL_RUBRIC_FILES + EXPORT_ZIPS + UPLOAD_ZIPS


@dataclass(frozen=True)
class Services:
    canvas: CourseCanvasClient
    roster: FakeRosterClient
    gradescope: FakeGradescope


@pytest.fixture
def services() -> Services:
    return Services(CourseCanvasClient(), course_roster_client(), FakeGradescope())


@pytest.fixture
def folder(tmp_path: Path) -> CourseFolder:
    return Workspace(tmp_path).course(COURSE_KEY)


def download_roster(services: Services, folder: CourseFolder) -> None:
    DownloadRosterUseCase(services.roster).execute(
        DownloadRosterRequest(term=TERM_CODE, class_number=CLASS_NUMBER, folder=folder)
    )


def download_gradebook(services: Services, folder: CourseFolder) -> None:
    DownloadGradebookUseCase(services.canvas).execute(
        DownloadGradebookRequest(course_id=COURSE.id, folder=folder)
    )


def download_consent_form(services: Services, folder: CourseFolder) -> None:
    DownloadConsentFormUseCase(services.canvas).execute(
        DownloadConsentFormRequest(course_id=COURSE.id, quiz_id=CONSENT_QUIZ.id, folder=folder)
    )


def download_all_quizzes(services: Services, folder: CourseFolder) -> None:
    result = DownloadAllQuizzesUseCase(services.canvas).execute(
        DownloadAllQuizzesRequest(course_id=COURSE.id, folder=folder)
    )
    assert not result.failed


def download_selected_rubrics(services: Services, folder: CourseFolder) -> None:
    use_case = DownloadRubricAssessmentUseCase(services.canvas)
    for assignment in (PROBLEM_SET, CAIRN):
        use_case.execute(
            DownloadRubricAssessmentRequest(
                course_id=COURSE.id, assignment=assignment, folder=folder
            )
        )


def download_all_rubrics(services: Services, folder: CourseFolder) -> None:
    result = DownloadAllRubricAssessmentsUseCase(services.canvas).execute(
        DownloadAllRubricAssessmentsRequest(course_id=COURSE.id, folder=folder)
    )
    assert not result.failed


def download_all_submissions(services: Services, folder: CourseFolder) -> None:
    result = DownloadAllAssignmentSubmissionsUseCase(services.canvas).execute(
        DownloadAllAssignmentSubmissionsRequest(course_id=COURSE.id, folder=folder)
    )
    assert not result.failed


def download_gradescope(services: Services, folder: CourseFolder) -> None:
    gradescope_use_case(services.gradescope)(services.canvas).execute(
        DownloadGradescopeSubmissionsRequest(course_id=COURSE.id, folder=folder)
    )


Download = Callable[[Services, CourseFolder], None]

# Each download with the manifest entries and the files under original/ it should leave.
DOWNLOADS: dict[str, tuple[Download, int, int]] = {
    "roster": (download_roster, 1, 1),
    "gradebook": (download_gradebook, 1, 1),
    "consent form": (download_consent_form, 1, 1),
    "all quizzes": (download_all_quizzes, len(QUIZZES_WITH_REPORT), len(QUIZZES_WITH_REPORT)),
    # The problem set has a definition and assessments; the cairn has assessments only.
    "selected rubric assessments": (download_selected_rubrics, 3, 3),
    "all rubric assessments": (download_all_rubrics, ALL_RUBRIC_FILES, ALL_RUBRIC_FILES),
    "all assignment submissions": (download_all_submissions, UPLOAD_ZIPS, UPLOAD_ZIPS),
    "Gradescope submissions": (download_gradescope, EXPORT_ZIPS + AUTOGRADERS, EXPORT_ZIPS),
}


def assert_manifest_matches_disk(check: ManifestCheck) -> None:
    assert check.ok, "\n".join(check.problems())
    assert check.matches == check.entries_checked
    assert check.files_with_one_entry == check.files_checked
    assert check.checksum_match_rate == 100.0
    assert check.manifest_completeness == 100.0


class TestEachDownload:
    @pytest.mark.parametrize("name", DOWNLOADS)
    def test_manifest_matches_disk_after_the_download(
        self, name: str, services: Services, folder: CourseFolder
    ) -> None:
        download, entries, files = DOWNLOADS[name]

        download(services, folder)

        check = check_manifest(folder)
        assert_manifest_matches_disk(check)
        assert (check.entries_checked, check.files_checked) == (entries, files)

    def test_manifest_matches_disk_as_downloads_add_to_one_folder(
        self, services: Services, folder: CourseFolder
    ) -> None:
        for download, _, _ in DOWNLOADS.values():
            download(services, folder)
            assert_manifest_matches_disk(check_manifest(folder))

        check = check_manifest(folder)
        assert check.entries_checked == DOWNLOAD_ALL_FILES + AUTOGRADERS
        assert check.files_checked == DOWNLOAD_ALL_FILES

    def test_an_extracted_export_is_covered_by_its_zip(
        self, services: Services, folder: CourseFolder
    ) -> None:
        download_gradescope(services, folder)

        extracted = folder.original.module_submissions(3).extracted_dir
        assert (extracted / "submission_1" / "Main.java").is_file()
        check = check_manifest(folder)
        assert MODULE_3_ZIP in check.files
        assert not [path for path in check.files if "/extracted/" in path]

    def test_a_submissions_json_is_covered_by_its_zip(
        self, services: Services, folder: CourseFolder
    ) -> None:
        download_all_submissions(services, folder)

        assert list(folder.original.root.rglob(ASSIGNMENT_SUBMISSIONS_JSON_FILE))
        check = check_manifest(folder)
        assert not [p for p in check.files if p.endswith(f"/{ASSIGNMENT_SUBMISSIONS_JSON_FILE}")]
        assert check.manifest_completeness == 100.0


class TestDownloadAll:
    """Download All from the Download page: every step into one course folder."""

    @pytest.fixture
    def vm(
        self, qapp, services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> DownloadViewModel:
        # The view model builds the Gradescope use case itself, so hand it the fake scraper.
        monkeypatch.setattr(
            download_viewmodel,
            "DownloadGradescopeSubmissionsUseCase",
            gradescope_use_case(services.gradescope),
        )
        vm = DownloadViewModel(
            roster_client=services.roster,
            canvas_client=services.canvas,
            default_output_dir=tmp_path,
            logger=AppLogger("test"),
            roster_configured=True,
        )
        vm.load_courses()
        wait_for_workers(qapp)
        vm.set_course_id(str(COURSE.id))
        vm.set_term(TERM_CODE)
        vm.set_class_number(CLASS_NUMBER)
        vm.set_consent_quiz_id(str(CONSENT_QUIZ.id))
        return vm

    def test_manifest_matches_disk_after_download_all(
        self, qapp, vm: DownloadViewModel, folder: CourseFolder, quality_metrics
    ) -> None:
        vm.download_all()
        wait_for_workers(qapp)

        state = vm.get_state()
        assert state.status is Status.NOMINAL, state.message
        check = check_manifest(folder)
        assert_manifest_matches_disk(check)
        assert check.entries_checked == DOWNLOAD_ALL_FILES + AUTOGRADERS
        assert check.files_checked == DOWNLOAD_ALL_FILES
        quality_metrics(check.summary())

    def test_manifest_matches_disk_after_download_all_replaces_every_file(
        self, qapp, vm: DownloadViewModel, services: Services, folder: CourseFolder
    ) -> None:
        vm.download_all()
        wait_for_workers(qapp)
        first = load_manifest(folder.manifest_path).artifact(GRADEBOOK)
        services.canvas.gradebook_csv += b"Student Two,8002,stwo,001\n"

        vm.set_overwrite_session(True)
        vm.download_all()
        wait_for_workers(qapp)

        assert vm.get_state().status is Status.NOMINAL, vm.get_state().message
        assert services.gradescope.downloads == 2
        check = check_manifest(folder)
        assert_manifest_matches_disk(check)
        assert check.entries_checked == DOWNLOAD_ALL_FILES + AUTOGRADERS
        second = load_manifest(folder.manifest_path).artifact(GRADEBOOK)
        assert first is not None and second is not None
        assert second.sha256 != first.sha256


class TestProblemsAreCaught:
    """``check_manifest`` reports each way the manifest and the disk can disagree."""

    @pytest.fixture
    def downloaded(self, services: Services, folder: CourseFolder) -> CourseFolder:
        download_roster(services, folder)
        download_gradebook(services, folder)
        download_gradescope(services, folder)
        return folder

    def test_a_changed_file(self, downloaded: CourseFolder) -> None:
        gradebook = downloaded.original.gradebook_csv
        gradebook.write_bytes(gradebook.read_bytes() + b"one more line\n")

        check = check_manifest(downloaded)

        assert not check.ok
        assert (check.mismatches, check.missing) == (1, 0)
        assert check.matches == check.entries_checked - 1
        assert check.checksum_match_rate < 100.0
        assert check.problems() == [
            f"{GRADEBOOK}: changed since the manifest recorded it (SHA-256 and size)"
        ]

    def test_a_changed_file_of_the_same_size(self, downloaded: CourseFolder) -> None:
        gradebook = downloaded.original.gradebook_csv
        content = bytearray(gradebook.read_bytes())
        content[0] ^= 0x01
        gradebook.write_bytes(bytes(content))

        check = check_manifest(downloaded)

        assert check.mismatches == 1
        assert check.problems() == [
            f"{GRADEBOOK}: changed since the manifest recorded it (SHA-256)"
        ]

    def test_a_missing_file(self, downloaded: CourseFolder) -> None:
        downloaded.original.roster_csv.unlink()

        check = check_manifest(downloaded)

        assert not check.ok
        assert (check.mismatches, check.missing) == (1, 1)
        assert check.problems() == [f"{ROSTER}: in the manifest but missing on disk"]
        # The file is gone, so it is not one of the files that lack an entry.
        assert check.files_without_entry == 0

    def test_a_file_with_no_manifest_entry(self, downloaded: CourseFolder) -> None:
        (downloaded.original.root / "notes.txt").write_text("copied in by hand", encoding="utf-8")

        check = check_manifest(downloaded)

        assert not check.ok
        assert check.unrecorded == ("original/notes.txt",)
        assert check.files_without_entry == 1
        assert check.mismatches == 0
        assert check.manifest_completeness < 100.0
        assert check.problems() == ["original/notes.txt: on disk but not in the manifest"]

    def test_a_file_with_two_manifest_entries(self, downloaded: CourseFolder) -> None:
        data = json.loads(downloaded.manifest_path.read_text(encoding="utf-8"))
        data["artifacts"].append(next(a for a in data["artifacts"] if a["path"] == GRADEBOOK))
        downloaded.manifest_path.write_text(json.dumps(data), encoding="utf-8")

        check = check_manifest(downloaded)

        assert not check.ok
        assert check.duplicated == (GRADEBOOK,)
        assert check.files_with_several_entries == 1
        assert check.files_with_one_entry == check.files_checked - 1
        assert check.manifest_completeness < 100.0
        assert check.problems() == [f"{GRADEBOOK}: listed more than once in the manifest"]

    def test_a_changed_autograder_outside_the_course_folder(self, downloaded: CourseFolder) -> None:
        autograder = downloaded.workspace_root / AUTOGRADER
        autograder.write_bytes(autograder.read_bytes() + b"tampered")

        check = check_manifest(downloaded)

        assert check.mismatches == 1
        assert check.problems() == [
            f"{AUTOGRADER}: changed since the manifest recorded it (SHA-256 and size)"
        ]

    def test_extracted_files_whose_zip_is_not_in_the_manifest(
        self, downloaded: CourseFolder
    ) -> None:
        data = json.loads(downloaded.manifest_path.read_text(encoding="utf-8"))
        data["artifacts"] = [a for a in data["artifacts"] if a["path"] != MODULE_3_ZIP]
        downloaded.manifest_path.write_text(json.dumps(data), encoding="utf-8")

        check = check_manifest(downloaded)

        # Nothing stands for the unzipped files any more, so each one is reported.
        assert MODULE_3_ZIP in check.unrecorded
        extracted = "original/gradescope_submissions/m3/extracted/"
        assert f"{extracted}submission_1/Main.java" in check.unrecorded
        assert f"{extracted}submission_metadata.yml" in check.unrecorded

    def test_a_folder_with_no_manifest(self, folder: CourseFolder) -> None:
        folder.original.root.mkdir(parents=True)
        folder.original.gradebook_csv.write_text("Student,ID\n", encoding="utf-8")

        check = check_manifest(folder)

        assert check.entries_checked == 0
        assert check.checksum_match_rate is None
        assert check.unrecorded == (GRADEBOOK,)
        assert check.manifest_completeness == 0.0


class TestRunOnACourseFolder:
    """The command that checks a real course folder."""

    def test_prints_the_counts_for_a_clean_folder(
        self, services: Services, folder: CourseFolder, capsys: pytest.CaptureFixture[str]
    ) -> None:
        download_roster(services, folder)
        download_gradescope(services, folder)

        assert main([str(folder.path)]) == 0

        assert capsys.readouterr().out.splitlines() == [
            "Manifest check for ser402_26fc_87275",
            "  Manifest entries checked: 5",
            "  Entries that match the file on disk: 5",
            "  Entries that do not match: 0 (0 missing, 0 changed)",
            "  Checksum match rate: 100.0%",
            "  Files under original/: 4",
            "  Files with exactly one manifest entry: 4",
            "  Files without a manifest entry: 0",
            "  Files with more than one manifest entry: 0",
            "  Manifest completeness: 100.0%",
        ]

    def test_lists_the_problems_and_fails(
        self, services: Services, folder: CourseFolder, capsys: pytest.CaptureFixture[str]
    ) -> None:
        download_roster(services, folder)
        download_gradebook(services, folder)
        folder.original.roster_csv.unlink()

        assert main([str(folder.path)]) == 1

        out = capsys.readouterr().out
        assert "  Entries that do not match: 1 (1 missing, 0 changed)" in out
        assert "  Checksum match rate: 50.0%" in out
        assert f"  Problem: {ROSTER}: in the manifest but missing on disk" in out

    def test_rejects_a_path_that_is_not_a_course_folder(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main([str(tmp_path / "not_a_course")]) == 2
        assert "not a valid course folder name" in capsys.readouterr().err

    def test_rejects_a_course_folder_that_does_not_exist(
        self, folder: CourseFolder, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main([str(folder.path)]) == 2
        assert "is not a folder" in capsys.readouterr().err
