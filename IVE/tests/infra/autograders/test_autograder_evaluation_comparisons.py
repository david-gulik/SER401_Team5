import json
from pathlib import Path
from unittest.mock import Mock, patch

from GAVEL.infra.autograders.autograder_evaluation_comparisons import (
    load_proxy_submission_results,
    load_submission_results,
)


def test_load_submission_results(tmp_path: Path):
    data = {
        "tests": [
            {
                "number": "1.1",
                "score": 5,
            },
            {
                "number": "1.2",
                "score": 8,
            },
        ]
    }

    file = tmp_path / "submission_12345.json"

    file.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    results = load_submission_results(tmp_path)

    assert results == {
        "12345": {
            "1.1": 5,
            "1.2": 8,
            "total": 13.0,
        }
    }

    def test_load_submission_results_multiple(tmp_path: Path):
        for sid, score in [
            ("111", 5),
            ("222", 8),
        ]:
            path = tmp_path / f"submission_{sid}.json"

            path.write_text(
                json.dumps(
                    {
                        "tests": [
                            {
                                "number": "1.1",
                                "score": score,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

        results = load_submission_results(tmp_path)

        assert len(results) == 2
        assert results["111"]["total"] == 5
        assert results["222"]["total"] == 8


@patch("GAVEL.infra.autograders.autograder_evaluation_comparisons.compute_proxy_grade")
def test_load_proxy_submission_results(
    mock_proxy,
    tmp_path,
):
    mock_proxy.return_value.criterion_scores = (
        2.0,
        3.0,
    )

    mock_proxy.return_value.total_score = 5.0

    file = tmp_path / "submission_12345.json"

    file.write_text(
        '{"tests":[]}',
        encoding="utf-8",
    )

    mapping = Mock()

    mapping.criteria = [
        Mock(name="crit1"),
        Mock(name="crit2"),
    ]

    results = load_proxy_submission_results(
        tmp_path,
        mapping,
    )

    assert "12345" in results
