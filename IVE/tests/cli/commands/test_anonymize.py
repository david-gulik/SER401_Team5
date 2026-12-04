import json
from argparse import Namespace
from pathlib import Path
from unittest.mock import Mock

from GAVEL.cli.commands.anonymize import handle_anonymize_run


def make_context():
    ctx = Mock()
    ctx.logger = Mock()
    return ctx


def test_missing_dataset_directory_returns_2(
    tmp_path: Path,
    capsys,
):
    ctx = make_context()

    args = Namespace(
        dataset_dir=str(tmp_path / "does-not-exist"),
    )

    result = handle_anonymize_run(ctx, args)

    captured = capsys.readouterr()

    assert result == 2
    assert "Dataset directory does not exist" in captured.err


def test_missing_consent_form_returns_2(
    tmp_path: Path,
    capsys,
):
    ctx = make_context()

    snapshot_dir = tmp_path / "snapshot"
    snapshot_dir.mkdir()

    args = Namespace(
        dataset_dir=str(snapshot_dir),
    )

    result = handle_anonymize_run(ctx, args)

    captured = capsys.readouterr()

    assert result == 2
    assert "Consent form is missing from the dataset" in captured.err


def write_consent_form(snapshot_dir: Path) -> None:
    original_dir = snapshot_dir / "original"
    original_dir.mkdir(parents=True, exist_ok=True)

    (original_dir / "consent_form.csv").write_text(
        "id,sis_id,name,attempt,leave blank if your name is correct,Do you consent\n"
        "100001,9999999999,Test Student,1,Test Student,True\n",
        encoding="utf-8",
    )


def write_roster(snapshot_dir: Path) -> None:
    (snapshot_dir / "original" / "roster.csv").write_text(
        "ID,Posting ID,First Name,Last Name,Status,Units,"
        "Grade Basis,Program and Plan,Academic Level,ASURITE,"
        "Residency,Zoom Email\n"
        "9999999999,9999999999-001,Test,Student,Enrolled,3,"
        "GRD,SER,Senior,teststudent,Resident,test@example.com\n",
        encoding="utf-8",
    )


def write_gradebook(snapshot_dir: Path) -> None:
    (snapshot_dir / "original" / "gradebook.csv").write_text(
        "Student,ID,SIS Login ID,Section,Module 1: Assignment (7216983)\n"
        "Manual Posting,,,,\n"
        "Points Possible,,,,10\n"
        '"Test Student",100001,teststudent,SER 401,9\n',
        encoding="utf-8",
    )


def write_rubric(snapshot_dir: Path) -> None:
    assignment_dir = snapshot_dir / "original" / "assignments" / "7216983_m1"
    assignment_dir.mkdir(parents=True, exist_ok=True)

    (assignment_dir / "rubric_assessments.json").write_text(
        json.dumps(
            [
                {
                    "student_id": 100001,
                    "submission_id": 9001,
                    "criteria": [
                        {
                            "criterion_id": "crit_1",
                            "points": 4.0,
                            "comments": "Good work",
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )


def test_a_rerun_removes_files_from_an_earlier_run(tmp_path: Path, capsys):
    snapshot_dir = tmp_path / "snapshot"
    write_consent_form(snapshot_dir)
    stale = snapshot_dir / "anonymized" / "gradescope_submissions" / "m1" / "submission_2"
    stale.mkdir(parents=True)
    (stale / "Main.java").write_text("withdrawn student's code", encoding="utf-8")

    result = handle_anonymize_run(make_context(), Namespace(dataset_dir=str(snapshot_dir)))

    assert result == 0
    assert not stale.exists()
    assert (snapshot_dir / "anonymized" / "consent_form.csv").exists()


def test_successful_run_returns_0_and_prints_summary(
    tmp_path: Path,
    capsys,
):
    ctx = make_context()

    snapshot_dir = tmp_path / "snapshot"

    write_consent_form(snapshot_dir)
    write_roster(snapshot_dir)
    write_gradebook(snapshot_dir)
    write_rubric(snapshot_dir)

    args = Namespace(
        dataset_dir=str(snapshot_dir),
    )

    result = handle_anonymize_run(ctx, args)

    captured = capsys.readouterr()

    assert result == 0
    assert "Anonymized dataset written to" in captured.out
    assert (
        "Consent filtering: 1 included, 0 overridden, 0 declined, 0 name blank, 0 possible typo, 0 name mismatch, 0 no response"
    ) in captured.out
    assert "Consent form:" in captured.out
    assert "Roster:" in captured.out
    assert "Gradebook:" in captured.out
    assert "Rubric assessments:" in captured.out
    assert "Assignment submissions: 0 file(s) processed, 0 skipped, 0 excluded" in captured.out

    assert (snapshot_dir / "anonymized" / "consent_form.csv").exists()
    assert (snapshot_dir / "anonymized" / "roster.csv").exists()
    assert (snapshot_dir / "anonymized" / "gradebook.csv").exists()

    assert (
        snapshot_dir / "anonymized" / "assignments" / "7216983_m1" / "rubric_assessments.json"
    ).exists()


def test_partial_run_writes_what_it_can_lists_failures_and_returns_1(
    tmp_path: Path,
    capsys,
):
    ctx = make_context()

    snapshot_dir = tmp_path / "snapshot"

    write_consent_form(snapshot_dir)
    write_roster(snapshot_dir)
    write_gradebook(snapshot_dir)
    write_rubric(snapshot_dir)
    broken = snapshot_dir / "original" / "assignments" / "7216984_m2" / "rubric_assessments.json"
    broken.parent.mkdir(parents=True)
    broken.write_text("[{not json", encoding="utf-8")

    result = handle_anonymize_run(ctx, Namespace(dataset_dir=str(snapshot_dir)))

    captured = capsys.readouterr()

    assert result == 1
    assert "Anonymized dataset written to" in captured.out
    assert "1 file(s) could not be anonymized" in captured.err
    assert "original/assignments/7216984_m2/rubric_assessments.json" in captured.err
    assert (snapshot_dir / "anonymized" / "gradebook.csv").exists()
