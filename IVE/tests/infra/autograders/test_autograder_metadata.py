from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from GAVEL.infra.autograders.autograder_metadata import (
    DEFAULT_METADATA,
    AutograderInfo,
    load_autograder,
    save_autograder_metadata,
)


@pytest.mark.parametrize("content", ["{not json", "", "[]", "null"])
def test_a_damaged_metadata_file_loads_as_never_run(tmp_path: Path, content: str) -> None:
    (tmp_path / "metadata.json").write_text(content, encoding="utf-8")

    info = load_autograder(tmp_path)

    assert info.has_run is False
    assert info.last_status == "never_run"
    assert info.last_run is None
    assert json.loads((tmp_path / "metadata.json").read_text(encoding="utf-8")) == DEFAULT_METADATA


def test_a_missing_metadata_file_is_created(tmp_path: Path) -> None:
    info = load_autograder(tmp_path)

    assert info.last_status == "never_run"
    assert (tmp_path / "metadata.json").is_file()


def test_saved_metadata_loads_back(tmp_path: Path) -> None:
    ran_at = datetime(2026, 12, 4, 10, 30)
    info = AutograderInfo(path=tmp_path, name=tmp_path.name)
    info.has_run = True
    info.duration_seconds = 12.5
    info.last_status = "success"
    info.last_run = ran_at

    save_autograder_metadata(info)
    loaded = load_autograder(tmp_path)

    assert (loaded.has_run, loaded.duration_seconds, loaded.last_status, loaded.last_run) == (
        True,
        12.5,
        "success",
        ran_at,
    )
    assert not (tmp_path / "metadata.json.tmp").exists()


def test_a_failed_save_keeps_the_previous_file(tmp_path: Path) -> None:
    info = AutograderInfo(path=tmp_path, name=tmp_path.name)
    info.last_status = "success"
    save_autograder_metadata(info)
    before = (tmp_path / "metadata.json").read_text(encoding="utf-8")

    info.duration_seconds = object()  # not JSON serializable
    with pytest.raises(TypeError):
        save_autograder_metadata(info)

    assert (tmp_path / "metadata.json").read_text(encoding="utf-8") == before
