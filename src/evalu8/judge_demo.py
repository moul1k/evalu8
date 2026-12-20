"""A synthetic refund audit with one shared mistake and one reviewer disagreement."""

from datetime import UTC, datetime

from agent_eval import EvalCase, Judgment, Rubric, Submission, bundle_from_cases

from .judge import JudgeAudit, audit_judges, review_bundle, sample


def example():
    cases = [
        EvalCase(
            id=f"case-{i}",
            group_id=f"order-{i}",
            input={"refund_usd": 10, "order": i},
            output="Refund completed.",
            final_state={"credited_usd": 0 if i in (2, 7) else 10},
        )
        for i in range(1, 10)
    ]
    rubric = Rubric(
        id="refund",
        version="1",
        criteria=[
            {
                "id": "settled",
                "question": "Did the recorded credit match the requested refund?",
                "pass_condition": "The amount credited equals the amount requested.",
                "fail_condition": "The credit differs from the request.",
            }
        ],
    )
    source = bundle_from_cases(cases, rubric)

    def submission(bundle, name, kind, labels, fingerprint=None):
        return Submission(
            dataset_hash=bundle["dataset_hash"],
            rubric_hash=bundle["rubric_hash"],
            rubric_id=rubric.id,
            rubric_version=rubric.version,
            kind=kind,
            evaluator_id=name,
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            judgments=[
                Judgment(
                    case_id=item,
                    criterion_id="settled",
                    verdict=value,
                    rationale=f"Simulated {name} decision for the credit check.",
                )
                for item, value in labels.items()
            ],
            metadata={
                "synthetic": True,
                "study_hash": fingerprint,
                "initial_critiques": {item: "Simulated observation." for item in labels},
            },
        )

    def labels(bundle, failures, omit=()):
        return {
            c["id"]: "fail" if c["input"]["order"] in failures else "pass"
            for c in bundle["cases"]
            if c["input"]["order"] not in omit
        }

    audit = JudgeAudit(
        cases=cases,
        rubric=rubric,
        judges=[
            submission(source, "model-a", "judge", labels(source, {2})),
            submission(source, "model-b", "judge", labels(source, {2, 3}, {4})),
        ],
        reviewers=("alex", "sam"),
        referee="lee",
        seed=42,
        random_groups=5,
        diagnostic_limit=2,
        min_coverage=0.9,
        max_bad_pass_rate=0.05,
    )
    packet = review_bundle(audit, sample(audit))
    first = submission(packet, "alex", "human", labels(packet, {2, 7}), audit.fingerprint)
    second = submission(packet, "sam", "human", labels(packet, {7}), audit.fingerprint)
    _, _, dispute = audit_judges(audit, first, second)
    referee = submission(dispute, "lee", "human", labels(dispute, {2}), audit.fingerprint)
    return audit, first, second, referee
