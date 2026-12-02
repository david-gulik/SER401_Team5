from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from GAVEL.app.dtos.rubric_definition import RubricCriterionDefinition
from GAVEL.theme.context import ThemeContext
from GAVEL.ui_components.section_card import SectionCard


class RubricCorrectionPanel(QWidget):
    correction_changed = pyqtSignal(object)
    notes_changed = pyqtSignal(str)

    def __init__(self, theme: ThemeContext) -> None:
        super().__init__()
        colors = theme.tokens.color
        shape = theme.tokens.shape

        self.card = SectionCard(theme, "Rubric Correction")

        self.original_grade_widget = QWidget()
        self.original_grade_layout = QHBoxLayout(self.original_grade_widget)
        self.original_grade_layout.setContentsMargins(0, 0, 0, 0)
        self.original_grade_layout.setSpacing(10)

        self.original_grade_label = QLabel("Original Grade (Canvas):")

        original_font = self.original_grade_label.font()
        original_font.setBold(True)
        self.original_grade_label.setFont(original_font)

        self.original_grade_value = QLabel("—")
        self.original_grade_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.original_grade_value.setMinimumWidth(64)

        self.original_grade_value.setStyleSheet(f"""
            QLabel {{
                background-color: {colors["selection_bg"]};
                color: {colors["selection_text"]};
                border-radius: {shape["radius_md"]}px;
                padding: 4px 10px;
                font-weight: bold;
            }}
        """)

        self.original_grade_layout.addWidget(self.original_grade_label)
        self.original_grade_layout.addWidget(self.original_grade_value)
        self.original_grade_layout.addStretch()

        self.card.add_row(self.original_grade_widget)

        grade_separator = QFrame()
        grade_separator.setFrameShape(QFrame.Shape.HLine)
        grade_separator.setFrameShadow(QFrame.Shadow.Sunken)
        self.card.add_row(grade_separator)

        self.grade_options_widget = QWidget()

        self.grade_options_layout = QVBoxLayout(self.grade_options_widget)
        self.grade_options_layout.setContentsMargins(0, 4, 0, 8)
        self.grade_options_layout.setSpacing(10)

        self.grade_options_label = QLabel("Set Corrected Grade")

        heading_font = self.grade_options_label.font()
        heading_font.setBold(True)
        self.grade_options_label.setFont(heading_font)

        self.grade_options_layout.addWidget(self.grade_options_label)

        self.grade_options_box = QFrame()
        self.grade_options_box.setObjectName("gradeOptionsBox")

        self.grade_options_box.setStyleSheet(f"""
            QFrame#gradeOptionsBox {{
                background-color: {colors["surface"]};
                border: {shape["border_width"]}px solid {colors["border"]};
                border-radius: {shape["radius_md"]}px;
            }}

            QFrame#gradeOptionsBox QRadioButton {{
                color: {colors["text"]};
                background-color: transparent;
                border: none;
            }}
        """)

        self.grade_buttons_layout = QHBoxLayout(self.grade_options_box)
        self.grade_buttons_layout.setContentsMargins(10, 10, 10, 10)
        self.grade_buttons_layout.setSpacing(8)

        self.grade_options_layout.addWidget(self.grade_options_box)

        self.grade_buttons = QButtonGroup(self)

        self.grade_buttons.setExclusive(True)

        self.card.add_row(self.grade_options_widget)

        self.description_label = QLabel("Criterion Description")
        self.description_label.setWordWrap(True)

        description_font = self.description_label.font()
        description_font.setBold(True)
        self.description_label.setFont(description_font)

        self.description_text = QLabel("Select a criterion to view its description.")
        self.description_text.setWordWrap(True)

        self.description_text.setStyleSheet(f"""
            QLabel {{
                background-color: {colors["surface"]};
                color: {colors["text"]};
                border: {shape["border_width"]}px solid {colors["border"]};
                border-radius: {shape["radius_md"]}px;
                padding: 10px;
            }}
        """)

        self.card.add_row(self.description_label)
        self.card.add_row(self.description_text)

        notes_separator = QFrame()
        notes_separator.setFrameShape(QFrame.Shape.HLine)
        notes_separator.setFrameShadow(QFrame.Shadow.Sunken)
        self.card.add_row(notes_separator)

        self.notes_label = QLabel("Correction Notes (optional)")

        notes_font = self.notes_label.font()
        notes_font.setBold(True)
        self.notes_label.setFont(notes_font)

        self.notes_input = QTextEdit()
        self.notes_input.setPlaceholderText("Add a note about this correction...")
        self.notes_input.setFixedHeight(140)
        self.notes_input.textChanged.connect(self._on_notes_changed)

        self.card.add_row(self.notes_label)
        self.card.add_row(self.notes_input)

        self.card.add_stretch()

        self.auto_save_label = QLabel("Changes are applied automatically.")
        self.auto_save_label.setWordWrap(True)
        self.auto_save_label.setProperty("role", "text_muted")

        footer_font = self.auto_save_label.font()
        footer_font.setPointSize(max(8, footer_font.pointSize() - 1))
        self.auto_save_label.setFont(footer_font)

        self.card.add_row(self.auto_save_label)

        layout = QVBoxLayout(self)

        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.card)

        self.clear()

    def set_criterion(
        self,
        student_id: int,
        criterion: RubricCriterionDefinition,
        original_score: float | None,
        corrected_score: float | None = None,
    ) -> None:
        self.clear()

        maximum = f"{criterion.points:g}" if criterion.points is not None else "—"
        original = f"{original_score:g}" if original_score is not None else "—"

        self.original_grade_value.setText(f"{original} / {maximum}")

        description = criterion.long_description or criterion.description
        self.description_text.setText(description)

        valid_ratings = [rating for rating in criterion.ratings if rating.points is not None]

        if not valid_ratings:
            message = QLabel("No predefined rubric ratings available.")
            self.grade_buttons_layout.addWidget(message)
        else:
            for rating in valid_ratings:
                button = QRadioButton(f"{rating.points:g} / {maximum}")
                button.setToolTip(rating.description)

                self.grade_buttons.addButton(button)
                self.grade_buttons_layout.addWidget(button)

                button.toggled.connect(
                    lambda checked, points=rating.points: (
                        self.correction_changed.emit(points) if checked else None
                    )
                )

                selected_score = corrected_score if corrected_score is not None else original_score

                if selected_score is not None and rating.points == selected_score:
                    button.blockSignals(True)
                    button.setChecked(True)
                    button.blockSignals(False)

        self.notes_input.setEnabled(True)

    def _on_notes_changed(self) -> None:
        self.notes_changed.emit(self.notes_input.toPlainText())

    def clear(self) -> None:
        self.original_grade_value.setText("—")
        self.description_text.setText("Select a criterion to view its description.")

        self.notes_input.blockSignals(True)
        self.notes_input.clear()
        self.notes_input.setEnabled(False)
        self.notes_input.blockSignals(False)

        for button in self.grade_buttons.buttons():
            self.grade_buttons.removeButton(button)

        while self.grade_buttons_layout.count():
            item = self.grade_buttons_layout.takeAt(0)
            widget = item.widget()

            if widget is not None:
                widget.deleteLater()
