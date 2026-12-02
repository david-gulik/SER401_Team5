from __future__ import annotations

from pathlib import Path

from GAVEL.app.dtos.course_summary import (
    AnonymizationStatus,
    ConsentTally,
    CourseSummary,
    FileState,
)
from GAVEL.app.usecases.list_workspace_courses import (
    ListWorkspaceCoursesRequest,
    ListWorkspaceCoursesUseCase,
)
from tests.pages.sanitize.course_folders import (
    ANONYMIZED,
    CHANGED_AFTER,
    DOWNLOADED,
    anonymize_export,
    build_course,
    change_original,
    export_zip,
    set_modified,
    write_export,
)

RUBRIC = "assignments/7216970_m1/rubric_assessments.json"
MODULE_1 = "gradescope_submissions/m1/"
MODULE_2 = "gradescope_submissions/m2/"


def list_courses(root: Path) -> tuple[CourseSummary, ...]:
    return ListWorkspaceCoursesUseCase().execute(ListWorkspaceCoursesRequest(root)).courses


def only_course(root: Path) -> CourseSummary:
    courses = list_courses(root)
    assert len(courses) == 1
    return courses[0]


class TestFindingCourses:
    def test_missing_workspace_has_no_courses(self, tmp_path: Path):
        assert list_courses(tmp_path / "nowhere") == ()

    def test_courses_are_sorted_by_folder_name(self, tmp_path: Path):
        build_course(tmp_path, "ser334_26u_33333")
        build_course(tmp_path, "ser222_26f_11111")

        names = [course.folder_name for course in list_courses(tmp_path)]

        assert names == ["ser222_26f_11111", "ser334_26u_33333"]

    def test_folders_that_are_not_course_names_are_ignored(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111")
        (tmp_path / "courses" / "scratch").mkdir()

        assert [course.folder_name for course in list_courses(tmp_path)] == ["ser222_26f_11111"]


class TestTrackedFiles:
    def test_top_level_files_are_always_listed_then_rubrics(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", gradebook=False, rubric_assessments=2)

        paths = [file.path for file in only_course(tmp_path).files]

        assert paths == [
            "consent_form.csv",
            "roster.csv",
            "gradebook.csv",
            "assignments/7216970_m1/rubric_assessments.json",
            "assignments/7216971_m2/rubric_assessments.json",
        ]

    def test_missing_file_has_no_original_time(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", gradebook=False)

        gradebook = only_course(tmp_path).file("gradebook.csv")

        assert gradebook.original_state is FileState.MISSING
        assert gradebook.anonymized_state is FileState.MISSING

    def test_copies_written_after_the_original_are_current(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)

        roster = only_course(tmp_path).file("roster.csv")

        assert roster.original_at == DOWNLOADED
        assert roster.anonymized_at == ANONYMIZED
        assert roster.anonymized_state is FileState.CURRENT

    def test_original_whose_content_changed_makes_the_copy_out_of_date(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        change_original(course_dir, "roster.csv")

        course = only_course(tmp_path)

        assert course.file("roster.csv").anonymized_state is FileState.OUT_OF_DATE
        assert course.file("consent_form.csv").anonymized_state is FileState.CURRENT

    def test_identical_redownload_keeps_the_copy_current(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        roster = course_dir / "original" / "roster.csv"
        # Same bytes written again, newer than the anonymized copy.
        roster.write_bytes(roster.read_bytes())
        set_modified(roster, CHANGED_AFTER)

        file = only_course(tmp_path).file("roster.csv")

        assert file.original_at == CHANGED_AFTER
        assert file.anonymized_state is FileState.CURRENT
        assert file.saved_again_unchanged

    def test_freshly_anonymized_copy_is_not_saved_again(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)

        assert not only_course(tmp_path).file("roster.csv").saved_again_unchanged

    def test_changed_original_is_not_saved_again_unchanged(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        change_original(course_dir, "roster.csv")

        assert not only_course(tmp_path).file("roster.csv").saved_again_unchanged

    def test_copy_without_a_recorded_hash_is_out_of_date(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED, record_hashes=False)

        roster = only_course(tmp_path).file("roster.csv")

        assert roster.anonymized_from_sha256 is None
        assert roster.anonymized_state is FileState.OUT_OF_DATE

    def test_originals_are_not_hashed_without_a_record_to_compare(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111")

        assert all(file.original_sha256 is None for file in only_course(tmp_path).files)

    def test_copy_left_behind_by_a_deleted_original_is_out_of_date(self, tmp_path: Path):
        course_dir = build_course(
            tmp_path, "ser222_26f_11111", rubric_assessments=1, anonymized_at=ANONYMIZED
        )
        (course_dir / "original" / RUBRIC).unlink()

        rubric = only_course(tmp_path).file(RUBRIC)

        assert rubric.original_state is FileState.MISSING
        assert rubric.anonymized_state is FileState.OUT_OF_DATE


class TestConsentTally:
    def test_counts_consenting_students_out_of_everyone(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", students=5, consented=3)

        assert only_course(tmp_path).consent == ConsentTally(included=3, total=5)

    def test_roster_students_who_never_responded_count_toward_the_total(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", students=3, consented=2)
        roster = course_dir / "original" / "roster.csv"
        roster.write_text(
            roster.read_text(encoding="utf-8")
            + "1099,1099-001,Late,Joiner,Enrolled,3,Standard,SER,Senior,ljoiner,Resident,"
            "ljoiner@example.com\n",
            encoding="utf-8",
        )

        assert only_course(tmp_path).consent == ConsentTally(included=2, total=4)

    def test_no_consent_form_has_no_tally(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", consent_form=False)

        course = only_course(tmp_path)

        assert course.consent is None
        assert not course.consent_unreadable

    def test_unreadable_consent_form_is_flagged_not_fatal(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111")
        (course_dir / "original" / "consent_form.csv").write_text("nonsense\n", encoding="utf-8")

        course = only_course(tmp_path)

        assert course.consent is None
        assert course.consent_unreadable


class TestManifest:
    def test_canvas_course_name_comes_from_the_manifest(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", canvas_course_name="SER 222 Fall 2026")

        assert only_course(tmp_path).canvas_course_name == "SER 222 Fall 2026"

    def test_unreadable_manifest_only_loses_the_name(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111")
        (course_dir / "manifest.json").write_text("{not json", encoding="utf-8")

        assert only_course(tmp_path).canvas_course_name is None

    def test_unreadable_manifest_makes_anonymized_copies_out_of_date(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        (course_dir / "manifest.json").write_text("{not json", encoding="utf-8")

        assert only_course(tmp_path).status is AnonymizationStatus.OUT_OF_DATE


class TestStatus:
    def test_missing_consent_form_cannot_be_anonymized(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", consent_form=False)

        assert only_course(tmp_path).status is AnonymizationStatus.NO_CONSENT_FORM

    def test_no_anonymized_copies_is_not_anonymized(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111")

        course = only_course(tmp_path)

        assert course.anonymized_at is None
        assert course.status is AnonymizationStatus.NOT_ANONYMIZED

    def test_every_copy_current_is_up_to_date(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", rubric_assessments=2, anonymized_at=ANONYMIZED)

        course = only_course(tmp_path)

        assert course.anonymized_at == ANONYMIZED
        assert course.status is AnonymizationStatus.UP_TO_DATE

    def test_one_changed_input_makes_the_course_out_of_date(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        change_original(course_dir, "gradebook.csv")

        assert only_course(tmp_path).status is AnonymizationStatus.OUT_OF_DATE

    def test_inputs_touched_but_unchanged_stay_up_to_date(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        for path in (course_dir / "original").iterdir():
            set_modified(path, CHANGED_AFTER)

        assert only_course(tmp_path).status is AnonymizationStatus.UP_TO_DATE

    def test_anonymized_copies_without_recorded_hashes_are_out_of_date(self, tmp_path: Path):
        build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED, record_hashes=False)

        assert only_course(tmp_path).status is AnonymizationStatus.OUT_OF_DATE

    def test_input_added_after_anonymizing_makes_the_course_out_of_date(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        rubric = course_dir / "original" / RUBRIC
        rubric.parent.mkdir(parents=True)
        rubric.write_text("[]\n", encoding="utf-8")

        assert only_course(tmp_path).status is AnonymizationStatus.OUT_OF_DATE

    def test_files_the_anonymizer_does_not_read_are_ignored(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        quiz = course_dir / "original" / "quizzes" / "1951349.csv"
        quiz.parent.mkdir(parents=True)
        quiz.write_text("x\n", encoding="utf-8")

        assert only_course(tmp_path).status is AnonymizationStatus.UP_TO_DATE


class TestGradescopeSubmissions:
    """A module of submissions is tracked by its export zip, without reading the zip."""

    def anonymized_course(self, tmp_path: Path) -> Path:
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        write_export(course_dir, 1)
        anonymize_export(course_dir, 1)
        return course_dir

    def test_each_module_is_one_entry_after_the_other_files(self, tmp_path: Path):
        course_dir = self.anonymized_course(tmp_path)
        write_export(course_dir, 2)
        anonymize_export(course_dir, 2)

        course = only_course(tmp_path)

        assert [file.path for file in course.files][-2:] == [MODULE_1, MODULE_2]
        assert course.file(MODULE_1).original_at == DOWNLOADED
        assert course.file(MODULE_1).anonymized_at == ANONYMIZED
        assert course.file(MODULE_1).anonymized_state is FileState.CURRENT
        assert course.status is AnonymizationStatus.UP_TO_DATE

    def test_an_unchanged_redownload_stays_up_to_date(self, tmp_path: Path):
        course_dir = self.anonymized_course(tmp_path)
        write_export(course_dir, 1, when=CHANGED_AFTER)

        course = only_course(tmp_path)

        assert course.file(MODULE_1).anonymized_state is FileState.CURRENT
        assert course.file(MODULE_1).saved_again_unchanged
        assert course.status is AnonymizationStatus.UP_TO_DATE

    def test_a_changed_export_makes_the_module_and_the_course_out_of_date(self, tmp_path: Path):
        course_dir = self.anonymized_course(tmp_path)
        write_export(course_dir, 1, contents=b"export, with late submissions", when=CHANGED_AFTER)

        course = only_course(tmp_path)

        assert course.file(MODULE_1).anonymized_state is FileState.OUT_OF_DATE
        assert course.file("roster.csv").anonymized_state is FileState.CURRENT
        assert course.status is AnonymizationStatus.OUT_OF_DATE

    def test_a_module_added_after_anonymizing_is_missing_its_copy(self, tmp_path: Path):
        course_dir = self.anonymized_course(tmp_path)
        write_export(course_dir, 2, when=CHANGED_AFTER)

        course = only_course(tmp_path)

        assert course.file(MODULE_1).anonymized_state is FileState.CURRENT
        assert course.file(MODULE_2).anonymized_state is FileState.MISSING
        assert course.file(MODULE_2).needs_anonymizing
        assert course.status is AnonymizationStatus.OUT_OF_DATE

    def test_submissions_without_a_recorded_hash_are_out_of_date(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        write_export(course_dir, 1)
        anonymize_export(course_dir, 1, record_hash=False)

        course = only_course(tmp_path)

        assert course.file(MODULE_1).anonymized_from_sha256 is None
        assert course.file(MODULE_1).anonymized_state is FileState.OUT_OF_DATE
        assert course.status is AnonymizationStatus.OUT_OF_DATE

    def test_the_export_zip_is_never_read(self, tmp_path: Path, monkeypatch):
        course_dir = self.anonymized_course(tmp_path)
        zip_path = export_zip(course_dir, 1)
        opened = []
        real_open = Path.open

        def spy(path, *args, **kwargs):
            opened.append(Path(path))
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr(Path, "open", spy)

        course = only_course(tmp_path)

        assert course.file(MODULE_1).anonymized_state is FileState.CURRENT
        assert course_dir / "original" / "roster.csv" in opened
        assert zip_path not in opened

    def test_a_zip_placed_by_hand_is_current_until_it_is_modified(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        zip_path = write_export(course_dir, 1, record_download=False)
        anonymize_export(course_dir, 1)

        assert only_course(tmp_path).file(MODULE_1).anonymized_state is FileState.CURRENT

        set_modified(zip_path, CHANGED_AFTER)

        assert only_course(tmp_path).file(MODULE_1).anonymized_state is FileState.OUT_OF_DATE

    def test_a_copy_left_behind_by_a_deleted_export_is_out_of_date(self, tmp_path: Path):
        course_dir = self.anonymized_course(tmp_path)
        export_zip(course_dir, 1).unlink()

        module = only_course(tmp_path).file(MODULE_1)

        assert module.original_state is FileState.MISSING
        assert module.anonymized_state is FileState.OUT_OF_DATE

    def test_an_anonymized_folder_never_tied_to_an_export_is_not_listed(self, tmp_path: Path):
        course_dir = build_course(tmp_path, "ser222_26f_11111", anonymized_at=ANONYMIZED)
        (course_dir / "anonymized" / "gradescope_submissions" / "m4" / "submission_1").mkdir(
            parents=True
        )

        course = only_course(tmp_path)

        assert course.file("gradescope_submissions/m4/") is None
        assert course.status is AnonymizationStatus.UP_TO_DATE
