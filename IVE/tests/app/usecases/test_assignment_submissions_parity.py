"""GAVEL's assignment submissions anonymizer against palantir's ``sanitize_assignment``.

``submissions.zip`` holds made-up students' files, named the way
``DownloadAssignmentSubmissionsUseCase`` names them. ``submissions_golden.zip``
is what palantir-util-public's ``sanitize_assignment`` wrote for it, given the
same ID maps and consent list as the ``actual`` fixture below and a roster with the last
names Smith (Canvas ID 101) and Li (102). Jones (103) did not consent.
"""

import zipfile
from pathlib import Path

import pytest

from GAVEL.app.usecases.anonymize_assignment_submissions import (
    AnonymizeAssignmentSubmissionsRequest,
    AnonymizeAssignmentSubmissionsUseCase,
)

FIXTURE_DIR = Path(__file__).parents[2] / "data" / "parity" / "assignment_submissions"

SMITH = "anon4242anon_4242_000000000_"
LI = "anon5151anon_5151_000000000_"

# Entries GAVEL names or fills differently on purpose, by palantir's name.
DIVERGENT_IN_PALANTIR = {
    f"{SMITH}.pdf",
    f"{LI}ent.pdf",
    f"{LI}Main.java",
    f"{LI}essay..pdf",
    f"{SMITH}util.h",
}


def read_zip(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


@pytest.fixture
def golden() -> dict[str, bytes]:
    return read_zip(FIXTURE_DIR / "submissions_golden.zip")


@pytest.fixture
def actual(tmp_path: Path) -> dict[str, bytes]:
    output_zip = tmp_path / "submissions.zip"
    AnonymizeAssignmentSubmissionsUseCase().execute(
        AnonymizeAssignmentSubmissionsRequest(
            input_zip=FIXTURE_DIR / "submissions.zip",
            output_zip=output_zip,
            extracted_dir=None,
            consented_ids=(101, 102),
            id_map=((101, 4242), (102, 5151), (103, 6060)),
            last_names=((101, "Smith"), (102, "Li"), (103, "Jones")),
        )
    )
    return read_zip(output_zip)


def test_matches_palantir_except_documented_divergences(actual, golden):
    shared = {
        name: content for name, content in golden.items() if name not in DIVERGENT_IN_PALANTIR
    }

    assert shared == {
        name: actual[name]
        for name in (
            f"{SMITH}_hw1.c",
            f"{SMITH}report.pdf",
            f"{SMITH}notes.txt",
        )
    }
    assert len(actual) == len(golden)


def test_declined_student_is_left_out_of_both(actual, golden):
    assert not any("6060" in name for name in (*actual, *golden))


def test_divergence_author_is_masked_in_java(actual, golden):
    # palantir masks @author in .c and .h only and copies .java as is.
    assert b"@author Wei Li" in golden[f"{LI}Main.java"]
    assert actual[f"{LI}Main.java"] == b"/**\n * @author MASKED\n */\npublic class Main {}\n"


def test_divergence_author_mask_keeps_a_block_comment_closed(actual, golden):
    # palantir masks to the end of the line, taking the "*/" with it.
    assert golden[f"{SMITH}util.h"].startswith(b"/* @author MASKED\n")
    assert (
        actual[f"{SMITH}util.h"]
        == b"/* @author MASKED */\n#ifndef UTIL_H\n#define UTIL_H\n#endif\n"
    )


def test_divergence_suffix_pattern_needs_a_literal_dot(actual, golden):
    # palantir's "-\d+." also eats the character after the digits.
    assert f"{LI}essay..pdf" in golden
    assert actual[f"{LI}essay-2024x.pdf"] == golden[f"{LI}essay..pdf"]


def test_divergence_last_name_inside_a_word_is_kept(actual, golden):
    # palantir finds "li" inside "client" and cuts through it.
    assert f"{LI}ent.pdf" in golden
    assert actual[f"{LI}client.pdf"] == golden[f"{LI}ent.pdf"]


def test_divergence_text_before_the_last_name_is_kept(actual, golden):
    # palantir drops everything up to and including the last name.
    assert f"{SMITH}.pdf" in golden
    assert actual[f"{SMITH}hw2_.pdf"] == golden[f"{SMITH}.pdf"]


def test_divergence_student_without_an_anonymous_id_is_skipped(tmp_path: Path):
    # palantir raises KeyError on an ID missing from its map, so the golden
    # zip cannot hold this case.
    source = tmp_path / "in.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("SmithJohn_101_1_a.pdf", b"kept")
        archive.writestr("GoneAlex_999_2_b.pdf", b"dropped student")

    result = AnonymizeAssignmentSubmissionsUseCase().execute(
        AnonymizeAssignmentSubmissionsRequest(
            input_zip=source,
            output_zip=tmp_path / "out.zip",
            extracted_dir=None,
            consented_ids=(101, 999),
            id_map=((101, 4242),),
            last_names=((101, "Smith"),),
        )
    )

    assert list(read_zip(tmp_path / "out.zip")) == [f"{SMITH}a.pdf"]
    assert (result.processed_count, result.skipped_count) == (1, 1)
