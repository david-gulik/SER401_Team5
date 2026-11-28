from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

from GAVEL.app.workspace.autograders import (
    AutograderListing,
    autograders_for_module,
    ensure_extracted,
    list_autograders,
)
from GAVEL.app.workspace.layout import CourseKey, Workspace
from GAVEL.app.workspace.manifest import AssignmentEntry
from GAVEL.app.workspace.recording import note_assignment, record

KEY = CourseKey.parse("ser334_25fc_82931")
OTHER_OFFERING = CourseKey.parse("ser334_26sc_11111")


def _zip(path: Path, files: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)


def _download(
    workspace: Workspace,
    key: CourseKey,
    name: str,
    label: str,
    source_id: int | None = None,
) -> Path:
    """Store an autograder zip for the course and record it in the offering's manifest."""
    path = workspace.course_autograders_dir(key) / name
    if not path.exists():
        _zip(path, {"config.json": "{}"})
    record(workspace.course(key), "autograder", path, source_id=source_id, label=label)
    return path


def test_each_module_gets_the_autograders_downloaded_for_it(tmp_path):
    workspace = Workspace(tmp_path)
    shell = _download(workspace, KEY, "shell.zip", "Module 3: Shell")
    scheduler = _download(workspace, KEY, "scheduler.zip", "Mod 9 - Scheduler")
    # No module in the Gradescope name; the Canvas assignment it matched has one.
    adj = _download(workspace, KEY, "adj.zip", "ADJ Problem Set", source_id=7216983)
    note_assignment(
        workspace.course(KEY),
        AssignmentEntry(
            canvas_id=7216983, name="ADJ Problem Set", module_number=9, has_rubric=False
        ),
    )
    _zip(workspace.course_autograders_dir(KEY) / "never_recorded.zip", {"config.json": "{}"})

    assert autograders_for_module(workspace, KEY, 3) == (shell,)
    assert autograders_for_module(workspace, KEY, 9) == (adj, scheduler)
    assert autograders_for_module(workspace, KEY, 5) == ()

    for_three = list_autograders(workspace, KEY, 3)
    for_nine = list_autograders(workspace, KEY, 9)

    assert [o.name for o in for_three.options] == ["shell"]
    assert sorted(o.name for o in for_nine.options) == ["adj", "scheduler"]
    assert not for_three.unmatched
    assert not for_nine.unmatched


def test_an_autograder_shared_by_two_offerings_is_found_once(tmp_path):
    workspace = Workspace(tmp_path)
    shared = _download(workspace, KEY, "scheduler.zip", "Module 9: Scheduler")
    _download(workspace, OTHER_OFFERING, "scheduler.zip", "Module 9: Scheduler")
    newer = _download(workspace, OTHER_OFFERING, "scheduler_v2.zip", "Module 9: Scheduler")
    # Another course keeps its own folder and is not read.
    _download(workspace, CourseKey.parse("ser222_25fc_70001"), "cairn.zip", "Module 9: Cairn")

    assert autograders_for_module(workspace, KEY, 9) == (shared, newer)
    assert autograders_for_module(workspace, OTHER_OFFERING, 9) == (shared, newer)
    assert sorted(o.name for o in list_autograders(workspace, KEY, 9).options) == [
        "scheduler",
        "scheduler_v2",
    ]


def test_a_hand_placed_folder_still_shows_for_its_module(tmp_path):
    workspace = Workspace(tmp_path)
    root = workspace.course_autograders_dir(KEY)
    _download(workspace, KEY, "shell.zip", "Module 3: Shell")
    _download(workspace, KEY, "scheduler.zip", "Module 9: Scheduler")
    (root / "m9" / "hand_placed").mkdir(parents=True)

    for_nine = list_autograders(workspace, KEY, 9)

    assert [(o.name, o.is_zip) for o in for_nine.options] == [
        ("hand_placed", False),
        ("scheduler", True),
    ]
    assert not for_nine.unmatched
    assert [o.name for o in list_autograders(workspace, KEY, 3).options] == ["shell"]


def test_every_autograder_is_listed_when_none_can_be_matched(tmp_path):
    workspace = Workspace(tmp_path)
    root = workspace.course_autograders_dir(KEY)
    _zip(root / "old_download.zip", {"config.json": "{}"})
    (root / "m9" / "hand_placed").mkdir(parents=True)

    listing = list_autograders(workspace, KEY, 9)

    assert autograders_for_module(workspace, KEY, 9) == ()
    assert [o.name for o in listing.options] == ["hand_placed", "old_download"]
    assert listing.unmatched

    # Matching another module's autograder does not help this one.
    _download(workspace, KEY, "shell.zip", "Module 3: Shell")

    listing = list_autograders(workspace, KEY, 9)

    assert sorted(o.name for o in listing.options) == ["hand_placed", "old_download", "shell"]
    assert listing.unmatched
    assert not list_autograders(workspace, KEY, 3).unmatched


def test_a_recorded_autograder_missing_from_disk_or_unreadable_is_skipped(tmp_path):
    workspace = Workspace(tmp_path)
    gone = _download(workspace, KEY, "gone.zip", "Module 9: Scheduler")
    kept = _download(workspace, KEY, "kept.zip", "Module 9: Scheduler")
    gone.unlink()
    workspace.course(OTHER_OFFERING).path.mkdir(parents=True)
    workspace.course(OTHER_OFFERING).manifest_path.write_text("not json", encoding="utf-8")

    assert autograders_for_module(workspace, KEY, 9) == (kept,)


def test_nothing_is_listed_for_a_course_without_autograders(tmp_path):
    assert list_autograders(Workspace(tmp_path), KEY, 9) == AutograderListing()


def test_folders_for_the_module_come_first_then_the_course_zips_newest_first(tmp_path):
    workspace = Workspace(tmp_path)
    root = workspace.course_autograders_dir(KEY)
    (root / "m9" / "hand_placed").mkdir(parents=True)
    (root / "m9" / "older_folder").mkdir()
    (root / "m9" / "stray.txt").write_text("not a folder", encoding="utf-8")
    for name in ("a_grader", "b_grader", "c_grader"):
        _zip(root / f"{name}.zip", {"config.json": "{}"})
    days_old = {
        "m9/hand_placed": 10,
        "m9/older_folder": 30,
        "b_grader.zip": 5,
        "a_grader.zip": 20,
        "c_grader.zip": 20,
    }
    for name, days in days_old.items():
        when = 1_700_000_000 - days * 86_400
        os.utime(root / name, (when, when))

    options = list_autograders(workspace, KEY, 9).options

    # Same age falls back to the name, so a_grader sits before c_grader.
    assert [(o.name, o.is_zip) for o in options] == [
        ("hand_placed", False),
        ("older_folder", False),
        ("b_grader", True),
        ("a_grader", True),
        ("c_grader", True),
    ]
    assert list_autograders(workspace, KEY, 3).options == options[2:]


def test_a_zip_is_extracted_into_the_module_folder_without_its_wrapper(tmp_path):
    workspace = Workspace(tmp_path)
    root = workspace.course_autograders_dir(KEY)
    _zip(
        root / "grader.zip",
        {"grader/config.json": json.dumps({"files_required": []}), "grader/src/main.py": "pass\n"},
    )
    [option] = list_autograders(workspace, KEY, 9).options

    folder = ensure_extracted(option, workspace, KEY, 9)

    assert folder == root / "m9" / "grader"
    assert (folder / "config.json").is_file()
    assert (folder / "src" / "main.py").read_text(encoding="utf-8") == "pass\n"
    assert [o.is_zip for o in list_autograders(workspace, KEY, 9).options] == [False]


def test_a_flat_zip_keeps_its_layout(tmp_path):
    workspace = Workspace(tmp_path)
    root = workspace.course_autograders_dir(KEY)
    _zip(root / "flat.zip", {"config.json": "{}", "main.py": "pass\n", "lib/x.jar": "jar"})
    [option] = list_autograders(workspace, KEY, 3).options

    folder = ensure_extracted(option, workspace, KEY, 3)

    assert sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()) == [
        "config.json",
        "lib/x.jar",
        "main.py",
    ]


def test_an_extracted_folder_is_reused_and_a_newer_zip_replaces_it(tmp_path):
    workspace = Workspace(tmp_path)
    root = workspace.course_autograders_dir(KEY)
    _zip(root / "grader.zip", {"config.json": "first"})
    [option] = list_autograders(workspace, KEY, 9).options
    folder = ensure_extracted(option, workspace, KEY, 9)
    (folder / "marker").write_text("kept", encoding="utf-8")

    assert ensure_extracted(option, workspace, KEY, 9) == folder
    assert (folder / "marker").is_file()

    _zip(root / "grader.zip", {"config.json": "second"})
    newer = root / "grader.zip"
    newer.touch()
    import os
    import time

    os.utime(newer, (time.time() + 5, time.time() + 5))

    ensure_extracted(option, workspace, KEY, 9)

    assert (folder / "config.json").read_text(encoding="utf-8") == "second"
    assert not (folder / "marker").exists()


def test_a_folder_option_is_used_as_is(tmp_path):
    workspace = Workspace(tmp_path)
    root = workspace.course_autograders_dir(KEY)
    (root / "m9" / "ready").mkdir(parents=True)
    [option] = list_autograders(workspace, KEY, 9).options

    assert ensure_extracted(option, workspace, KEY, 9) == root / "m9" / "ready"


def test_zip_entries_that_escape_the_folder_are_skipped(tmp_path):
    workspace = Workspace(tmp_path)
    root = workspace.course_autograders_dir(KEY)
    _zip(root / "evil.zip", {"config.json": "{}", "../outside.txt": "no"})
    [option] = list_autograders(workspace, KEY, 9).options

    folder = ensure_extracted(option, workspace, KEY, 9)

    assert (folder / "config.json").is_file()
    assert not (root / "m9" / "outside.txt").exists()
