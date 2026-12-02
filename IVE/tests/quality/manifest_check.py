"""Check a course folder's ``manifest.json`` against the files on disk.

It answers two questions:

- Does every manifest entry point at a file that is on disk, with the SHA-256
  and size the manifest recorded? (Checksum match rate)
- Does every downloaded file under ``original/`` have exactly one manifest
  entry? (Manifest completeness)

A Gradescope export and a Canvas assignment's uploaded files are each recorded
by their ``submissions.zip``. That entry stands for the unzipped copy in
``extracted/`` beside it, and for the ``submissions.json`` written beside a
Canvas zip. Those files are therefore not counted on their own, as long as the
zip beside them is in the manifest.

To check a real course folder, run this from ``IVE/``:

    python -m tests.quality.manifest_check ~/Downloads/GAVEL/courses/ser222_25sc_12345
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from GAVEL.app.workspace.layout import (
    ASSIGNMENT_SUBMISSIONS_JSON_FILE,
    EXTRACTED_DIR,
    SUBMISSIONS_FILE,
    CourseFolder,
    CourseKey,
)
from GAVEL.app.workspace.manifest import ArtifactEntry, ManifestError, load_manifest
from GAVEL.app.workspace.recording import artifact_path, relative_posix, sha256_of


@dataclass(frozen=True)
class EntryCheck:
    """One manifest entry compared with its file."""

    path: str
    kind: str
    exists: bool
    sha256_matches: bool
    size_matches: bool

    @property
    def matches(self) -> bool:
        return self.exists and self.sha256_matches and self.size_matches

    @property
    def problem(self) -> str | None:
        """What is wrong with the file, or None when it matches."""
        if not self.exists:
            return f"{self.path}: in the manifest but missing on disk"
        if not self.sha256_matches or not self.size_matches:
            changed = [
                name
                for name, same in (("SHA-256", self.sha256_matches), ("size", self.size_matches))
                if not same
            ]
            return f"{self.path}: changed since the manifest recorded it ({' and '.join(changed)})"
        return None


@dataclass(frozen=True)
class ManifestCheck:
    """The result of checking one course folder. Paths are as the manifest writes them."""

    folder_name: str
    entries: tuple[EntryCheck, ...]
    # Every downloaded file found under original/.
    files: tuple[str, ...]
    # The ones among ``files`` with no manifest entry.
    unrecorded: tuple[str, ...]
    # Paths the manifest lists more than once.
    duplicated: tuple[str, ...]

    @property
    def entries_checked(self) -> int:
        return len(self.entries)

    @property
    def matches(self) -> int:
        return sum(1 for entry in self.entries if entry.matches)

    @property
    def mismatches(self) -> int:
        """Entries whose file is missing or no longer has the recorded SHA-256 and size."""
        return self.entries_checked - self.matches

    @property
    def missing(self) -> int:
        return sum(1 for entry in self.entries if not entry.exists)

    @property
    def files_checked(self) -> int:
        return len(self.files)

    @property
    def files_without_entry(self) -> int:
        return len(self.unrecorded)

    @property
    def files_with_several_entries(self) -> int:
        return sum(1 for path in self.duplicated if path in self.files)

    @property
    def files_with_one_entry(self) -> int:
        return self.files_checked - self.files_without_entry - self.files_with_several_entries

    @property
    def checksum_match_rate(self) -> float | None:
        """Percent of manifest entries that match their file; None with no entries."""
        return _percent(self.matches, self.entries_checked)

    @property
    def manifest_completeness(self) -> float | None:
        """Percent of files under original/ with exactly one entry; None with no files."""
        return _percent(self.files_with_one_entry, self.files_checked)

    @property
    def ok(self) -> bool:
        return not self.problems()

    def problems(self) -> list[str]:
        """One line per thing that is wrong; empty when the manifest and the disk agree."""
        found = [entry.problem for entry in self.entries if entry.problem is not None]
        found += [f"{path}: on disk but not in the manifest" for path in self.unrecorded]
        found += [f"{path}: listed more than once in the manifest" for path in self.duplicated]
        return found

    def summary(self) -> str:
        """The counts, one per line, ready to copy into the Software Quality Report."""
        changed = self.mismatches - self.missing
        return "\n".join(
            [
                f"Manifest check for {self.folder_name}",
                f"  Manifest entries checked: {self.entries_checked}",
                f"  Entries that match the file on disk: {self.matches}",
                f"  Entries that do not match: {self.mismatches} "
                f"({self.missing} missing, {changed} changed)",
                f"  Checksum match rate: {_format_percent(self.checksum_match_rate)}",
                f"  Files under original/: {self.files_checked}",
                f"  Files with exactly one manifest entry: {self.files_with_one_entry}",
                f"  Files without a manifest entry: {self.files_without_entry}",
                f"  Files with more than one manifest entry: {self.files_with_several_entries}",
                f"  Manifest completeness: {_format_percent(self.manifest_completeness)}",
            ]
        )


def _percent(part: int, whole: int) -> float | None:
    return None if whole == 0 else 100.0 * part / whole


def _format_percent(value: float | None) -> str:
    return "n/a (nothing to check)" if value is None else f"{value:.1f}%"


def check_manifest(folder: CourseFolder) -> ManifestCheck:
    """Compare ``folder``'s manifest with its files. A folder with no manifest has no entries."""
    artifacts: tuple[ArtifactEntry, ...] = ()
    if folder.manifest_path.is_file():
        artifacts = load_manifest(folder.manifest_path).artifacts

    recorded = Counter(entry.path for entry in artifacts)
    files = _downloaded_files(folder, set(recorded))
    return ManifestCheck(
        folder_name=folder.key.folder_name,
        entries=tuple(_check_entry(folder, entry) for entry in artifacts),
        files=files,
        unrecorded=tuple(path for path in files if path not in recorded),
        duplicated=tuple(sorted(path for path, count in recorded.items() if count > 1)),
    )


def _check_entry(folder: CourseFolder, entry: ArtifactEntry) -> EntryCheck:
    """Find the entry's file (autograders are stored beside ``courses/``) and hash it again."""
    path = artifact_path(folder, entry)
    exists = path.is_file()
    return EntryCheck(
        path=entry.path,
        kind=entry.kind,
        exists=exists,
        sha256_matches=exists and sha256_of(path) == entry.sha256,
        size_matches=exists and path.stat().st_size == entry.size_bytes,
    )


def _downloaded_files(folder: CourseFolder, recorded: set[str]) -> tuple[str, ...]:
    """Every file under original/ that should have its own manifest entry, sorted."""
    root = folder.original.root
    if not root.is_dir():
        return ()
    return tuple(
        sorted(
            relative_posix(folder, path)
            for path in root.rglob("*")
            if path.is_file() and not _is_covered_by_zip(folder, path, recorded)
        )
    )


def _is_covered_by_zip(folder: CourseFolder, path: Path, recorded: set[str]) -> bool:
    """Whether ``path`` was written with a zip that is in the manifest.

    That is a file inside an ``extracted/`` folder, or the ``submissions.json``
    beside a Canvas assignment's zip.
    """
    if path.name == ASSIGNMENT_SUBMISSIONS_JSON_FILE:
        return relative_posix(folder, path.with_name(SUBMISSIONS_FILE)) in recorded
    for parent in path.parents:
        if parent == folder.original.root:
            return False
        if parent.name == EXTRACTED_DIR:
            zip_path = parent.with_name(SUBMISSIONS_FILE)
            if relative_posix(folder, zip_path) in recorded:
                return True
    return False


def course_folder_at(path: Path) -> CourseFolder:
    """The course folder at ``path``, like ``.../courses/ser222_25sc_12345``.

    Raises ValueError when the last part of the path is not a course folder name.
    """
    path = path.expanduser().resolve()
    return CourseFolder(path, CourseKey.parse(path.name))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check a course folder's manifest.json against the files on disk."
    )
    parser.add_argument(
        "course_folder",
        type=Path,
        help="Path to a course folder, like ~/Downloads/GAVEL/courses/ser222_25sc_12345",
    )
    args = parser.parse_args(argv)

    try:
        folder = course_folder_at(args.course_folder)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if not folder.exists():
        print(f"Error: {folder.path} is not a folder.", file=sys.stderr)
        return 2

    try:
        check = check_manifest(folder)
    except ManifestError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(check.summary())
    for problem in check.problems():
        print(f"  Problem: {problem}")
    return 0 if check.ok else 1


if __name__ == "__main__":
    sys.exit(main())
