from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QSettings

from GAVEL.app.usecases.proxy_grade.mappings.registry import MAPPINGS
from GAVEL.app.workspace.layout import Workspace, default_workspace_root
from GAVEL.app_context import AppContext
from GAVEL.app_services import AppServices
from GAVEL.bootstrap import build_asu_browser, build_canvas_client, build_roster_client
from GAVEL.cli.commands.anonymize import handle_anonymize_run
from GAVEL.cli.commands.asu_login import handle_asu_login_forget
from GAVEL.cli.commands.canvas_course import handle_canvas_course_download
from GAVEL.cli.commands.canvas_course_dataset import (
    handle_canvas_course_dataset_download,
)
from GAVEL.cli.commands.canvas_gradebook import handle_canvas_gradebook_download
from GAVEL.cli.commands.canvas_submissions import (
    handle_canvas_submissions_download,
    handle_canvas_submissions_download_all,
)
from GAVEL.cli.commands.consent_form import handle_consent_form_download
from GAVEL.cli.commands.gradescope_download import handle_gradescope_download
from GAVEL.cli.commands.proxy_grade_report import (
    handle_proxy_grade_heat_map_report,
    handle_proxy_grade_report,
)
from GAVEL.cli.commands.quiz_analysis import handle_quiz_analysis_download
from GAVEL.cli.commands.roster import handle_roster_download, handle_roster_list_terms
from GAVEL.cli.commands.rubric_assessment import (
    handle_rubric_assessment_download,
    handle_rubric_assessment_download_all,
)
from GAVEL.cli.commands.workspace_args import add_workspace_arguments
from GAVEL.core.active_course import ActiveCourse
from GAVEL.services.config_service import ConfigService
from GAVEL.services.logger import AppLogger, configure_logging
from GAVEL.theme.context import ThemeContext
from GAVEL.theme.tokens import load_tokens


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    configure_logging()
    ctx = _build_app_context()

    handler: Callable[[AppContext, argparse.Namespace], int] = args.handler
    try:
        return handler(ctx, args)
    finally:
        # The login browser outlives individual downloads; the command owns its end.
        if ctx.services.asu_browser is not None:
            ctx.services.asu_browser.close()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ExtendableUI CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    canvas_parser = subparsers.add_parser("canvas-course", help="Canvas course operations")
    canvas_subparsers = canvas_parser.add_subparsers(dest="canvas_command", required=True)

    download_parser = canvas_subparsers.add_parser("download", help="Download Canvas course data")
    download_parser.add_argument(
        "--course-id", required=True, help="Canvas course numeric identifier"
    )
    add_workspace_arguments(download_parser)
    download_parser.set_defaults(handler=handle_canvas_course_download)

    dataset_parser = canvas_subparsers.add_parser(
        "download-dataset",
        help="Download full Canvas dataset (gradebook, consent form, rubric assessments)",
    )

    dataset_parser.add_argument(
        "--course-id", type=int, required=True, help="Canvas course numeric identifier"
    )
    dataset_parser.add_argument(
        "--quiz-id", type=int, required=True, help="Canvas quiz numeric identifier"
    )
    dataset_parser.add_argument(
        "--assignment-ids",
        default="",
        help="Comma-separated assignment IDs (e.g. 1,2,3)",
    )
    add_workspace_arguments(dataset_parser)

    dataset_parser.set_defaults(handler=handle_canvas_course_dataset_download)

    gradebook_parser = subparsers.add_parser("canvas-gradebook", help="Canvas gradebook operations")
    gradebook_subparsers = gradebook_parser.add_subparsers(dest="gradebook_command", required=True)

    gradebook_download_parser = gradebook_subparsers.add_parser(
        "download", help="Download Canvas gradebook CSV"
    )
    gradebook_download_parser.add_argument(
        "--course-id", required=True, help="Canvas course numeric identifier"
    )
    add_workspace_arguments(gradebook_download_parser)
    gradebook_download_parser.set_defaults(handler=handle_canvas_gradebook_download)

    # -- roster commands ----------------------------------------------------
    roster_parser = subparsers.add_parser("roster", help="ASU roster operations")
    roster_subparsers = roster_parser.add_subparsers(dest="roster_command", required=True)

    # roster list-terms
    terms_parser = roster_subparsers.add_parser("list-terms", help="List available academic terms")
    terms_parser.set_defaults(handler=handle_roster_list_terms)

    # roster download
    roster_dl = roster_subparsers.add_parser("download", help="Download a roster CSV")
    roster_dl.add_argument("--term", required=True, help="ASU term code (e.g. '2261')")
    roster_dl.add_argument("--class-number", help="Five-digit class number (direct mode)")
    roster_dl.add_argument("--subject", help="Subject prefix for catalog lookup (e.g. 'SER')")
    roster_dl.add_argument("--catalog-number", help="Catalog number for lookup (e.g. '222')")
    roster_dl.add_argument(
        "--info-only", action="store_true", help="Show class info only, skip download"
    )
    add_workspace_arguments(roster_dl)
    roster_dl.set_defaults(handler=handle_roster_download)

    # quiz commands
    quiz_parser = subparsers.add_parser("quiz", help="Canvas quiz operations")
    quiz_subparsers = quiz_parser.add_subparsers(dest="quiz_command", required=True)

    # quizzes download
    quiz_dl = quiz_subparsers.add_parser(
        "download",
        help="Download student analysis reports for all quizzes in a course",
    )
    quiz_dl.add_argument(
        "--course-id",
        required=True,
        help="Canvas course numeric identifier",
    )
    add_workspace_arguments(quiz_dl)
    quiz_dl.set_defaults(handler=handle_quiz_analysis_download)

    # rubric commands
    rubric_parser = subparsers.add_parser("rubric", help="Canvas rubric assessment operations")
    rubric_subparsers = rubric_parser.add_subparsers(dest="rubric_command", required=True)

    # rubric download
    rubric_dl = rubric_subparsers.add_parser(
        "download", help="Download rubric assessments for an assignment"
    )
    rubric_dl.add_argument("--course-id", required=True, help="Canvas course numeric identifier")
    rubric_dl.add_argument(
        "--assignment-id", required=True, help="Canvas assignment numeric identifier"
    )
    add_workspace_arguments(rubric_dl)
    rubric_dl.set_defaults(handler=handle_rubric_assessment_download)

    # rubric download-all
    rubric_dl_all = rubric_subparsers.add_parser(
        "download-all", help="Download rubric assessments for every assignment in a course"
    )
    rubric_dl_all.add_argument(
        "--course-id", required=True, help="Canvas course numeric identifier"
    )
    add_workspace_arguments(rubric_dl_all)
    rubric_dl_all.set_defaults(handler=handle_rubric_assessment_download_all)

    # Canvas assignment submission commands
    submissions_parser = subparsers.add_parser(
        "canvas-submissions", help="Files students uploaded to Canvas assignments"
    )
    submissions_subparsers = submissions_parser.add_subparsers(
        dest="submissions_command", required=True
    )

    # canvas-submissions download
    submissions_dl = submissions_subparsers.add_parser(
        "download", help="Download the files students uploaded to one assignment"
    )
    submissions_dl.add_argument(
        "--course-id", required=True, help="Canvas course numeric identifier"
    )
    submissions_dl.add_argument(
        "--assignment-id", required=True, help="Canvas assignment numeric identifier"
    )
    add_workspace_arguments(submissions_dl)
    submissions_dl.set_defaults(handler=handle_canvas_submissions_download)

    # canvas-submissions download-all
    submissions_dl_all = submissions_subparsers.add_parser(
        "download-all",
        help="Download the uploaded files for every file-upload assignment in a course",
    )
    submissions_dl_all.add_argument(
        "--course-id", required=True, help="Canvas course numeric identifier"
    )
    add_workspace_arguments(submissions_dl_all)
    submissions_dl_all.set_defaults(handler=handle_canvas_submissions_download_all)

    # consent form commands
    consent_parser = subparsers.add_parser("consent_form", help="Canvas consent form operations")
    consent_subparsers = consent_parser.add_subparsers(dest="consent_command", required=True)

    # consent form download
    consent_dl = consent_subparsers.add_parser("download", help="Download consent form CSV")
    consent_dl.add_argument("--course-id", required=True, help="Canvas course numeric identifier")
    consent_dl.add_argument("--quiz-id", required=True, help="Canvas quiz numeric identifier")
    add_workspace_arguments(consent_dl)
    consent_dl.set_defaults(handler=handle_consent_form_download)

    # Gradescope downloader parser
    gradescope_parser = subparsers.add_parser("gradescope", help="Gradescope Submission Downloader")
    gradescope_subparsers = gradescope_parser.add_subparsers(
        dest="gradescope_command", required=True
    )

    gradescope_dl = gradescope_subparsers.add_parser(
        "download", help="Download all Gradescope assignment submissions for a given Canvas course"
    )
    gradescope_dl.add_argument("--course-id", required=True)
    gradescope_dl.add_argument(
        "--show-browser",
        action="store_true",
        help="Show Chrome instead of running headless",
    )
    add_workspace_arguments(gradescope_dl)
    gradescope_dl.set_defaults(handler=handle_gradescope_download)

    # proxy-grade commands
    proxy_grade_parser = subparsers.add_parser(
        "proxy-grade", help="Proxy-grade computation operations"
    )
    proxy_grade_subparsers = proxy_grade_parser.add_subparsers(
        dest="proxy_grade_command", required=True
    )

    proxy_grade_report = proxy_grade_subparsers.add_parser(
        "report",
        help="Generate a signed-error report from real Gradescope submissions and a gradebook",
    )
    proxy_grade_report.add_argument(
        "--submissions-dir", required=True, help="Folder of Gradescope submission YAML files"
    )
    proxy_grade_report.add_argument(
        "--mapping",
        required=True,
        choices=sorted(MAPPINGS),
        help="Proxy-grade mapping that matches the assignment",
    )
    proxy_grade_report.add_argument(
        "--gradebook", required=True, help="Path to the Canvas gradebook CSV"
    )
    proxy_grade_report.add_argument(
        "--gradebook-column",
        required=True,
        help="Exact gradebook column header to use as the human score",
    )
    proxy_grade_report.add_argument(
        "--output", "-o", required=True, help="Path where the JSON report will be written"
    )
    proxy_grade_report.set_defaults(handler=handle_proxy_grade_report)

    proxy_grade_heat_map_report = proxy_grade_subparsers.add_parser(
        "heat-map-report",
        help="Generate a heat map report from real Gradescope submissions and a rubric",
    )
    proxy_grade_heat_map_report.add_argument(
        "--submissions-dir", required=True, help="Folder of Gradescope submission YAML files"
    )
    proxy_grade_heat_map_report.add_argument(
        "--mapping",
        required=True,
        choices=sorted(MAPPINGS),
        help="Proxy-grade mapping that matches the assignment",
    )
    proxy_grade_heat_map_report.add_argument(
        "--gradebook", required=True, help="Path to the Canvas gradebook CSV"
    )
    proxy_grade_heat_map_report.add_argument(
        "--rubric-definition", required=True, help="Path to the rubric_definition.json file"
    )
    proxy_grade_heat_map_report.add_argument(
        "--rubric-assessments", required=True, help="Path to the rubric_assessments.json file"
    )
    proxy_grade_heat_map_report.add_argument(
        "--output", "-o", required=True, help="Path where the JSON report will be written"
    )
    proxy_grade_heat_map_report.set_defaults(handler=handle_proxy_grade_heat_map_report)

    # anonymize commands
    anonymize_parser = subparsers.add_parser(
        "anonymize",
        help="Anonymize a downloaded course dataset",
    )
    anonymize_subparsers = anonymize_parser.add_subparsers(
        dest="anonymize_command",
        required=True,
    )

    anonymize_run = anonymize_subparsers.add_parser(
        "run",
        help="Run the anonymization pipeline on a dataset",
    )
    anonymize_run.add_argument(
        "--dataset-dir",
        required=True,
        help="Path to the downloaded course snapshot directory",
    )

    anonymize_run.set_defaults(handler=handle_anonymize_run)

    # ASU login commands
    asu_login_parser = subparsers.add_parser("asu-login", help="Saved ASU login operations")
    asu_login_subparsers = asu_login_parser.add_subparsers(dest="asu_login_command", required=True)

    asu_login_forget = asu_login_subparsers.add_parser(
        "forget",
        help="Delete the saved ASU login so the next download signs in again",
    )
    asu_login_forget.set_defaults(handler=handle_asu_login_forget)

    return parser


def _build_app_context() -> AppContext:
    root = Path(__file__).resolve().parents[1]
    tokens_path = root / "theme" / "tokens_dark.json"
    tokens = load_tokens(tokens_path)
    theme = ThemeContext(tokens=tokens)

    config_service = ConfigService()
    logger = AppLogger(name="GAVEL.cli")

    canvas_client = build_canvas_client(config_service.get(), logger)
    asu_browser = build_asu_browser(config_service.get(), logger)
    roster_client = build_roster_client(config_service.get(), logger, asu_browser)
    services = AppServices.build(canvas_client, roster_client, logger, asu_browser=asu_browser)

    # No command reads the course picked in the app or its settings, but the
    # context is the one the pages use, so both are built the way the app
    # builds them.
    settings = QSettings("GAVEL", "GAVEL")
    active_course = ActiveCourse(Workspace(default_workspace_root()), settings)

    return AppContext(
        theme=theme,
        config=config_service,
        logger=logger,
        services=services,
        active_course=active_course,
        settings=settings,
    )


if __name__ == "__main__":
    sys.exit(main())
