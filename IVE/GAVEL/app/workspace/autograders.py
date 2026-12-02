"""The autograders a course can run, and getting one out of its zip.

Downloads keep each autograder as the zip Gradescope served, in the course's
folder under ``autograders/``. Running one needs a folder, so the first run
extracts the zip to ``autograders/<course>/m<module>/<zip name>/`` and later
runs reuse that folder. Autograders that were placed there by hand are listed
the same way.

One course folder holds the autograders of every module, and a file name does
not have to say which module it is for. The course manifests do: each download
records the autograder with the Gradescope assignment it came from. A module's
list is narrowed to the zips recorded for it.
"""

from __future__ import annotations

import os
import shutil
import stat
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from GAVEL.app.workspace.layout import CourseKey, Workspace, module_number_from_name
from GAVEL.app.workspace.manifest import ArtifactEntry, CourseManifest, ManifestError, load_manifest
from GAVEL.app.workspace.recording import artifact_path


@dataclass(frozen=True)
class AutograderOption:
    name: str
    path: Path

    @property
    def is_zip(self) -> bool:
        return self.path.suffix.lower() == ".zip"


@dataclass(frozen=True)
class AutograderListing:
    """The autograders offered for one module."""

    options: tuple[AutograderOption, ...] = ()
    # True when no stored zip could be tied to the module, so every zip of the
    # course is listed.
    unmatched: bool = False


def autograders_for_module(
    workspace: Workspace, key: CourseKey, module_number: int
) -> tuple[Path, ...]:
    """The course's stored autograder zips that were downloaded for the module, sorted by name.

    Reads the manifest of every offering of the course, because they all share
    one autograders folder; a zip that two offerings recorded is returned once.
    A zip no manifest lists, or one that is gone from disk, is not returned.
    """
    root = workspace.course_autograders_dir(key)
    found: set[Path] = set()
    for folder in workspace.list_courses():
        if workspace.course_autograders_dir(folder.key) != root:
            continue
        if not folder.manifest_path.is_file():
            continue
        try:
            manifest = load_manifest(folder.manifest_path)
        except (ManifestError, OSError):
            continue
        for entry in manifest.artifacts_of_kind("autograder"):
            if _module_of(entry, manifest) != module_number:
                continue
            path = artifact_path(folder, entry)
            if path.parent == root and path.is_file():
                found.add(path)
    return tuple(sorted(found))


def _module_of(entry: ArtifactEntry, manifest: CourseManifest) -> int | None:
    """The module an autograder was downloaded for.

    The number in the Gradescope assignment name wins, as it does when the
    download is filed; otherwise it is the module of the Canvas assignment the
    download matched it to.
    """
    module = module_number_from_name(entry.label)
    if module is None and entry.source_id is not None:
        assignment = manifest.assignment(entry.source_id)
        if assignment is not None:
            module = assignment.module_number
    return module


def list_autograders(workspace: Workspace, key: CourseKey, module_number: int) -> AutograderListing:
    """Folders extracted for the module, then its zips not yet extracted; newest first in each.

    A course keeps every autograder version it downloaded, so the one wanted is
    usually the latest and goes on top. Only the zips downloaded for the module
    are listed. When none can be tied to it (an older download with no manifest
    entry, or a zip copied in by hand), every zip of the course is listed and
    the listing says so.
    """
    root = workspace.course_autograders_dir(key)
    options: dict[str, AutograderOption] = {}
    module_dir = root / f"m{module_number}"
    if module_dir.is_dir():
        for path in _newest_first(p for p in module_dir.iterdir() if p.is_dir()):
            options[path.name] = AutograderOption(path.name, path)
    zips = list(root.glob("*.zip")) if root.is_dir() else []
    for_module = autograders_for_module(workspace, key, module_number)
    unmatched = bool(zips) and not for_module
    for path in _newest_first(zips if unmatched else for_module):
        options.setdefault(path.stem, AutograderOption(path.stem, path))
    return AutograderListing(tuple(options.values()), unmatched)


def _newest_first(paths: Iterable[Path]) -> list[Path]:
    return sorted(paths, key=lambda p: (-p.stat().st_mtime, p.name))


def ensure_extracted(
    option: AutograderOption, workspace: Workspace, key: CourseKey, module_number: int
) -> Path:
    """The folder to run; a zip is extracted on first use and reused after that."""
    if not option.is_zip:
        return option.path
    target = workspace.course_autograders_dir(key) / f"m{module_number}" / option.name
    if target.is_dir() and target.stat().st_mtime >= option.path.stat().st_mtime:
        return target
    if target.exists():
        _remove_tree(target)
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(option.path) as archive:
        members = [m for m in archive.infolist() if _is_safe(m.filename)]
        prefix = _common_folder(members)
        for member in members:
            relative = member.filename[len(prefix) :]
            if not relative or relative.endswith("/"):
                continue
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, destination.open("wb") as sink:
                shutil.copyfileobj(source, sink)
    os.utime(target)
    return target


def _common_folder(members: list[zipfile.ZipInfo]) -> str:
    """``"grader/"`` when every file sits under one top-level folder, else ``""``."""
    tops = {m.filename.split("/", 1)[0] for m in members if not m.filename.endswith("/")}
    if len(tops) != 1:
        return ""
    [top] = tops
    if any("/" not in m.filename for m in members if not m.filename.endswith("/")):
        return ""
    return top + "/"


def _is_safe(name: str) -> bool:
    parts = Path(name).parts
    return not Path(name).is_absolute() and ".." not in parts


def _remove_tree(root: Path) -> None:
    for path in (root, *root.rglob("*")):
        try:
            os.chmod(path, path.stat().st_mode | stat.S_IWRITE)
        except OSError:
            pass
    shutil.rmtree(root, ignore_errors=True)
