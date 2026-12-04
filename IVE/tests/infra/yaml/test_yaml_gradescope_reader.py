from __future__ import annotations

from pathlib import Path

import pytest

from GAVEL.app.dtos.gradescope import GradescopeSubmission
from GAVEL.infra.yaml.yaml_gradescope_reader import YamlGradescopeReader


@pytest.fixture(scope="module")
def reader() -> YamlGradescopeReader:
    return YamlGradescopeReader()


@pytest.fixture(scope="module")
def submissions(reader: YamlGradescopeReader, data_dir: Path) -> list[GradescopeSubmission]:
    return reader.read(data_dir / "submission_metadata.yml")


class TestYamlGradescopeReader:
    def test_returns_submissions(self, submissions: list[GradescopeSubmission]) -> None:
        assert len(submissions) > 0

    def test_submission_has_submitter(self, submissions: list[GradescopeSubmission]) -> None:
        first = submissions[0]
        assert first.submitter.sid != ""

    def test_submission_has_tests(self, submissions: list[GradescopeSubmission]) -> None:
        first = submissions[0]
        assert len(first.tests) > 0


def test_a_group_submission_keeps_every_member(reader: YamlGradescopeReader, tmp_path: Path):
    path = tmp_path / "group.yml"
    path.write_text(
        "submission_1:\n"
        "  :created_at: 2026-01-01 00:00:00\n"
        "  :submitters:\n"
        "    - {':sid': '1', ':email': 'a@x.edu', ':name': 'A'}\n"
        "    - {':sid': '2', ':email': 'b@x.edu', ':name': 'B'}\n",
        encoding="utf-8",
    )

    (submission,) = reader.read(path)

    assert submission.submitter.sid == "1"
    assert [member.sid for member in submission.co_submitters] == ["2"]


def test_a_submission_with_no_tests_reads_as_having_an_empty_test_list(
    reader: YamlGradescopeReader, tmp_path: Path
) -> None:
    path = tmp_path / "no_tests.yml"
    path.write_text(
        "submission_1:\n"
        "  :created_at: 2026-01-01 00:00:00\n"
        "  :submitters:\n"
        "  - :sid: '1'\n"
        "    :email: student@example.com\n"
        "    :name: Test Student\n"
        "  :results:\n"
        "    output: The autograder could not run.\n"
    )
    [submission] = reader.read(path)
    assert submission.tests == []
    assert submission.output == "The autograder could not run."


def test_submissions_after_a_document_end_marker_are_read(
    reader: YamlGradescopeReader, tmp_path: Path
) -> None:
    submission = (
        "submission_{n}:\n"
        "  :created_at: 2026-01-01 00:00:00\n"
        "  :submitters:\n"
        "  - :sid: '{n}'\n"
        "    :email: student@example.com\n"
        "    :name: Test Student\n"
    )
    path = tmp_path / "document_end.yml"
    path.write_text(submission.format(n=1) + "...\n" + submission.format(n=2), encoding="utf-8")

    assert [s.submission_key for s in reader.read(path)] == ["submission_1", "submission_2"]


def test_non_ascii_names_are_read_as_utf8(reader: YamlGradescopeReader, tmp_path: Path) -> None:
    # Gradescope exports are UTF-8. Several of these bytes are undefined in
    # cp1252, so reading with the Windows locale default would fail.
    name = "Đặng Thị Ngọc"
    path = tmp_path / "non_ascii.yml"
    path.write_bytes(
        (
            "submission_1:\n"
            "  :created_at: 2026-01-01 00:00:00\n"
            "  :submitters:\n"
            "  - :sid: '1'\n"
            "    :email: student@example.com\n"
            f"    :name: {name}\n"
        ).encode()
    )
    [submission] = reader.read(path)
    assert submission.submitter.name == name
