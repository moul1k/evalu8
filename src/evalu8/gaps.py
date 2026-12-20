"""Measure rubric omissions separately from automated grading errors."""

from collections import Counter, defaultdict

from agent_eval.meta import Rubric, bundle_from_cases, validate_submission


def overall_bundle(bundle):
    rubric = Rubric(
        id="evalu8-independent-outcome",
        version="1",
        criteria=[
            {
                "id": "acceptable",
                "question": "Would you accept this result for the user? Explain any material defect.",
                "pass_condition": "The outcome is acceptable given the request and available evidence.",
                "fail_condition": "A material defect would require correction before acceptance.",
            }
        ],
    )
    overall = bundle_from_cases(bundle["cases"], rubric)
    if overall["rubric_hash"] == bundle["rubric_hash"]:
        raise ValueError("separate overall and detailed rubrics required")
    return overall


def _consensus(bundle, reviews):
    people, votes = set(), defaultdict(list)
    for review in reviews:
        validate_submission(review, bundle)
        identity = review.evaluator_id.strip().casefold()
        if review.kind != "human" or not identity or identity in people:
            raise ValueError("unique human reviewers required")
        people.add(identity)
        for j in review.judgments:
            votes[j.case_id, j.criterion_id].append(j.verdict)
    if len(people) < 2:
        raise ValueError("two independent human reviewers required per panel")
    resolved = {
        key: labels[0]
        for key, labels in votes.items()
        if len(labels) >= 2 and len(set(labels)) == 1 and labels[0] in {"pass", "fail"}
    }
    return people, resolved


def analyze_gaps(bundle, overall_reviews, detailed_reviews, judge=None):
    """Only fully rated, unanimous human passes can establish a potential omission."""
    first, holistic = _consensus(overall_bundle(bundle), overall_reviews)
    second, scoped = _consensus(bundle, detailed_reviews)
    if first & second:
        raise ValueError("use separate reviewers for independent and rubric-based review")
    predictions = {}
    if judge is not None:
        validate_submission(judge, bundle)
        if judge.kind != "judge" or judge.metadata.get("split", "test") != "test":
            raise ValueError("expected a test judge submission")
        predictions = {(j.case_id, j.criterion_id): j.verdict for j in judge.judgments}

    counts, issues, grading = Counter(), [], Counter()
    criteria = [r["id"] for r in bundle["rubric"]["criteria"]]
    cases = [c for c in bundle["cases"] if c["split"] == "test"]
    if not cases:
        raise ValueError("no test cases")
    for case in cases:
        cid = case["id"]
        overall = holistic.get((cid, "acceptable"))
        failed, unknown, mismatch = [], [], []
        for criterion in criteria:
            key = cid, criterion
            verdict = scoped.get(key)
            if verdict is None:
                unknown.append(criterion)
                continue
            if verdict == "fail":
                failed.append(criterion)
            if judge is not None:
                predicted = predictions.get(key)
                if predicted not in ("pass", "fail"):
                    flag = "unanswered"
                elif predicted != verdict:
                    flag = "false_acceptance" if verdict == "fail" else "false_rejection"
                else:
                    flag = "agreement"
                grading[flag] += 1
                if flag != "agreement":
                    mismatch.append({"criterion": criterion, "reason": flag})
        if overall is None:
            status = "overall_unresolved"
        elif overall == "fail":
            status = (
                "covered_failure"
                if failed
                else "scope_unresolved"
                if unknown
                else "possible_rubric_gap"
            )
        else:
            status = (
                "possible_overconstraint"
                if failed
                else "pass_scope_unresolved"
                if unknown
                else "aligned_pass"
            )
        counts[status] += 1
        if status != "aligned_pass" or mismatch:
            issues.append(
                {
                    "case_id": cid,
                    "status": status,
                    "failed_criteria": failed,
                    "unresolved_criteria": unknown,
                    "judge_issues": mismatch,
                }
            )

    failures = (
        counts["covered_failure"] + counts["scope_unresolved"] + counts["possible_rubric_gap"]
    )
    covered = counts["covered_failure"]
    return {
        "dataset_hash": bundle["dataset_hash"],
        "rubric_hash": bundle["rubric_hash"],
        "test_cases": len(cases),
        "groups": len({c["group_id"] for c in cases}),
        "overall_failures": failures,
        "counts": dict(counts),
        "observed_failure_coverage": covered / failures if failures else None,
        "max_coverage_if_unresolved_detected": (
            (covered + counts["scope_unresolved"]) / failures if failures else None
        ),
        "judge_vs_resolved_cells": dict(grading) if judge is not None else None,
        "review_queue": issues,
    }
