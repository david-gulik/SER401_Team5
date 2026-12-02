"""Compare two course folders: the same files, the same contents, the same manifest.

Two downloads of one course should leave identical course folders whichever
front end started them. This compares:

- the file paths under each course folder,
- each file's SHA-256,
- the autograders each manifest lists, which are stored beside ``courses/``, and
- the two ``manifest.json`` files with the times they were written removed.

To compare two real course folders, run this from ``IVE/``:

    python -m tests.quality.folder_compare <course folder> <other course folder>
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from GAVEL.app.workspace.layout import MANIFEST_FILE, CourseFolder, CourseKey
from GAVEL.app.workspace.manifest import ManifestError, load_manifest, manifest_to_dict
from GAVEL.app.workspace.recording import (
    WORKSPACE_RELATIVE_ROOTS,
    artifact_path,
    relative_posix,
    sha256_of,
)

# When a manifest or one of its entries was written. Two downloads never share
# these, so they are left out of the comparison. Canvas dates such as due_at
# are course data and are compared.
TIMESTAMP_FIELDS = frozenset(
    {"created_at", "updated_at", "downloaded_at", "anonymized_at", "overridden_at"}
)
# Fields that tell the items of a manifest list apart, in order of preference.
_ITEM_KEYS = ("path", "canvas_id", "id")


@dataclass(frozen=True)
class FolderComparison:
    """How two course folders differ. Paths are as a manifest writes them."""

    first: Path
    second: Path
    # Every file path found in either folder.
    files: tuple[str, ...]
    only_in_first: tuple[str, ...]
    only_in_second: tuple[str, ...]
    # In both folders, with different contents.
    different: tuple[str, ...]
    # One line per manifest field that differs, timestamps aside.
    manifest_differences: tuple[str, ...]

    @property
    def files_compared(self) -> int:
        return len(self.files)

    @property
    def files_matching(self) -> int:
        return (
            self.files_compared
            - len(self.only_in_first)
            - len(self.only_in_second)
            - len(self.different)
        )

    @property
    def ok(self) -> bool:
        return not self.problems()

    def problems(self) -> list[str]:
        """One line per difference; empty when the folders match."""
        found = [f"{path}: only in {self.first}" for path in self.only_in_first]
        found += [f"{path}: only in {self.second}" for path in self.only_in_second]
        found += [f"{path}: contents differ" for path in self.different]
        found += [f"{MANIFEST_FILE}: {line}" for line in self.manifest_differences]
        return found

    def summary(self) -> str:
        """The counts, one per line, ready to copy into the Software Quality Report."""
        return "\n".join(
            [
                f"Course folder comparison: {self.first} and {self.second}",
                f"  Files compared: {self.files_compared}",
                f"  Files that match: {self.files_matching}",
                f"  Files with different contents: {len(self.different)}",
                f"  Files only in the first folder: {len(self.only_in_first)}",
                f"  Files only in the second folder: {len(self.only_in_second)}",
                f"  Manifest differences (timestamps ignored): {len(self.manifest_differences)}",
            ]
        )


def compare_course_folders(first: CourseFolder, second: CourseFolder) -> FolderComparison:
    """Compare everything two downloads of a course left behind."""
    first_files = _file_hashes(first)
    second_files = _file_hashes(second)
    return FolderComparison(
        first=first.path,
        second=second.path,
        files=tuple(sorted(first_files.keys() | second_files.keys())),
        only_in_first=tuple(sorted(first_files.keys() - second_files.keys())),
        only_in_second=tuple(sorted(second_files.keys() - first_files.keys())),
        different=tuple(
            sorted(
                path
                for path in first_files.keys() & second_files.keys()
                if first_files[path] != second_files[path]
            )
        ),
        manifest_differences=_manifest_differences(first, second),
    )


def _file_hashes(folder: CourseFolder) -> dict[str, str]:
    """SHA-256 of every file a download left, by manifest path.

    The manifest itself is left out: it holds the time of the download and is
    compared field by field instead. A file the manifest lists outside the
    course folder (an autograder) is included; one that is missing from disk
    is skipped here and shows up as only being in the other folder.
    """
    hashes: dict[str, str] = {}
    if folder.path.is_dir():
        for path in folder.path.rglob("*"):
            if path.is_file() and path != folder.manifest_path:
                hashes[relative_posix(folder, path)] = sha256_of(path)
    if folder.manifest_path.is_file():
        for entry in load_manifest(folder.manifest_path).artifacts:
            path = artifact_path(folder, entry)
            if entry.path.split("/", 1)[0] in WORKSPACE_RELATIVE_ROOTS and path.is_file():
                hashes[entry.path] = sha256_of(path)
    return hashes


def _manifest_differences(first: CourseFolder, second: CourseFolder) -> tuple[str, ...]:
    present = [folder.manifest_path.is_file() for folder in (first, second)]
    if not any(present):
        return ()
    if not all(present):
        return (f"only in {first.path if present[0] else second.path}",)
    ours = _manifest_fields(first)
    theirs = _manifest_fields(second)
    return tuple(
        f"{field}: {ours.get(field, '(absent)')!r} in the first folder, "
        f"{theirs.get(field, '(absent)')!r} in the second"
        for field in sorted(ours.keys() | theirs.keys())
        if ours.get(field, _ABSENT) != theirs.get(field, _ABSENT)
    )


_ABSENT = object()


def _manifest_fields(folder: CourseFolder) -> dict[str, Any]:
    """The manifest as one flat mapping, like ``artifacts[original/roster.csv].sha256``."""
    return _flatten(manifest_to_dict(load_manifest(folder.manifest_path)))


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    """Flatten nested manifest data, dropping the timestamp fields.

    A list of entries is keyed by what identifies each entry (its path or
    Canvas id) instead of its position, so one extra entry does not make every
    entry after it look different.
    """
    if isinstance(value, dict):
        flat: dict[str, Any] = {}
        for key, item in value.items():
            if key not in TIMESTAMP_FIELDS:
                flat.update(_flatten(item, f"{prefix}.{key}" if prefix else str(key)))
        return flat
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        flat = {}
        for index, item in enumerate(value):
            label = next((item[key] for key in _ITEM_KEYS if key in item), index)
            flat.update(_flatten(item, f"{prefix}[{label}]"))
        return flat
    return {prefix: value}


def course_folder_at(path: Path) -> CourseFolder:
    """The course folder at ``path``, like ``.../courses/ser222_25sc_12345``.

    Raises ValueError when the last part of the path is not a course folder name.
    """
    path = path.expanduser().resolve()
    return CourseFolder(path, CourseKey.parse(path.name))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare two course folders: files, contents and manifest."
    )
    parser.add_argument(
        "first",
        type=Path,
        help="Path to a course folder, like ~/Downloads/GAVEL/courses/ser222_25sc_12345",
    )
    parser.add_argument("second", type=Path, help="Path to the course folder to compare it with")
    args = parser.parse_args(argv)

    folders = []
    for path in (args.first, args.second):
        try:
            folder = course_folder_at(path)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if not folder.exists():
            print(f"Error: {folder.path} is not a folder.", file=sys.stderr)
            return 2
        folders.append(folder)

    try:
        comparison = compare_course_folders(folders[0], folders[1])
    except ManifestError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(comparison.summary())
    for problem in comparison.problems():
        print(f"  Difference: {problem}")
    return 0 if comparison.ok else 1


if __name__ == "__main__":
    sys.exit(main())
