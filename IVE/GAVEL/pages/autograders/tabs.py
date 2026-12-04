import logging
import os
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from GAVEL.app.dtos.proxy_grade_mapping import ProxyGradeMapping
from GAVEL.app.usecases.proxy_grade.mappings.ser334_m2 import SER334_M2
from GAVEL.app.usecases.proxy_grade.mappings.ser334_m3 import SER334_M3
from GAVEL.app.usecases.proxy_grade.mappings.ser334_m9 import SER334_M9
from GAVEL.app.workspace import CourseFolder
from GAVEL.app_context import AppContext
from GAVEL.core.background import run_in_background
from GAVEL.core.base_tab import ScrollableTab
from GAVEL.infra.autograders.autograder_evaluation_comparisons import (
    MatplotlibWidget,
    compare_evaluations,
    plot_bland_altman,
    plot_criterion_heatmap,
    plot_difference_histogram,
    plot_scatter_comparison,
    plot_score_distribution,
)
from GAVEL.infra.autograders.autograder_metadata import (
    AutograderInfo,
    AutograderRow,
    load_autograder,
    save_autograder_metadata,
)
from GAVEL.infra.autograders.parallel_autograder_client import (
    autograde_submissions_folder,
)
from GAVEL.ui_components.log_handler import QtLogHandler
from GAVEL.ui_components.section_card import SectionCard

log = logging.getLogger(__name__)


@dataclass
class AATSettings:
    agreement_threshold: float = 1.0
    show_individual_scores: bool = False


def get_assignment_subfolders(folder: Path) -> list[str]:
    if not folder.exists():
        return []

    if not folder.is_dir():
        return []

    return [p.name for p in folder.iterdir() if p.is_dir() and p.name != "_unmatched"]


class RunAutogradersTab(ScrollableTab):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx.theme)
        self._ctx = ctx
        self._theme = self._ctx.theme
        self._active_course = ctx.active_course

        self.assignment_folder: Path | None = None

        course = self._active_course.course if self._active_course else None

        if course is not None and course.path is not None:
            self.assignment_folder = course.path / "anonymized" / "gradescope_submissions"

        load_dotenv()
        env_dir = (os.getenv("DEFAULT_OUTPUT_DIR") or "").strip()
        self.root_path = (
            Path(env_dir).expanduser() if env_dir else Path.home() / "Downloads" / "GAVEL"
        )
        self.courses_path = self.root_path / "courses"
        self.autograders_path = self.root_path / "autograders"

        self.assignment_combo: QComboBox | None = None

        self.autograders_card: SectionCard | None = None
        self.autograder_rows: list[AutograderRow] = []

        self.add_section(self._build_course_label_card())
        self.add_section(self._build_assignments_dropdown())
        self.add_section(self._build_available_autograders_dropdown())

        self.run_btn = QPushButton("Run")

        icon = QApplication.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay)

        self.run_btn.setIcon(icon)
        self.run_btn.setEnabled(False)
        self.run_btn.clicked.connect(self._run_autograders)
        self.add_section(self.run_btn)

        self.log_output = QPlainTextEdit()
        self.log_output.setReadOnly(True)

        self.log_handler = QtLogHandler()

        self.log_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))

        self.log_handler.message_emitted.connect(self.log_output.appendPlainText)
        autograder_logger = logging.getLogger("autograder_client")

        autograder_logger.addHandler(self.log_handler)
        self._log_card = SectionCard(self._theme, "Execution Log")
        self._log_card.add_row(self.log_output)

        clear_log_btn = QPushButton("Clear Log")
        clear_log_btn.clicked.connect(self._clear_text_log)
        self._log_card.add_title_suffix(clear_log_btn)

        self.add_section(self._log_card)

        self.add_stretch()
        self._active_course.changed.connect(self._on_active_course_changed)

        self._on_active_course_changed(self._active_course.course)

    def _clear_text_log(self):
        self.log_output.clear()

    # building a stub description card

    def _build_description_card(self) -> QWidget:
        card = SectionCard(self._theme, "Run Autograder(s)")
        badge = QLabel("(early alpha)")
        badge.setProperty("role", "text_muted")
        card.add_title_suffix(badge)
        description = QLabel("What a mess this page is!..")
        description.setWordWrap(True)
        card.add_row(description)
        return card

    def _build_course_label_card(self) -> QWidget:
        card = SectionCard(self._theme, "Selected Course:")
        # Both labels are filled in by _update_course_label, which also covers
        # having no course selected.
        self._course_label = QLabel()
        card.add_title_suffix(self._course_label)
        self._course_assignment_count_label = QLabel()
        self._active_course.changed.connect(self._update_course_label)

        self._update_course_label(self._active_course.course)

        card.add_row(self._course_assignment_count_label)
        return card

    # this is the assignments dropdown which will populate upon selection of a course

    def _build_assignments_dropdown(self) -> QWidget:
        card = SectionCard(self._theme, "Select Assignment:")

        self.assignment_combo = QComboBox()
        self.assignment_combo.setProperty("role", "dropdown")

        self.assignment_combo.setCurrentIndex(-1)

        self.assignment_combo.currentTextChanged.connect(self._on_assignment_selected)

        card.add_row(self.assignment_combo)
        return card

    # this checkbox field populates upon selection of an assignment

    def _build_available_autograders_dropdown(self) -> QWidget:
        self.autograders_card = SectionCard(self._theme, "Select Autograder(s):")

        controls = QWidget()
        controls_layout = QHBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)

        self.select_all_btn = QPushButton("Select All")
        self.select_unrun_btn = QPushButton("Select Not Yet Run")
        self.deselect_all_btn = QPushButton("Clear Selections")

        self.select_all_btn.clicked.connect(self._select_all_autograders)

        self.select_unrun_btn.clicked.connect(self._select_unrun_autograders)

        self.deselect_all_btn.clicked.connect(self._deselect_autograders)
        controls_layout.addStretch()
        controls_layout.addWidget(self.select_all_btn)
        controls_layout.addWidget(self.select_unrun_btn)
        controls_layout.addWidget(self.deselect_all_btn)

        self.autograders_card.add_title_suffix(controls)

        return self.autograders_card

    def _select_all_autograders(self) -> None:
        for row in self.autograder_rows:
            row.checkbox.setChecked(True)

        self._update_run_button_state()

    def _select_unrun_autograders(self) -> None:
        for row in self.autograder_rows:
            row.checkbox.setChecked(not row.autograder.has_run)

        self._update_run_button_state()

    def _deselect_autograders(self) -> None:
        for row in self.autograder_rows:
            row.checkbox.setChecked(False)
        self._update_run_button_state()

    # this method updates the available assignments and clears the autograders

    def _on_active_course_changed(
        self,
        course: CourseFolder | None,
    ) -> None:
        if course is None:
            self.assignment_combo.clear()
            self._clear_autograders()
            return

        self.assignment_folder = course.path / "anonymized" / "gradescope_submissions"

        self.evaluations_folder = course.path / "anonymized" / "evaluations"

        self.saved_evaluations_folder = self.evaluations_folder

        assignments = get_assignment_subfolders(self.assignment_folder)

        self.assignment_combo.clear()
        self.assignment_combo.addItems(assignments)
        self.assignment_combo.setCurrentIndex(-1)

        self._clear_autograders()

    def _on_assignment_selected(self, assignment: str) -> None:
        active_course = self._active_course.course

        if active_course is None or not assignment:
            return

        course_name = active_course.key.course_label

        def normalize(s: str) -> str:
            return "".join(s.lower().split())

        course_name = normalize(course_name)
        autograder_folder = self.autograders_path / course_name / assignment

        self.evaluations_folder = self.saved_evaluations_folder / assignment

        self.submissions_folder = (
            active_course.path / "anonymized" / "gradescope_submissions" / assignment
        )
        self._update_run_button_state()

        self._populate_autograders(autograder_folder)

    def _populate_autograders(self, autograders_folder: Path) -> None:

        self._clear_autograders()

        self.autograder_rows = []

        for folder_name in get_assignment_subfolders(autograders_folder):
            folder = autograders_folder / folder_name

            info = load_autograder(folder)

            row = AutograderRow(self._theme, info)

            row.checkbox.stateChanged.connect(self._update_run_button_state)

            self.autograder_rows.append(row)

            self.autograders_card.add_row(row)

    def _clear_autograders(self) -> None:
        while self.autograder_rows:
            row = self.autograder_rows.pop()

            self.autograders_card._body_layout.removeWidget(row)

            row.deleteLater()

    def _run_autograders(self):
        for row in self.autograder_rows:
            if not row.checkbox.isChecked():
                continue

            def work(row=row):
                return autograde_submissions_folder(
                    input_folder=self.submissions_folder,
                    output_folder=self.evaluations_folder,
                    autograder_folder_arg=row.autograder.path.resolve(),
                )

            def on_result(elapsed, row=row):
                row.autograder.has_run = True
                row.autograder.duration_seconds = elapsed
                row.autograder.last_run = datetime.now()
                row.autograder.last_status = "success"

                save_autograder_metadata(row.autograder)
                row.refresh()

            def on_error(exc, row=row):
                row.autograder.has_run = True
                row.autograder.duration_seconds = None
                row.autograder.last_run = None
                row.autograder.last_status = "failure"

                save_autograder_metadata(row.autograder)
                row.refresh()

            run_in_background(
                work,
                on_result,
                on_error,
            )

    def _update_run_button_state(self) -> None:
        self.run_btn.setEnabled(self._can_run())

    def _can_run(self) -> bool:
        course_selected = self._active_course.course is not None
        assignment_selected = bool(self.assignment_combo.currentText())

        autograder_selected = any(row.checkbox.isChecked() for row in self.autograder_rows)

        if not course_selected:
            self.run_btn.setToolTip("Select a course")

        elif not assignment_selected:
            self.run_btn.setToolTip("Select an assignment")

        elif not autograder_selected:
            self.run_btn.setToolTip("Select at least one autograder")

        else:
            self.run_btn.setToolTip("")

        return course_selected and assignment_selected and autograder_selected

    def selected_autograders(self) -> list[AutograderInfo]:
        return [row.autograder for row in self.autograder_rows if row.checkbox.isChecked()]

    def _update_course_label(
        self,
        course: CourseFolder | None,
    ) -> None:
        if course is None:
            self._course_label.setText("No course selected")
            self._course_assignment_count_label.setText(
                "0 assignment(s) available for autograding."
            )
            return

        self._course_label.setText(course.key.folder_name)

        assignment_folder = course.path / "anonymized" / "gradescope_submissions"

        assignments = len(get_assignment_subfolders(assignment_folder))

        self._course_assignment_count_label.setText(
            f"{assignments} assignment(s) available for autograding."
        )


class AATComparisonPage(ScrollableTab):
    PROXY_MAPPINGS = {
        "m2": SER334_M2,
        "m3": SER334_M3,
        "m9": SER334_M9,
    }

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx.theme)
        self.mapping_label = QLabel()
        self._ctx = ctx
        self._theme = ctx.theme
        self._active_course = ctx.active_course
        self._active_course.changed.connect(self._on_active_course_changed)
        load_dotenv()
        env_dir = (os.getenv("DEFAULT_OUTPUT_DIR") or "").strip()
        self.root_path = (
            Path(env_dir).expanduser() if env_dir else Path.home() / "Downloads" / "GAVEL"
        )
        self.courses_path = self.root_path / "courses"
        self.autograders_path = self.root_path / "autograders"
        # The page is built before the course gate, so there may be no course yet.
        course = self._active_course.course
        self.assignment_folder: Path | None = (
            course.path / "anonymized" / "gradescope_submissions" if course is not None else None
        )
        self._evaluation_sets: list[str] = []
        self.reference_combo = QComboBox()
        self.reference_combo.currentTextChanged.connect(self._on_reference_changed)
        self.candidate_combo = QComboBox()
        self.visualization_tabs: QTabWidget | None = None
        self.proxy_mapping: ProxyGradeMapping | None = None

        self.stacked_widget: QStackedWidget | None = None

        self.selection_page: QWidget | None = None
        self.results_page: QWidget | None = None

        self.scatter_chart: MatplotlibWidget | None = None
        self.histogram_chart: MatplotlibWidget | None = None
        self.distribution_chart: MatplotlibWidget | None = None
        self.bland_altman_chart: MatplotlibWidget | None = None
        self.heatmap_chart: MatplotlibWidget | None = None

        self.summary_tab: QWidget | None = None
        self.outliers_tab: QWidget | None = None

        self.outliers_table: QTableWidget | None = None

        self.correlation_label: QLabel | None = None
        self.mean_difference_label: QLabel | None = None
        self.std_difference_label: QLabel | None = None
        self.within_one_label: QLabel | None = None
        self.largest_difference_label: QLabel | None = None

        self._comparison_df = None
        self._reference_name = None
        self._candidate_name = None

        self.correlation_warning_threshold = 0.90
        self.max_outliers_to_display = 20

        self.stacked_widget = QStackedWidget()
        self.settings = AATSettings()

        self.selection_page = self._build_selection_page()
        self.results_page = self._build_results_page()

        self.stacked_widget.addWidget(self.selection_page)

        self.stacked_widget.addWidget(self.results_page)

        self.add_section(self.stacked_widget)

        self.visualization_tabs.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        self.visualization_tabs.setMinimumSize(
            0,
            0,
        )

    def _build_selection_page(self) -> QWidget:
        page = QWidget()

        layout = QVBoxLayout(page)

        layout.addWidget(self._build_assignments_dropdown())

        self._on_active_course_changed(self._active_course.course)

        layout.addWidget(self._build_evaluations_selection())

        layout.addWidget(self._build_settings_card())

        layout.addStretch()

        return page

    def _build_results_page(self) -> QWidget:
        page = QWidget()

        layout = QVBoxLayout(page)
        button_layout = QHBoxLayout()
        self.back_btn = QPushButton("← Return to Selection")
        button_layout.addWidget(self.back_btn)

        self.back_btn.clicked.connect(self._show_selection_page)

        self.export_btn = QPushButton("Export Visualizations")

        self.export_btn.clicked.connect(self._export_comparison_report)
        button_layout.addWidget(self.export_btn)

        self.copy_summary_btn = QPushButton("Copy Summary")

        self.copy_summary_btn.clicked.connect(self._copy_summary_to_clipboard)
        button_layout.addWidget(self.copy_summary_btn)
        layout.addLayout(button_layout)

        layout.addWidget(
            self._build_visualizations_card(),
            stretch=1,
        )

        return page

    def _build_summary_text(self) -> str:
        df = self._comparison_df

        threshold = self.settings.agreement_threshold

        ref_col = f"{self._reference_name}_total"
        cand_col = f"{self._candidate_name}_total"

        correlation = np.corrcoef(
            df[ref_col],
            df[cand_col],
        )[0, 1]

        mean_difference = df["difference"].mean()
        std_difference = df["difference"].std()

        within_threshold = (np.abs(df["difference"]) <= threshold).mean() * 100

        reference_mean = df[ref_col].mean()
        candidate_mean = df[cand_col].mean()

        reference_suffix = f"_{self._reference_name}"
        candidate_suffix = f"_{self._candidate_name}"

        criterion_rows = [
            "| Criterion | "
            f"{self._reference_name} Mean | "
            f"{self._candidate_name} Mean | "
            "Difference |",
            "|-----------|-----------:|-----------:|-----------:|",
        ]

        for ref_column in sorted(df.columns):
            if not ref_column.endswith(reference_suffix):
                continue

            if ref_column == ref_col:
                continue

            criterion_name = ref_column.removesuffix(reference_suffix)

            candidate_column = criterion_name + candidate_suffix

            if candidate_column not in df.columns:
                continue

            ref_mean = df[ref_column].mean()
            cand_mean = df[candidate_column].mean()

            criterion_rows.append(
                f"| {criterion_name} | "
                f"{ref_mean:.2f} | "
                f"{cand_mean:.2f} | "
                f"{(cand_mean - ref_mean):+.2f} |"
            )

        criterion_summary = (
            "\n".join(criterion_rows)
            if criterion_rows
            else "- No criterion-level statistics available."
        )

        return (
            "# Autograder Comparison Report\n\n"
            f"Reference: {self._reference_name}\n"
            f"Candidate: {self._candidate_name}\n\n"
            "## Overall Means\n"
            f"- {self._reference_name}: {reference_mean:.2f}\n"
            f"- {self._candidate_name}: {candidate_mean:.2f}\n\n"
            "## Per-Criterion Means\n\n"
            f"{criterion_summary}\n\n"
            "## Agreement Statistics\n"
            f"- Correlation: {correlation:.3f}\n"
            f"- Mean Difference: {mean_difference:.3f}\n"
            f"- Standard Deviation: {std_difference:.3f}\n"
            f"- Within ±{threshold:g} Point(s): "
            f"{within_threshold:.1f}%\n"
        )

    def _copy_summary_to_clipboard(self) -> None:
        if self._comparison_df is None:
            return

        QApplication.clipboard().setText(self._build_summary_text())

        toast = QLabel(
            "✓ Copied to clipboard!",
            self,
        )

        toast.setStyleSheet("""
            background-color: #2d8f4e;
            color: white;
            padding: 6px;
            border-radius: 2px;
            font-weight: bold;
        """)

        toast.adjustSize()

        toast.move(
            self.width() - toast.width() - 20,
            20,
        )

        toast.show()

        QTimer.singleShot(
            2000,
            toast.deleteLater,
        )

    def _open_submission_folder(self, folder: str) -> None:
        # print("OPENING:", folder)

        path = Path(folder)

        if path.exists():
            # print("EXISTS")

            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        # else:
        #     print("MISSING")

    def _export_comparison_report(self) -> None:
        if self._comparison_df is None:
            return

        active_course = self._active_course.course
        threshold = self.settings.agreement_threshold

        if active_course is None:
            return

        try:
            report_folder = self._write_comparison_report(active_course, threshold)
        except OSError as exc:
            log.exception("Could not export the comparison report")
            QMessageBox.warning(self, "Export failed", f"Could not save the report: {exc}")
            return

        self._show_toast(f"✓ Export saved to {report_folder.name}!")

    def _write_comparison_report(self, active_course: CourseFolder, threshold: float) -> Path:
        reports_folder = active_course.path / "anonymized" / "reports"

        reports_folder.mkdir(
            parents=True,
            exist_ok=True,
        )

        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

        report_folder = (
            reports_folder / f"{self._reference_name}_vs_{self._candidate_name}_{timestamp}"
        )

        report_folder.mkdir(
            exist_ok=True,
        )

        self.distribution_chart.figure.savefig(
            report_folder / "distribution.png",
            dpi=300,
            bbox_inches="tight",
        )

        self.scatter_chart.figure.savefig(
            report_folder / "scatter.png",
            dpi=300,
            bbox_inches="tight",
        )

        self.histogram_chart.figure.savefig(
            report_folder / "differences.png",
            dpi=300,
            bbox_inches="tight",
        )

        self.bland_altman_chart.figure.savefig(
            report_folder / "bland_altman.png",
            dpi=300,
            bbox_inches="tight",
        )

        self.heatmap_chart.figure.savefig(
            report_folder / "criteria_heatmap.png",
            dpi=300,
            bbox_inches="tight",
        )

        df = self._comparison_df

        summary_text = self._build_summary_text()

        with open(
            report_folder / "summary.txt",
            "w",
            encoding="utf-8",
        ) as file:
            file.write(summary_text)

        outliers = df[np.abs(df["difference"]) > threshold]

        outliers.to_csv(
            report_folder / "outliers.csv",
            index=False,
        )

        return report_folder

    def _show_toast(self, message: str) -> None:
        toast = QLabel(
            message,
            self,
        )

        toast.setStyleSheet("""
            background-color: #2d8f4e;
            color: white;
            padding: 8px 16px;
            border-radius: 6px;
            font-weight: bold;
        """)

        toast.adjustSize()

        toast.move(
            self.width() - toast.width() - 20,
            20,
        )

        toast.show()

        QTimer.singleShot(
            2500,
            toast.deleteLater,
        )

    def _show_selection_page(self) -> None:
        self.stacked_widget.setCurrentWidget(self.selection_page)

    def _show_results_page(self) -> None:
        self.stacked_widget.setCurrentWidget(self.results_page)

    def _build_assignments_dropdown(self) -> QWidget:
        card = SectionCard(self._theme, "Select Assignment:")

        self.assignment_combo = QComboBox()
        self.assignment_combo.setProperty("role", "dropdown")

        self.assignment_combo.setCurrentIndex(-1)

        self.assignment_combo.currentTextChanged.connect(self._on_assignment_selected)

        card.add_row(self.assignment_combo)
        return card

    def _build_evaluations_selection(self) -> QWidget:
        card = SectionCard(
            self._theme,
            "Select Autograder Evaluation Sets:",
        )

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        reference_label = QLabel("Reference")
        candidate_label = QLabel("Candidate")

        reference_label.setStyleSheet(
            """
            font-size: 14px;
            font-weight: 700;
            """
        )

        candidate_label.setStyleSheet(
            """
            font-size: 14px;
            font-weight: 700;
            """
        )

        layout.addWidget(reference_label)
        layout.addWidget(self.reference_combo)

        layout.addWidget(candidate_label)
        layout.addWidget(self.candidate_combo)

        self.compare_btn = QPushButton("Compare")

        self.compare_btn.clicked.connect(self._compare_selected_evaluations)

        layout.addWidget(self.compare_btn)

        layout.addWidget(self.mapping_label)
        self.mapping_label.setText("")

        card.add_row(container)

        return card

    def _build_visualizations_card(self) -> QWidget:
        card = SectionCard(
            self._theme,
            "Comparison Visualizations",
        )

        self.visualization_tabs = QTabWidget()

        self.distribution_chart = MatplotlibWidget()
        self.scatter_chart = MatplotlibWidget()
        self.histogram_chart = MatplotlibWidget()
        self.bland_altman_chart = MatplotlibWidget()
        self.heatmap_chart = MatplotlibWidget()

        for chart in (
            self.distribution_chart,
            self.scatter_chart,
            self.histogram_chart,
            self.bland_altman_chart,
            self.heatmap_chart,
        ):
            chart.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Expanding,
            )

        self.summary_tab = self._build_summary_tab()
        self.outliers_tab = self._build_outliers_tab()

        self.visualization_tabs.addTab(
            self.distribution_chart,
            "Distribution",
        )

        self.visualization_tabs.addTab(
            self.scatter_chart,
            "Scatter",
        )

        self.visualization_tabs.addTab(
            self.histogram_chart,
            "Differences",
        )

        self.visualization_tabs.addTab(
            self.bland_altman_chart,
            "Bland-Altman",
        )

        self.visualization_tabs.addTab(
            self.heatmap_chart,
            "Criteria",
        )

        self.visualization_tabs.addTab(
            self.summary_tab,
            "Statistics",
        )

        self.visualization_tabs.addTab(
            self.outliers_tab,
            "Outliers",
        )

        card.add_row(self.visualization_tabs)

        return card

    def _populate_summary_statistics(
        self,
        df,
        reference_name: str,
        candidate_name: str,
        threshold: float = 1.0,
    ) -> None:

        ref_col = f"{reference_name}_total"
        cand_col = f"{candidate_name}_total"

        correlation = np.corrcoef(
            df[ref_col],
            df[cand_col],
        )[0, 1]

        mean_difference = df["difference"].mean()

        std_difference = df["difference"].std()

        within_threshold = (np.abs(df["difference"]) <= threshold).mean() * 100

        largest = df.loc[df["abs_difference"].idxmax()]

        self.correlation_label.setText(f"Correlation: {correlation:.3f}")

        self.mean_difference_label.setText(f"Mean Difference: {mean_difference:.3f}")

        self.std_difference_label.setText(f"Standard Deviation: {std_difference:.3f}")

        self.within_one_label.setText(f"Within ±{threshold:g} Point(s): {within_threshold:.1f}%")

        self.largest_difference_label.setText(
            f"Largest Difference: {largest['submission']} ({largest['abs_difference']:.2f})"
        )

    def _populate_outliers_table(
        self,
        df,
        reference_name: str,
        candidate_name: str,
        threshold: float = 1.0,
    ) -> None:

        ref_col = f"{reference_name}_total"
        cand_col = f"{candidate_name}_total"

        outliers = df[np.abs(df["difference"]) > threshold].copy()

        delta_columns = [col for col in df.columns if col.endswith("_delta")]

        self.outliers_table.clearContents()

        self.outliers_table.setRowCount(len(outliers))

        for row_idx, (_, row) in enumerate(outliers.iterrows()):
            criterion_deltas = []

            for column in delta_columns:
                value = row[column]

                if value != 0:
                    criterion_name = column.removesuffix("_delta")

                    criterion_deltas.append(
                        (
                            criterion_name,
                            abs(value),
                            value,
                        )
                    )

            criterion_deltas.sort(
                key=lambda x: x[1],
                reverse=True,
            )

            top_five = criterion_deltas[:5]

            criterion_text = "\n".join(f"{name}: {delta:+.1f}" for name, _, delta in top_five)

            self.outliers_table.setItem(
                row_idx,
                0,
                QTableWidgetItem(row["submission"]),
            )

            self.outliers_table.setItem(
                row_idx,
                1,
                QTableWidgetItem(f"{row[ref_col]:.1f}"),
            )

            self.outliers_table.setItem(
                row_idx,
                2,
                QTableWidgetItem(f"{row[cand_col]:.1f}"),
            )

            self.outliers_table.setItem(
                row_idx,
                3,
                QTableWidgetItem(f"{row['difference']:+.1f}"),
            )

            self.outliers_table.setItem(
                row_idx,
                4,
                QTableWidgetItem(criterion_text),
            )

            submission_name = row["submission"]

            submission_folder = self.submissions_folder / f"submission_{submission_name}"

            button = QPushButton("📁")

            button.clicked.connect(
                partial(
                    self._open_submission_folder,
                    str(submission_folder),
                )
            )

            self.outliers_table.setCellWidget(
                row_idx,
                5,
                button,
            )

        self.outliers_table.resizeColumnsToContents()

    def _compare_selected_evaluations(self) -> None:

        reference_name = self.reference_combo.currentText()
        candidate_name = self.candidate_combo.currentText()

        if not reference_name or not candidate_name:
            return

        if reference_name == candidate_name:
            return

        self.reference_evaluation_folder = self.evaluations_folder / reference_name
        self.candidate_evaluation_folder = self.evaluations_folder / candidate_name

        # Evaluation folders come from earlier runs on disk, which may be empty,
        # half-written or from a different autograder; any of those is reported
        # instead of closing the page.
        try:
            df = compare_evaluations(
                reference_folder=self.reference_evaluation_folder,
                candidate_folder=self.candidate_evaluation_folder,
                reference_name=reference_name,
                candidate_name=candidate_name,
                mapping=self.proxy_mapping,
                # simulate_changes=True,
            )
            self._populate_visualizations(
                df,
                reference_name,
                candidate_name,
            )
        except Exception as exc:  # noqa: BLE001 - shown to the user instead of crashing
            log.exception("Could not compare %s with %s", reference_name, candidate_name)
            QMessageBox.warning(
                self,
                "Comparison failed",
                f"Could not compare '{reference_name}' with '{candidate_name}': "
                f"{type(exc).__name__}: {exc}",
            )
            return

        self._comparison_df = df
        self._reference_name = reference_name
        self._candidate_name = candidate_name

        self._show_results_page()

    def _build_summary_tab(self) -> QWidget:
        widget = QWidget()

        layout = QVBoxLayout(widget)

        self.correlation_label = QLabel()
        self.mean_difference_label = QLabel()
        self.std_difference_label = QLabel()
        self.within_one_label = QLabel()
        self.largest_difference_label = QLabel()

        for label in (
            self.correlation_label,
            self.mean_difference_label,
            self.std_difference_label,
            self.within_one_label,
            self.largest_difference_label,
        ):
            label.setStyleSheet(
                """
                font-size: 16px;
                padding: 4px;
                """
            )

            layout.addWidget(label)

        layout.addStretch()

        return widget

    def _build_outliers_tab(self) -> QWidget:
        widget = QWidget()

        layout = QVBoxLayout(widget)

        self.outliers_table = QTableWidget()

        self.outliers_table.setColumnCount(6)

        self.outliers_table.setHorizontalHeaderLabels(
            [
                "Submission",
                "Reference",
                "Candidate",
                "Difference",
                "Top Differences",
                "Folder",
            ]
        )

        self.outliers_table.setSortingEnabled(True)

        layout.addWidget(self.outliers_table)

        return widget

    def _populate_visualizations(
        self,
        df,
        reference_name: str,
        candidate_name: str,
    ) -> None:

        threshold = self.settings.agreement_threshold

        ax = self.distribution_chart.get_axis()

        plot_score_distribution(
            ax,
            df,
            reference_name,
            candidate_name,
            self.settings.show_individual_scores,
        )

        self.distribution_chart.draw()

        ax = self.scatter_chart.get_axis()

        plot_scatter_comparison(
            ax,
            df,
            reference_name,
            candidate_name,
            threshold,
        )

        self.scatter_chart.draw()

        ax = self.histogram_chart.get_axis()

        plot_difference_histogram(
            ax,
            df,
            threshold,
        )

        self.histogram_chart.draw()

        ax = self.bland_altman_chart.get_axis()

        plot_bland_altman(
            ax,
            df,
            reference_name,
            candidate_name,
        )

        self.bland_altman_chart.draw()

        ax = self.heatmap_chart.get_axis()

        plot_criterion_heatmap(
            ax,
            df,
        )

        self.heatmap_chart.draw()

        self._populate_summary_statistics(
            df,
            reference_name,
            candidate_name,
            threshold,
        )

        self._populate_outliers_table(
            df,
            reference_name,
            candidate_name,
            threshold,
        )

        self.scatter_chart.store_home_view()
        self.distribution_chart.store_home_view()
        self.histogram_chart.store_home_view()
        self.bland_altman_chart.store_home_view()
        self.heatmap_chart.store_home_view()

    def _populate_evaluation_lists(
        self,
        evaluations_folder: Path,
    ) -> None:
        self._evaluation_sets = get_assignment_subfolders(evaluations_folder)

        self.reference_combo.clear()
        self.reference_combo.addItems(self._evaluation_sets)

        if self._evaluation_sets:
            self.reference_combo.setCurrentIndex(0)

        self._on_reference_changed()

    def _on_reference_changed(self) -> None:
        selected_reference = self.reference_combo.currentText()

        self.candidate_combo.clear()

        candidates = [
            evaluation for evaluation in self._evaluation_sets if evaluation != selected_reference
        ]

        self.candidate_combo.addItems(candidates)

        if candidates:
            self.candidate_combo.setCurrentIndex(0)

    def _on_assignment_selected(self, assignment: str) -> None:
        active_course = self._active_course.course

        if active_course is None or not assignment:
            return

        self.proxy_mapping = self.PROXY_MAPPINGS.get(
            assignment.lower(),
            None,
        )

        self.evaluations_folder = self.saved_evaluations_folder / assignment

        self.submissions_folder = (
            active_course.path / "anonymized" / "gradescope_submissions" / assignment
        )

        self._populate_evaluation_lists(self.evaluations_folder)
        self.mapping_label.setText(
            f"Proxy Mapping: {self.proxy_mapping.name if self.proxy_mapping else 'None'}"
        )

    def _on_active_course_changed(
        self,
        course: CourseFolder | None,
    ) -> None:
        if course is None:
            self.assignment_folder = None
            self.assignment_combo.clear()
            self.reference_combo.clear()
            self.candidate_combo.clear()
            return

        self.assignment_folder = course.path / "anonymized" / "gradescope_submissions"

        self.evaluations_folder = course.path / "anonymized" / "evaluations"

        self.saved_evaluations_folder = self.evaluations_folder

        assignments = get_assignment_subfolders(self.assignment_folder)

        self.assignment_combo.clear()
        self.assignment_combo.addItems(assignments)
        self.assignment_combo.setCurrentIndex(-1)

        self.reference_combo.clear()
        self.candidate_combo.clear()

    def _build_settings_card(self) -> QWidget:
        card = SectionCard(
            self._theme,
            "AAT Settings",
        )

        settings_widget = QWidget()
        layout = QFormLayout(settings_widget)

        self.outlier_threshold_spin = QDoubleSpinBox()
        self.outlier_threshold_spin.setRange(0.0, 20.0)
        self.outlier_threshold_spin.setSingleStep(0.5)
        self.outlier_threshold_spin.setValue(1.0)
        self.outlier_threshold_spin.valueChanged.connect(self._on_threshold_changed)

        layout.addRow(
            "Difference Threshold:",
            self.outlier_threshold_spin,
        )

        self.show_scores_checkbox = QCheckBox("Show Individual Scores")

        self.show_scores_checkbox.setChecked(self.settings.show_individual_scores)

        self.show_scores_checkbox.toggled.connect(self._on_show_scores_changed)

        layout.addRow(
            "Distribution Plot:",
            self.show_scores_checkbox,
        )

        card.add_row(settings_widget)

        return card

    def _on_threshold_changed(self, value: float) -> None:
        self.settings.agreement_threshold = value

    def _on_show_scores_changed(self, checked: bool) -> None:
        self.settings.show_individual_scores = checked
