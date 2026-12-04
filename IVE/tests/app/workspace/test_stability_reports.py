from __future__ import annotations

import dataclasses
import json
from datetime import datetime
from pathlib import Path

import pytest

from GAVEL.app.dtos.proxy_grade_mapping import Criterion, ProxyGradeMapping, Tier
from GAVEL.app.dtos.stability import StabilityState
from GAVEL.app.usecases.check_stability import CheckStabilityRequest, CheckStabilityUseCase
from GAVEL.app.workspace.layout import Workspace
from GAVEL.app.workspace.stability_reports import (
    StabilityReportStore,
    report_from_json,
    report_to_json,
)
from tests.fakes.autograder_runner import FakeAutograderRunner, completed, timed_out

MAPPING = ProxyGradeMapping(
    name="test_m1", criteria=(Criterion("adding", (Tier(2.0, all_of=("Adds",)),)),)
)


def _report(tmp_path: Path, started: datetime, flaky: bool = True):
    folder = tmp_path / "extracted"
    folder.mkdir(exist_ok=True)
    for name in ("anon_1", "anon_2"):
        (folder / name).mkdir(exist_ok=True)

    def script(name, index):
        if flaky and name == "anon_2" and index == 1:
            return timed_out(5.0)
        if flaky and name == "anon_2" and index == 2:
            return completed({"Adds": (0.0, 2.0)}, output_tail="x")
        return completed({"Adds": (2.0, 2.0)})

    times = iter([started, started.replace(minute=started.minute + 5)])
    request = CheckStabilityRequest(
        course="ser334_25fc_82931",
        module_number=9,
        autograder="ser334_m9_grader.zip",
        autograder_dir=tmp_path / "grader",
        submission_dirs=tuple(sorted(p for p in folder.iterdir() if p.is_dir())),
        runs=3,
        workers=2,
        timeout_seconds=5.0,
        mapping=MAPPING,
    )
    return CheckStabilityUseCase(FakeAutograderRunner(script), lambda: next(times)).execute(request)


@pytest.fixture
def store(tmp_path: Path) -> StabilityReportStore:
    return StabilityReportStore(Workspace(tmp_path / "workspace"))


def test_a_report_round_trips_through_json(tmp_path):
    report = _report(tmp_path, datetime(2026, 11, 16, 14, 0, 0))

    restored = report_from_json(report_to_json(report))

    assert restored == report
    assert restored.verdict is StabilityState.BROKE
    assert restored.criteria[0].built_from == ("Adds",)


def test_a_test_number_round_trips(tmp_path):
    report = _report(tmp_path, datetime(2026, 11, 16, 14, 0, 0))
    numbered = dataclasses.replace(
        report, tests=tuple(dataclasses.replace(t, number="5.1") for t in report.tests)
    )

    restored = report_from_json(report_to_json(numbered))

    assert restored == numbered
    assert [t.number for t in restored.tests] == ["5.1"]
    assert [t.label for t in restored.tests] == ["5.1 Adds"]


def test_a_report_saved_without_test_numbers_still_opens(tmp_path):
    report = _report(tmp_path, datetime(2026, 11, 16, 14, 0, 0))
    data = json.loads(report_to_json(report))
    for item in (*data["tests"], *data["criteria"]):
        del item["number"]

    restored = report_from_json(json.dumps(data))

    assert restored == report
    assert [t.number for t in restored.tests] == [None]


def test_the_message_of_an_untested_run_round_trips(tmp_path):
    report = _report(tmp_path, datetime(2026, 11, 16, 14, 0, 0))
    first, *rest = report.executions
    untested = dataclasses.replace(
        first, scores=(), message="Error: Cannot find required file(s)", output_tail="checking"
    )
    noted = dataclasses.replace(report, executions=(untested, *rest))

    restored = report_from_json(report_to_json(noted))

    assert restored == noted
    assert restored.executions[0].untested
    assert restored.executions[0].message == "Error: Cannot find required file(s)"


def test_a_report_saved_without_run_messages_still_opens(tmp_path):
    report = _report(tmp_path, datetime(2026, 11, 16, 14, 0, 0))
    data = json.loads(report_to_json(report))
    for execution in data["executions"]:
        del execution["message"]

    restored = report_from_json(json.dumps(data))

    assert restored == report


def test_json_carries_a_schema_version_and_plain_values(tmp_path):
    report = _report(tmp_path, datetime(2026, 11, 16, 14, 0, 0))

    data = json.loads(report_to_json(report))

    assert data["schema_version"] == 1
    assert data["tests"][0]["state"] == "changed"
    assert data["tests"][0]["runs_broke"] == 1
    assert data["executions"][0]["status"] == "completed"


def test_an_unknown_schema_version_is_refused():
    with pytest.raises(ValueError):
        report_from_json(json.dumps({"schema_version": 99}))


def test_save_puts_the_report_under_the_runs_folder(store, tmp_path):
    report = _report(tmp_path, datetime(2026, 11, 16, 14, 0, 0))

    path = store.save(report)

    expected = (
        tmp_path
        / "workspace"
        / "runs"
        / "ser334_25fc_82931"
        / "m9"
        / "ser334_m9_grader.zip"
        / "2026-11-16T14-00-00.json"
    )
    assert path == expected
    assert path.is_file()
    assert store.load(path) == report


def test_list_gives_newest_first_with_a_summary(store, tmp_path):
    older = _report(tmp_path, datetime(2026, 11, 1, 9, 12, 0), flaky=False)
    newer = _report(tmp_path, datetime(2026, 11, 16, 14, 0, 0))
    store.save(older)
    newer_path = store.save(newer)

    summaries = store.list("ser334_25fc_82931", 9, "ser334_m9_grader.zip")

    assert [s.started_at for s in summaries] == ["2026-11-16T14:00:00", "2026-11-01T09:12:00"]
    assert summaries[0].path == newer_path
    assert summaries[0].verdict is StabilityState.BROKE
    assert (summaries[0].runs_completed, summaries[0].runs_requested) == (3, 3)
    assert summaries[0].submissions_broke == 1
    assert summaries[0].tests_changed == 1
    assert summaries[1].verdict is StabilityState.PASS
    assert not summaries[1].cancelled


def test_list_is_empty_for_an_assignment_never_checked(store):
    assert store.list("ser334_25fc_82931", 3, "other.zip") == ()


def test_latest_autograder_is_the_one_of_the_report_saved_last(store, tmp_path):
    assert store.latest_autograder("ser334_25fc_82931", 9) is None
    store.save(_report(tmp_path, datetime(2026, 11, 16, 14, 0, 0)))
    with_other = dataclasses.replace(
        _report(tmp_path, datetime(2026, 11, 17, 9, 0, 0)), autograder="newer_grader.zip"
    )
    store.save(with_other)

    assert store.latest_autograder("ser334_25fc_82931", 9) == "newer_grader.zip"
    assert store.latest_autograder("ser334_25fc_82931", 3) is None


def test_delete_removes_the_report_and_the_folder_once_empty(store, tmp_path):
    first = store.save(_report(tmp_path, datetime(2026, 11, 16, 14, 0, 0)))
    second = store.save(_report(tmp_path, datetime(2026, 11, 17, 9, 0, 0)))

    store.delete(first)

    assert not first.exists()
    assert [s.path for s in store.list("ser334_25fc_82931", 9, "ser334_m9_grader.zip")] == [second]

    store.delete(second)
    store.delete(second)  # already gone: not an error

    assert not second.parent.exists()
    assert store.list("ser334_25fc_82931", 9, "ser334_m9_grader.zip") == ()
    assert store.latest_autograder("ser334_25fc_82931", 9) is None


def test_two_checks_started_in_the_same_second_keep_both_files(store, tmp_path):
    report = _report(tmp_path, datetime(2026, 11, 16, 14, 0, 0))

    first = store.save(report)
    second = store.save(report)

    assert first.name == "2026-11-16T14-00-00.json"
    assert second.name == "2026-11-16T14-00-00-2.json"
    assert len(store.list("ser334_25fc_82931", 9, "ser334_m9_grader.zip")) == 2
