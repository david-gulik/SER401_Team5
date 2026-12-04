# Workspace Layout

Where GAVEL puts downloaded course data, and how to read it back.

This layout was agreed with Dr. Acuña on 2026-09-10.

## 1. The tree

```
<workspace root>                       # DEFAULT_OUTPUT_DIR, defaults to ~/Downloads/GAVEL
├── courses/
│   └── ser222_25sc_12345/             # one folder per course offering
│       ├── manifest.json              # what was downloaded, when, checksums
│       ├── ground_truth/              # reserved: human grade corrections
│       ├── original/                  # data as downloaded; contains PII
│       │   ├── roster.csv             # myASU roster
│       │   ├── gradebook.csv          # Canvas gradebook export
│       │   ├── consent_form.csv       # Canvas consent quiz, student analysis export
│       │   ├── quizzes/
│       │   │   └── <quiz id>.csv      # other quiz exports, keyed by Canvas quiz id
│       │   ├── assignments/
│       │   │   └── <assignment id>_m<module>/     # e.g. 7216983_m4
│       │   │       ├── rubric_definition.json     # criteria, ratings, points
│       │   │       ├── rubric_assessments.json    # one entry per graded submission
│       │   │       ├── submissions.zip            # each student's latest Canvas file upload
│       │   │       ├── submissions.json           # sidecar: who, what, late
│       │   │       └── extracted/                 # the same, unzipped
│       │   └── gradescope_submissions/
│       │       ├── m<module>/                     # Gradescope exports, grouped by module
│       │       │   ├── submissions.zip            # the bulk export as downloaded
│       │       │   └── extracted/                 # the same, unzipped
│       │       └── _unmatched/<name>.zip          # exports whose module could not be told
│       └── anonymized/                # same shape as original/, consented students only, Anon ids
├── autograders/
│   └── <subject><catalog>/<uploaded filename>.zip   # Gradescope autograders, shared by every section
└── runs/                              # reserved: autograder executions and comparisons
```

`original/` and `anonymized/` have exactly the same shape, with one exception:
an assignment's `submissions.json` holds names and Canvas IDs and is never
written to `anonymized/`. To share a course, share only its `anonymized/` folder.
`manifest.json` in the course folder records consent overrides by SIS ID, so it
must not be shared.

In `anonymized/`, an assignment's `submissions.zip` and `extracted/` hold only
consenting students' files, renamed to
`anon<anon id>anon_<anon id>_000000000_<submitted filename>`. See
`docs/anonymize_dataset.md` §8.

Gradescope data is in `gradescope_submissions/`, not `submissions/`, so it is not
mistaken for the Canvas data in `assignments/` (agreed with Dr. Acuña on 2026-10-29).

## 2. Course folder name

`ser222_25sc_12345` is three parts joined by `_`:

| Part | Meaning | Source |
| --- | --- | --- |
| `ser222` | subject and catalog number, lower case | Canvas course code, or the myASU catalog search |
| `25sc` | two-digit year, term letter, session letter | Canvas course code `2026FallC-…` or myASU term code `2267` plus the section's session |
| `12345` | myASU class number (the section); any run of digits | Canvas course code, or the roster selection |

Term letters: `s` Spring, `u` Summer, `f` Fall, `w` Winter. The session letter
is omitted when unknown (`ser222_25s_12345`).


## 3. Assignment folder name

`<canvas assignment id>_m<module number>`, for example `7216983_m4`. The module
number is parsed from the assignment name (`"Module 4: Cairn"`, `"Mod 4: ADJ
Problem Set"`); an assignment whose name does not start that way is stored as
the id alone (`7216983`).

## 4. manifest.json

Written by GAVEL, updated after every download.
`docs/manifest.schema.json` is the formal schema. Top level:

| Field | Meaning |
| --- | --- |
| `schema_version` | `1`. Bump when the shape changes. |
| `course` | The folder name parts plus `term_code`, `canvas_course_id`, `canvas_course_name`, `canvas_course_code`, `canvas_time_zone` (IANA name, the course's local time for reading due dates), `canvas_start_at`, `canvas_end_at`. |
| `created_at`, `updated_at` | ISO 8601 UTC. |
| `gavel_version` | The GAVEL build that last wrote the file. |
| `modules` | Canvas modules (`id`, `name`, `position`, `unlock_at`) for the course. |
| `assignments` | One entry per Canvas assignment seen: `canvas_id`, `name`, `module_number`, `has_rubric`, and when known `gradescope_name` plus the Canvas fields `due_at`, `points_possible`, `unlock_at`, `lock_at`, `has_overrides`, `submission_types`, `assignment_group_id`, `published`, `omit_from_final_grade`, `grading_type`. `has_overrides` true means some sections or students have their own dates, which `due_at` does not show. |
| `quizzes` | One entry per downloaded Canvas quiz: `canvas_id`, `name`, and when known `due_at`, `points_possible`, `unlock_at`, `lock_at`, `quiz_type` (`assignment`, `practice_quiz`, `graded_survey`, `survey`), `assignment_id` (the quiz's assignment and gradebook column), `allowed_attempts` (`-1` is unlimited), `time_limit` (minutes, `null` is none), `question_count`, `published`. |

All Canvas timestamps (`due_at`, `unlock_at`, `lock_at`, `canvas_start_at`, ...) are stored with a UTC offset (`+00:00`), like the manifest's own; use `canvas_time_zone` to show them in course-local time.
| `artifacts` | One entry per downloaded file: `kind`, `path` (relative to the course folder, `/` separators), `downloaded_at`, `sha256`, `size_bytes`, `source_id` (quiz or assignment id), `label` (quiz title or Gradescope assignment name when the path alone does not say). |
| `anonymization` | The last run that wrote `anonymized/`: `anonymized_at`; `sources`, the `path` and `sha256` of each `original/` file it read; and `consent_overrides`, the SIS IDs overridden when it ran. A module of Gradescope submissions is recorded by its export zip, `original/gradescope_submissions/m<N>/submissions.zip`, which stands for everything extracted from it. The Sanitize page marks a course Out of date when an original no longer matches its recorded hash, when it has no recorded hash, or when the overrides changed. It shows each module as one row, `gradescope_submissions/m<N>/`, and does not read the zip to check it: the zip's current hash is the `sha256` its download recorded under `artifacts`. `null` until the course is anonymized. |
| `consent_overrides` | Students included by hand on the Sanitize page although their typed name was a possible typo or did not match, keyed by SIS ID: `{"1220440005": {"override": true, "overridden_at": "..."}}`. Applied on every review and anonymization of the course, but only while the student's latest attempt still says yes with a typo or mismatched name. Never copied into `anonymized/`. |

Artifact kinds: `roster`, `gradebook`, `consent_form`, `quiz`,
`rubric_definition`, `rubric_assessments`, `submissions`, `autograder`,
`assignment_submissions`.

## 5. Re-downloading

A file that is already on disk is never replaced without asking. The CLI stops with:

> `original/gradebook.csv` was already downloaded for SER 222 (ser222_25sc_12345).
> Download it again with overwrite to replace it.

and `--overwrite` replaces it. On the Download page, the same situation opens a prompt
listing the files that are already there, with three answers:

- **Overwrite** replaces those files this time only.
- **Overwrite for this session** replaces them and every later one without asking until
  GAVEL closes. The Status card shows that it is on and has a button to turn it off.
- **Skip** keeps them and shows the usual download summary.

A batch download (Download All, all quiz reports, several rubrics) asks once for the
whole batch, and an overwrite re-runs only the files that were refused. Each replaced
file is logged as a warning, and its manifest entry gets the new timestamp, checksum
and size.

A file the manifest lists but that was deleted from disk is downloaded again without
asking. Gradescope sends every export at once, so its download files only the modules
that are missing (no zip, or no extracted copy) and keeps the ones still on disk.

Autograders are never replaced, with or without overwrite, because file names are not
assumed to be unique: an autograder is sometimes updated without being renamed, and two
modules can upload the same name. A downloaded autograder is filed like this:

- The first file stored under a name keeps that name unchanged.
- The same name with the same contents is the same autograder, so it is stored once.
- The same name with different contents is kept beside the first as
  `<stem>_m<module>_<YYYYMMDD>.zip`, where the date is the day of the download. If the
  module is not known it is `<stem>_<YYYYMMDD>.zip`.
- If that name is also taken by a different file, `_<sha8>` (the first eight characters
  of the file's SHA-256) is added to the end, so nothing is overwritten.

For example, `autograder.zip` uploaded for module 2 and a different `autograder.zip`
for module 3, both downloaded on 24 November 2026, are stored as `autograder.zip` and
`autograder_m3_20261124.zip`. A file is recognised by its contents under any of these
names, so downloading the same autograder again on a later day does not add a copy.
Files saved as `<stem>_<sha8>.zip` by earlier versions are left as they are. The
manifest records whichever name the file was stored under.

Because one folder holds the autograders of every module, the manifests are what tie a
file to its module: each autograder entry has the Gradescope assignment name as its label
and the matching Canvas assignment as its `source_id`. `autograders_for_module(workspace,
key, module)` in `GAVEL.app.workspace.autograders` reads the manifests of every offering of
the course and returns the stored zips for one module, each once. The Stability Check page
uses it to list only the picked assignment's autograders, plus any folder placed by hand
under `autograders/<course>/m<N>/`. When no zip can be tied to the module (an older
download with no manifest entry, or a zip copied in by hand), it lists all of the course's
autograders and says so.

## 6. Reading a course folder from code

```python
from pathlib import Path
from GAVEL.app.workspace import CourseDataset, CourseKey, Workspace

folder = Workspace(Path("~/Downloads/GAVEL").expanduser()).course(
    CourseKey.parse("ser222_25sc_12345")
)
data = CourseDataset.original(folder, ctx.services.dataset_readers)

roster = data.roster()  # list[RosterStudent]
gradebook = data.gradebook()  # CanvasGradebook
consent = data.consent_form()  # Sequence[ConsentFormEntry]
for entry in data.assignments():  # AssignmentEntry, from the manifest
    definition = data.rubric_definition(entry.canvas_id)  # RubricDefinition | None
    scores = data.rubric_assessments(entry.canvas_id)  # tuple[RubricAssessment, ...]
    submissions = data.gradescope_submissions(entry.canvas_id)  # list[GradescopeSubmission]
```

`CourseDataset.anonymized(folder, readers)` reads the other tree with the same
calls. A file that was never downloaded raises `MissingArtifactError`.

## 7. Writing into a course folder from a use case

```python
from GAVEL.app.workspace import guard_not_downloaded, record

target = folder.original.gradebook_csv
guard_not_downloaded(folder, target, overwrite=request.overwrite)  # ArtifactExistsError
target.parent.mkdir(parents=True, exist_ok=True)
target.write_bytes(csv_bytes)
record(folder, "gradebook", target)  # updates manifest.json
```

Use cases take a `CourseFolder`
## 8. From the GUI and the CLI

The Download page names the course folder from its selections and shows the result
under the workspace path as `Course folder: courses/ser222_25sc_12345`, or the reason
it cannot yet. The order is: the selected Canvas course SIS code (with the roster
class number picking the section of a cross-listed course), then the roster term plus a
catalog search result. A Canvas id or class number typed by hand is not enough, but a
course folder name typed into the override field under the workspace path always wins;
use it for training courses and renamed courses.

Every CLI download command takes `--workspace` (default `DEFAULT_OUTPUT_DIR`),
`--course-folder` (for example `ser222_25sc_12345`) and `--overwrite`. Canvas commands
derive the course folder from `--course-id` when `--course-folder` is omitted;
`roster download` derives it from the term and the looked-up section, and needs
`--course-folder` in `--class-number` mode.

Gradescope exports are grouped by the module number in the Gradescope assignment name
(`Module 2: Programming` goes to `gradescope_submissions/m2/`), because the assignment that carries
the rubric and the one Gradescope grades are usually different Canvas assignments in
the same module. The zip is kept and also extracted next to itself. An export whose
module cannot be told is kept in `original/gradescope_submissions/_unmatched/` and still recorded
in the manifest. Autograder zips go to the workspace-level `autograders/` area under
their course (`autograders/ser334/`), not their section, because any section can run
any of the course's autograders. They keep the filename the instructor uploaded
(`SER334Module2Autograder_SEP10b_hotfix1.zip`), which changes with each version, so
versions accumulate side by side. A download that brings an autograder already there
with the same bytes leaves it alone; one with the same name and different bytes is kept
beside it under a name with its module and the download date (see section 5). Each
course's manifest records the autograders its
download brought, with the Gradescope assignment name as the label; their manifest
paths are relative to the workspace root and start with `autograders/`.
