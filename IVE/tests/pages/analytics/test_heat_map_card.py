from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from GAVEL.pages.analytics.heat_map_card import HeatMapCard
from GAVEL.ui_components.chart_canvas import ChartCanvas


@dataclass
class _FakeMouseEvent:
    inaxes: object
    xdata: float | None
    ydata: float | None
    guiEvent: object = None


def _write_report(path: Path, rows: list[dict]) -> None:
    path.write_text(json.dumps({"rows": rows}), encoding="utf-8")


def test_starts_with_no_chart_shown(qapp, theme):
    card = HeatMapCard(theme)

    canvas = card.findChild(ChartCanvas)

    assert not canvas.is_showing_chart()


def test_loading_a_report_draws_a_chart(qapp, theme, tmp_path: Path):
    path = tmp_path / "report.json"
    _write_report(
        path,
        [{"criterion": "main menu", "human_points": 1.0, "proxy_points": 2.0}],
    )
    card = HeatMapCard(theme)

    card.load_report(path)

    canvas = card.findChild(ChartCanvas)
    assert canvas.is_showing_chart()


def test_clear_returns_to_the_empty_state(qapp, theme, tmp_path: Path):
    path = tmp_path / "report.json"
    _write_report(path, [{"criterion": "main menu", "human_points": 1.0, "proxy_points": 2.0}])
    card = HeatMapCard(theme)
    card.load_report(path)

    card.clear()

    assert not card.findChild(ChartCanvas).is_showing_chart()
    assert card._status.text() == "No report chosen yet."


def test_unreadable_report_is_handled_without_crashing(qapp, theme, tmp_path: Path):
    path = tmp_path / "missing.json"
    card = HeatMapCard(theme)

    card.load_report(path)

    canvas = card.findChild(ChartCanvas)
    assert not canvas.is_showing_chart()


def test_empty_report_shows_no_chart(qapp, theme, tmp_path: Path):
    path = tmp_path / "report.json"
    _write_report(path, [])
    card = HeatMapCard(theme)

    card.load_report(path)

    canvas = card.findChild(ChartCanvas)
    assert not canvas.is_showing_chart()
    assert "no scored submissions" in card._status.text()


class _RaisingViewModel:
    def load(self, report_path: Path):
        raise RuntimeError("boom")


def test_an_unexpected_exception_is_reported_without_crashing(qapp, theme, tmp_path: Path):
    card = HeatMapCard(theme, _RaisingViewModel())

    card.load_report(tmp_path / "whatever.json")

    canvas = card.findChild(ChartCanvas)
    assert not canvas.is_showing_chart()
    assert "boom" in card._status.text()


def test_hovering_a_cell_shows_the_contributing_student_and_scores(
    qapp, theme, tmp_path, monkeypatch
):
    path = tmp_path / "report.json"
    _write_report(
        path,
        [
            {
                "criterion": "main menu",
                "human_points": 1.0,
                "proxy_points": 2.0,
                "student_identifier": "student_042",
            }
        ],
    )
    card = HeatMapCard(theme)
    card.load_report(path)
    shown = []
    monkeypatch.setattr(
        "GAVEL.pages.analytics.heat_map_card.QToolTip.showText", lambda *a: shown.append(a)
    )

    card._on_hover(_FakeMouseEvent(inaxes=card._axes, xdata=0, ydata=0))

    assert len(shown) == 1
    [(_position, text, *_rest)] = shown
    assert "student_042" in text
    assert "human 1" in text
    assert "proxy 2" in text


def test_hovering_a_cell_with_multiple_students_lists_all_of_them(
    qapp, theme, tmp_path, monkeypatch
):
    path = tmp_path / "report.json"
    _write_report(
        path,
        [
            {
                "criterion": "main menu",
                "human_points": 1.0,
                "proxy_points": 2.0,
                "student_identifier": "student_a",
            },
            {
                "criterion": "main menu",
                "human_points": 0.0,
                "proxy_points": 1.0,
                "student_identifier": "student_b",
            },
        ],
    )
    card = HeatMapCard(theme)
    card.load_report(path)
    shown = []
    monkeypatch.setattr(
        "GAVEL.pages.analytics.heat_map_card.QToolTip.showText", lambda *a: shown.append(a)
    )

    card._on_hover(_FakeMouseEvent(inaxes=card._axes, xdata=0, ydata=0))

    [(_position, text, *_rest)] = shown
    assert "student_a" in text
    assert "student_b" in text


def test_hovering_outside_the_heat_map_axes_hides_the_tooltip(qapp, theme, tmp_path, monkeypatch):
    path = tmp_path / "report.json"
    _write_report(path, [{"criterion": "main menu", "human_points": 1.0, "proxy_points": 2.0}])
    card = HeatMapCard(theme)
    card.load_report(path)
    hidden = []
    monkeypatch.setattr(
        "GAVEL.pages.analytics.heat_map_card.QToolTip.hideText", lambda: hidden.append(True)
    )

    card._on_hover(_FakeMouseEvent(inaxes=None, xdata=None, ydata=None))

    assert hidden == [True]


def test_hovering_a_cell_with_no_students_hides_the_tooltip(qapp, theme, tmp_path, monkeypatch):
    path = tmp_path / "report.json"
    _write_report(
        path,
        [
            {"criterion": "main menu", "human_points": 1.0, "proxy_points": 2.0},
            {"criterion": "memory leaks", "human_points": 1.0, "proxy_points": 1.0},
        ],
    )
    card = HeatMapCard(theme)
    card.load_report(path)
    hidden = []
    monkeypatch.setattr(
        "GAVEL.pages.analytics.heat_map_card.QToolTip.hideText", lambda: hidden.append(True)
    )

    # "main menu" is row 0; its EXACT-category cell (col 1) has no students.
    card._on_hover(_FakeMouseEvent(inaxes=card._axes, xdata=1, ydata=0))

    assert hidden == [True]
