"""Anonymizes the files students uploaded to a Canvas assignment.

A port of ``sanitize_assignment`` from palantir-util-public. The input is the
zip ``DownloadAssignmentSubmissionsUseCase`` writes, whose entries are named
``<lastname><firstname>_<canvas user id>_<attachment id>_<submitted filename>``.

Differences from palantir, each asserted in
``tests/app/usecases/test_assignment_submissions_parity.py``:

* ``@author`` lines are masked in ``.java`` files as well as ``.c`` and ``.h``.
* The mask stops before a ``*/`` on the same line, so a one-line block comment
  stays closed and the file still compiles. palantir masks to the end of the
  line.
* The resubmission suffixes ``-N`` and `` (N)`` are only removed when they sit
  directly before a ``.``; palantir's patterns leave the ``.`` unescaped and
  also eat one character after the digits.
* The student's last name is removed from the submitted filename wherever it
  appears, and the text before it is kept. palantir cuts everything up to and
  including the first place the letters appear. A last name of three letters
  or fewer is only removed where it stands as a word of its own, so
  ``client.pdf`` from a student named Li stays ``client.pdf`` where palantir
  writes ``ent.pdf``.
* A file from a student with no anonymous ID is left out and counted, where
  palantir stops with an error.
"""

from __future__ import annotations

import re
import shutil
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path

# Extensions whose ``@author`` lines are masked. Everything else is copied as is.
MASKED_SOURCE_SUFFIXES = frozenset({".c", ".h", ".java"})

# Stands in for the Canvas attachment ID, as in palantir's output.
ATTACHMENT_ID_PLACEHOLDER = "000000000"

# Up to the end of the line, or to a "*/" that closes the comment on it.
_AUTHOR_LINE = re.compile(rb"@author(?:(?!\s*\*/)[^\r\n])*")
_DASH_NUMBER_SUFFIX = re.compile(r"-\d+\.")
_PAREN_NUMBER_SUFFIX = re.compile(r" \(\d+\)\.")
_NAME_PART_SEPARATORS = re.compile(r"[\s\-]+")
_APOSTROPHES = re.compile(r"['\u2019`]")
# Names this short are often letters inside ordinary words ("Li" in "client").
_SHORT_NAME_LENGTH = 3


@dataclass(frozen=True)
class AnonymizeAssignmentSubmissionsRequest:
    input_zip: Path
    output_zip: Path
    # Where the anonymized zip is also unpacked; None leaves it zipped only.
    extracted_dir: Path | None
    # Canvas user IDs.
    consented_ids: tuple[int, ...]
    # Canvas user ID to anonymous ID.
    id_map: tuple[tuple[int, int], ...]
    # Canvas user ID to the student's last name, removed from submitted filenames.
    last_names: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class AnonymizeAssignmentSubmissionsResult:
    output_zip: Path
    # Files written to the anonymized zip.
    processed_count: int
    # Files left out because the entry name is not in Canvas's format, or the
    # student has no anonymous ID or no known last name.
    skipped_count: int
    # Files left out because the student did not consent.
    excluded_count: int
    # Files written whose contents were copied byte for byte. A name typed
    # inside one of these (a PDF, for example) is still there.
    unscrubbed_count: int


def anonymous_name_prefix(anonymous_id: int) -> str:
    """``<anonlast><anonfirst>_<anon id>``, matching the anonymized roster's
    names (last name ``Anon<id>``, first name ``Anon``) in lower case."""
    return f"anon{anonymous_id}anon_{anonymous_id}"


def mask_author_lines(content: bytes) -> bytes:
    """Replace everything from ``@author`` to the end of its line with
    ``@author MASKED``, keeping line endings and every other byte.

    A ``*/`` later on the line, and the spaces before it, are kept, so
    ``/* @author Name */`` stays a closed comment.
    """
    return _AUTHOR_LINE.sub(b"@author MASKED", content)


def strip_last_name(filename: str, last_name: str) -> str:
    """Remove a student's last name from the filename they submitted.

    Every part of a hyphenated or spaced last name is removed, ignoring case,
    accents and apostrophes, so ``García`` matches ``garcia_hw1.pdf`` and
    ``O'Brien`` matches ``obrien_hw1.pdf``. A part of four or more letters is
    removed wherever it appears, including run together with other words
    (``smithjohn_hw1.pdf``). A shorter part is only removed where it stands as
    its own word: next to the start or end of the name, a character that is not
    a letter, or a lower-to-upper case change (``LiWei_hw1.pdf``).
    """
    parts = [part for part in _NAME_PART_SEPARATORS.split(last_name) if part]
    spellings = {*parts, *(_APOSTROPHES.sub("", part) for part in parts)}
    for spelling in sorted(spellings, key=len, reverse=True):
        filename = _remove_word(filename, spelling)
    return filename


def _fold(text: str) -> str:
    """``text`` in lower case without accents, one character for each of ``text``'s."""
    return "".join(unicodedata.normalize("NFKD", c)[0].lower()[0] for c in text)


def _remove_word(text: str, word: str) -> str:
    folded_text, folded_word = _fold(text), _fold(word)
    if not folded_word:
        return text
    anywhere = len(folded_word) > _SHORT_NAME_LENGTH
    kept: list[str] = []
    position = 0
    start = folded_text.find(folded_word)
    while start != -1:
        end = start + len(folded_word)
        if anywhere or _stands_alone(text, start, end):
            kept.append(text[position:start])
            position = end
            start = folded_text.find(folded_word, end)
        else:
            start = folded_text.find(folded_word, start + 1)
    kept.append(text[position:])
    return "".join(kept)


def _stands_alone(text: str, start: int, end: int) -> bool:
    before = text[start - 1] if start > 0 else ""
    after = text[end] if end < len(text) else ""
    starts_word = (
        not before.isalpha()
        # camelCase: "hwSmith"
        or (before.islower() and text[start].isupper())
    )
    ends_word = (
        not after.isalpha()
        # camelCase: "SmithJohn"
        or (text[end - 1].islower() and after.isupper())
    )
    return starts_word and ends_word


def strip_resubmission_suffix(filename: str) -> str:
    """Remove the ``-N`` and `` (N)`` Canvas and browsers add to a repeated filename."""
    filename = _DASH_NUMBER_SUFFIX.sub(".", filename)
    return _PAREN_NUMBER_SUFFIX.sub(".", filename)


def _parse_entry_name(name: str) -> tuple[int, str] | None:
    """``(canvas user id, submitted filename)``, or None for a name in another format."""
    pieces = name.split("_", 3)
    if len(pieces) != 4 or not pieces[1].isdigit() or not pieces[3]:
        return None
    return int(pieces[1]), pieces[3]


def _unused_name(name: str, used: set[str]) -> str:
    """``name``, or ``name`` with ``_2``, ``_3``... before its extension if taken.

    Two of one student's files can end up with the same name once the
    attachment ID and resubmission suffix are gone.
    """
    if name not in used:
        return name
    stem, dot, extension = name.rpartition(".")
    if not dot:
        stem, extension = name, ""
    count = 2
    while f"{stem}_{count}{dot}{extension}" in used:
        count += 1
    return f"{stem}_{count}{dot}{extension}"


class AnonymizeAssignmentSubmissionsUseCase:
    """Writes a copy of one assignment's submissions zip for consenting students only."""

    def execute(
        self, request: AnonymizeAssignmentSubmissionsRequest
    ) -> AnonymizeAssignmentSubmissionsResult:
        consented = set(request.consented_ids)
        id_map = dict(request.id_map)
        last_names = dict(request.last_names)

        processed = skipped = excluded = unscrubbed = 0
        used: set[str] = set()

        request.output_zip.parent.mkdir(parents=True, exist_ok=True)
        with (
            zipfile.ZipFile(request.input_zip) as source,
            zipfile.ZipFile(request.output_zip, "w", zipfile.ZIP_DEFLATED) as output,
        ):
            for info in source.infolist():
                if info.is_dir():
                    continue

                parsed = _parse_entry_name(info.filename)
                if parsed is None:
                    skipped += 1
                    continue
                canvas_id, filename = parsed

                if canvas_id not in consented:
                    excluded += 1
                    continue
                if canvas_id not in id_map:
                    skipped += 1
                    continue
                last_name = last_names.get(canvas_id, "").strip()
                if not last_name:
                    # Without it the name cannot be taken out of the filename.
                    skipped += 1
                    continue

                # A path separator would let the entry leave extracted/.
                filename = filename.replace("/", "_").replace("\\", "_")
                filename = strip_resubmission_suffix(strip_last_name(filename, last_name))
                prefix = anonymous_name_prefix(id_map[canvas_id])
                renamed = _unused_name(f"{prefix}_{ATTACHMENT_ID_PLACEHOLDER}_{filename}", used)
                used.add(renamed)

                content = source.read(info)
                if Path(info.filename).suffix.lower() in MASKED_SOURCE_SUFFIXES:
                    content = mask_author_lines(content)
                else:
                    unscrubbed += 1
                output.writestr(renamed, content)
                processed += 1

        if request.extracted_dir is not None:
            _extract(request.output_zip, request.extracted_dir)

        return AnonymizeAssignmentSubmissionsResult(
            output_zip=request.output_zip,
            processed_count=processed,
            skipped_count=skipped,
            excluded_count=excluded,
            unscrubbed_count=unscrubbed,
        )


def _extract(zip_path: Path, destination: Path) -> None:
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(destination)
