"""Calibrate a judge first, then run a paired instruction experiment."""

import json
import tempfile
from pathlib import Path

from agent_eval.audit import Contract, audit
from agent_eval.demo import write_json
from agent_eval.meta import Rubric, bundle_from_cases, digest
from agent_eval.runner import run
from agent_eval.schemas import StrictModel
from agent_eval.skill_loop import Control, Plan, experiment
from agent_eval.skill_patch import Proposal, read_target, revised, section, sha
from pydantic import Field, model_validator

from .cross_grade import cross_grade as replay
from .dataset import _normalized
from .snapshots import verify_dataset


class FeedbackPlan(Plan):
    """Only discovery rows may be disclosed to the rubric editor."""

    discovery: list[Control] = Field(min_length=2)

    @model_validator(mode="after")
    def independent_controls(self):
        if not {"pass", "fail"} <= {c.expected for c in self.discovery}:
            raise ValueError("discovery requires both a pass and a fail")
        if any(c.case.split != "discovery" for c in self.discovery):
            raise ValueError("invalid discovery split")
        seen = [c.case for c in self.discovery]
        reserved = [c.case for c in self.controls]
        # The kit stores both kinds of controls in the discovery split.
        if {c.group_id for c in seen} & {c.group_id for c in reserved} or {
            digest(c.input) for c in seen
        } & {digest(c.input) for c in reserved}:
            raise ValueError("reserved controls overlap discovery")
        bundle_from_cases(seen + reserved + [t.case(None) for t in self.tasks], self.rubric)
        return self


class Revision(StrictModel):
    hypothesis: str = Field(min_length=1, max_length=1000)
    rubric: Rubric


def _audit(rows, rubric, judge, folder, name, config):
    bundle = bundle_from_cases([r.case for r in rows], rubric)
    sub = run(
        bundle,
        judge,
        "feedback-judge",
        split="discovery",
        configuration=config,
        max_calls=len(rows),
    )
    write_json(folder / f"{name}-submission.json", sub.model_dump(mode="json"))
    contracts = [
        Contract(
            case_id=r.case.id,
            criterion_id=rubric.criteria[0].id,
            expected=r.expected,
            defect="control",
        )
        for r in rows
    ]
    report = audit(bundle, sub, contracts)
    write_json(folder / f"{name}.json", report)
    if sub.metadata["errors"] or report["missing"]:
        raise ValueError("incomplete control judgments")
    return report


def _summary(report):
    return {
        key: report[key]
        for key in ("cells", "match_rate", "false_acceptances", "false_rejections", "missing")
    }


def _check_revision(old, new):
    if (
        new.id != old.id
        or not new.version.strip()
        or new.version == old.version
        or len(new.criteria) != 1
        or new.criteria[0].id != old.criteria[0].id
        or new.criteria == old.criteria
    ):
        raise ValueError("revision must change one criterion in place and bump the version")
    for value in new.criteria[0].model_dump().values():
        if not value.strip() or "<!--" in value:
            raise ValueError("invalid criterion text")


def _history(rows, families):
    keys = {digest({key: getattr(row, key)}) for row in rows for key in ("input", "group_id")}
    keys.update(digest({"normalized": _normalized(row.input)}) for row in rows)
    keys.update(digest({"family": families[row.id]}) for row in rows if row.id in families)
    return keys


def _lineage(plan, snapshot):
    members = {m.id: m for m in snapshot.members} if snapshot else {}
    families, roles = {}, {}
    parts = {
        "editor": [c.case for c in plan.discovery],
        "reserved": [c.case for c in plan.controls],
        "development": [t for t in plan.tasks if t.split == "development"],
        "test": [t for t in plan.tasks if t.split == "test"],
    }
    for role, rows in parts.items():
        for row in rows:
            if snapshot:
                m = members.get(row.id)
                if (
                    not m
                    or row.group_id != m.group_id
                    or digest(row.input) != m.input_hash
                    or row.split != m.split
                ):
                    raise ValueError("feedback task does not match the frozen dataset")
                if role in ("reserved", "test") and m.previously_seen:
                    raise ValueError("supply fresh controls and test families")
                families[row.id] = m.family
            for key in _history([row], families):
                if roles.setdefault(key, role) != role:
                    raise ValueError("an incident family crosses feedback roles")
    return families


def _resume(folder, plan, families):
    manifest = json.loads((folder / "manifest.json").read_bytes())
    name = manifest["skill"]
    if Path(name).name != name:
        raise ValueError("invalid skill name")
    target = folder / name
    rubric = Rubric.model_validate_json((folder / "rubric.json").read_bytes())
    if (
        sha(read_target(target)) != manifest["skill_sha256"]
        or digest(rubric.model_dump()) != manifest["rubric_hash"]
        or rubric.id != plan.rubric.id
        or [c.id for c in rubric.criteria] != [c.id for c in plan.rubric.criteria]
    ):
        raise ValueError("pair is inconsistent with its manifest or task")
    previous = set(manifest["seen"])
    held_out = [c.case for c in plan.controls] + [t for t in plan.tasks if t.split == "test"]
    if manifest.get("dataset_hash") and not families:
        raise ValueError("supply a dataset for this versioned feedback chain")
    if previous & _history(held_out, families):
        raise ValueError("supply fresh reserved controls and test groups for the next cycle")
    plan.rubric = rubric
    return target, previous


def cycle(
    plan: FeedbackPlan,
    target: Path,
    output: Path,
    *,
    agent,
    judge,
    revise,
    coach,
    configuration: dict,
    trials: int = 1,
    max_calls: int = 100,
    snapshot: Path | None = None,
    expected_hash: str | None = None,
    cross_grade: bool = False,
) -> dict:
    """Use trusted callables. Nothing in a task or a proposal selects an executable or path."""
    plan = FeedbackPlan.model_validate(plan.model_dump())
    target = Path(target)
    if expected_hash is not None and snapshot is None:
        raise ValueError("a pinned digest requires a dataset")
    version = verify_dataset(snapshot, expected_hash) if snapshot else None
    families = _lineage(plan, version)
    history = set()
    if target.is_dir():
        target, history = _resume(target, plan, families)
    history.update(
        _history([c.case for c in plan.discovery + plan.controls] + plan.tasks, families)
    )
    original = read_target(target)
    section(original)
    n, k = len(plan.discovery), len(plan.controls)
    limit = 2 * (n + k) + (6 if cross_grade else 4) * len(plan.tasks) * trials + 2
    if not 1 <= trials <= 10 or limit > max_calls:
        raise ValueError("invalid trials or insufficient max_calls for worst case")
    output.mkdir(parents=True, exist_ok=False)
    old = plan.rubric
    info = {
        "decision": "blocked",
        "reason": "incomplete",
        "calls": 0,
        "call_limit": limit,
        "plan_hash": digest(plan.model_dump()),
        "dataset_hash": version.fingerprint if version else None,
        "cross_grade_requested": cross_grade,
        "config_hash": digest(configuration),
        "original_hash": sha(original),
        "rubric_before": digest(old.model_dump()),
        "rubric_changed": False,
        "target_name": target.name,
        "trials": trials,
        "seen": sorted(history),
    }
    write_json(output / "original-rubric.json", old.model_dump())

    def evaluate():
        config = configuration["judge"]
        info["calls"] += n
        first = _audit(plan.discovery, old, judge, output, "discovery-before", config)
        info["discovery_before"] = _summary(first)
        frozen = old
        if first["match_rate"] < 1:
            info["calls"] += 1
            # Do not include reserved control verdicts, task data or the plan.
            request = {
                "rubric": old.model_dump(),
                "results": first["rows"],
                "cases": [c.case.model_dump() for c in plan.discovery],
            }
            candidate = Revision.model_validate(revise(request))
            frozen = candidate.rubric.model_copy(deep=True)
            _check_revision(old, frozen)
            write_json(output / "revision.json", candidate.model_dump())
            info["calls"] += n
            second = _audit(plan.discovery, frozen, judge, output, "discovery-after", config)
            info["discovery_after"] = _summary(second)
            if second["match_rate"] != 1:
                info["reason"] = "revised rubric missed a discovery control"
                return
            info["rubric_changed"] = True
        # Compare on fresh controls only after the revision is sealed. The kit
        # runs the candidate control check before invoking either agent.
        info["rubric_frozen"] = digest(frozen.model_dump())
        write_json(output / "frozen-rubric.json", frozen.model_dump())
        if info["rubric_changed"]:
            info["calls"] += k
            reserved = _audit(plan.controls, old, judge, output, "reserved-before", config)
            info["reserved_before"] = _summary(reserved)
        if read_target(target) != original:
            raise ValueError("instructions changed during calibration")

        def propose(feedback):
            suggestion = Proposal.model_validate(coach(feedback))
            criterion = frozen.criteria[0]
            # Copy only the public objective and pass rule. Keep labels and failure
            # examples out of the template. Review free text from trusted coaches.
            instructions = (
                f"### Objective\n{criterion.question}\n\n"
                f"### Acceptance rule\n{criterion.pass_condition}\n\n"
                f"### Procedure\n{suggestion.instructions.strip()}"
            )
            return Proposal(hypothesis=suggestion.hypothesis, instructions=instructions)

        skill = experiment(
            Plan(rubric=frozen, controls=plan.controls, tasks=plan.tasks),
            target,
            output / "skill",
            agent=agent,
            judge=judge,
            proposer=propose,
            configuration=configuration,
            trials=trials,
            max_calls=max_calls - info["calls"],
        )
        info["calls"] += skill["calls"]
        info.update(
            decision=skill["decision"],
            reason=skill["reason"],
            splits=skill["splits"],
            reserved_frozen=skill.get("audit"),
            candidate_hash=skill.get("candidate_sha256"),
        )
        if skill["baseline_sha256"] != info["original_hash"]:
            info.update(decision="blocked", reason="baseline changed")
        if cross_grade and info["decision"] == "review":
            if info["rubric_changed"]:
                info["cross_grade"] = replay(output / "skill", plan, frozen, judge, config, info)
            else:
                info["cross_grade"] = {"skipped": "identical rubric"}

    try:
        evaluate()
    except Exception as exc:
        info.update(
            decision="blocked", reason=f"calibration or adapter error: {type(exc).__name__}"
        )
    write_json(output / "result.json", info)
    return info


def export_pair(run_dir: Path, destination: Path) -> None:
    """Publish an explicitly reviewed pair to a new local directory, never over live files."""
    result = json.loads((run_dir / "result.json").read_bytes())
    skill = run_dir / "skill"
    decision = json.loads((skill / "decision.json").read_bytes())
    if result["decision"] != "review" or decision["decision"] != "review":
        raise ValueError("run has no eligible pair")
    name = result["target_name"]
    if Path(name).name != name or Path(name).suffix.lower() != ".md":
        raise ValueError("invalid target name")
    baseline = (skill / "baseline.md").read_bytes()
    candidate = (skill / "candidate.md").read_bytes()
    proposal = Proposal.model_validate_json((skill / "proposal.json").read_bytes())
    rubric = Rubric.model_validate_json((run_dir / "frozen-rubric.json").read_bytes())
    if not (
        sha(baseline) == result["original_hash"] == decision["baseline_sha256"]
        and sha(candidate) == result["candidate_hash"] == decision["candidate_sha256"]
        and revised(baseline, proposal) == candidate
        and digest(rubric.model_dump()) == result["rubric_frozen"]
    ):
        raise ValueError("candidate or rubric changed")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / "pair"
        stage.mkdir()
        (stage / name).write_bytes(candidate)
        write_json(stage / "rubric.json", rubric.model_dump())
        write_json(
            stage / "manifest.json",
            {
                "skill": name,
                "skill_sha256": sha(candidate),
                "rubric_hash": result["rubric_frozen"],
                "plan_hash": result["plan_hash"],
                "dataset_hash": result.get("dataset_hash"),
                "configuration_hash": result["config_hash"],
                "seen": result["seen"],
            },
        )
        stage.rename(destination)
