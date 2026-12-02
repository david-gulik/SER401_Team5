"""Tests that carry the autograder's number are shown as "5.1 Name" and ordered by it."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from GAVEL.app.dtos.proxy_grade_mapping import Criterion, ProxyGradeMapping, Tier
from GAVEL.app.usecases.check_stability import CheckStabilityRequest, CheckStabilityUseCase
from GAVEL.pages.stability_check.results_view import Grouping, ResultsView, SortOrder
from tests.fakes.autograder_runner import FakeAutograderRunner, completed

# Listed out of order, the way an autograder is free to report them.
FULL = {
    "Sorts": (3.0, 3.0),
    "Unnumbered": (1.0, 1.0),
    "Prints": (1.0, 1.0),
    "Adds": (2.0, 2.0),
}
NUMBERS = {"Sorts": "5.10", "Prints": "10.1", "Adds": "5.2"}
IN_ORDER = ["5.2 Adds", "5.10 Sorts", "10.1 Prints", "Unnumbered"]
MAPPING = ProxyGradeMapping(
    name="test_m9",
    criteria=(Criterion("everything", (Tier(6.0, all_of=("Sorts", "Prints", "Adds")),)),),
)


def _steady(name, index):
    return completed(FULL, numbers=NUMBERS)


def _flaky(name, index):
    """anon_2 loses Sorts and Adds on every other run."""
    if name == "anon_2" and index % 2 == 1:
        return completed({**FULL, "Sorts": (0.0, 3.0), "Adds": (0.0, 2.0)}, numbers=NUMBERS)
    return completed(FULL, numbers=NUMBERS)


def _report(tmp_path: Path, script, mapping=None):
    folder = tmp_path / "extracted"
    folder.mkdir(exist_ok=True)
    names = ("anon_1", "anon_2")
    for name in names:
        (folder / name).mkdir(exist_ok=True)
    times = iter([datetime(2026, 11, 16, 14, 2, 0), datetime(2026, 11, 16, 14, 25, 36)])
    request = CheckStabilityRequest(
        course="ser334_25fc_82931",
        module_number=9,
        autograder="ser334_m9_grader",
        autograder_dir=tmp_path / "grader",
        submission_dirs=tuple(folder / n for n in names),
        runs=4,
        mapping=mapping,
    )
    return CheckStabilityUseCase(FakeAutograderRunner(script), lambda: next(times)).execute(request)


@pytest.fixture
def view(qapp, theme) -> ResultsView:
    return ResultsView(theme)


def _top(view: ResultsView) -> list:
    return [view.tree.topLevelItem(i) for i in range(view.tree.topLevelItemCount())]


def _children(item) -> list:
    return [item.child(i) for i in range(item.childCount())]


def _texts(item) -> list[str]:
    return [child.text(0) for child in _children(item)]


def _set_sort(view: ResultsView, order: SortOrder) -> None:
    view.sort_combo.setCurrentIndex(list(SortOrder).index(order))


def test_tests_show_their_number_and_sit_in_number_order(view, tmp_path):
    view.set_report(_report(tmp_path, _steady))
    view.show_stable_check.setChecked(True)
    index = list(SortOrder).index(SortOrder.NAME)

    assert view.sort_combo.itemText(index) == "Test number"

    _set_sort(view, SortOrder.NAME)

    # Part by part as numbers: 5.2 before 5.10 before 10.1; no number goes last.
    assert _texts(_top(view)[0]) == IN_ORDER


def test_the_other_sorts_break_ties_in_number_order(view, tmp_path):
    view.set_report(_report(tmp_path, _steady))
    view.show_stable_check.setChecked(True)

    _set_sort(view, SortOrder.WORST_FIRST)
    assert _texts(_top(view)[0]) == IN_ORDER

    _set_sort(view, SortOrder.MOST_AFFECTED)
    assert _texts(_top(view)[0]) == IN_ORDER


def test_tests_that_share_a_number_stay_apart_and_go_by_name(view, tmp_path):
    scores = {"Second": (1.0, 1.0), "First": (1.0, 1.0)}
    numbers = {"Second": "11.6", "First": "11.6"}
    view.set_report(_report(tmp_path, lambda name, index: completed(scores, numbers=numbers)))
    view.show_stable_check.setChecked(True)

    assert _texts(_top(view)[0]) == ["11.6 First", "11.6 Second"]


def test_a_submission_lists_its_tests_with_numbers_in_order(view, tmp_path):
    view.set_report(_report(tmp_path, _flaky))
    view.set_grouping(Grouping.SUBMISSION)

    [anon_2] = _children(_top(view)[0])

    assert _texts(anon_2)[:2] == ["5.2 Adds", "5.10 Sorts"]


def test_the_detail_dialog_names_the_test_with_its_number(view, tmp_path):
    view.set_report(_report(tmp_path, _flaky))
    opened = []
    view.dialog_launcher = opened.append
    adds = _children(_top(view)[0])[0]
    assert adds.text(0) == "5.2 Adds"
    [anon_2] = _children(adds)
    all_runs = next(row for row in _children(anon_2) if row.text(0) == "All runs")

    view.tree.itemClicked.emit(all_runs, 0)

    [dialog] = opened
    assert dialog.title_label.text() == "anon_2 · 5.2 Adds"
    assert dialog.windowTitle() == "anon_2 · 5.2 Adds"
    # The runs are still found by the bare test name.
    assert dialog.tree.topLevelItemCount() == 2


def test_a_criterion_lists_the_numbered_tests_it_is_built_from(view, tmp_path):
    view.set_report(_report(tmp_path, _flaky, mapping=MAPPING), mapping=MAPPING)
    view.set_grouping(Grouping.CRITERION)

    [criterion] = _children(_top(view)[0])
    built_from = _children(criterion)[0]

    assert criterion.text(0) == "everything"
    assert built_from.text(0) == "Built from"
    assert sorted(_texts(built_from)) == sorted(["5.2 Adds", "5.10 Sorts", "10.1 Prints"])

    # Jumping to a test still finds it, although its row no longer reads as the bare name.
    sorts = next(row for row in _children(built_from) if row.text(0) == "5.10 Sorts")
    view.tree.itemClicked.emit(sorts, 0)

    assert view.grouping is Grouping.TEST
    assert view.tree.currentItem().text(0) == "5.10 Sorts"
