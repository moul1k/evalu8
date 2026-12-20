"""Stable, incident-aware partitions shared by case exports and release policies."""

from collections import Counter, defaultdict
from typing import Annotated, Literal

from agent_eval.meta import digest
from agent_eval.schemas import StrictModel
from pydantic import Field, model_validator

from .release import Name

Split = Literal["discovery", "development", "test"]
SPLITS = ("discovery", "development", "test")
Hash = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Percent = Annotated[int, Field(strict=True, ge=0, le=100)]


class DatasetError(ValueError):
    """Messages contain only trusted diagnostics and opaque identifiers."""


class Allocation(StrictModel):
    seed: int = Field(default=0, strict=True)
    test_percent: Percent = 100
    discovery_percent: Percent = 0

    @model_validator(mode="after")
    def valid(self):
        if self.test_percent + self.discovery_percent > 100:
            raise DatasetError("Test and discovery percentages cannot exceed 100 together.")
        return self

    def assign(self, family: str) -> Split:
        rank = int(digest([self.seed, family])[:16], 16) * 100 // (1 << 64)
        if rank < self.test_percent:
            return "test"
        if rank < self.test_percent + self.discovery_percent:
            return "discovery"
        return "development"


class Origin(StrictModel):
    id: Name
    source_id: Name
    split: Split | None = None
    tags: list[Name] = Field(default_factory=list)


class Identity(StrictModel):
    family: Hash
    split: Split


class Member(Identity):
    id: Name
    source_id: Name
    group_id: Name
    tags: list[Name]
    input_hash: Hash
    record_hash: Hash
    previously_seen: bool


class Manifest(StrictModel):
    schema_version: Literal["1"] = "1"
    kind: Literal["policy", "cases"]
    parent: Hash | None
    allocation: Allocation
    members: list[Member] = Field(min_length=1)
    history: dict[Hash, Identity]
    files: dict[Split, Hash]
    warnings: list[dict[str, list[Name]]]

    @property
    def fingerprint(self):
        return digest(self.model_dump(mode="json"))

    def summary(self):
        counts = {}
        for split in SPLITS:
            rows = [m for m in self.members if m.split == split]
            counts[split] = {
                "cases": len(rows),
                "families": len({m.family for m in rows}),
                "seen_cases": sum(m.previously_seen for m in rows),
                "tags": dict(sorted(Counter(tag for m in rows for tag in m.tags).items())),
            }
        return {
            "dataset_hash": self.fingerprint,
            "kind": self.kind,
            "parent": self.parent,
            "splits": counts,
            "warnings": self.warnings,
        }


def _keys(row, source):
    return [
        digest([label, value])
        for label, value in (
            ("source", source),
            ("group", row.group_id),
            ("case", row.id),
            ("input", row.input),
            ("normalized", _normalized(row.input)),
        )
    ]


class _Families:
    """Union connected identifiers, including prior aliases of removed records."""

    def __init__(self):
        self.roots = {}

    def find(self, key):
        self.roots.setdefault(key, key)
        while self.roots[key] != key:
            self.roots[key] = self.roots[self.roots[key]]
            key = self.roots[key]
        return key

    def join(self, keys):
        roots = {self.find(k) for k in keys}
        root = min(roots)
        for k in roots:
            self.roots[k] = root


def _normalized(value):
    if isinstance(value, str):
        return " ".join(value.casefold().split())
    if isinstance(value, list):
        return [_normalized(v) for v in value]
    if isinstance(value, dict):
        return {k: _normalized(v) for k, v in value.items()}
    return value


def partition(
    rows,
    origins: list[Origin] | None,
    allocation: Allocation,
    previous: Manifest | None = None,
    *,
    fresh_test: bool = False,
):
    """Return members, cumulative identity bindings and review warnings. Never split a family."""
    if not rows or len({r.id for r in rows}) != len(rows):
        raise DatasetError("Supply at least one case with a unique ID per row.")
    if origins is None:
        origins = [Origin(id=r.id, source_id=r.group_id) for r in rows]
    by_id = {o.id: o for o in origins}
    if len(by_id) != len(origins) or set(by_id) != {r.id for r in rows}:
        raise DatasetError("Lineage must contain exactly one entry for every case ID.")
    if fresh_test and previous is None:
        raise DatasetError("A fresh-test check needs a previous dataset.")
    known = previous.history if previous else {}
    linked = _Families()
    for key, binding in known.items():
        linked.join([key, binding.family])
    rows = sorted(rows, key=lambda r: r.id)
    groups, ids = {}, {}
    similar = defaultdict(list)
    for row in rows:
        if groups.setdefault(row.group_id, digest(row.input)) != digest(row.input):
            raise DatasetError(
                "Use different group IDs for different inputs and link them by source_id."
            )
        ids[row.id] = _keys(row, by_id[row.id].source_id)
        linked.join(ids[row.id])
        similar[digest(_normalized(row.input))].append(row)

    inherited, assigned = defaultdict(set), defaultdict(set)
    for key, binding in known.items():
        root = linked.find(key)
        inherited[root].add(binding.family)
        assigned[root].add(binding.split)
    for row in rows:
        root = linked.find(ids[row.id][0])
        for split in (by_id[row.id].split, getattr(row, "split", None)):
            if split is not None:
                assigned[root].add(split)
    if any(len(splits) > 1 for splits in assigned.values()):
        raise DatasetError(
            "Split conflict. Linked cases, inputs, groups and prior sources must stay together."
        )

    # Prefer an existing family ID. For new families, use a source key so renaming
    # an example or reordering input lines cannot affect source-based assignment.
    sources = defaultdict(set)
    for keys in ids.values():
        sources[linked.find(keys[0])].add(keys[0])
    bindings = {}
    for root in set(inherited) | set(sources):
        family = min(inherited[root] or sources[root])
        split = next(iter(assigned[root]), allocation.assign(family))
        bindings[root] = Identity(family=family, split=split)
    history = {k: bindings[linked.find(k)] for k in linked.roots}
    members = []
    for row in rows:
        origin = by_id[row.id]
        root = linked.find(ids[row.id][0])
        binding = bindings[root]
        seen = bool(inherited[root])
        if fresh_test and binding.split == "test" and seen:
            raise DatasetError(
                "Test includes an identity used in an earlier version. Use a new source and input."
            )
        data = row.model_dump(mode="json")
        data.pop("split", None)
        members.append(
            Member(
                **binding.model_dump(),
                id=row.id,
                group_id=row.group_id,
                source_id=origin.source_id,
                tags=sorted(set(origin.tags)),
                input_hash=digest(row.input),
                record_hash=digest(data),
                previously_seen=seen,
            )
        )
    if fresh_test and not any(m.split == "test" for m in members):
        raise DatasetError("A fresh-test check needs at least one test case.")
    warnings = []
    for matches in similar.values():
        if len({by_id[r.id].source_id for r in matches}) > 1:
            reason = (
                "shared_input" if len({digest(r.input) for r in matches}) == 1 else "similar_text"
            )
            warnings.append({reason: [r.id for r in matches]})
    return members, history, warnings


def compare_versions(left: Manifest, right: Manifest):
    a, b = ({m.id: m for m in version.members} for version in (left, right))
    return {
        "from": left.fingerprint,
        "to": right.fingerprint,
        "direct_child": right.parent == left.fingerprint,
        "allocation_changed": left.allocation != right.allocation,
        "changed_splits": [s for s in SPLITS if left.files.get(s) != right.files.get(s)],
        "added": sorted(b.keys() - a.keys()),
        "removed": sorted(a.keys() - b.keys()),
        "changed": {
            key: [
                field
                for field in (
                    "input_hash",
                    "record_hash",
                    "group_id",
                    "source_id",
                    "tags",
                    "split",
                    "family",
                )
                if getattr(a[key], field) != getattr(b[key], field)
            ]
            for key in sorted(a.keys() & b.keys())
            if a[key].model_dump(exclude={"previously_seen"})
            != b[key].model_dump(exclude={"previously_seen"})
        },
    }
