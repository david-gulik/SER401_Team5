import json
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from GAVEL.infra.autograders.parallel_autograder_client import (
    AutograderRunFailed,
    Language,
    _autograder_language,
    _detect_language,
    _remove_worker,
    autograde_submissions_folder,
    grade_one_submission,
)


def test_detect_java(tmp_path):
    (tmp_path / "Student.java").write_text("class Student {}")

    assert _detect_language(tmp_path) == Language.JAVA


def test_detect_c(tmp_path):
    (tmp_path / "main.c").write_text("int main(){}")

    assert _detect_language(tmp_path) == Language.C


def test_detect_none(tmp_path):
    (tmp_path / "notes.txt").write_text("hello")

    assert _detect_language(tmp_path) is None


def test_remove_worker(tmp_path):
    worker = tmp_path / "worker"
    worker.mkdir()

    file = worker / "test.txt"
    file.write_text("hello")

    _remove_worker(worker)

    assert not worker.exists()


@patch("GAVEL.infra.autograders.parallel_autograder_client.subprocess.run")
def test_java_success(mock_run, tmp_path):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"

    input_dir.mkdir()
    output_dir.mkdir()

    source_dir = autograder_dir / "src"
    source_dir.mkdir(parents=True)

    autograder_dir.mkdir(exist_ok=True)

    (input_dir / "Student.java").write_text("public class Student {}")

    config = {
        "project_location": "/autograder/source/src/",
        "files_required": ["Student.java"],
    }

    mock_run.return_value = Mock(
        returncode=0,
        stdout=json.dumps({"score": 100}),
        stderr="",
    )

    result = grade_one_submission(
        "Student.java",
        config,
        Language.JAVA,
        str(autograder_dir),
        str(input_dir),
        str(output_dir),
    )

    assert "done" in result

    output_file = output_dir / "Student.json"

    assert output_file.exists()

    with open(output_file, encoding="utf-8") as f:
        data = json.load(f)

    assert data["score"] == 100


@patch("GAVEL.infra.autograders.parallel_autograder_client.subprocess.run")
def test_java_maven_failure(mock_run, tmp_path):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"

    input_dir.mkdir()
    output_dir.mkdir()
    autograder_dir.mkdir()

    (input_dir / "Student.java").write_text("bad")

    config = {
        "project_location": "/autograder/source/src/",
        "files_required": ["Student.java"],
    }

    mock_run.return_value = Mock(
        returncode=1,
        stdout="",
        stderr="compile failed",
    )

    with pytest.raises(AutograderRunFailed) as exc:
        grade_one_submission(
            "Student.java",
            config,
            Language.JAVA,
            str(autograder_dir),
            str(input_dir),
            str(output_dir),
        )

    assert exc.value.returncode == 1


@patch("GAVEL.infra.autograders.parallel_autograder_client.subprocess.run")
def test_java_invalid_json(mock_run, tmp_path):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"

    input_dir.mkdir()
    output_dir.mkdir()
    autograder_dir.mkdir()

    (input_dir / "Student.java").write_text("test")

    config = {
        "project_location": "/autograder/source/src/",
        "files_required": ["Student.java"],
    }

    mock_run.return_value = Mock(
        returncode=0,
        stdout="not json",
        stderr="",
    )

    with pytest.raises(AutograderRunFailed):
        grade_one_submission(
            "Student.java",
            config,
            Language.JAVA,
            str(autograder_dir),
            str(input_dir),
            str(output_dir),
        )


def test_java_output_exists(tmp_path):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"

    input_dir.mkdir()
    output_dir.mkdir()
    autograder_dir.mkdir()

    (input_dir / "Student.java").write_text("test")

    (output_dir / "Student.json").write_text("{}")

    config = {
        "project_location": "/autograder/source/src/",
        "files_required": ["Student.java"],
    }

    result = grade_one_submission(
        "Student.java",
        config,
        Language.JAVA,
        str(autograder_dir),
        str(input_dir),
        str(output_dir),
    )

    assert result == "Student.java: already exists"


@patch(
    "GAVEL.infra.autograders.parallel_autograder_client._docker_available",
    new=lambda: True,
)
@patch("GAVEL.infra.autograders.parallel_autograder_client.subprocess.run")
def test_c_success(mock_run, tmp_path):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"

    input_dir.mkdir()
    output_dir.mkdir()
    autograder_dir.mkdir()

    submission = input_dir / "student1"
    submission.mkdir()

    (submission / "main.c").write_text("int main(){}")

    config = {
        "project_location": "submission",
        "files_required": ["main.c"],
    }

    def create_results(*args, **kwargs):

        mount_arg = next(x for x in args[0] if str(x).startswith("type=bind"))

        worker_root = mount_arg.split("source=")[1].split(",target=")[0]

        results = Path(worker_root) / "results" / "results.json"

        results.parent.mkdir(exist_ok=True)

        results.write_text(json.dumps({"score": 95}))

        return Mock(
            returncode=0,
            stdout="ok",
            stderr="",
        )

    mock_run.side_effect = create_results

    result = grade_one_submission(
        "student1",
        config,
        Language.C,
        str(autograder_dir),
        str(input_dir),
        str(output_dir),
    )

    assert "done" in result


@patch(
    "GAVEL.infra.autograders.parallel_autograder_client._docker_available",
    new=lambda: True,
)
@patch("GAVEL.infra.autograders.parallel_autograder_client.subprocess.run")
def test_c_docker_failure(mock_run, tmp_path):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"

    input_dir.mkdir()
    output_dir.mkdir()
    autograder_dir.mkdir()

    submission = input_dir / "s1"
    submission.mkdir()

    (submission / "main.c").write_text("test")

    config = {
        "project_location": "submission",
        "files_required": ["main.c"],
    }

    mock_run.return_value = Mock(
        returncode=125,
        stdout="",
        stderr="docker error",
    )

    with pytest.raises(AutograderRunFailed) as exc:
        grade_one_submission(
            "s1",
            config,
            Language.C,
            str(autograder_dir),
            str(input_dir),
            str(output_dir),
        )

    assert exc.value.returncode == 125


@patch(
    "GAVEL.infra.autograders.parallel_autograder_client._docker_available",
    new=lambda: True,
)
@patch("GAVEL.infra.autograders.parallel_autograder_client.subprocess.run")
def test_c_no_results_file(mock_run, tmp_path):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"

    input_dir.mkdir()
    output_dir.mkdir()
    autograder_dir.mkdir()

    submission = input_dir / "s1"
    submission.mkdir()

    (submission / "main.c").write_text("test")

    config = {
        "project_location": "submission",
        "files_required": ["main.c"],
    }

    mock_run.return_value = Mock(
        returncode=0,
        stdout="ok",
        stderr="",
    )

    with pytest.raises(AutograderRunFailed, match="produced no results"):
        grade_one_submission(
            "s1",
            config,
            Language.C,
            str(autograder_dir),
            str(input_dir),
            str(output_dir),
        )


@patch("GAVEL.infra.autograders.parallel_autograder_client.grade_one_submission")
@patch("GAVEL.infra.autograders.parallel_autograder_client.ProcessPoolExecutor")
def test_required_files_backward_compatibility(
    mock_pool,
    mock_grade,
    tmp_path,
):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"

    input_dir.mkdir()
    output_dir.mkdir()
    autograder_dir.mkdir()

    (input_dir / "student1").mkdir()

    config = {"required_files": ["main.c"]}

    with open(
        autograder_dir / "config.json",
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(config, f)

    future = type(
        "Future",
        (),
        {"result": lambda self: "done"},
    )()

    pool = mock_pool.return_value.__enter__.return_value

    pool.submit.return_value = future

    with patch(
        "GAVEL.infra.autograders.parallel_autograder_client.as_completed",
        return_value=[future],
    ):
        runtime = autograde_submissions_folder(
            input_dir,
            output_dir,
            autograder_dir,
        )

    assert isinstance(runtime, float)


OPTIONAL_FILE_CONFIG = {
    "project_location": "/autograder/source/src/",
    "files_required": ["CompletedList.java"],
    "files_optional": ["DoubleLinearNode.java"],
}


def _maven_that_notes_the_project_files(seen: dict[str, str]):
    """A stand-in for Maven that records the project folder as it finds it."""

    def run(*args, cwd, **kwargs):
        for file in (Path(cwd) / "src").iterdir():
            seen[file.name] = file.read_text()
        return Mock(returncode=0, stdout=json.dumps({"score": 1}), stderr="")

    return run


@patch("GAVEL.infra.autograders.parallel_autograder_client.subprocess.run")
def test_java_folder_submission_copies_optional_files(mock_run, tmp_path):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"
    submission_dir = input_dir / "submission_1"

    submission_dir.mkdir(parents=True)
    output_dir.mkdir()
    (autograder_dir / "src").mkdir(parents=True)

    (submission_dir / "CompletedList.java").write_text("uses DoubleLinearNode")
    (submission_dir / "DoubleLinearNode.java").write_text("the student's node")
    (submission_dir / "Notes.txt").write_text("not part of the project")

    seen: dict[str, str] = {}
    mock_run.side_effect = _maven_that_notes_the_project_files(seen)

    grade_one_submission(
        "submission_1",
        OPTIONAL_FILE_CONFIG,
        Language.JAVA,
        str(autograder_dir),
        str(input_dir),
        str(output_dir),
    )

    assert seen == {
        "CompletedList.java": "uses DoubleLinearNode",
        "DoubleLinearNode.java": "the student's node",
    }


@patch("GAVEL.infra.autograders.parallel_autograder_client.subprocess.run")
def test_java_folder_submission_without_optional_file_keeps_autograders_copy(mock_run, tmp_path):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"
    submission_dir = input_dir / "submission_1"

    submission_dir.mkdir(parents=True)
    output_dir.mkdir()
    (autograder_dir / "src").mkdir(parents=True)

    (autograder_dir / "src" / "DoubleLinearNode.java").write_text("the autograder's node")
    (submission_dir / "CompletedList.java").write_text("uses DoubleLinearNode")

    seen: dict[str, str] = {}
    mock_run.side_effect = _maven_that_notes_the_project_files(seen)

    grade_one_submission(
        "submission_1",
        OPTIONAL_FILE_CONFIG,
        Language.JAVA,
        str(autograder_dir),
        str(input_dir),
        str(output_dir),
    )

    assert seen == {
        "CompletedList.java": "uses DoubleLinearNode",
        "DoubleLinearNode.java": "the autograder's node",
    }


@patch("GAVEL.infra.autograders.parallel_autograder_client.subprocess.run")
def test_java_zip_submission_extracts_optional_files(mock_run, tmp_path):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"

    input_dir.mkdir()
    output_dir.mkdir()
    (autograder_dir / "src").mkdir(parents=True)

    with zipfile.ZipFile(input_dir / "submission_1.zip", "w") as archive:
        archive.writestr("CompletedList.java", "uses DoubleLinearNode")
        archive.writestr("DoubleLinearNode.java", "the student's node")
        archive.writestr("Notes.txt", "not part of the project")

    seen: dict[str, str] = {}
    mock_run.side_effect = _maven_that_notes_the_project_files(seen)

    grade_one_submission(
        "submission_1.zip",
        OPTIONAL_FILE_CONFIG,
        Language.JAVA,
        str(autograder_dir),
        str(input_dir),
        str(output_dir),
    )

    assert seen == {
        "CompletedList.java": "uses DoubleLinearNode",
        "DoubleLinearNode.java": "the student's node",
    }


def test_autograder_language_comes_from_its_required_files():

    assert _autograder_language({"files_required": ["CompletedList.java"]}) is Language.JAVA
    assert _autograder_language({"required_files": ["CompletedScheduler.c"]}) is Language.C
    assert _autograder_language({"files_required": ["answer.txt"]}) is None
    assert _autograder_language({}) is None


@patch("GAVEL.infra.autograders.parallel_autograder_client.grade_one_submission")
@patch("GAVEL.infra.autograders.parallel_autograder_client.ProcessPoolExecutor")
def test_java_files_handed_in_to_a_c_autograder_are_graded_as_c(
    mock_pool,
    mock_grade,
    tmp_path,
):

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    autograder_dir = tmp_path / "autograder"

    (input_dir / "student1").mkdir(parents=True)
    output_dir.mkdir()
    autograder_dir.mkdir()

    (input_dir / "student1" / "CompletedList.java").write_text("class CompletedList {}")

    with open(autograder_dir / "config.json", "w", encoding="utf-8") as f:
        json.dump({"required_files": ["CompletedScheduler.c"]}, f)

    future = type(
        "Future",
        (),
        {"result": lambda self: "done"},
    )()

    pool = mock_pool.return_value.__enter__.return_value

    pool.submit.return_value = future

    with patch(
        "GAVEL.infra.autograders.parallel_autograder_client.as_completed",
        return_value=[future],
    ):
        autograde_submissions_folder(
            input_dir,
            output_dir,
            autograder_dir,
        )

    language = pool.submit.call_args.args[3]

    assert language is Language.C
