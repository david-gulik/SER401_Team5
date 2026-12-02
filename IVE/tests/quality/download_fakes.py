"""One fake course that answers every download, for tests that run whole downloads.

The Canvas, roster and Gradescope fakes here serve fixed files from
``tests/data``, so a download can run from start to finish with no login, no
network and no student data. The course has one of everything a download can
meet: a quiz with no report, an assignment with no rubric, an assignment whose
name has no module, an assignment that takes file uploads, a Gradescope export
that matches no module, and an autograder.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from datetime import date
from functools import partial
from pathlib import Path

from GAVEL.app.dtos.canvas_course import (
    CanvasAssignment,
    CanvasAttachment,
    CanvasCourse,
    CanvasCourseData,
    CanvasModule,
    CanvasQuiz,
    CanvasSubmission,
)
from GAVEL.app.dtos.roster import ClassSection, TermInfo
from GAVEL.app.dtos.rubric_assessment import RubricAssessment
from GAVEL.app.dtos.rubric_definition import RubricDefinition
from GAVEL.app.ports.canvas_client import QuizReportUnavailableError
from GAVEL.app.progress import DownloadProgress
from GAVEL.app.usecases.download_gradescope_submissions import (
    DownloadGradescopeSubmissionsUseCase,
)
from GAVEL.app.workspace.layout import CourseKey
from GAVEL.infra.json.rubric_json import assessments_from_json, definition_from_json
from tests.pages.download.fakes import FakeCanvasClient, FakeRosterClient

DATA_DIR = Path(__file__).parents[1] / "data"
_RUBRIC_DIR = (
    DATA_DIR / "workspace" / "courses" / "ser222_25sc_12345" / "original" / "assignments"
) / "7216983_m4"

TERM_CODE = "2267"
CLASS_NUMBER = "87275"
COURSE = CanvasCourse(
    id=273116,
    name="SER 402",
    course_code=f"2026FallC-X-SER402-{CLASS_NUMBER}",
    time_zone="America/Phoenix",
)
COURSE_KEY = CourseKey.parse(f"ser402_26fc_{CLASS_NUMBER}")
MODULES = (
    CanvasModule(id=31, name="Module 3", position=3),
    CanvasModule(id=41, name="Module 4", position=4),
)

CONSENT_QUIZ = CanvasQuiz(id=9001, name="Research Consent Form", quiz_type="graded_survey")
QUIZ_WITHOUT_REPORT = CanvasQuiz(id=9004, name="Practice Survey", quiz_type="survey")
QUIZZES = (
    CONSENT_QUIZ,
    CanvasQuiz(id=9002, name="Module 3 Quiz", points_possible=10.0, quiz_type="assignment"),
    CanvasQuiz(id=9003, name="Module 4 Quiz", points_possible=10.0, quiz_type="assignment"),
    QUIZ_WITHOUT_REPORT,
)
# The quizzes Canvas has a report for, so the ones a quiz download saves.
QUIZZES_WITH_REPORT = tuple(q for q in QUIZZES if q != QUIZ_WITHOUT_REPORT)

PROGRAMMING = CanvasAssignment(
    id=7216972,
    name="Module 3: Programming (Gradescope)",
    due_at="2026-09-14T06:59:00+00:00",
    points_possible=26.0,
)
# Students upload their work to Canvas, so a submissions download saves it.
PROBLEM_SET = CanvasAssignment(
    id=7216983,
    name="Module 4: ADJ Problem Set",
    points_possible=30.0,
    submission_types=("online_upload",),
)
# No rubric attached: a rubric download skips it.
FINAL_EXAM = CanvasAssignment(id=7216990, name="Final Exam", has_rubric=False)
# No module in the name, so its folder is the id alone. Canvas lists it as
# having a rubric but returns no definition, so only the assessments are saved.
CAIRN = CanvasAssignment(id=7217000, name="Cairn")
ASSIGNMENTS = (PROGRAMMING, PROBLEM_SET, FINAL_EXAM, CAIRN)
ASSIGNMENTS_WITH_RUBRIC = tuple(a for a in ASSIGNMENTS if a.has_rubric)

# What students uploaded to ``PROBLEM_SET``, and the file behind each attachment url.
PROBLEM_SET_SUBMISSIONS = (
    CanvasSubmission(
        user_id=8001,
        sortable_name="One, Student",
        late=False,
        attachments=(
            CanvasAttachment(id=50001, display_name="adj.pdf", url="https://files/50001"),
            CanvasAttachment(id=50002, display_name="notes.txt", url="https://files/50002"),
        ),
    ),
    CanvasSubmission(
        user_id=8002,
        sortable_name="Two, Student",
        late=True,
        attachments=(
            CanvasAttachment(id=50003, display_name="adj.pdf", url="https://files/50003"),
        ),
    ),
    # Submitted nothing.
    CanvasSubmission(user_id=8003, sortable_name="Three, Student", late=False),
)
ATTACHMENT_FILES = {
    "https://files/50001": b"%PDF student one",
    "https://files/50002": b"student one notes",
    "https://files/50003": b"%PDF student two",
}

# The day the fake Gradescope download happens; only used to name an autograder
# that clashes with a stored one.
DOWNLOAD_DATE = date(2026, 12, 1)


def zip_bytes(files: dict[str, str]) -> bytes:
    """A zip of ``files`` (name to text). The same input always gives the same bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), text)
    return buffer.getvalue()


def _export(*submissions: str) -> bytes:
    """A Gradescope-style bulk export: a metadata file and one folder per submission."""
    files = {"submission_metadata.yml": "---\n"}
    files.update({f"{name}/Main.java": f"class Main {{}} // {name}\n" for name in submissions})
    return zip_bytes(files)


# Gradescope assignment name to export zip. The last one names no module and
# matches no Canvas assignment, so it is kept as unmatched.
GRADESCOPE_EXPORTS = {
    "Module 3 Programming": _export("submission_1", "submission_2"),
    "Module 4 ADJ Problem Set": _export("submission_3"),
    "Practice Upload": _export("submission_4"),
}
# Gradescope assignment name to the autograder's uploaded filename and bytes.
GRADESCOPE_AUTOGRADERS = {
    "Module 3 Programming": (
        "SER402Module3Autograder.zip",
        zip_bytes({"run_autograder": "#!/bin/sh\n"}),
    ),
}


class CourseCanvasClient(FakeCanvasClient):
    """Canvas with one course, ``COURSE``, and a fixed answer for every download.

    Asking about any other course or quiz raises, so a download that was sent
    the wrong id fails instead of saving the wrong file. ``gradebook_csv`` can
    be replaced to stand for the gradebook changing on Canvas between downloads.
    """

    def __init__(self) -> None:
        super().__init__(courses=[COURSE], quizzes=QUIZZES, assignments=ASSIGNMENTS)
        self.gradebook_csv = (DATA_DIR / "test_gradebook.csv").read_bytes()
        self.consent_form_csv = (DATA_DIR / "test_consentform.csv").read_bytes()
        self._assessments = assessments_from_json(
            (_RUBRIC_DIR / "rubric_assessments.json").read_text(encoding="utf-8")
        )
        self._definition = definition_from_json(
            (_RUBRIC_DIR / "rubric_definition.json").read_text(encoding="utf-8")
        )

    @staticmethod
    def _require_course(course_id: int) -> None:
        if course_id != COURSE.id:
            raise RuntimeError(f"Canvas has no course {course_id}")

    def list_quizzes(self, course_id: int) -> list[CanvasQuiz]:
        self._require_course(course_id)
        return super().list_quizzes(course_id)

    def list_assignments(self, course_id: int) -> list[CanvasAssignment]:
        self._require_course(course_id)
        return super().list_assignments(course_id)

    def fetch_course_data(self, course_id: int) -> CanvasCourseData:
        self._require_course(course_id)
        return CanvasCourseData(course=COURSE, modules=list(MODULES))

    def fetch_gradebook_csv(self, course_id: int) -> bytes:
        self._require_course(course_id)
        return self.gradebook_csv

    def fetch_quiz_student_analysis(self, course_id: int, quiz_id: int) -> bytes:
        self._require_course(course_id)
        if quiz_id == CONSENT_QUIZ.id:
            return self.consent_form_csv
        if quiz_id == QUIZ_WITHOUT_REPORT.id:
            raise QuizReportUnavailableError(f"Quiz {quiz_id} has no student analysis report")
        if quiz_id not in {q.id for q in QUIZZES}:
            raise RuntimeError(f"Canvas has no quiz {quiz_id}")
        return f"name,id,score\nStudent One,8001,{quiz_id % 10}\n".encode()

    def fetch_rubric_assessments(
        self, course_id: int, assignment_id: int
    ) -> list[RubricAssessment]:
        self._require_course(course_id)
        return list(self._assessments)

    def fetch_rubric_definition(
        self, course_id: int, assignment_id: int
    ) -> RubricDefinition | None:
        self._require_course(course_id)
        return None if assignment_id == CAIRN.id else self._definition

    def list_assignment_submissions(
        self, course_id: int, assignment_id: int
    ) -> list[CanvasSubmission]:
        self._require_course(course_id)
        if assignment_id not in {a.id for a in ASSIGNMENTS}:
            raise RuntimeError(f"Canvas has no assignment {assignment_id}")
        return list(PROBLEM_SET_SUBMISSIONS) if assignment_id == PROBLEM_SET.id else []

    def fetch_attachment_bytes(self, url: str) -> bytes:
        if url not in ATTACHMENT_FILES:
            raise RuntimeError(f"Canvas has no file at {url}")
        return ATTACHMENT_FILES[url]


def course_roster_client() -> FakeRosterClient:
    """myASU with the roster of ``COURSE``'s one section."""
    return FakeRosterClient(
        terms=[TermInfo(TERM_CODE, "Fall 2026", default=True)],
        sections=[
            ClassSection(CLASS_NUMBER, "SER", "402", "Capstone II", "Staff", "", session="C")
        ],
        roster_csv=(DATA_DIR / "test_roster.csv").read_text(encoding="utf-8"),
    )


class FakeGradescope:
    """Stands in for the Gradescope scraper: writes the exports and autograders where asked."""

    def __init__(self) -> None:
        self.options: dict = {}
        self.downloads = 0

    def __call__(self, **options) -> FakeGradescope:  # noqa: ANN003
        self.options = options
        return self

    def download_all_assignments(self, username: str, password: str, on_progress=None) -> None:  # noqa: ANN001
        self.downloads += 1
        staging = Path(self.options["submissions_folder"])
        total = len(GRADESCOPE_EXPORTS)
        for index, (name, content) in enumerate(GRADESCOPE_EXPORTS.items(), start=1):
            (staging / f"{name}.zip").write_bytes(content)
            if on_progress is not None:
                on_progress(DownloadProgress("Downloading submissions", index, total, name))
        for name, (uploaded_name, content) in GRADESCOPE_AUTOGRADERS.items():
            target = staging / "autograders" / name / uploaded_name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)


def gradescope_use_case(
    gradescope: FakeGradescope,
) -> Callable[..., DownloadGradescopeSubmissionsUseCase]:
    """``DownloadGradescopeSubmissionsUseCase`` built to use ``gradescope``, with a login filled in.

    Takes the arguments the real class takes. Put it in place of the class in
    a module that builds the use case itself, like the Download page view
    model or a CLI command.
    """
    return partial(
        DownloadGradescopeSubmissionsUseCase,
        client_factory=gradescope,
        credentials=lambda: ("user", "password"),
        today=lambda: DOWNLOAD_DATE,
    )
