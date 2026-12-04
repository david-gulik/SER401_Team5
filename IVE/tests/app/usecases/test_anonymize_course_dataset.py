import json
import os
import time
import zipfile
from pathlib import Path

import pytest

from GAVEL.app.dtos.consent_decision import ConsentStatus
from GAVEL.app.dtos.course_summary import AnonymizationStatus
from GAVEL.app.usecases import list_workspace_courses
from GAVEL.app.usecases.anonymize_assignment_submissions import (
    AnonymizeAssignmentSubmissionsUseCase,
)
from GAVEL.app.usecases.anonymize_consent_form import AnonymizeConsentFormUseCase
from GAVEL.app.usecases.anonymize_course_dataset import (
    AnonymizeCourseDatasetRequest,
    AnonymizeCourseDatasetUseCase,
)
from GAVEL.app.usecases.anonymize_gradebook import AnonymizeGradebookUseCase
from GAVEL.app.usecases.anonymize_gradescope_submissions import (
    AnonymizeGradescopeSubmissionsUseCase,
)
from GAVEL.app.usecases.anonymize_gradescope_yml import AnonymizeGradescopeYMLUseCase
from GAVEL.app.usecases.anonymize_roster import AnonymizeRosterUseCase
from GAVEL.app.usecases.anonymize_rubric_assessment import (
    AnonymizeRubricAssessmentUseCase,
)
from GAVEL.app.usecases.downselect_consented_students import (
    DownselectConsentedStudentsUseCase,
)
from GAVEL.app.usecases.generate_anonymous_id_map import (
    GenerateAnonymousIdMapRequest,
    GenerateAnonymousIdMapUseCase,
)
from GAVEL.app.usecases.list_workspace_courses import (
    ListWorkspaceCoursesRequest,
    ListWorkspaceCoursesUseCase,
)
from GAVEL.app.usecases.proxy_grade.submission_matching import (
    gradebook_rows_by_login,
    student_key,
)
from GAVEL.app.workspace.layout import CourseFolder, CourseKey
from GAVEL.app.workspace.manifest import load_manifest
from GAVEL.app.workspace.recording import record, sha256_of
from GAVEL.infra.csv.canvas_consent_form_csv_reader import (
    CanvasConsentFormCSVReader,
)
from GAVEL.infra.csv.canvas_gradebook_csv_reader import LegacyGradebookCSVReader
from GAVEL.infra.csv.canvas_roster_csv_reader import CanvasRosterCSVReader
from GAVEL.infra.json.rubric_assessment_json_reader import (
    RubricAssessmentJSONReader,
)
from GAVEL.infra.yaml.yaml_gradescope_reader import YamlGradescopeReader


def make_use_case(**overrides) -> AnonymizeCourseDatasetUseCase:
    parts = {
        "consent_form_reader": CanvasConsentFormCSVReader(),
        "downselect_use_case": DownselectConsentedStudentsUseCase(),
        "id_map_use_case": GenerateAnonymousIdMapUseCase(),
        "roster_reader": CanvasRosterCSVReader(),
        "anonymize_roster_use_case": AnonymizeRosterUseCase(),
        "gradebook_reader": LegacyGradebookCSVReader(),
        "anonymize_gradebook_use_case": AnonymizeGradebookUseCase(),
        "anonymize_consent_form_use_case": AnonymizeConsentFormUseCase(),
        "rubric_reader": RubricAssessmentJSONReader(),
        "anonymize_rubric_use_case": AnonymizeRubricAssessmentUseCase(),
        "gradescope_reader": YamlGradescopeReader(),
        "anonymize_gradescope_use_case": AnonymizeGradescopeSubmissionsUseCase(),
        "anonymize_gradescope_yml_use_case": AnonymizeGradescopeYMLUseCase(),
        "anonymize_assignment_submissions_use_case": AnonymizeAssignmentSubmissionsUseCase(),
    }
    return AnonymizeCourseDatasetUseCase(**{**parts, **overrides})


@pytest.fixture
def use_case() -> AnonymizeCourseDatasetUseCase:
    return make_use_case()


def write_consent_form(snapshot_dir: Path) -> None:
    original_dir = snapshot_dir / "original"
    original_dir.mkdir(parents=True, exist_ok=True)

    consent_path = original_dir / "consent_form.csv"

    consent_path.write_text(
        "id,sis_id,name,attempt,leave blank if your name is correct,Do you consent\n"
        "100001,9999999999,Test Student,1,Test Student,True\n",
        encoding="utf-8",
    )


def write_roster(snapshot_dir: Path) -> None:
    roster_path = snapshot_dir / "original" / "roster.csv"

    roster_path.write_text(
        "ID,Posting ID,First Name,Last Name,Status,Units,"
        "Grade Basis,Program and Plan,Academic Level,ASURITE,"
        "Residency,Zoom Email\n"
        "9999999999,9999999999-001,Test,Student,Enrolled,3,"
        "GRD,SER,Senior,teststudent,Resident,test@example.com\n",
        encoding="utf-8",
    )


def write_gradebook(snapshot_dir: Path) -> None:
    gradebook_path = snapshot_dir / "original" / "gradebook.csv"

    gradebook_path.write_text(
        "Student,ID,SIS Login ID,Section,Module 1: Assignment (7216983)\n"
        "Manual Posting,,,,\n"
        "Points Possible,,,,10\n"
        '"Test Student",100001,teststudent,SER 401,9\n',
        encoding="utf-8",
    )


def write_rubric(snapshot_dir: Path) -> Path:
    assignment_dir = snapshot_dir / "original" / "assignments" / "7216983_m1"
    assignment_dir.mkdir(parents=True, exist_ok=True)

    rubric_path = assignment_dir / "rubric_assessments.json"

    rubric_path.write_text(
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

    return rubric_path


def write_gradescope_submissions(snapshot_dir: Path) -> None:
    extracted_dir = (
        snapshot_dir
        / "original"
        / "gradescope_submissions"
        / "m1"
        / "extracted"
        / "assignment_123_export"
    )
    extracted_dir.mkdir(parents=True, exist_ok=True)

    metadata_path = extracted_dir / "submission_metadata.yml"

    metadata_path.write_text(
        """
submission_1:
  :submitters:
    - :sid: "9999999999"
      :email: "test@example.com"
      :name: "Test Student"
  :created_at: 2026-10-07 12:00:00
  :results:
    tests: []

submission_2:
  :submitters:
    - :sid: "8888888888"
      :email: "other@example.com"
      :name: "Other Student"
  :created_at: 2026-10-07 12:00:00
  :results:
    tests: []
""".strip(),
        encoding="utf-8",
    )

    included_dir = extracted_dir / "submission_1"
    included_dir.mkdir()
    (included_dir / "Main.java").write_text(
        "class Main { // remove me\n}\n",
        encoding="utf-8",
    )

    excluded_dir = extracted_dir / "submission_2"
    excluded_dir.mkdir()
    (excluded_dir / "Main.java").write_text(
        "class Main { // should never be included\n}\n",
        encoding="utf-8",
    )


def write_consent_form_with_declined_student(snapshot_dir: Path) -> None:
    original_dir = snapshot_dir / "original"
    original_dir.mkdir(parents=True, exist_ok=True)

    (original_dir / "consent_form.csv").write_text(
        "id,sis_id,name,attempt,leave blank if your name is correct,Do you consent\n"
        "100001,9999999999,Test Student,1,Test Student,True\n"
        "100002,9999999998,Declined Student,1,Declined Student,False\n",
        encoding="utf-8",
    )


def write_rubric_with_declined_student(snapshot_dir: Path) -> None:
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
                },
                {
                    "student_id": 100002,
                    "submission_id": 9002,
                    "criteria": [
                        {
                            "criterion_id": "crit_1",
                            "points": 2.0,
                            "comments": "Should be excluded",
                        }
                    ],
                },
            ]
        ),
        encoding="utf-8",
    )


class TestValidation:
    def test_missing_consent_form_raises_error(
        self,
        use_case,
        tmp_path: Path,
    ):
        original_dir = tmp_path / "original"
        original_dir.mkdir()

        request = AnonymizeCourseDatasetRequest(
            snapshot_dir=tmp_path,
            seed=42,
        )

        with pytest.raises(
            ValueError,
            match="Consent form is missing from the dataset",
        ):
            use_case.execute(request)


class TestMissingArtifacts:
    def test_missing_roster_is_skipped(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form(tmp_path)

        request = AnonymizeCourseDatasetRequest(
            snapshot_dir=tmp_path,
            seed=42,
        )

        result = use_case.execute(request)

        assert result.roster.processed_count == 0
        assert result.roster.skipped_count == 1
        assert result.roster.excluded_count == 0

    def test_missing_gradebook_is_skipped(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form(tmp_path)

        request = AnonymizeCourseDatasetRequest(
            snapshot_dir=tmp_path,
            seed=42,
        )

        result = use_case.execute(request)

        assert result.gradebook.processed_count == 0
        assert result.gradebook.skipped_count == 1
        assert result.gradebook.excluded_count == 0

    def test_no_rubric_files_returns_zero_counts(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form(tmp_path)

        request = AnonymizeCourseDatasetRequest(
            snapshot_dir=tmp_path,
            seed=42,
        )

        result = use_case.execute(request)

        assert result.rubric_assessment.processed_count == 0
        assert result.rubric_assessment.skipped_count == 0
        assert result.rubric_assessment.excluded_count == 0


class TestFullPipeline:
    def test_shared_anonymous_id_across_outputs(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form(tmp_path)
        write_roster(tmp_path)
        write_gradebook(tmp_path)
        write_rubric(tmp_path)

        request = AnonymizeCourseDatasetRequest(
            snapshot_dir=tmp_path,
            seed=42,
        )

        result = use_case.execute(request)

        output_dir = tmp_path / "anonymized"

        assert (output_dir / "consent_form.csv").exists()
        assert (output_dir / "roster.csv").exists()
        assert (output_dir / "gradebook.csv").exists()

        rubric_output = output_dir / "assignments" / "7216983_m1" / "rubric_assessments.json"

        assert rubric_output.exists()

        roster_students = CanvasRosterCSVReader().read(output_dir / "roster.csv")
        anonymous_roster_id = int(roster_students[0].id)

        gradebook = LegacyGradebookCSVReader().parse(output_dir / "gradebook.csv")
        anonymous_gradebook_id = gradebook.rows[0].canvas_id

        rubric_data = json.loads(rubric_output.read_text(encoding="utf-8"))
        anonymous_rubric_id = rubric_data[0]["student_id"]

        assert anonymous_roster_id == anonymous_gradebook_id
        assert anonymous_roster_id == anonymous_rubric_id

        assert result.roster.processed_count == 1
        assert result.gradebook.processed_count == 1
        assert result.rubric_assessment.processed_count == 1

    def test_gradescope_only_includes_consented_students(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form(tmp_path)
        write_gradescope_submissions(tmp_path)

        request = AnonymizeCourseDatasetRequest(
            snapshot_dir=tmp_path,
            seed=42,
        )

        use_case.execute(request)

        output_dir = tmp_path / "anonymized" / "gradescope_submissions" / "m1"

        included_file = output_dir / "submission_1" / "Main.java"
        excluded_file = output_dir / "submission_2" / "Main.java"

        assert included_file.exists()
        assert not excluded_file.exists()

        cleaned = included_file.read_text(encoding="utf-8")
        assert "// remove me" not in cleaned
        assert "class Main" in cleaned

    def test_a_group_submission_needs_every_member_to_consent(
        self,
        use_case,
        tmp_path: Path,
    ):
        original = tmp_path / "original"
        original.mkdir(parents=True)
        (original / "consent_form.csv").write_text(
            "id,sis_id,name,attempt,leave blank if your name is correct,Do you consent\n"
            "100001,9999999999,Test Student,1,Test Student,True\n"
            "100003,7777777777,Pair Student,1,Pair Student,True\n",
            encoding="utf-8",
        )
        extracted = original / "gradescope_submissions" / "m1" / "extracted" / "export"
        extracted.mkdir(parents=True)
        # submission_1 pairs two consenting students; submission_2 pairs a
        # consenting student with one who never consented.
        (extracted / "submission_metadata.yml").write_text(
            """
submission_1:
  :submitters:
    - :sid: "9999999999"
      :email: "test@example.com"
      :name: "Test Student"
    - :sid: "7777777777"
      :email: "pair@example.com"
      :name: "Pair Student"
  :created_at: 2026-10-07 12:00:00
  :results:
    tests: []
submission_2:
  :submitters:
    - :sid: "9999999999"
      :email: "test@example.com"
      :name: "Test Student"
    - :sid: "8888888888"
      :email: "other@example.com"
      :name: "Other Student"
  :created_at: 2026-10-07 12:00:00
  :results:
    tests: []
""".strip(),
            encoding="utf-8",
        )
        for key in ("submission_1", "submission_2"):
            (extracted / key).mkdir()
            (extracted / key / "Main.java").write_text("class Main {}\n", encoding="utf-8")

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=tmp_path, seed=42))

        assert not result.failures
        module = tmp_path / "anonymized" / "gradescope_submissions" / "m1"
        assert (module / "submission_1" / "Main.java").exists()
        assert not (module / "submission_2").exists()
        metadata = (module / "submission_metadata.yml").read_text(encoding="utf-8")
        assert "submission_2" not in metadata
        for private in ("9999999999", "7777777777", "8888888888", "Student", "example.com"):
            assert private not in metadata
        kept = YamlGradescopeReader().read(module / "submission_metadata.yml")
        assert [s.submission_key for s in kept] == ["submission_1"]
        assert len(kept[0].co_submitters) == 1

    def test_anonymized_submitter_matches_their_gradebook_row_and_roster_entry(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form(tmp_path)
        write_roster(tmp_path)
        write_gradebook(tmp_path)
        write_gradescope_submissions(tmp_path)

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=tmp_path, seed=42))

        output_dir = tmp_path / "anonymized"
        submissions = YamlGradescopeReader().read(
            output_dir / "gradescope_submissions" / "m1" / "submission_metadata.yml"
        )
        gradebook = LegacyGradebookCSVReader().parse(output_dir / "gradebook.csv")
        roster_students = CanvasRosterCSVReader().read(output_dir / "roster.csv")

        assert len(submissions) == 1
        login = student_key(submissions[0].submitter.email)

        assert login in gradebook_rows_by_login(gradebook)
        assert login == roster_students[0].asurite

    def test_rubric_is_anonymized_and_preserves_assessment_data(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form(tmp_path)
        write_rubric(tmp_path)

        request = AnonymizeCourseDatasetRequest(
            snapshot_dir=tmp_path,
            seed=42,
        )

        result = use_case.execute(request)

        rubric_output = (
            tmp_path / "anonymized" / "assignments" / "7216983_m1" / "rubric_assessments.json"
        )

        assert rubric_output.exists()

        rubric_data = json.loads(rubric_output.read_text(encoding="utf-8"))

        assert len(rubric_data) == 1

        rubric_entry = rubric_data[0]

        id_map_result = GenerateAnonymousIdMapUseCase().execute(
            GenerateAnonymousIdMapRequest(
                student_ids={100001},
                seed=42,
            )
        )

        expected_anonymous_id = id_map_result.id_map[100001]

        assert rubric_entry["student_id"] == expected_anonymous_id
        assert rubric_entry["submission_id"] == 300000000 + expected_anonymous_id

        assert rubric_entry["criteria"][0]["criterion_id"] == "crit_1"
        assert rubric_entry["criteria"][0]["points"] == 4.0
        assert rubric_entry["criteria"][0]["comments"] == "Good work"

        assert result.rubric_assessment.processed_count == 1
        assert result.rubric_assessment.skipped_count == 0

    def test_rubric_definition_is_copied_alongside_assessments(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form(tmp_path)
        write_rubric(tmp_path)
        definition_text = json.dumps({"rubric_id": "1", "criteria": []})
        (
            tmp_path / "original" / "assignments" / "7216983_m1" / "rubric_definition.json"
        ).write_text(definition_text, encoding="utf-8")

        use_case.execute(
            AnonymizeCourseDatasetRequest(
                snapshot_dir=tmp_path,
                seed=42,
            )
        )

        definition_output = (
            tmp_path / "anonymized" / "assignments" / "7216983_m1" / "rubric_definition.json"
        )

        assert definition_output.exists()
        assert definition_output.read_text(encoding="utf-8") == definition_text

    def test_missing_rubric_definition_does_not_block_anonymization(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form(tmp_path)
        write_rubric(tmp_path)

        result = use_case.execute(
            AnonymizeCourseDatasetRequest(
                snapshot_dir=tmp_path,
                seed=42,
            )
        )

        definition_output = (
            tmp_path / "anonymized" / "assignments" / "7216983_m1" / "rubric_definition.json"
        )

        assert not definition_output.exists()
        assert result.rubric_assessment.processed_count == 1

    def test_rubric_excludes_declined_student(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form_with_declined_student(tmp_path)
        write_rubric_with_declined_student(tmp_path)

        result = use_case.execute(
            AnonymizeCourseDatasetRequest(
                snapshot_dir=tmp_path,
                seed=42,
            )
        )

        rubric_output = (
            tmp_path / "anonymized" / "assignments" / "7216983_m1" / "rubric_assessments.json"
        )

        rubric_data = json.loads(rubric_output.read_text(encoding="utf-8"))

        assert len(rubric_data) == 1

        rubric_entry = rubric_data[0]

        assert rubric_entry["criteria"][0]["comments"] == "Good work"

        assert all(
            entry["criteria"][0]["comments"] != "Should be excluded" for entry in rubric_data
        )

        assert result.rubric_assessment.processed_count == 1
        assert result.rubric_assessment.skipped_count == 1


class TestConsentDecisions:
    def test_result_reports_why_each_student_was_left_out(
        self,
        use_case,
        tmp_path: Path,
    ):
        original_dir = tmp_path / "original"
        original_dir.mkdir(parents=True)

        (original_dir / "consent_form.csv").write_text(
            "id,sis_id,name,attempt,leave blank if your name is correct,Do you consent\n"
            "100001,9999999991,Test Student,1,Test Student,True\n"
            "100002,9999999992,Other Student,1,Other Student,False\n",
            encoding="utf-8",
        )

        (original_dir / "roster.csv").write_text(
            "ID,Posting ID,First Name,Last Name,Status,Units,"
            "Grade Basis,Program and Plan,Academic Level,ASURITE,"
            "Residency,Zoom Email\n"
            "9999999991,9999999991-001,Test,Student,Enrolled,3,"
            "GRD,SER,Senior,teststudent,Resident,test@example.com\n"
            "9999999992,9999999992-001,Other,Student,Enrolled,3,"
            "GRD,SER,Senior,otherstudent,Resident,other@example.com\n"
            "9999999993,9999999993-001,Silent,Student,Enrolled,3,"
            "GRD,SER,Senior,silentstudent,Resident,silent@example.com\n",
            encoding="utf-8",
        )

        result = use_case.execute(
            AnonymizeCourseDatasetRequest(
                snapshot_dir=tmp_path,
                seed=42,
            )
        )

        statuses = {decision.sis_id: decision.status for decision in result.consent_decisions}

        assert statuses == {
            9999999991: ConsentStatus.INCLUDED,
            9999999992: ConsentStatus.DECLINED,
            9999999993: ConsentStatus.NO_RESPONSE,
        }
        assert result.roster.processed_count == 1

    def test_without_roster_only_respondents_have_decisions(
        self,
        use_case,
        tmp_path: Path,
    ):
        write_consent_form(tmp_path)

        result = use_case.execute(
            AnonymizeCourseDatasetRequest(
                snapshot_dir=tmp_path,
                seed=42,
            )
        )

        assert [decision.status for decision in result.consent_decisions] == [
            ConsentStatus.INCLUDED,
        ]


class TestReplaceExisting:
    def test_stale_files_are_kept_by_default(self, use_case, tmp_path: Path):
        write_consent_form(tmp_path)
        stale = tmp_path / "anonymized" / "assignments" / "old" / "rubric_assessments.json"
        stale.parent.mkdir(parents=True)
        stale.write_text("[]", encoding="utf-8")

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=tmp_path, seed=42))

        assert stale.exists()

    def test_replace_existing_clears_anonymized_first(self, use_case, tmp_path: Path):
        write_consent_form(tmp_path)
        stale = tmp_path / "anonymized" / "assignments" / "old" / "rubric_assessments.json"
        stale.parent.mkdir(parents=True)
        stale.write_text("[]", encoding="utf-8")

        use_case.execute(
            AnonymizeCourseDatasetRequest(snapshot_dir=tmp_path, seed=42, replace_existing=True)
        )

        assert not stale.exists()
        assert (tmp_path / "anonymized" / "consent_form.csv").exists()

    def test_replace_existing_keeps_autograder_results(self, use_case, tmp_path: Path):
        write_consent_form(tmp_path)
        anonymized = tmp_path / "anonymized"
        evaluation = anonymized / "evaluations" / "m1" / "run_a" / "submission_1.json"
        report = anonymized / "reports" / "run_a_vs_run_b" / "summary.txt"
        stale = anonymized / "gradescope_submissions" / "m1" / "submission_2" / "Main.java"
        for path in (evaluation, report, stale):
            path.parent.mkdir(parents=True)
            path.write_text("x", encoding="utf-8")

        use_case.execute(
            AnonymizeCourseDatasetRequest(snapshot_dir=tmp_path, seed=42, replace_existing=True)
        )

        assert evaluation.exists()
        assert report.exists()
        assert not stale.exists()

    def test_missing_consent_form_leaves_anonymized_untouched(self, use_case, tmp_path: Path):
        (tmp_path / "original").mkdir()
        kept = tmp_path / "anonymized" / "roster.csv"
        kept.parent.mkdir()
        kept.write_text("x", encoding="utf-8")

        with pytest.raises(ValueError):
            use_case.execute(
                AnonymizeCourseDatasetRequest(snapshot_dir=tmp_path, replace_existing=True)
            )

        assert kept.exists()

    def test_missing_consent_form_does_not_create_anonymized(self, use_case, tmp_path: Path):
        (tmp_path / "original").mkdir()

        with pytest.raises(ValueError):
            use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=tmp_path))

        assert not (tmp_path / "anonymized").exists()


class TestRecordsSources:
    @pytest.fixture
    def course_dir(self, tmp_path: Path) -> Path:
        course_dir = tmp_path / "courses" / "ser222_26f_11111"
        write_consent_form(course_dir)
        write_roster(course_dir)
        write_rubric(course_dir)
        return course_dir

    def test_hash_of_each_input_is_recorded_in_the_manifest(self, use_case, course_dir: Path):
        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        anonymization = load_manifest(course_dir / "manifest.json").anonymization
        assert {s.path: s.sha256 for s in anonymization.sources} == {
            path: sha256_of(course_dir / path)
            for path in (
                "original/assignments/7216983_m1/rubric_assessments.json",
                "original/consent_form.csv",
                "original/roster.csv",
            )
        }

    def test_existing_manifest_keeps_its_downloads(self, use_case, course_dir: Path):
        folder = CourseFolder(course_dir, CourseKey.parse(course_dir.name))
        record(folder, "roster", course_dir / "original" / "roster.csv")

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        manifest = load_manifest(course_dir / "manifest.json")
        assert manifest.artifact("original/roster.csv") is not None
        assert manifest.anonymization is not None

    def test_folder_not_named_like_a_course_gets_no_manifest(self, use_case, tmp_path: Path):
        write_consent_form(tmp_path)

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=tmp_path, seed=42))

        assert not (tmp_path / "manifest.json").exists()

    def test_freshly_anonymized_course_lists_as_up_to_date(self, use_case, course_dir: Path):
        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        (course,) = (
            ListWorkspaceCoursesUseCase()
            .execute(ListWorkspaceCoursesRequest(course_dir.parents[1]))
            .courses
        )
        assert course.status is AnonymizationStatus.UP_TO_DATE


class WritesThenFails:
    """A submission anonymizer that gets one file out before failing."""

    def execute(self, request) -> None:
        output = Path(request.output_folder)
        output.mkdir(parents=True)
        (output / "Main.java").write_text("class Main {}\n", encoding="utf-8")
        raise OSError("disk full")


def write_broken_rubric(snapshot_dir: Path) -> Path:
    assignment_dir = snapshot_dir / "original" / "assignments" / "7216984_m2"
    assignment_dir.mkdir(parents=True, exist_ok=True)
    (assignment_dir / "rubric_definition.json").write_text("{}", encoding="utf-8")
    rubric_path = assignment_dir / "rubric_assessments.json"
    rubric_path.write_text("[{not json", encoding="utf-8")
    return rubric_path


def gradescope_metadata(course_dir: Path) -> Path:
    return next(
        (course_dir / "original" / "gradescope_submissions").rglob("submission_metadata.yml")
    )


class TestPartialFailures:
    @pytest.fixture
    def course_dir(self, tmp_path: Path) -> Path:
        course_dir = tmp_path / "courses" / "ser222_26f_11111"
        write_consent_form(course_dir)
        write_roster(course_dir)
        write_gradebook(course_dir)
        write_rubric(course_dir)
        write_gradescope_submissions(course_dir)
        return course_dir

    def test_a_clean_run_reports_no_failures(self, use_case, course_dir: Path):
        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        assert result.failures == ()

    def test_a_broken_rubric_file_does_not_stop_the_others(self, use_case, course_dir: Path):
        write_broken_rubric(course_dir)

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        anonymized = course_dir / "anonymized"
        assert [(f.path, f.error) for f in result.failures] == [
            ("assignments/7216984_m2/rubric_assessments.json", "JSONDecodeError")
        ]
        assert (anonymized / "assignments" / "7216983_m1" / "rubric_assessments.json").is_file()
        assert not (anonymized / "assignments" / "7216984_m2" / "rubric_assessments.json").exists()
        assert result.rubric_assessment.processed_count == 1
        # Steps after the rubrics still run.
        assert (anonymized / "gradescope_submissions" / "m1" / "submission_1").is_dir()

    def test_a_failed_rubric_leaves_no_copied_definition(self, use_case, course_dir: Path):
        write_broken_rubric(course_dir)

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        copied = course_dir / "anonymized" / "assignments" / "7216984_m2" / "rubric_definition.json"
        assert not copied.exists()

    def test_an_unreadable_roster_still_anonymizes_everything_else(
        self, use_case, course_dir: Path
    ):
        # No Units column, so the reader cannot build the students.
        (course_dir / "original" / "roster.csv").write_text(
            "ID,First Name\n9999999999,Test\n", encoding="utf-8"
        )

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        anonymized = course_dir / "anonymized"
        assert [f.path for f in result.failures] == ["roster.csv"]
        assert not (anonymized / "roster.csv").exists()
        assert (anonymized / "consent_form.csv").is_file()
        assert (anonymized / "gradebook.csv").is_file()
        assert result.gradebook.processed_count == 1

    def test_unreadable_gradescope_metadata_is_reported(self, use_case, course_dir: Path):
        gradescope_metadata(course_dir).write_text("submission_1: [unclosed\n", encoding="utf-8")

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        assert [f.path for f in result.failures] == [
            "gradescope_submissions/m1/extracted/assignment_123_export/submission_metadata.yml"
        ]
        assert (course_dir / "anonymized" / "gradebook.csv").is_file()

    def test_document_end_markers_in_gradescope_metadata_are_not_a_failure(
        self, use_case, course_dir: Path
    ):
        # Gradescope has sent "..." lines between submissions; PyYAML alone
        # refuses whatever follows one.
        metadata = gradescope_metadata(course_dir)
        metadata.write_text(
            metadata.read_text(encoding="utf-8").replace(
                "\n\nsubmission_2:", "\n...\nsubmission_2:"
            ),
            encoding="utf-8",
        )
        assert "\n...\n" in metadata.read_text(encoding="utf-8")

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        anonymized = course_dir / "anonymized" / "gradescope_submissions" / "m1"
        assert result.failures == ()
        assert (anonymized / "submission_1").is_dir()
        assert "submission_1" in (anonymized / "submission_metadata.yml").read_text(
            encoding="utf-8"
        )

    def test_a_submission_that_fails_partway_leaves_nothing_behind(self, course_dir: Path):
        use_case = make_use_case(anonymize_gradescope_use_case=WritesThenFails())

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        assert [(f.path, f.error) for f in result.failures] == [
            ("gradescope_submissions/m1/extracted/assignment_123_export/submission_1", "OSError")
        ]
        assert not (
            course_dir / "anonymized" / "gradescope_submissions" / "m1" / "submission_1"
        ).exists()

    def test_failure_names_the_error_type_but_not_its_message(self, use_case, course_dir: Path):
        # Parser messages can quote the offending line, student names and all.
        gradescope_metadata(course_dir).write_text("Test Student: [unclosed\n", encoding="utf-8")

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        assert "Test Student" not in result.failures[0].error

    def test_failed_input_is_not_recorded_so_the_course_is_out_of_date(
        self, use_case, course_dir: Path
    ):
        write_broken_rubric(course_dir)

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        anonymization = load_manifest(course_dir / "manifest.json").anonymization
        recorded = {s.path for s in anonymization.sources}
        assert "original/assignments/7216984_m2/rubric_assessments.json" not in recorded
        assert "original/assignments/7216984_m2/rubric_definition.json" not in recorded
        assert "original/gradebook.csv" in recorded
        (course,) = (
            ListWorkspaceCoursesUseCase()
            .execute(ListWorkspaceCoursesRequest(course_dir.parents[1]))
            .courses
        )
        assert course.status is AnonymizationStatus.OUT_OF_DATE


def write_assignment_submissions(
    snapshot_dir: Path, files: dict[str, bytes] | None = None, *, sidecar: bool = True
) -> Path:
    """A Canvas assignment's uploads as the download writes them; returns the zip."""
    assignment_dir = snapshot_dir / "original" / "assignments" / "7216983_m1"
    assignment_dir.mkdir(parents=True, exist_ok=True)
    if files is None:
        files = {
            "StudentTest_100001_5001_student_hw1.c": b"// @author Test Student\nint x;\n",
            "StudentTest_100001_5002_report.pdf": b"%PDF Test Student",
        }
    zip_path = assignment_dir / "submissions.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    if sidecar:
        (assignment_dir / "submissions.json").write_text(
            json.dumps(
                [
                    {
                        "user_id": 100001,
                        "sortable_name": "Student, Test",
                        "late": False,
                        "attachment_id": 5001,
                        "display_name": "student_hw1.c",
                        "saved_as": "StudentTest_100001_5001_student_hw1.c",
                    }
                ]
            ),
            encoding="utf-8",
        )
    return zip_path


class TestAssignmentSubmissions:
    @pytest.fixture
    def course_dir(self, tmp_path: Path) -> Path:
        course_dir = tmp_path / "courses" / "ser222_26f_11111"
        write_consent_form(course_dir)
        write_roster(course_dir)
        return course_dir

    @staticmethod
    def anonymous_id(course_dir: Path) -> str:
        roster = (course_dir / "anonymized" / "roster.csv").read_text(encoding="utf-8")
        return roster.splitlines()[1].split(",")[0]

    def test_zip_is_anonymized_under_the_same_assignment_folder(self, use_case, course_dir: Path):
        write_assignment_submissions(course_dir)

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        anon = self.anonymous_id(course_dir)
        output_dir = course_dir / "anonymized" / "assignments" / "7216983_m1"
        with zipfile.ZipFile(output_dir / "submissions.zip") as archive:
            files = {info.filename: archive.read(info) for info in archive.infolist()}
        assert files == {
            f"anon{anon}anon_{anon}_000000000__hw1.c": b"// @author MASKED\nint x;\n",
            f"anon{anon}anon_{anon}_000000000_report.pdf": b"%PDF Test Student",
        }
        assert sorted(p.name for p in (output_dir / "extracted").iterdir()) == sorted(files)
        report = result.assignment_submissions
        assert (report.assignment_count, report.processed_count) == (1, 2)
        assert (report.skipped_count, report.excluded_count) == (0, 0)
        assert report.unscrubbed_count == 1

    def test_sidecar_is_not_copied_into_anonymized(self, use_case, course_dir: Path):
        write_assignment_submissions(course_dir)

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        assert not list((course_dir / "anonymized").rglob("submissions.json"))

    def test_declined_student_has_no_files(self, use_case, course_dir: Path):
        write_consent_form_with_declined_student(course_dir)
        write_assignment_submissions(
            course_dir,
            {
                "StudentTest_100001_1_a.pdf": b"a",
                "StudentDeclined_100002_2_b.pdf": b"b",
            },
        )

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        output_zip = course_dir / "anonymized" / "assignments" / "7216983_m1" / "submissions.zip"
        with zipfile.ZipFile(output_zip) as archive:
            assert len(archive.namelist()) == 1
        report = result.assignment_submissions
        assert report.processed_count == 1
        assert (report.excluded_count, report.skipped_count) == (1, 0)

    def test_without_a_roster_the_last_name_comes_from_the_sidecar(
        self, use_case, course_dir: Path
    ):
        (course_dir / "original" / "roster.csv").unlink()
        write_assignment_submissions(course_dir)

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        output_zip = course_dir / "anonymized" / "assignments" / "7216983_m1" / "submissions.zip"
        with zipfile.ZipFile(output_zip) as archive:
            names = archive.namelist()
        assert result.assignment_submissions.processed_count == 2
        assert not any("student" in name.lower() for name in names)

    def test_without_a_roster_or_sidecar_the_files_are_skipped(self, use_case, course_dir: Path):
        (course_dir / "original" / "roster.csv").unlink()
        write_assignment_submissions(course_dir, sidecar=False)

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        report = result.assignment_submissions
        assert (report.processed_count, report.skipped_count) == (0, 2)

    def test_no_submission_zips_reports_zero(self, use_case, course_dir: Path):
        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        assert result.assignment_submissions.assignment_count == 0
        assert not (course_dir / "anonymized" / "assignments").exists()

    def test_zip_hash_is_recorded_as_a_source(self, use_case, course_dir: Path):
        zip_path = write_assignment_submissions(course_dir)

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        anonymization = load_manifest(course_dir / "manifest.json").anonymization
        source = anonymization.source("original/assignments/7216983_m1/submissions.zip")
        assert source is not None
        assert source.sha256 == sha256_of(zip_path)

    def test_downloading_different_submissions_makes_the_course_out_of_date(
        self, use_case, course_dir: Path
    ):
        write_assignment_submissions(course_dir)
        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        def status() -> AnonymizationStatus:
            (course,) = (
                ListWorkspaceCoursesUseCase()
                .execute(ListWorkspaceCoursesRequest(course_dir.parents[1]))
                .courses
            )
            return course.status

        assert status() is AnonymizationStatus.UP_TO_DATE
        zip_path = write_assignment_submissions(
            course_dir, {"StudentTest_100001_9_new.pdf": b"new"}
        )
        later = time.time() + 60
        os.utime(zip_path, (later, later))
        assert status() is AnonymizationStatus.OUT_OF_DATE

    def test_listing_courses_does_not_hash_the_zip(
        self, use_case, course_dir: Path, monkeypatch: pytest.MonkeyPatch
    ):
        zip_path = write_assignment_submissions(course_dir)
        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))
        hashed: list[Path] = []
        real_sha256_of = list_workspace_courses.sha256_of

        def spy(path: Path) -> str:
            hashed.append(Path(path))
            return real_sha256_of(path)

        monkeypatch.setattr(list_workspace_courses, "sha256_of", spy)
        ListWorkspaceCoursesUseCase().execute(ListWorkspaceCoursesRequest(course_dir.parents[1]))

        assert hashed
        assert zip_path not in hashed

    def test_newly_downloaded_submissions_make_the_course_out_of_date(
        self, use_case, course_dir: Path
    ):
        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))
        write_assignment_submissions(course_dir)

        (course,) = (
            ListWorkspaceCoursesUseCase()
            .execute(ListWorkspaceCoursesRequest(course_dir.parents[1]))
            .courses
        )
        assert course.status is AnonymizationStatus.OUT_OF_DATE

    def test_an_unreadable_zip_is_reported_and_leaves_nothing_behind(
        self, use_case, course_dir: Path
    ):
        zip_path = write_assignment_submissions(course_dir)
        zip_path.write_bytes(b"not a zip")

        result = use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        assert [(f.path, f.error) for f in result.failures] == [
            ("assignments/7216983_m1/submissions.zip", "BadZipFile")
        ]
        output_dir = course_dir / "anonymized" / "assignments" / "7216983_m1"
        assert not (output_dir / "submissions.zip").exists()
        assert not (output_dir / "extracted").exists()
        assert (course_dir / "anonymized" / "roster.csv").is_file()
        anonymization = load_manifest(course_dir / "manifest.json").anonymization
        assert anonymization.source("original/assignments/7216983_m1/submissions.zip") is None


def write_export_zip(course_dir: Path, module: str = "m1") -> Path:
    zip_path = course_dir / "original" / "gradescope_submissions" / module / "submissions.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    zip_path.write_bytes(b"the export Gradescope served")
    return zip_path


class TestRecordsSubmissionExports:
    ZIP = "original/gradescope_submissions/m1/submissions.zip"

    @pytest.fixture
    def course_dir(self, tmp_path: Path) -> Path:
        course_dir = tmp_path / "courses" / "ser222_26f_11111"
        write_consent_form(course_dir)
        write_roster(course_dir)
        write_gradescope_submissions(course_dir)
        write_export_zip(course_dir)
        return course_dir

    def recorded(self, course_dir: Path) -> dict[str, str]:
        anonymization = load_manifest(course_dir / "manifest.json").anonymization
        return {s.path: s.sha256 for s in anonymization.sources}

    def module(self, course_dir: Path, path: str = "gradescope_submissions/m1/"):
        (course,) = (
            ListWorkspaceCoursesUseCase()
            .execute(ListWorkspaceCoursesRequest(course_dir.parents[1]))
            .courses
        )
        return course.file(path)

    def test_the_hash_of_each_modules_export_zip_is_recorded(self, use_case, course_dir: Path):
        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        assert self.recorded(course_dir)[self.ZIP] == sha256_of(course_dir / self.ZIP)
        assert self.module(course_dir).anonymized_from_sha256 == sha256_of(course_dir / self.ZIP)

    def test_a_module_whose_submission_failed_is_not_recorded(self, course_dir: Path):
        use_case = make_use_case(anonymize_gradescope_use_case=WritesThenFails())

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        assert self.ZIP not in self.recorded(course_dir)
        assert "original/roster.csv" in self.recorded(course_dir)

    def test_a_module_whose_metadata_cannot_be_read_is_not_recorded(
        self, use_case, course_dir: Path
    ):
        gradescope_metadata(course_dir).write_text("submission_1: [unclosed\n", encoding="utf-8")

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        assert self.ZIP not in self.recorded(course_dir)

    def test_a_module_nobody_consented_in_still_gets_its_folder(self, use_case, course_dir: Path):
        # Its only submission belongs to a student the consent form does not list.
        other = course_dir / "original" / "gradescope_submissions" / "m2"
        export = other / "extracted" / "assignment_456_export"
        (export / "submission_9").mkdir(parents=True)
        (export / "submission_metadata.yml").write_text(
            "submission_9:\n"
            "  :submitters:\n"
            '    - :sid: "1111111111"\n'
            '      :email: "nobody@example.com"\n'
            '      :name: "Nobody Listed"\n'
            "  :created_at: 2026-10-07 12:00:00\n"
            "  :results:\n"
            "    tests: []\n",
            encoding="utf-8",
        )
        write_export_zip(course_dir, "m2")

        use_case.execute(AnonymizeCourseDatasetRequest(snapshot_dir=course_dir, seed=42))

        anonymized = course_dir / "anonymized" / "gradescope_submissions" / "m2"
        assert anonymized.is_dir()
        assert not (anonymized / "submission_9").exists()
        assert self.module(course_dir, "gradescope_submissions/m2/").anonymized_at is not None
