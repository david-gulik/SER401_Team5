from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from GAVEL.app.dtos.rubric_definition import RubricDefinition
from GAVEL.theme.context import ThemeContext
from GAVEL.ui_components.section_card import SectionCard


class CriterionCard(QFrame):
    clicked = pyqtSignal(int)

    def __init__(self, index: int) -> None:
        super().__init__()
        self.index = index
        self.setProperty("role", "grade_criterion")
        self.setProperty("selected", "false")
        self.setFixedHeight(48)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.index)
        super().mousePressEvent(event)


class GradeComparisonPanel(QWidget):
    criterion_selected = pyqtSignal(int)

    def __init__(self, theme: ThemeContext, title: str) -> None:
        super().__init__()

        self.indicator_colors = {
            "match": theme.tokens.color["status_nominal"],
            "mismatch": theme.tokens.color["status_critical"],
            "unavailable": theme.tokens.color["status_unknown"],
        }

        self.card = SectionCard(theme, title)

        self.total_label = QLabel("Total: —")
        self.total_label.setProperty("role", "text_muted")
        self.total_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.card.add_action(self.total_label)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setMinimumHeight(300)
        self.scroll_area.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.content_widget = QWidget()
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(8)

        self.message_label = QLabel("Select a student to view grading details.")
        self.message_label.setProperty("role", "text_muted")
        self.message_label.setWordWrap(True)

        self.content_layout.addWidget(self.message_label)

        self.criteria_widget = QWidget()

        self.criteria_layout = QVBoxLayout(self.criteria_widget)
        self.criteria_layout.setContentsMargins(0, 0, 0, 0)
        self.criteria_layout.setSpacing(8)
        self.content_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        self.criteria_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.content_layout.addWidget(self.criteria_widget)
        self.content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.scroll_area.setWidget(self.content_widget)
        self.card.add_row(self.scroll_area)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.card)

    def display_criteria(
        self,
        rubric: RubricDefinition,
        scores: dict[str, float] | None,
        comparison_scores: dict[str, float] | None = None,
    ) -> None:

        self.clear()
        self.message_label.setVisible(False)

        for index, criterion in enumerate(rubric.criteria, start=1):
            row_widget = CriterionCard(index - 1)
            row_widget.clicked.connect(self.criterion_selected.emit)

            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(8, 4, 8, 4)
            row_layout.setSpacing(8)

            current_score = scores.get(criterion.id) if scores is not None else None

            comparison_score = (
                comparison_scores.get(criterion.id) if comparison_scores is not None else None
            )

            if current_score is None or comparison_score is None:
                indicator_status = "unavailable"
            elif abs(current_score - comparison_score) < 0.0001:
                indicator_status = "match"
            else:
                indicator_status = "mismatch"

            indicator = QFrame()
            indicator.setFixedWidth(5)
            indicator.setSizePolicy(
                QSizePolicy.Policy.Fixed,
                QSizePolicy.Policy.Expanding,
            )
            indicator.setStyleSheet(
                "QFrame {"
                f"background-color: {self.indicator_colors[indicator_status]};"
                "border: none;"
                "border-radius: 2px;"
                "}"
            )

            indicator.setToolTip(
                {
                    "match": "Human and proxy grades match",
                    "mismatch": "Human and proxy grades differ",
                    "unavailable": "Grade comparison unavailable",
                }[indicator_status]
            )

            row_layout.addWidget(indicator)

            text_widget = QWidget()
            text_layout = QVBoxLayout(text_widget)
            text_layout.setContentsMargins(0, 0, 0, 0)
            text_layout.setSpacing(3)

            description = QLabel(f"C{index}: {criterion.description}")
            description.setWordWrap(True)
            description.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

            description.setToolTip(criterion.long_description or criterion.description)

            text_layout.addWidget(description)

            points = scores.get(criterion.id) if scores is not None else None

            if points is None:
                score_text = "—"
            else:
                score_text = f"{points:g} / {criterion.points:g}"

            score_label = QLabel(score_text)
            score_label.setMinimumWidth(65)
            score_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            score_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

            row_layout.addWidget(text_widget, 1)
            row_layout.addWidget(score_label)

            self.criteria_layout.addWidget(row_widget)

    def clear(self) -> None:
        self.total_label.setText("Total: —")
        self.total_label.setToolTip("")

        while self.criteria_layout.count():
            item = self.criteria_layout.takeAt(0)
            widget = item.widget()

            if widget is not None:
                widget.hide()
                widget.deleteLater()

        self.message_label.setText("Select a student to view grading details.")
        self.message_label.setVisible(True)
        self.scroll_area.verticalScrollBar().setValue(0)

    def select_criterion(self, selected_index: int) -> None:
        for index in range(self.criteria_layout.count()):
            card = self.criteria_layout.itemAt(index).widget()

            if card is None:
                continue

            card.setProperty("selected", "true" if index == selected_index else "false")

            card.style().unpolish(card)
            card.style().polish(card)
            card.update()
