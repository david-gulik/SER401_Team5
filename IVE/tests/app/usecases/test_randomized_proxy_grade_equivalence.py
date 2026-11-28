"""An independent second reference scoring function that runs alongside
compute_proxy_grade against 20,000 random pass/fail patterns per
mapping. Prevents a shared bug in the production tier logic from failing to be caught by
unit tests that exercise the same code path twice."""

from __future__ import annotations

import random
from datetime import UTC, datetime

from GAVEL.app.dtos.gradescope import (
    GradescopeSubmission,
    GradescopeSubmitter,
    GradescopeTestScore,
)
from GAVEL.app.dtos.proxy_grade_mapping import Criterion, ProxyGradeMapping
from GAVEL.app.usecases.proxy_grade.compute_proxy_grade import compute_proxy_grade
from GAVEL.app.usecases.proxy_grade.mappings.ser334_m2 import SER334_M2
from GAVEL.app.usecases.proxy_grade.mappings.ser334_m3 import SER334_M3
from GAVEL.app.usecases.proxy_grade.mappings.ser334_m9 import SER334_M9

_SEED = 20261128
_PATTERNS_PER_MAPPING = 20000


def _reference_criterion_score(criterion: Criterion, passed: dict[str, bool]) -> float:
    """Scores one criterion from its related Tier data where the first tier whose
    required tests have all passed. Otherwise, 0.0 is returned."""
    for tier in criterion.tiers:
        missing_required = [name for name in tier.all_of if not passed.get(name, False)]
        if missing_required:
            continue
        if tier.any_of:
            passing_any_of = [name for name in tier.any_of if passed.get(name, False)]
            if len(passing_any_of) < tier.at_least:
                continue
        return tier.points
    return 0.0


def _reference_scores(mapping: ProxyGradeMapping, passed: dict[str, bool]) -> tuple[float, ...]:
    return tuple(_reference_criterion_score(criterion, passed) for criterion in mapping.criteria)


def _submission_for(pattern: dict[str, bool]) -> GradescopeSubmission:
    return GradescopeSubmission(
        submission_key="pattern",
        submitter=GradescopeSubmitter(sid="1", email="student@asu.edu", name="Student"),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        tests=[
            GradescopeTestScore(name=name, score=1.0 if passed_ else 0.0, max_score=1.0)
            for name, passed_ in pattern.items()
        ],
    )


def _random_pattern(test_names: tuple[str, ...], rng: random.Random) -> dict[str, bool]:
    return {name: rng.random() < 0.5 for name in test_names}


def _check_mapping_against_reference(mapping: ProxyGradeMapping) -> None:
    """Runs every random pattern through both implementations."""
    test_names = mapping.test_names()
    rng = random.Random(_SEED)

    for _ in range(_PATTERNS_PER_MAPPING):
        pattern = _random_pattern(test_names, rng)
        submission = _submission_for(pattern)
        result = compute_proxy_grade(submission, mapping)
        expected = _reference_scores(mapping, pattern)
        assert result.criterion_scores == expected, (
            f"{mapping.name} disagreement for pattern {pattern}: "
            f"compute_proxy_grade={result.criterion_scores}, reference={expected}"
        )


class TestRandomizedProxyGradeEquivalence:
    def test_ser334_m2_matches_the_reference_implementation(self):
        _check_mapping_against_reference(SER334_M2)

    def test_ser334_m3_matches_the_reference_implementation(self):
        _check_mapping_against_reference(SER334_M3)

    def test_ser334_m9_matches_the_reference_implementation(self):
        _check_mapping_against_reference(SER334_M9)
