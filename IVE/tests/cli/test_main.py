"""The CLI builds its own application context and runs a command with it."""

from __future__ import annotations

from pathlib import Path

import pytest
from PyQt6.QtCore import QSettings

from GAVEL.app.workspace.layout import Workspace
from GAVEL.app.workspace.manifest import load_manifest
from GAVEL.app_context import AppContext
from GAVEL.cli import main as cli_main
from GAVEL.services.config_service import ConfigService
from tests.quality.download_fakes import (
    COURSE,
    COURSE_KEY,
    CourseCanvasClient,
    course_roster_client,
)


class FakeBrowser:
    def __init__(self) -> None:
        self.close_calls = 0

    def close(self) -> None:
        self.close_calls += 1


@pytest.fixture
def browser() -> FakeBrowser:
    return FakeBrowser()


@pytest.fixture
def canvas() -> CourseCanvasClient:
    return CourseCanvasClient()


@pytest.fixture(autouse=True)
def fake_services(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    canvas: CourseCanvasClient,
    browser: FakeBrowser,
) -> None:
    """Everything the context is built from, kept away from this machine's own setup.

    No ``.env`` is read, no saved login is touched, and the settings and the
    workspace are in ``tmp_path``. The context itself is built by the real code.
    """
    roster = course_roster_client()
    monkeypatch.setattr(cli_main, "ConfigService", lambda: ConfigService(env={}))
    monkeypatch.setattr(cli_main, "build_canvas_client", lambda cfg, logger: canvas)
    monkeypatch.setattr(cli_main, "build_asu_browser", lambda cfg, logger: browser)
    monkeypatch.setattr(cli_main, "build_roster_client", lambda cfg, logger, asu_browser: roster)
    monkeypatch.setattr(
        cli_main,
        "QSettings",
        lambda *names: QSettings(str(tmp_path / "gavel.ini"), QSettings.Format.IniFormat),
    )
    monkeypatch.setenv("DEFAULT_OUTPUT_DIR", str(tmp_path / "workspace"))


def test_the_context_is_built_with_everything_it_holds(
    tmp_path: Path, canvas: CourseCanvasClient, browser: FakeBrowser
) -> None:
    context = cli_main._build_app_context()

    assert isinstance(context, AppContext)
    assert context.services.canvas_client is canvas
    assert context.services.asu_browser is browser
    assert context.active_course.workspace == Workspace(tmp_path / "workspace")
    assert context.active_course.course is None


def test_a_download_command_runs_with_the_context_the_cli_builds(
    tmp_path: Path, browser: FakeBrowser
) -> None:
    exit_code = cli_main.main(["canvas-gradebook", "download", "--course-id", str(COURSE.id)])

    assert exit_code == 0
    # No --workspace was given, so the file is in the default workspace.
    folder = Workspace(tmp_path / "workspace").course(COURSE_KEY)
    assert folder.original.gradebook_csv.is_file()
    assert load_manifest(folder.manifest_path).artifact("original/gradebook.csv") is not None
    assert browser.close_calls == 1
