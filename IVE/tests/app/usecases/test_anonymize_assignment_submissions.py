import zipfile
from pathlib import Path

import pytest

from GAVEL.app.usecases.anonymize_assignment_submissions import (
    AnonymizeAssignmentSubmissionsRequest,
    AnonymizeAssignmentSubmissionsResult,
    AnonymizeAssignmentSubmissionsUseCase,
    anonymous_name_prefix,
    mask_author_lines,
    strip_last_name,
    strip_resubmission_suffix,
)

PREFIX = "anon4242anon_4242_000000000_"


def run(
    tmp_path: Path,
    entries: dict[str, bytes],
    *,
    consented_ids: tuple[int, ...] = (101,),
    id_map: tuple[tuple[int, int], ...] = ((101, 4242),),
    last_names: tuple[tuple[int, str], ...] = ((101, "Smith"),),
    extracted_dir: Path | None = None,
) -> tuple[AnonymizeAssignmentSubmissionsResult, dict[str, bytes]]:
    source = tmp_path / "source.zip"
    with zipfile.ZipFile(source, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    output = tmp_path / "anonymized" / "submissions.zip"

    result = AnonymizeAssignmentSubmissionsUseCase().execute(
        AnonymizeAssignmentSubmissionsRequest(
            input_zip=source,
            output_zip=output,
            extracted_dir=extracted_dir,
            consented_ids=consented_ids,
            id_map=id_map,
            last_names=last_names,
        )
    )

    with zipfile.ZipFile(output) as archive:
        return result, {info.filename: archive.read(info) for info in archive.infolist()}


class TestAnonymousNamePrefix:
    def test_matches_the_anonymized_roster_names_in_lower_case(self):
        assert anonymous_name_prefix(4242) == "anon4242anon_4242"


class TestMaskAuthorLines:
    def test_masks_to_the_end_of_the_line(self):
        assert mask_author_lines(b" * @author John Smith\n * more\n") == (
            b" * @author MASKED\n * more\n"
        )

    def test_keeps_windows_line_endings(self):
        assert (
            mask_author_lines(b"// @author J\r\nint x;\r\n") == b"// @author MASKED\r\nint x;\r\n"
        )

    def test_keeps_the_end_of_a_one_line_block_comment(self):
        assert mask_author_lines(b"/* @author John Smith */\n#ifndef X\n") == (
            b"/* @author MASKED */\n#ifndef X\n"
        )

    def test_masks_every_author_line(self):
        assert mask_author_lines(b"@author A\n@author B") == b"@author MASKED\n@author MASKED"

    def test_bytes_that_are_not_utf8_pass_through(self):
        assert mask_author_lines(b"\xff\xfe @author X\n\xff") == b"\xff\xfe @author MASKED\n\xff"


class TestStripLastName:
    @pytest.mark.parametrize(
        ("filename", "last_name", "expected"),
        [
            ("smith_hw1.c", "Smith", "_hw1.c"),
            ("hw1_smith.pdf", "Smith", "hw1_.pdf"),
            ("hw1-SMITH-final.pdf", "Smith", "hw1--final.pdf"),
            ("SmithJohn_hw1.pdf", "Smith", "John_hw1.pdf"),
            ("hwSmith.pdf", "Smith", "hw.pdf"),
            ("smith_smith.pdf", "Smith", "_.pdf"),
            ("hw1.pdf", "Smith", "hw1.pdf"),
            ("LiWei_hw1.pdf", "Li", "Wei_hw1.pdf"),
        ],
    )
    def test_removes_the_name_where_it_is_a_word(self, filename, last_name, expected):
        assert strip_last_name(filename, last_name) == expected

    @pytest.mark.parametrize(
        ("filename", "expected"),
        [
            ("smithjohn_hw1.pdf", "john_hw1.pdf"),
            ("johnsmith_hw1.pdf", "john_hw1.pdf"),
            ("jsmith_hw1.c", "j_hw1.c"),
            ("SMITHJOHN.pdf", "JOHN.pdf"),
            ("JOHNSMITH.pdf", "JOHN.pdf"),
            # Removing a name inside an ordinary word is the price of catching it
            # in run-together names.
            ("blacksmithing.pdf", "blacking.pdf"),
        ],
    )
    def test_removes_a_longer_name_run_together_with_other_words(self, filename, expected):
        assert strip_last_name(filename, "Smith") == expected

    @pytest.mark.parametrize(
        ("filename", "last_name"),
        [
            ("client.pdf", "Li"),
            ("CLIENT.pdf", "Li"),
            ("sleep.c", "Lee"),
        ],
    )
    def test_leaves_a_short_name_inside_a_longer_word(self, filename, last_name):
        assert strip_last_name(filename, last_name) == filename

    @pytest.mark.parametrize(
        ("filename", "last_name", "expected"),
        [
            ("Garcia_hw1.pdf", "Garc\u00eda", "_hw1.pdf"),
            ("garc\u00eda_hw1.pdf", "Garcia", "_hw1.pdf"),
            ("obrien_hw1.pdf", "O'Brien", "_hw1.pdf"),
            ("OBrienSean_hw1.pdf", "O\u2019Brien", "Sean_hw1.pdf"),
        ],
    )
    def test_ignores_accents_and_apostrophes(self, filename, last_name, expected):
        assert strip_last_name(filename, last_name) == expected

    def test_removes_every_part_of_a_hyphenated_name(self):
        assert strip_last_name("Tabuchi-Lee_hw1.pdf", "Tabuchi-Lee") == "-_hw1.pdf"

    def test_removes_a_hyphenated_name_written_without_the_hyphen(self):
        assert strip_last_name("tabuchilee_hw1.pdf", "Tabuchi-Lee") == "_hw1.pdf"

    def test_removes_every_part_of_a_spaced_name(self):
        assert strip_last_name("de_la_cruz_hw1.pdf", "De La Cruz") == "___hw1.pdf"

    def test_name_with_regex_characters_is_matched_literally(self):
        assert strip_last_name("o'brien(1).pdf", "O'Brien") == "(1).pdf"


class TestStripResubmissionSuffix:
    @pytest.mark.parametrize(
        ("filename", "expected"),
        [
            ("report-1.pdf", "report.pdf"),
            ("report-12.pdf", "report.pdf"),
            ("notes (2).txt", "notes.txt"),
            ("essay-2024x.pdf", "essay-2024x.pdf"),
            ("notes (2)x.txt", "notes (2)x.txt"),
            ("plain.pdf", "plain.pdf"),
            ("Makefile-1", "Makefile-1"),
        ],
    )
    def test_strips_only_a_number_directly_before_a_dot(self, filename, expected):
        assert strip_resubmission_suffix(filename) == expected


class TestUseCase:
    def test_renames_to_the_anonymous_format(self, tmp_path: Path):
        result, files = run(tmp_path, {"SmithJohn_101_5001_hw1.pdf": b"pdf"})

        assert files == {f"{PREFIX}hw1.pdf": b"pdf"}
        assert result.processed_count == 1

    def test_declined_student_is_excluded(self, tmp_path: Path):
        result, files = run(
            tmp_path,
            {"SmithJohn_101_1_a.pdf": b"a", "JonesDana_103_2_b.pdf": b"b"},
            id_map=((101, 4242), (103, 6060)),
            last_names=((101, "Smith"), (103, "Jones")),
        )

        assert list(files) == [f"{PREFIX}a.pdf"]
        assert (result.processed_count, result.excluded_count, result.skipped_count) == (1, 1, 0)

    def test_student_without_an_anonymous_id_is_skipped(self, tmp_path: Path):
        result, files = run(tmp_path, {"GoneAlex_999_2_b.pdf": b"b"}, consented_ids=(101, 999))

        assert files == {}
        assert (result.processed_count, result.skipped_count) == (0, 1)

    def test_declined_student_without_an_anonymous_id_is_excluded(self, tmp_path: Path):
        # The pipeline only maps consenting students, so a declined student has no ID.
        result, files = run(tmp_path, {"JonesDana_103_2_b.pdf": b"b"})

        assert files == {}
        assert (result.excluded_count, result.skipped_count) == (1, 0)

    def test_student_without_a_known_last_name_is_skipped(self, tmp_path: Path):
        result, files = run(tmp_path, {"SmithJohn_101_1_smith.pdf": b"a"}, last_names=())

        assert files == {}
        assert result.skipped_count == 1

    @pytest.mark.parametrize(
        "name", ["notes.txt", "SmithJohn_abc_1_a.pdf", "SmithJohn_101_1", "SmithJohn_101_1_"]
    )
    def test_entry_not_in_canvas_format_is_skipped(self, tmp_path: Path, name: str):
        result, files = run(tmp_path, {name: b"x"})

        assert files == {}
        assert result.skipped_count == 1

    def test_underscores_in_the_submitted_filename_are_kept(self, tmp_path: Path):
        _, files = run(tmp_path, {"SmithJohn_101_1_my_final_report.pdf": b"x"})

        assert list(files) == [f"{PREFIX}my_final_report.pdf"]

    @pytest.mark.parametrize("extension", [".c", ".h", ".java", ".JAVA"])
    def test_author_is_masked_in_source_files(self, tmp_path: Path, extension: str):
        result, files = run(
            tmp_path, {f"SmithJohn_101_1_Main{extension}": b"// @author John Smith\ncode\n"}
        )

        assert files == {f"{PREFIX}Main{extension}": b"// @author MASKED\ncode\n"}
        assert result.unscrubbed_count == 0

    def test_other_files_are_copied_byte_for_byte_and_counted(self, tmp_path: Path):
        content = b"%PDF-1.4 @author John Smith \x00\xff"

        result, files = run(
            tmp_path, {"SmithJohn_101_1_a.pdf": content, "SmithJohn_101_2_b.c": b"int x;\n"}
        )

        assert files[f"{PREFIX}a.pdf"] == content
        assert (result.processed_count, result.unscrubbed_count) == (2, 1)

    def test_files_that_end_up_with_the_same_name_are_both_kept(self, tmp_path: Path):
        _, files = run(
            tmp_path,
            {
                "SmithJohn_101_1_hw.c": b"first\n",
                "SmithJohn_101_2_hw-1.c": b"second\n",
                "SmithJohn_101_3_hw (2).c": b"third\n",
            },
        )

        assert files == {
            f"{PREFIX}hw.c": b"first\n",
            f"{PREFIX}hw_2.c": b"second\n",
            f"{PREFIX}hw_3.c": b"third\n",
        }

    def test_path_separators_in_the_submitted_filename_are_replaced(self, tmp_path: Path):
        _, files = run(tmp_path, {"SmithJohn_101_1_../../evil.txt": b"x"})

        assert list(files) == [f"{PREFIX}.._.._evil.txt"]

    def test_no_real_name_or_canvas_id_in_any_output_name(self, tmp_path: Path):
        _, files = run(
            tmp_path,
            {"SmithJohn_101_5001_Smith_hw1.c": b"x", "SmithJohn_101_5002_hw2_smith.pdf": b"y"},
        )

        for name in files:
            assert "smith" not in name.lower()
            assert "_101_" not in name
            assert "500" not in name

    def test_extracts_the_anonymized_zip(self, tmp_path: Path):
        extracted = tmp_path / "anonymized" / "extracted"

        run(tmp_path, {"SmithJohn_101_1_a.pdf": b"a"}, extracted_dir=extracted)

        assert [p.name for p in extracted.iterdir()] == [f"{PREFIX}a.pdf"]

    def test_extracting_again_replaces_what_was_there(self, tmp_path: Path):
        extracted = tmp_path / "anonymized" / "extracted"
        extracted.mkdir(parents=True)
        (extracted / "SmithJohn_101_1_stale.pdf").write_bytes(b"stale")

        run(tmp_path, {"SmithJohn_101_1_a.pdf": b"a"}, extracted_dir=extracted)

        assert [p.name for p in extracted.iterdir()] == [f"{PREFIX}a.pdf"]

    def test_empty_zip_writes_an_empty_zip(self, tmp_path: Path):
        result, files = run(tmp_path, {})

        assert files == {}
        assert result.processed_count == 0
