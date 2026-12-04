from __future__ import annotations

import logging
import sys

import pytest

from GAVEL.core.error_hook import build_error_hook


def _raise(exc: BaseException):
    try:
        raise exc
    except BaseException:
        return sys.exc_info()


def test_an_unhandled_error_is_logged_and_shown(caplog: pytest.LogCaptureFixture) -> None:
    shown: list[str] = []
    hook = build_error_hook(show=shown.append)

    with caplog.at_level(logging.ERROR, logger="GAVEL"):
        hook(*_raise(KeyError("tests")))

    assert len(shown) == 1
    assert "KeyError" in shown[0]
    assert "'tests'" in shown[0]
    assert "still running" in shown[0]
    assert "Unhandled error" in caplog.text
    assert "KeyError" in caplog.text


def test_a_failing_dialog_does_not_raise(caplog: pytest.LogCaptureFixture) -> None:
    def broken(_message: str) -> None:
        raise RuntimeError("no display")

    hook = build_error_hook(show=broken)

    with caplog.at_level(logging.ERROR, logger="GAVEL"):
        hook(*_raise(ValueError("bad")))

    assert "Could not show the error dialog" in caplog.text


def test_an_error_while_the_dialog_is_open_is_only_logged() -> None:
    shown: list[str] = []
    hook = None

    def show(message: str) -> None:
        shown.append(message)
        hook(*_raise(ValueError("second")))

    hook = build_error_hook(show=show)
    hook(*_raise(ValueError("first")))

    assert len(shown) == 1
    assert "first" in shown[0]


def test_keyboard_interrupt_goes_to_the_default_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    passed: list[type[BaseException]] = []
    monkeypatch.setattr(sys, "__excepthook__", lambda t, e, tb: passed.append(t))
    shown: list[str] = []
    hook = build_error_hook(show=shown.append)

    hook(*_raise(KeyboardInterrupt()))

    assert passed == [KeyboardInterrupt]
    assert shown == []
