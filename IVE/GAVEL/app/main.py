import sys
from pathlib import Path

from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import QApplication, QSplashScreen

from GAVEL.app.workspace.layout import Workspace, default_workspace_root
from GAVEL.app_context import AppContext
from GAVEL.app_services import AppServices
from GAVEL.bootstrap import build_asu_browser, build_canvas_client, build_roster_client
from GAVEL.core.active_assignment import ActiveAssignment
from GAVEL.core.active_course import ActiveCourse
from GAVEL.core.error_hook import install_error_hook
from GAVEL.core.main_window import MainWindow
from GAVEL.core.page_registry import PageRegistry
from GAVEL.pages.analytics.page import AnalyticsPage  # noqa: F401
from GAVEL.pages.autograders.page import AutogradersPage  # noqa: F401
from GAVEL.pages.download.page import DownloadPage  # noqa: F401
from GAVEL.pages.home.page import HomePage  # noqa: F401
from GAVEL.pages.inspect_grades.page import InspectGradesPage  # noqa: F401
from GAVEL.pages.sanitize.page import SanitizePage  # noqa: F401
from GAVEL.pages.settings.page import SettingsPage  # noqa: F401
from GAVEL.pages.stability_check.page import StabilityCheckPage  # noqa: F401
from GAVEL.services.config_service import ConfigService
from GAVEL.services.logger import AppLogger, configure_logging
from GAVEL.theme.context import ThemeContext
from GAVEL.theme.qss_builder import build_app_qss
from GAVEL.theme.tokens import load_tokens


def _build_splash() -> QSplashScreen | None:
    splash_path = Path(__file__).resolve().parents[1] / "assets" / "icons" / "GAVEL_logo.png"
    pixmap = QPixmap(str(splash_path))
    if pixmap.isNull():
        return None
    pixmap = pixmap.scaled(
        480,
        480,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    return QSplashScreen(pixmap, Qt.WindowType.WindowStaysOnTopHint)


def main() -> None:
    configure_logging()
    install_error_hook()
    app = QApplication(sys.argv)

    splash = _build_splash()
    if splash is not None:
        splash.show()
        app.processEvents()

    tokens_path = Path(__file__).resolve().parents[1] / "theme" / "tokens_dark.json"
    tokens = load_tokens(tokens_path)
    app.setStyleSheet(build_app_qss(tokens))
    icon_path = Path(__file__).resolve().parents[1] / "assets" / "icons" / "GAVEL_logo.ico"
    app_icon = QIcon(str(icon_path))
    app.setWindowIcon(app_icon)

    theme = ThemeContext(tokens=tokens)
    config_service = ConfigService()
    logger = AppLogger()

    canvas_client = build_canvas_client(config_service.get(), logger)
    asu_browser = build_asu_browser(config_service.get(), logger)
    roster_client = build_roster_client(config_service.get(), logger, asu_browser)
    services = AppServices.build(canvas_client, roster_client, logger, asu_browser=asu_browser)
    # The login browser stays open between downloads; close it with the app.
    app.aboutToQuit.connect(asu_browser.close)

    # Settings persist to the user's other per-app settings (the registry on
    # Windows). Shared by the last course pick and the Analytics dock layout.
    settings = QSettings("GAVEL", "GAVEL")
    active_course = ActiveCourse(Workspace(default_workspace_root()), settings)

    ctx = AppContext(
        theme=theme,
        config=config_service,
        logger=logger,
        services=services,
        active_course=active_course,
        settings=settings,
        active_assignment=ActiveAssignment(),
    )

    registry = PageRegistry.get()
    window = MainWindow(registry, ctx)
    window.resize(1200, 800)
    window.setWindowIcon(app_icon)
    window.show()
    if splash is not None:
        splash.finish(window)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
