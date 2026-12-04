# Anonymize Course Dataset

## 1. Overview

The `anonymize` CLI command runs GAVEL's anonymization pipeline on a downloaded course dataset.

It uses the consent form to determine which students should be included, generates one shared anonymous ID map, anonymizes the supported course artifacts, and writes the results to a separate `anonymized/` folder.

The original files are not modified.

---

## 2. Running the Command

Run the following from the `IVE/` directory:

```bash
python -m GAVEL.cli.main anonymize run \
    --dataset-dir <PATH>
```

### Arguments

| Argument | Required | Description |
|----------|----------|-------------|
| `--dataset-dir` | Yes | Path to the downloaded course snapshot directory |

### Example

```bash
python -m GAVEL.cli.main anonymize run \
    --dataset-dir GAVEL/courses/ser222_25sc_12345/20260901T1430
```

---

## 3. Expected Dataset Structure

The path provided to `--dataset-dir` should point to a course snapshot directory.

Example:

```text
snapshot/
├── original/
│   ├── consent_form.csv
│   ├── roster.csv
│   ├── gradebook.csv
│   └── assignments/
│       └── 7216983_m1/
│           ├── rubric_assessment_12345_7216983.json
│           ├── submissions.zip
│           └── submissions.json
└── anonymized/
```

The consent form is required.

The roster, gradebook, rubric assessment, and assignment submission files are optional. Missing optional artifacts are skipped and reported in the command summary.

---

## 4. Output

Anonymized files are written to:

```text
snapshot/anonymized/
```

The anonymized output follows the same dataset structure where applicable.

Example:

```text
snapshot/
├── original/
│   └── ...
└── anonymized/
    ├── consent_form.csv
    ├── roster.csv
    ├── gradebook.csv
    └── assignments/
        └── 7216983_m1/
            ├── rubric_assessment_12345_7216983.json
            ├── submissions.zip
            └── extracted/
```

`submissions.json` is not written to `anonymized/`.

Each run replaces what an earlier run wrote to `anonymized/`, so a student who has since withdrawn consent is removed. The `evaluations/` and `reports/` folders the Autograders pages write there are kept.

A group submission on Gradescope is kept only when every member of the group consented.

The original files remain unchanged.

---

## 5. Summary Output

After the pipeline finishes, the CLI prints how many students each consent rule kept or left out, then a summary for each artifact.

Example:

```text
Anonymized dataset written to GAVEL/courses/ser222_25sc_12345/20260901T1430/anonymized
Consent filtering: 10 included, 1 declined, 0 name blank, 1 possible typo, 0 name mismatch, 2 no response
Consent form: 10 processed, 0 skipped, 2 excluded
Roster: 10 processed, 0 skipped, 2 excluded
Gradebook: 10 processed, 0 skipped, 2 excluded
Rubric assessments: 25 processed, 0 skipped, 5 excluded
Assignment submissions: 18 file(s) processed, 1 skipped, 4 excluded
  12 file(s) were copied without content scrubbing and can still hold a name inside the document
```

### Summary Fields

| Field | Description |
|-------|-------------|
| `processed` | Records successfully included in the anonymized output |
| `skipped` | Records or artifacts that could not be processed or were missing |
| `excluded` | Records excluded because the student was not included in the consent set |

### Consent Filtering Reasons

Each student's latest consent form attempt decides whether they are kept. Every student ends up with exactly one of these statuses:

| Status | Meaning |
|--------|---------|
| `included` | Answered yes and typed a name that matches their Canvas name |
| `declined` | Answered no to the consent question |
| `name blank` | Answered yes but left the name question blank |
| `possible typo` | Answered yes and the typed name is a letter or two off from their Canvas name |
| `name mismatch` | Answered yes but the typed name does not match their Canvas name |
| `no response` | On the roster but never submitted the consent form (only reported when `roster.csv` is present) |

A typed name matches when any word of the Canvas name appears in it, so first and last names in either order are accepted ("Bourque, Bailey" matches "Bailey Bourque").

A `possible typo` is a name where some word is close to a word of the Canvas name but not exact. Names of 4 to 7 letters may be off by one letter, names of 8 or more letters by two, and names shorter than 4 letters must match exactly. A missing, extra or changed letter, or two neighboring letters swapped, each count as one. These students are still left out of the anonymized output; the status exists so someone can confirm the student and follow up.

Only `included` students appear in the anonymized output. The CLI prints counts only. The per-student list, with names and answers, is available to callers as `consent_decisions` on the pipeline result.

---

## 6. Errors

### Missing Dataset Directory

If the path provided to `--dataset-dir` does not exist:

```text
Dataset directory does not exist: <PATH>
```

The command exits with code `2`.

### Invalid Dataset Path

If the provided path is not a directory:

```text
Dataset path is not a directory: <PATH>
```

The command exits with code `2`.

### Missing Consent Form

If the dataset does not contain:

```text
original/consent_form.csv
```

the command prints:

```text
Invalid dataset: Consent form is missing from the dataset
```

The command exits with code `2`.

---

## 7. How It Works

The anonymization pipeline performs the following steps:

1. Loads the consent form.
2. Determines the set of consented students and records why every other student was left out.
3. Generates one shared anonymous ID map.
4. Anonymizes the consent form.
5. Anonymizes the roster if present.
6. Anonymizes the gradebook if present.
7. Anonymizes rubric assessments if present.
8. Anonymizes Canvas assignment submission files if present (§8).
9. Writes all anonymized output to the `anonymized/` directory.
10. Prints the consent filtering counts and the processed, skipped, and excluded counts for each artifact.

---

## 8. Canvas Assignment Submissions

For each `original/assignments/<id>_m<module>/submissions.zip`, the pipeline writes `anonymized/assignments/<id>_m<module>/submissions.zip` and unpacks it into `extracted/` beside it. The logic is ported from `sanitize_assignment` in palantir-util-public (`GAVEL/app/usecases/anonymize_assignment_submissions.py`).

Each entry in the original zip is named `<lastname><firstname>_<canvas user id>_<attachment id>_<submitted filename>`. For each one:

1. The Canvas user ID is read from the name. Files from students who did not consent are left out (`excluded`).
2. The student's last name is removed from the submitted filename, ignoring case, accents and apostrophes. A name of four or more letters is removed wherever it appears, including run together with other words (`smithjohn_hw1.pdf`); a shorter one only where it is a word of its own. The last name comes from the roster, or from `submissions.json` for a student the roster lacks.
3. The `-N` and ` (N)` suffixes Canvas and browsers add to a repeated filename are removed.
4. The file is renamed to `anon<anon id>anon_<anon id>_000000000_<filename>`, the anonymized roster's last and first name in lower case, the anonymous ID, and a placeholder for the attachment ID.
5. `@author` lines in `.c`, `.h`, and `.java` files become `@author MASKED`, keeping a `*/` that closes the comment on the same line. Every other file is copied byte for byte.

A file is `skipped` when its name is not in the format above, or a consenting student has no anonymous ID or no known last name.

**Files copied byte for byte are not scrubbed.** A PDF or document with the student's name typed inside still has it. The CLI and the Sanitize page report how many such files were written so they can be checked by hand.

### Differences from palantir

`tests/app/usecases/test_assignment_submissions_parity.py` compares GAVEL's output with a zip palantir produced and asserts each of these:

| | palantir | GAVEL |
|---|---|---|
| `@author` in `.java` | Copied as is | Masked |
| `/* @author Name */` on one line | Masked to the end of the line, so the `*/` is lost and the file no longer compiles | Masked up to the `*/`, which is kept |
| Suffix patterns | `-\d+.` also removes the character after the digits (`essay-2024x.pdf` becomes `essay..pdf`) | Only a number directly before a `.` is removed |
| Last name in the filename | Cuts everything up to and including the first place the letters appear (`client.pdf` from a student named Li becomes `ent.pdf`) | Removes a name of four or more letters wherever it appears and a shorter one only where it is a word of its own (`client.pdf` stays as is), keeps the text before it, and removes every part of a hyphenated or spaced last name |
| Student missing from the ID map | Stops with an error | File is skipped and counted |

When two of one student's files end up with the same name, the later ones get `_2`, `_3` before the extension.