"""The Download page's download operations and the CLI commands that do the same job.

One table, read by two tests: the same-files test runs each operation from
both front ends, and the command check confirms each CLI command exists.

Every download button on the page calls one ``DownloadViewModel.download_*``
method. A new download needs a row here with the CLI commands that cover it;
the command check fails until it has one.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from GAVEL.pages.download.viewmodel import DownloadViewModel
from tests.quality.download_fakes import (
    CAIRN,
    CLASS_NUMBER,
    CONSENT_QUIZ,
    COURSE,
    COURSE_KEY,
    PROBLEM_SET,
    TERM_CODE,
)

Command = tuple[str, ...]


@dataclass(frozen=True)
class Operation:
    name: str
    # The DownloadViewModel method behind the page's button.
    view_model_method: str
    # Makes the selections the page needs before the button is pressed.
    select: Callable[[DownloadViewModel], None]
    # The CLI commands that together do the same download, in order. The
    # tests add --workspace.
    cli_commands: tuple[Command, ...]


def _nothing_more(vm: DownloadViewModel) -> None:
    """The course is already picked, and that is all the download needs."""


def _roster_class(vm: DownloadViewModel) -> None:
    vm.set_term(TERM_CODE)
    vm.set_class_number(CLASS_NUMBER)


def _consent_quiz(vm: DownloadViewModel) -> None:
    vm.set_consent_quiz_id(str(CONSENT_QUIZ.id))


def _two_assignments(vm: DownloadViewModel) -> None:
    vm.set_assignment_ids(f"{PROBLEM_SET.id}, {CAIRN.id}")


def _every_assignment_with_a_rubric(vm: DownloadViewModel) -> None:
    """What the page's Select All with Rubric button checks."""
    vm.set_assignment_ids(", ".join(str(a.id) for a in vm.get_state().assignments if a.has_rubric))


def _every_assignment_with_file_uploads(vm: DownloadViewModel) -> None:
    """What the page's Select File Uploads button checks."""
    vm.set_assignment_ids(
        ", ".join(
            str(a.id)
            for a in vm.get_state().assignments
            if a.submission_types and "online_upload" in a.submission_types
        )
    )


def _everything(vm: DownloadViewModel) -> None:
    _roster_class(vm)
    _consent_quiz(vm)


_COURSE = ("--course-id", str(COURSE.id))

# A class number alone cannot name the course folder, so this command is told it.
ROSTER_COMMAND: Command = (
    "roster",
    "download",
    "--term",
    TERM_CODE,
    "--class-number",
    CLASS_NUMBER,
    "--course-folder",
    COURSE_KEY.folder_name,
)
# The Canvas commands name the course folder from the course id, as the page
# names it from the picked course.
GRADEBOOK_COMMAND: Command = ("canvas-gradebook", "download", *_COURSE)
CONSENT_COMMAND: Command = (
    "consent_form",
    "download",
    *_COURSE,
    "--quiz-id",
    str(CONSENT_QUIZ.id),
)
QUIZZES_COMMAND: Command = ("quiz", "download", *_COURSE)
ALL_RUBRICS_COMMAND: Command = ("rubric", "download-all", *_COURSE)
GRADESCOPE_COMMAND: Command = ("gradescope", "download", *_COURSE)
ALL_SUBMISSIONS_COMMAND: Command = ("canvas-submissions", "download-all", *_COURSE)


def _rubric_command(assignment_id: int) -> Command:
    return ("rubric", "download", *_COURSE, "--assignment-id", str(assignment_id))


def _submissions_command(assignment_id: int) -> Command:
    return ("canvas-submissions", "download", *_COURSE, "--assignment-id", str(assignment_id))


OPERATIONS: tuple[Operation, ...] = (
    Operation("roster", "download_roster", _roster_class, (ROSTER_COMMAND,)),
    Operation("gradebook", "download_gradebook", _nothing_more, (GRADEBOOK_COMMAND,)),
    Operation("consent form", "download_consent", _consent_quiz, (CONSENT_COMMAND,)),
    Operation("all quizzes", "download_all_quizzes", _nothing_more, (QUIZZES_COMMAND,)),
    Operation(
        "selected rubric assessments",
        "download_rubric_assessment",
        _two_assignments,
        (_rubric_command(PROBLEM_SET.id), _rubric_command(CAIRN.id)),
    ),
    Operation(
        "all rubric assessments",
        "download_rubric_assessment",
        _every_assignment_with_a_rubric,
        (ALL_RUBRICS_COMMAND,),
    ),
    Operation(
        "selected assignment submissions",
        "download_assignment_submissions",
        _two_assignments,
        (_submissions_command(PROBLEM_SET.id), _submissions_command(CAIRN.id)),
    ),
    Operation(
        "all assignment submissions",
        "download_assignment_submissions",
        _every_assignment_with_file_uploads,
        (ALL_SUBMISSIONS_COMMAND,),
    ),
    Operation(
        "Gradescope submissions",
        "download_gradescope_submissions",
        _nothing_more,
        (GRADESCOPE_COMMAND,),
    ),
    # The CLI's download-dataset command has no roster, quiz or Gradescope
    # step, so Download All is matched by the single commands, in the order
    # the page runs its steps.
    Operation(
        "Download All",
        "download_all",
        _everything,
        (
            ROSTER_COMMAND,
            GRADEBOOK_COMMAND,
            GRADESCOPE_COMMAND,
            CONSENT_COMMAND,
            QUIZZES_COMMAND,
            ALL_RUBRICS_COMMAND,
            ALL_SUBMISSIONS_COMMAND,
        ),
    ),
)
