"""Blinded, group-sampled audits of judge approvals against human decisions."""

from collections import Counter, defaultdict
from math import ceil, expm1, log, log1p
from typing import Literal

from agent_eval import EvalCase, Rubric, Submission, bundle_from_cases
from agent_eval.meta import digest, validate_submission
from pydantic import BaseModel, ConfigDict, Field, model_validator

BINARY = {"pass", "fail"}


class JudgeAudit(BaseModel):
    """Private, self-contained audit. Keep the original files away from reviewers."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    version: Literal["1"] = "1"
    cases: list[EvalCase]
    rubric: Rubric
    judges: list[Submission] = Field(min_length=1)
    reviewers: tuple[str, str]
    referee: str
    seed: int
    random_groups: int = Field(gt=0)
    diagnostic_limit: int = Field(ge=0)
    max_bad_pass_rate: float = Field(ge=1e-9, lt=1)
    min_coverage: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def validate_design(self):
        bundle = bundle_from_cases(self.cases, self.rubric)
        if any(c.split != "test" for c in self.cases):
            raise ValueError("use test cases only")
        groups = {c.group_id for c in self.cases}
        if self.random_groups > len(groups):
            raise ValueError("too few groups")
        if len(groups) != len({digest(c.input) for c in self.cases}):
            raise ValueError("combine exact input duplicates under one group")
        identities = [*self.reviewers, self.referee, *(s.evaluator_id for s in self.judges)]
        if any(not x.strip() or x.strip() != x for x in identities) or len(
            {x.casefold() for x in identities}
        ) != len(identities):
            raise ValueError("distinct judge, reviewer and referee IDs required")
        for judge in self.judges:
            validate_submission(judge, bundle)
            if judge.kind != "judge" or judge.metadata.get("split", "test") != "test":
                raise ValueError("expected test judge")
        return self

    @property
    def fingerprint(self):
        return digest(self.model_dump(mode="json"))


def _votes(submission):
    return {(j.case_id, j.criterion_id): j.verdict for j in submission.judgments}


def sample(audit: JudgeAudit):
    """Draw one variant uniformly per group. Never condition the random draw on judges."""
    groups = defaultdict(list)
    for case in audit.cases:
        groups[case.group_id].append(case)

    def rank(stage, key):
        return digest([audit.seed, stage, key])

    ordered = sorted(groups, key=lambda g: rank("group", g))
    draws = [min(groups[g], key=lambda c: rank("variant", c.id)) for g in ordered]
    random = draws[: audit.random_groups]
    judges = [_votes(s) for s in audit.judges]
    priority = []
    for case in draws[audit.random_groups :]:
        cells = [{v.get((case.id, r.id)) for v in judges} for r in audit.rubric.criteria]
        if any(BINARY <= cell for cell in cells):
            priority.append((0, case))
        elif any(cell - BINARY for cell in cells):
            priority.append((1, case))
    priority.sort(key=lambda item: item[0])
    selected = [(c, "random") for c in random]
    selected.extend((c, "diagnostic") for _, c in priority[: audit.diagnostic_limit])
    selected.sort(key=lambda item: rank("display", item[0].id))
    return {f"item-{i:05d}": pair for i, pair in enumerate(selected, 1)}


def review_bundle(audit, selected):
    masked = [
        case.model_copy(update={"id": key, "group_id": key}) for key, (case, _) in selected.items()
    ]
    return bundle_from_cases(masked, audit.rubric)


def _read_votes(bundle, review, reviewer, fingerprint):
    validate_submission(review, bundle)
    if (
        review.kind != "human"
        or review.evaluator_id != reviewer
        or review.metadata.get("study_hash") != fingerprint
    ):
        raise ValueError("review identity or audit mismatch")
    initial = review.metadata.get("initial_critiques")
    if not isinstance(initial, dict) or any(
        not j.rationale.strip()
        or not isinstance(initial.get(j.case_id), str)
        or not initial[j.case_id].strip()
        for j in review.judgments
    ):
        raise ValueError("record observations before applying criteria")
    return _votes(review)


def _metrics(keys, predictions, truth):
    counts = Counter()
    for key in keys:
        pred, label = predictions.get(key), truth.get(key)
        if pred not in BINARY:
            counts["missing" if pred is None else "abstained"] += 1
        if label is None:
            counts["unresolved"] += 1
        elif pred in BINARY:
            counts[("correct_" if label == pred else "wrong_") + pred] += 1
        else:
            counts["unanswered_" + label] += 1
    result = {
        key: counts[key]
        for key in (
            "correct_pass",
            "wrong_pass",
            "correct_fail",
            "wrong_fail",
            "unresolved",
            "abstained",
            "missing",
            "unanswered_pass",
            "unanswered_fail",
        )
    }
    n = len(keys)
    result["total"] = n
    result["coverage"] = (n - counts["missing"] - counts["abstained"]) / n if n else None
    return result


def required_passes(alpha, max_bad_pass_rate):
    return ceil(log(alpha) / log1p(-max_bad_pass_rate))


def _score(random, diagnostic, alpha, audit):
    # Only judge passes are candidates for reduced human review. All else escalates.
    passes = random["correct_pass"] + random["wrong_pass"]
    needed = required_passes(alpha, audit.max_bad_pass_rate)
    upper = None
    if passes and not random["unresolved"] and not random["wrong_pass"]:
        upper = -expm1(log(alpha) / passes)
    reasons = []
    if random["wrong_pass"] or diagnostic["wrong_pass"]:
        reasons.append("wrong_pass")
    if random["unresolved"] or diagnostic["unresolved"]:
        reasons.append("finish_review")
    if random["coverage"] < audit.min_coverage:
        reasons.append("low_coverage")
    if passes < needed:
        reasons.append("too_few_random_passes")
    return {
        "recommendation": "keep_human_review" if reasons else "consider_reduced_pass_review",
        "reasons": reasons,
        "random": random,
        "diagnostic": diagnostic,
        "random_passes_needed_if_zero_errors": needed,
        "bad_pass_upper_if_zero_errors": upper,
    }


def audit_judges(
    audit: JudgeAudit, first: Submission, second: Submission, referee: Submission | None = None
):
    """Return aggregate results, a private action list and an optional referee packet."""
    selected = sample(audit)
    bundle = review_bundle(audit, selected)
    fingerprint = audit.fingerprint
    a, b = [
        _read_votes(bundle, review, name, fingerprint)
        for review, name in zip((first, second), audit.reviewers, strict=True)
    ]
    resolved, pending = {}, {}
    for item in selected:
        for criterion in audit.rubric.criteria:
            key = (item, criterion.id)
            if key not in a or key not in b:
                pending[key] = "missing_vote"
            elif a[key] not in BINARY or b[key] not in BINARY:
                pending[key] = "check_scope_or_evidence"
            elif a[key] != b[key]:
                pending[key] = "dispute"
            else:
                resolved[key] = a[key]

    disputes = {k for k, reason in pending.items() if reason == "dispute"}
    disputed_items = {item for item, _ in disputes}
    packet = (
        review_bundle(audit, {i: v for i, v in selected.items() if i in disputed_items})
        if disputes
        else None
    )
    if referee is not None:
        if not packet:
            raise ValueError("no disputes")
        for key, verdict in _read_votes(packet, referee, audit.referee, fingerprint).items():
            if key not in disputes:
                raise ValueError("referee may only address disputes")
            if verdict in BINARY:
                resolved[key] = verdict
                del pending[key]

    actions = [
        {"item": item, "criterion": criterion, "action": action}
        for (item, criterion), action in pending.items()
    ]
    alpha = 0.05 / (len(audit.judges) * len(audit.rubric.criteria))
    scores = {}
    panel = {}
    sources = {j.evaluator_id: _votes(j) for j in audit.judges}
    for rule in audit.rubric.criteria:
        panel[rule.id] = {}
        for lane in ("random", "diagnostic"):
            counts = Counter()
            for item, (case, group) in selected.items():
                if group != lane:
                    continue
                key = (item, rule.id)
                if key in disputes:
                    counts["disputed"] += 1
                elif key in resolved:
                    counts["agreed"] += 1
                else:
                    counts["incomplete_or_nonbinary"] += 1
                if (
                    len(sources) > 1
                    and resolved.get(key) == "fail"
                    and all(v.get((case.id, rule.id)) == "pass" for v in sources.values())
                ):
                    counts["all_judges_wrongly_passed"] += 1
            panel[rule.id][lane] = {
                k: counts[k]
                for k in (
                    "agreed",
                    "disputed",
                    "incomplete_or_nonbinary",
                    "all_judges_wrongly_passed",
                )
            }
    for judge in audit.judges:
        source = sources[judge.evaluator_id]
        results = scores[judge.evaluator_id] = {}
        for rule in audit.rubric.criteria:
            lanes = {"random": [], "diagnostic": []}
            predictions = {}
            for item, (case, lane) in selected.items():
                key = (item, rule.id)
                lanes[lane].append(key)
                pred = predictions[key] = source.get((case.id, rule.id))
                if key in resolved and pred != resolved[key]:
                    actions.append(
                        {
                            "item": item,
                            "criterion": rule.id,
                            "judge": judge.evaluator_id,
                            "action": "wrong_" + pred if pred in BINARY else "unanswered",
                        }
                    )
            results[rule.id] = _score(
                _metrics(lanes["random"], predictions, resolved),
                _metrics(lanes["diagnostic"], predictions, resolved),
                alpha,
                audit,
            )
    report = {
        "audit_hash": fingerprint,
        "review_hashes": [digest(s.model_dump(mode="json")) for s in (first, second, referee) if s],
        "family_alpha": 0.05,
        "per_check_alpha": alpha,
        "min_coverage": audit.min_coverage,
        "max_bad_pass_rate": audit.max_bad_pass_rate,
        "sampled_groups": len(selected),
        "initial_disputes": len(disputes),
        "adjudicated": len(disputes.intersection(resolved)),
        "unresolved": len(pending),
        "panel": panel,
        "judges": scores,
    }
    return report, actions, packet
