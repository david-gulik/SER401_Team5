from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from GAVEL.app.dtos.course_summary import ConsentTally, CourseSummary, TrackedFile
from GAVEL.app.usecases.review_course_consent import (
    CONSENT_READ_ERRORS,
    ReviewCourseConsentRequest,
    ReviewCourseConsentUseCase,
)
from GAVEL.app.workspace.layout import (
    ASSIGNMENT_SUBMISSIONS_FILE,
    ASSIGNMENTS_DIR,
    CONSENT_FORM_FILE,
    GRADEBOOK_FILE,
    ORIGINAL_DIR,
    ROSTER_FILE,
    RUBRIC_ASSESSMENTS_FILE,
    SUBMISSIONS_DIR,
    SUBMISSIONS_FILE,
    CourseFolder,
    Workspace,
)
from GAVEL.app.workspace.manifest import (
    AnonymizationEntry,
    CourseManifest,
    ManifestError,
    load_manifest,
)
from GAVEL.app.workspace.recording import sha256_of

# The files the anonymizer reads from original/ and writes to anonymized/,
# besides one rubric_assessments.json and one submissions.zip per assignment folder
# and one Gradescope export per module.
_TOP_LEVEL_FILES = (CONSENT_FORM_FILE, ROSTER_FILE, GRADEBOOK_FILE)


@dataclass(frozen=True)
class ListWorkspaceCoursesRequest:
    workspace_root: Path


@dataclass(frozen=True)
class ListWorkspaceCoursesResult:
    # Sorted by folder name. Folders under courses/ whose names do not parse
    # as a course are left out.
    courses: tuple[CourseSummary, ...]


class ListWorkspaceCoursesUseCase:
    """Summarize every course folder in a workspace. Reads only; writes nothing."""

    def __init__(self, review_consent: ReviewCourseConsentUseCase | None = None) -> None:
        self._review_consent = review_consent or ReviewCourseConsentUseCase()

    def execute(self, request: ListWorkspaceCoursesRequest) -> ListWorkspaceCoursesResult:
        folders = Workspace(request.workspace_root).list_courses()
        return ListWorkspaceCoursesResult(
            courses=tuple(self._summarize(folder) for folder in folders),
        )

    def _summarize(self, folder: CourseFolder) -> CourseSummary:
        consent, unreadable = self._tally_consent(folder)
        manifest = _manifest(folder)
        return CourseSummary(
            key=folder.key,
            path=folder.path,
            files=_tracked_files(folder, manifest),
            consent=consent,
            consent_unreadable=unreadable,
            canvas_course_name=manifest.canvas_course_name if manifest else None,
            consent_overrides_changed=_consent_overrides_changed(manifest),
        )

    def _tally_consent(self, folder: CourseFolder) -> tuple[ConsentTally | None, bool]:
        """``(tally, unreadable)``: the same filtering the anonymizer applies."""
        try:
            review = self._review_consent.execute(ReviewCourseConsentRequest(folder.path))
        except CONSENT_READ_ERRORS:
            # One bad CSV should not keep the other courses from listing.
            return None, True
        if not review.consent_form_found:
            return None, False
        return ConsentTally(included=review.included_count, total=len(review.decisions)), False


def _tracked_files(
    folder: CourseFolder, manifest: CourseManifest | None
) -> tuple[TrackedFile, ...]:
    anonymization = manifest.anonymization if manifest else None
    original, anonymized = folder.original, folder.anonymized
    rubric_paths = sorted(
        {
            f"{ASSIGNMENTS_DIR}/{assignment.name}/{RUBRIC_ASSESSMENTS_FILE}"
            for tree in (original, anonymized)
            for assignment in tree.list_assignments()
            if assignment.rubric_assessments_json.is_file()
        }
    )
    submission_paths = sorted(
        {
            f"{ASSIGNMENTS_DIR}/{assignment.name}/{ASSIGNMENT_SUBMISSIONS_FILE}"
            for tree in (original, anonymized)
            for assignment in tree.list_assignments()
            if assignment.submissions_zip.is_file()
        }
    )
    files = tuple(
        _tracked_file(original.root / path, anonymized.root / path, path, anonymization)
        for path in (*_TOP_LEVEL_FILES, *rubric_paths)
    )
    uploads = tuple(
        _tracked_upload_zip(original.root / path, anonymized.root / path, path, manifest)
        for path in submission_paths
    )
    return (*files, *uploads, *_tracked_submissions(folder, manifest))


def _tracked_upload_zip(
    original: Path, anonymized: Path, path: str, manifest: CourseManifest | None
) -> TrackedFile:
    """An assignment's ``submissions.zip``, hashed the way module exports are.

    Uploaded files can make the zip large, so its hash comes from the manifest
    rather than from reading the zip on every course list.
    """
    anonymization = manifest.anonymization if manifest else None
    zip_relative = f"{ORIGINAL_DIR}/{path}"
    recorded = anonymization.source(zip_relative) if anonymization else None
    original_at = _modified_at(original)
    return TrackedFile(
        path=path,
        original_at=original_at,
        anonymized_at=_modified_at(anonymized),
        original_sha256=_export_sha256(manifest, zip_relative, original_at),
        anonymized_from_sha256=recorded.sha256 if recorded else None,
    )


def _tracked_submissions(
    folder: CourseFolder, manifest: CourseManifest | None
) -> tuple[TrackedFile, ...]:
    """One entry per module of Gradescope submissions, e.g. ``gradescope_submissions/m1/``.

    The original side is the module's export zip and the anonymized side is the
    module's folder of anonymized submissions. An anonymized folder with no
    export zip is listed only when the last run recorded one for it, which
    means the export was deleted since.
    """
    anonymization = manifest.anonymization if manifest else None
    exports = {
        module.module_number: module.zip_path
        for module in folder.original.list_module_submissions()
        if module.zip_path.is_file()
    }
    copies = {
        module.module_number: module.path for module in folder.anonymized.list_module_submissions()
    }
    tracked = []
    for number in sorted(exports.keys() | copies.keys()):
        zip_relative = f"{ORIGINAL_DIR}/{SUBMISSIONS_DIR}/m{number}/{SUBMISSIONS_FILE}"
        recorded = anonymization.source(zip_relative) if anonymization else None
        if number not in exports and recorded is None:
            continue
        original_at = _modified_at(exports[number]) if number in exports else None
        tracked.append(
            TrackedFile(
                path=f"{SUBMISSIONS_DIR}/m{number}/",
                original_at=original_at,
                anonymized_at=_folder_modified_at(copies[number]) if number in copies else None,
                original_sha256=_export_sha256(manifest, zip_relative, original_at),
                anonymized_from_sha256=recorded.sha256 if recorded else None,
            )
        )
    return tuple(tracked)


def _export_sha256(
    manifest: CourseManifest | None, zip_relative: str, modified_at: datetime | None
) -> str | None:
    """The hash of a downloaded zip as it is now, without reading the zip.

    Zips can be large and the course list is built on the UI thread, so the
    hash is the one the download recorded in the manifest. A zip with no
    download record (one copied in by hand) counts as unchanged while it has
    not been modified since the last anonymization.
    """
    if manifest is None or modified_at is None:
        return None
    downloaded = manifest.artifact(zip_relative)
    if downloaded is not None:
        return downloaded.sha256
    anonymization = manifest.anonymization
    recorded = anonymization.source(zip_relative) if anonymization else None
    if anonymization is None or recorded is None:
        return None
    try:
        ran_at = datetime.fromisoformat(anonymization.anonymized_at).astimezone()
    except ValueError:
        return None
    # The run's time is kept to the second.
    unchanged = modified_at.astimezone().replace(microsecond=0) <= ran_at
    return recorded.sha256 if unchanged else None


def _tracked_file(
    original: Path, anonymized: Path, path: str, anonymization: AnonymizationEntry | None
) -> TrackedFile:
    original_at = _modified_at(original)
    anonymized_at = _modified_at(anonymized)
    recorded = anonymization.source(f"{ORIGINAL_DIR}/{path}") if anonymization else None
    # Hashing is only worth it when there is a copy and a record to compare with.
    compare = recorded is not None and original_at is not None and anonymized_at is not None
    return TrackedFile(
        path=path,
        original_at=original_at,
        anonymized_at=anonymized_at,
        original_sha256=sha256_of(original) if compare else None,
        anonymized_from_sha256=recorded.sha256 if recorded else None,
    )


def _consent_overrides_changed(manifest: CourseManifest | None) -> bool:
    if manifest is None or manifest.anonymization is None:
        return False
    return frozenset(manifest.anonymization.consent_overrides) != manifest.overridden_sis_ids


def _modified_at(path: Path) -> datetime | None:
    return datetime.fromtimestamp(path.stat().st_mtime) if path.is_file() else None


def _folder_modified_at(path: Path) -> datetime | None:
    return datetime.fromtimestamp(path.stat().st_mtime) if path.is_dir() else None


def _manifest(folder: CourseFolder) -> CourseManifest | None:
    # A missing or unreadable manifest costs the label and makes every
    # anonymized copy read as out of date, but keeps the course listed.
    if not folder.manifest_path.is_file():
        return None
    try:
        return load_manifest(folder.manifest_path)
    except (ManifestError, OSError):
        return None
