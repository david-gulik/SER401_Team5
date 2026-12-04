from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import yaml

from GAVEL.infra.yaml.gradescope_metadata import load_gradescope_metadata


@dataclass(frozen=True)
class AnonymizeGradescopeYMLRequest:
    """
    Request object for anonymizing a Gradescope YML
    """

    input_YML: Path
    consented_ids: tuple[int, ...]
    id_map: tuple[tuple[int, int], ...]
    output_YML: Path


@dataclass(frozen=True)
class AnonymizeGradescopeYMLResult:
    """
    Result object containing processed and downselected submissions
    """

    processed_count: int
    downselected_count: int
    output_YML: Path


class AnonymizeGradescopeYMLUseCase:
    """
    Use case for anonymizing Gradescope YML
    """

    def execute(
        self, request: AnonymizeGradescopeYMLRequest
    ) -> AnonymizeGradescopeYMLResult | None:

        # TODO: preserve original yaml formatting
        # class LiteralString(str):
        #     pass
        #
        # def literal_representer(dumper, data):
        #     return dumper.represent_scalar('tag:yaml.org,2002:str', data, style='|')
        #
        # yaml.add_representer(LiteralString, literal_representer)
        log = logging.getLogger("AnonymizeGradescopeYMLUseCase")
        id_map = dict(request.id_map)
        consented = set(request.consented_ids)
        processed_count = 0
        downselected_count = 0
        try:
            data = load_gradescope_metadata(request.input_YML)
        except yaml.YAMLError as e:
            log.error(f"Invalid YAML in {request.input_YML}: {e}")
            return
        except OSError as e:
            log.error(f"Could not open {request.input_YML}: {e}")
            return

        downselected = []

        for key, submission in data.items():
            if not key.startswith("submission_"):
                continue

            submitters = submission.get(":submitters")
            if not isinstance(submitters, list):
                print(f"Warning: {key} has no valid submitters list")
                downselected.append(key)
                downselected_count += 1
                continue

            # Collect SIDs safely
            sids = set()
            unreadable = False
            for s in submitters:
                sid_raw = s.get(":sid")
                if sid_raw is None:
                    print(f"Warning: submitter missing SID in {key}")
                    unreadable = True
                    continue
                try:
                    sid = int(sid_raw)
                except ValueError:
                    print(f"Warning: non-integer SID in {key}: {sid_raw}")
                    unreadable = True
                    continue
                sids.add(sid)

            # A group submission is every member's work, so it is kept only when
            # every member is known and consented, the same rule the submission
            # files follow. Otherwise the whole submission is left out.
            if unreadable or not sids or not sids <= consented or not sids <= id_map.keys():
                downselected.append(key)
                downselected_count += 1
                continue

            filtered_submitters = []
            for s in submitters:
                sid = int(s[":sid"])

                # Rewrite sid, anonymize name/email. The email's local part is
                # the anonymized gradebook SIS Login ID and roster ASURITE, so
                # a submitter can still be matched to their gradebook row.
                s[":sid"] = id_map[sid]
                s[":name"] = f"Anon {id_map[sid]}"
                s[":email"] = f"aanon{id_map[sid]}@asu.edu"

                filtered_submitters.append(s)

            submission[":submitters"] = filtered_submitters
            processed_count += 1

        for key in downselected:
            del data[key]

        with open(request.output_YML, "w", encoding="utf-8") as file:
            yaml.dump(data, file, default_flow_style=False)

        return AnonymizeGradescopeYMLResult(
            processed_count=processed_count,
            downselected_count=downselected_count,
            output_YML=request.output_YML,
        )
