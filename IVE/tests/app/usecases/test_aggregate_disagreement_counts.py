from __future__ import annotations

from GAVEL.app.dtos.disagreement_category import DisagreementCategory
from GAVEL.app.usecases.aggregate_disagreement_counts import (
    CriterionScorePair,
    HeatMapCell,
    aggregate_disagreement_counts,
)


def test_empty_input_produces_no_cells() -> None:
    assert aggregate_disagreement_counts([]) == ()


def test_one_pair_produces_one_cell_with_count_one() -> None:
    pair = CriterionScorePair("main menu", human_points=1.0, proxy_points=2.0)

    cells = aggregate_disagreement_counts([pair])

    assert cells == (HeatMapCell("main menu", DisagreementCategory.STRICTER, 1, (pair,)),)


def test_multiple_students_in_the_same_cell_are_counted_together() -> None:
    stricter_a = CriterionScorePair("main menu", human_points=1.0, proxy_points=2.0)
    stricter_b = CriterionScorePair("main menu", human_points=0.0, proxy_points=1.0)
    exact = CriterionScorePair("main menu", human_points=2.0, proxy_points=2.0)

    cells = aggregate_disagreement_counts([stricter_a, stricter_b, exact])

    assert cells == (
        HeatMapCell("main menu", DisagreementCategory.STRICTER, 2, (stricter_a, stricter_b)),
        HeatMapCell("main menu", DisagreementCategory.EXACT, 1, (exact,)),
    )


def test_a_cell_carries_the_students_who_contributed_to_it() -> None:
    pair = CriterionScorePair(
        "main menu", human_points=1.0, proxy_points=2.0, student_identifier="student_042"
    )

    [cell] = aggregate_disagreement_counts([pair])

    assert cell.students == (pair,)


def test_criteria_appear_in_first_seen_order() -> None:
    pairs = [
        CriterionScorePair("memory leaks", human_points=1.0, proxy_points=1.0),
        CriterionScorePair("main menu", human_points=1.0, proxy_points=1.0),
    ]

    cells = aggregate_disagreement_counts(pairs)

    assert [cell.criterion for cell in cells] == ["memory leaks", "main menu"]


def test_cells_with_no_students_are_left_out() -> None:
    pair = CriterionScorePair("main menu", human_points=1.0, proxy_points=1.0)

    cells = aggregate_disagreement_counts([pair])

    assert cells == (HeatMapCell("main menu", DisagreementCategory.EXACT, 1, (pair,)),)
