from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QSettings

from GAVEL.app.workspace.layout import CourseFolder, Workspace
from GAVEL.core.active_course import ActiveCourse
from GAVEL.pages.autograders import tabs
from GAVEL.pages.autograders.tabs import AATComparisonPage, RunAutogradersTab

COURSE = "ser334_26f_11111"


def make_course(tmp_path: Path) -> CourseFolder:
    (tmp_path / "courses" / COURSE).mkdir(parents=True)
    return Workspace(tmp_path).list_courses()[0]


@pytest.fixture
def active_course(qapp, tmp_path: Path) -> ActiveCourse:
    settings = QSettings(str(tmp_path / "gavel.ini"), QSettings.Format.IniFormat)
    return ActiveCourse(Workspace(tmp_path), settings)


@pytest.fixture
def warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    shown: list[str] = []
    monkeypatch.setattr(
        tabs.QMessageBox, "warning", lambda _parent, title, text: shown.append(f"{title}: {text}")
    )
    return shown


def build_page(theme, active_course: ActiveCourse) -> AATComparisonPage:
    return AATComparisonPage(SimpleNamespace(theme=theme, active_course=active_course))


def test_run_tab_builds_with_no_course_selected(theme, active_course: ActiveCourse) -> None:
    tab = RunAutogradersTab(SimpleNamespace(theme=theme, active_course=active_course))

    assert tab._course_label.text() == "No course selected"
    assert tab._course_assignment_count_label.text() == "0 assignment(s) available for autograding."


def test_comparison_page_builds_with_no_course_selected(theme, active_course: ActiveCourse) -> None:
    page = build_page(theme, active_course)

    assert page.assignment_folder is None
    assert page.assignment_combo.count() == 0


def test_clearing_the_course_clears_the_run_lists(
    theme, active_course: ActiveCourse, tmp_path: Path
) -> None:
    active_course.select(make_course(tmp_path))
    page = build_page(theme, active_course)
    evaluations = tmp_path / "evaluations"
    (evaluations / "run_a").mkdir(parents=True)
    (evaluations / "run_b").mkdir()
    page._populate_evaluation_lists(evaluations)
    assert page.candidate_combo.count() == 1

    active_course.select(None)

    assert page.assignment_folder is None
    assert page.reference_combo.count() == 0
    assert page.candidate_combo.count() == 0


def test_comparing_runs_with_no_results_shows_a_message(
    theme, active_course: ActiveCourse, tmp_path: Path, warnings: list[str]
) -> None:
    page = build_page(theme, active_course)
    evaluations = tmp_path / "evaluations"
    (evaluations / "run_a").mkdir(parents=True)
    (evaluations / "run_b").mkdir()
    page.evaluations_folder = evaluations
    page.proxy_mapping = None
    page._populate_evaluation_lists(evaluations)
    reference = page.reference_combo.currentText()
    candidate = page.candidate_combo.currentText()
    assert {reference, candidate} == {"run_a", "run_b"}

    page._compare_selected_evaluations()

    assert len(warnings) == 1
    assert warnings[0].startswith(
        f"Comparison failed: Could not compare '{reference}' with '{candidate}'"
    )
    assert page._comparison_df is None


def test_a_failed_export_shows_a_message(
    theme,
    active_course: ActiveCourse,
    tmp_path: Path,
    warnings: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_course.select(make_course(tmp_path))
    page = build_page(theme, active_course)
    page._comparison_df = object()

    def fail(*_args) -> Path:
        raise PermissionError("the folder is read-only")

    monkeypatch.setattr(page, "_write_comparison_report", fail)

    page._export_comparison_report()

    assert warnings == ["Export failed: Could not save the report: the folder is read-only"]
