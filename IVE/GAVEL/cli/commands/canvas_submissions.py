from __future__ import annotations

import sys
from argparse import Namespace

from GAVEL.app.dtos.canvas_course import CanvasAssignment
from GAVEL.app.usecases.download_all_assignment_submissions import (
    DownloadAllAssignmentSubmissionsRequest,
    DownloadAllAssignmentSubmissionsUseCase,
)
from GAVEL.app.usecases.download_assignment_submissions import (
    DownloadAssignmentSubmissionsRequest,
    DownloadAssignmentSubmissionsUseCase,
)
from GAVEL.app.workspace.recording import ArtifactExistsError
from GAVEL.app_context import AppContext
from GAVEL.cli.commands.workspace_args import resolve_course_folder


def _known_assignment(
    ctx: AppContext, course_id: int, assignment_id: int
) -> CanvasAssignment | None:
    """The assignment as Canvas lists it, or None when it is not listed or the list fails."""
    try:
        for assignment in ctx.services.canvas_client.list_assignments(course_id):
            if assignment.id == assignment_id:
                return assignment
    except Exception:  # noqa: BLE001 - an unlisted assignment is still attempted by id
        pass
    return None


def _accepts_uploads(assignment: CanvasAssignment) -> bool:
    return bool(assignment.submission_types and "online_upload" in assignment.submission_types)


def handle_canvas_submissions_download(ctx: AppContext, args: Namespace) -> int:
    try:
        course_id = int(args.course_id)
        assignment_id = int(args.assignment_id)
    except (TypeError, ValueError):
        print("course_id and assignment_id must be valid integers.", file=sys.stderr)
        return 2
    folder = resolve_course_folder(ctx, args, course_id=course_id)
    if folder is None:
        return 2

    # Same rule as the Download page: a listed assignment that takes no file
    # uploads is skipped, and an unlisted id is attempted as-is.
    assignment = _known_assignment(ctx, course_id, assignment_id)
    if assignment is not None and not _accepts_uploads(assignment):
        print(f"[SUBMISSIONS] Skipped '{assignment.name}': it does not accept file uploads.")
        return 0
    if assignment is None:
        assignment = CanvasAssignment(id=assignment_id, name="")

    try:
        print(
            f"[SUBMISSIONS] Downloading submission files for course={course_id}, "
            f"assignment={assignment_id}..."
        )
        result = DownloadAssignmentSubmissionsUseCase(ctx.services.canvas_client).execute(
            DownloadAssignmentSubmissionsRequest(
                course_id=course_id,
                assignment=assignment,
                folder=folder,
                overwrite=args.overwrite,
            )
        )
    except ArtifactExistsError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        ctx.logger.error(
            f"Assignment submissions download failed for assignment {assignment_id}: {exc}"
        )
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    for failed in result.failed_attachments:
        print(
            f"[SUBMISSIONS] FAILED {failed.display_name} "
            f"(user {failed.user_id}, attachment {failed.attachment_id}): {failed.error}",
            file=sys.stderr,
        )
    ctx.logger.info(result.message)
    print(f"[SUBMISSIONS] {result.message}")
    return 1 if result.failed_attachments else 0


def handle_canvas_submissions_download_all(ctx: AppContext, args: Namespace) -> int:
    try:
        course_id = int(args.course_id)
    except (TypeError, ValueError):
        print("course_id must be a valid integer.", file=sys.stderr)
        return 2
    folder = resolve_course_folder(ctx, args, course_id=course_id)
    if folder is None:
        return 2
    try:
        print(
            "[SUBMISSIONS] Downloading submission files for every file-upload assignment "
            f"in course={course_id}..."
        )
        result = DownloadAllAssignmentSubmissionsUseCase(ctx.services.canvas_client).execute(
            DownloadAllAssignmentSubmissionsRequest(
                course_id=course_id, folder=folder, overwrite=args.overwrite
            )
        )
    except (RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    for outcome in result.failed:
        print(
            f"[SUBMISSIONS] FAILED {outcome.assignment_name} ({outcome.assignment_id}): "
            f"{outcome.error}",
            file=sys.stderr,
        )
    for outcome in result.already_downloaded:
        print(
            f"[SUBMISSIONS] ALREADY DOWNLOADED {outcome.assignment_name} ({outcome.assignment_id})",
            file=sys.stderr,
        )
    print(
        f"[SUBMISSIONS] {len(result.succeeded)} succeeded, {len(result.skipped)} skipped, "
        f"{len(result.already_downloaded)} already downloaded, {len(result.failed)} failed"
    )
    return 0
