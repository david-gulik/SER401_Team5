from __future__ import annotations

import pytest
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT

from GAVEL.ui_components.chart_canvas import ChartCanvas, _ExportChoice


def test_starts_with_placeholder_visible(qapp, theme):
    canvas = ChartCanvas(theme, placeholder_text="Nothing yet")
    assert not canvas.is_showing_chart()


def test_draw_switches_to_the_chart(qapp, theme):
    canvas = ChartCanvas(theme)
    canvas.figure.add_subplot().plot([1, 2, 3], [1, 2, 3])
    canvas.draw()
    assert canvas.is_showing_chart()


def test_clear_returns_to_the_placeholder(qapp, theme):
    canvas = ChartCanvas(theme)
    canvas.figure.add_subplot().plot([1, 2, 3], [1, 2, 3])
    canvas.draw()
    canvas.clear()
    assert not canvas.is_showing_chart()


def test_toolbar_is_hidden_while_the_placeholder_is_showing(qapp, theme):
    canvas = ChartCanvas(theme)
    canvas.show()

    [toolbar] = canvas.findChildren(NavigationToolbar2QT)
    assert not toolbar.isVisible()


def test_toolbar_appears_once_a_chart_is_drawn(qapp, theme):
    canvas = ChartCanvas(theme)
    canvas.show()
    canvas.figure.add_subplot().plot([1, 2, 3], [1, 2, 3])

    canvas.draw()

    [toolbar] = canvas.findChildren(NavigationToolbar2QT)
    assert toolbar.isVisible()


def test_toolbar_hides_again_after_clear(qapp, theme):
    canvas = ChartCanvas(theme)
    canvas.show()
    canvas.figure.add_subplot().plot([1, 2, 3], [1, 2, 3])
    canvas.draw()

    canvas.clear()

    [toolbar] = canvas.findChildren(NavigationToolbar2QT)
    assert not toolbar.isVisible()


def test_home_restores_the_view_after_a_zoom(qapp, theme):
    canvas = ChartCanvas(theme)
    axes = canvas.figure.add_subplot()
    axes.plot([0, 1], [0, 1])
    canvas.draw()
    original_xlim = axes.get_xlim()
    axes.set_xlim(0.2, 0.8)

    canvas._toolbar.home()

    assert axes.get_xlim() == original_xlim


def test_redrawing_resets_the_pan_zoom_history(qapp, theme):
    canvas = ChartCanvas(theme)
    canvas.figure.add_subplot().plot([0, 1], [0, 1])
    canvas.draw()

    canvas.clear()
    canvas.figure.add_subplot().plot([0, 1], [1, 0])
    canvas.draw()

    assert len(canvas._toolbar._nav_stack) == 1


def test_toolbar_icons_are_recolored_for_the_dark_theme(qapp, theme):
    canvas = ChartCanvas(theme)

    [toolbar] = canvas.findChildren(NavigationToolbar2QT)
    assert toolbar.palette().color(toolbar.backgroundRole()).value() < 128


def _drawn_canvas(theme):
    canvas = ChartCanvas(theme)
    axes = canvas.figure.add_subplot()
    axes.plot([0, 1], [0, 1])
    canvas.draw()
    return canvas, axes


def test_view_matches_default_right_after_drawing(qapp, theme):
    canvas, _axes = _drawn_canvas(theme)
    assert canvas.view_matches_default()


def test_view_no_longer_matches_default_after_a_pan_or_zoom(qapp, theme):
    canvas, axes = _drawn_canvas(theme)
    axes.set_xlim(0.2, 0.8)
    assert not canvas.view_matches_default()


def test_export_proceeds_without_a_prompt_when_the_view_matches_the_default(
    qapp, theme, monkeypatch
):
    canvas, _axes = _drawn_canvas(theme)
    calls = []
    monkeypatch.setattr(NavigationToolbar2QT, "save_figure", lambda self, *a: calls.append("saved"))
    monkeypatch.setattr(
        canvas._toolbar, "_ask_export_choice", lambda: pytest.fail("should not prompt")
    )

    canvas._toolbar.save_figure()

    assert calls == ["saved"]


def test_export_saves_the_current_view_when_chosen(qapp, theme, monkeypatch):
    canvas, axes = _drawn_canvas(theme)
    axes.set_xlim(0.2, 0.8)
    seen_xlim = []
    monkeypatch.setattr(
        NavigationToolbar2QT, "save_figure", lambda self, *a: seen_xlim.append(axes.get_xlim())
    )
    monkeypatch.setattr(canvas._toolbar, "_ask_export_choice", lambda: _ExportChoice.CURRENT_VIEW)

    canvas._toolbar.save_figure()

    assert seen_xlim == [(0.2, 0.8)]
    assert axes.get_xlim() == (0.2, 0.8)


def test_canceling_the_prompt_does_not_export(qapp, theme, monkeypatch):
    canvas, axes = _drawn_canvas(theme)
    axes.set_xlim(0.2, 0.8)
    calls = []
    monkeypatch.setattr(NavigationToolbar2QT, "save_figure", lambda self, *a: calls.append("saved"))
    monkeypatch.setattr(canvas._toolbar, "_ask_export_choice", lambda: _ExportChoice.CANCEL)

    canvas._toolbar.save_figure()

    assert calls == []


def test_export_saves_the_default_view_and_restores_the_current_view_after(
    qapp, theme, monkeypatch
):
    canvas, axes = _drawn_canvas(theme)
    original_xlim = axes.get_xlim()
    axes.set_xlim(0.2, 0.8)
    seen_xlim = []
    monkeypatch.setattr(
        NavigationToolbar2QT, "save_figure", lambda self, *a: seen_xlim.append(axes.get_xlim())
    )
    monkeypatch.setattr(canvas._toolbar, "_ask_export_choice", lambda: _ExportChoice.DEFAULT_VIEW)

    canvas._toolbar.save_figure()

    assert seen_xlim == [original_xlim]
    assert axes.get_xlim() == (0.2, 0.8)
