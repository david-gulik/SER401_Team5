from datetime import datetime

from GAVEL.app.dtos.gradescope import GradescopeSubmission, GradescopeSubmitter, GradescopeTestScore
from GAVEL.app.dtos.proxy_grade_mapping import ProxyGradeMapping
from GAVEL.app.dtos.proxy_grade_result import ProxyGradeResult
from GAVEL.app.usecases.proxy_grade.compute_proxy_grade import compute_proxy_grade


def compute_proxy_grade_from_evaluation(
    evaluation: dict,
    mapping: ProxyGradeMapping,
) -> ProxyGradeResult:
    tests = [
        GradescopeTestScore(
            name=test["name"],
            score=float(test["score"]),
            max_score=float(test["max_score"]),
            output=test.get("output"),
            number=test.get("number"),
        )
        for test in evaluation["tests"]
    ]
    gs = GradescopeSubmitter("1", "2", "3")
    submission = GradescopeSubmission(
        tests=tests, submitter=gs, created_at=datetime.now(), submission_key="1"
    )

    return compute_proxy_grade(submission, mapping)


def evaluation_to_proxy_record(
    evaluation: dict,
    mapping: ProxyGradeMapping,
) -> dict:
    result = compute_proxy_grade_from_evaluation(
        evaluation,
        mapping,
    )

    return {
        "proxy_total": result.total_score,
        **{
            criterion.name: score
            for criterion, score in zip(
                mapping.criteria,
                result.criterion_scores,
                strict=True,
            )
        },
    }
