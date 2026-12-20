"""Build portable datasets. A manifest is published only after its split files."""

import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

from agent_eval import EvalCase
from agent_eval.meta import digest

from .dataset import SPLITS, Allocation, DatasetError, Manifest, Origin, Split, partition
from .release import Name, Policy
from .storage import read, read_lines, save


class CaseInput(EvalCase):
    id: Name
    group_id: Name
    split: Split | None = None


def _file_digest(path):
    with path.open("rb") as stream:
        h = sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
        return h.hexdigest()


def _write_cases(path, rows):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(
                json.dumps(
                    row.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, allow_nan=False
                )
                + "\n"
            )


def build_dataset(
    source: Path,
    output: Path,
    *,
    lineage: Path | None = None,
    allocation: Allocation | None = None,
    previous: Path | None = None,
    fresh_test: bool = False,
    previous_hash: str | None = None,
) -> Manifest:
    """Accept an existing release policy or canonical EvalCase JSONL. Never modify the source."""
    source, output = Path(source), Path(output)
    policy = None
    if source.suffix.lower() == ".jsonl":
        rows = list(read_lines(source, CaseInput))
        kind = "cases"
    else:
        policy = read(source, Policy)
        rows = policy.cases
        kind = "policy"
    if previous_hash is not None and not previous:
        raise DatasetError("Specify the previous snapshot to check its digest.")
    parent = verify_dataset(previous, previous_hash) if previous else None
    origins = list(read_lines(Path(lineage), Origin)) if lineage else None
    rule = allocation or (parent.allocation if parent else Allocation())
    members, history, warnings = partition(rows, origins, rule, parent, fresh_test=fresh_test)
    index = {row.id: row for row in rows}
    output.mkdir(parents=True, exist_ok=False)
    files = {}
    for split in SPLITS:
        part = [index[m.id] for m in members if m.split == split]
        if not part:
            continue
        if policy:
            path = output / f"{split}.json"
            save(path, policy.model_copy(update={"cases": part}).model_dump(mode="json"))
        else:
            path = output / f"{split}.jsonl"
            _write_cases(path, [row.model_copy(update={"split": split}) for row in part])
        files[split] = _file_digest(path)
    manifest = Manifest(
        kind=kind,
        allocation=rule,
        parent=parent.fingerprint if parent else None,
        members=members,
        history=history,
        files=files,
        warnings=warnings,
    )
    with (output / "dataset.sha256").open("x", encoding="ascii", newline="\n") as pin:
        pin.write(manifest.fingerprint + "\n")
    save(output / "manifest.json", manifest.model_dump(mode="json"))
    return manifest


def verify_dataset(root: Path, expected_hash: str | None = None) -> Manifest:
    """Use a separately pinned digest when the snapshot itself is not trusted."""
    root = Path(root)
    manifest = read(root / "manifest.json", Manifest)
    if (root / "dataset.sha256").read_text(encoding="ascii").strip() != manifest.fingerprint:
        raise DatasetError("The local dataset digest does not match its manifest.")
    if expected_hash is not None and manifest.fingerprint != expected_hash:
        raise DatasetError("The dataset differs from the pinned digest.")
    suffix = "json" if manifest.kind == "policy" else "jsonl"
    if set(manifest.files) != {m.split for m in manifest.members}:
        raise DatasetError("The split list does not match the dataset.")
    seen = set()
    for split in SPLITS:
        path = root / f"{split}.{suffix}"
        if split not in manifest.files:
            if path.exists():
                raise DatasetError(f"Unexpected {split} file.")
            continue
        if not path.is_file() or _file_digest(path) != manifest.files[split]:
            raise DatasetError(f"Missing or modified {split} file. Build a new version.")
        rows = (
            read(path, Policy).cases
            if manifest.kind == "policy"
            else list(read_lines(path, EvalCase))
        )
        members = [m for m in manifest.members if m.split == split]
        if len(rows) != len(members):
            raise DatasetError("The split size does not match the manifest.")
        for row, member in zip(rows, members, strict=True):
            data = row.model_dump(mode="json")
            if (
                data.pop("split", split) != split
                or digest(data) != member.record_hash
                or row.id != member.id
                or row.group_id != member.group_id
                or row.id in seen
                or digest(row.input) != member.input_hash
            ):
                raise DatasetError("Case content or identity differs from the manifest.")
            seen.add(row.id)
    return manifest


def audit_sample(root: Path, output: Path, *, seed: int, expected_hash: str | None = None):
    """One test item per connected incident family before judging or seeing predictions."""
    version = verify_dataset(root, expected_hash)
    if version.kind != "cases" or "test" not in version.files:
        raise DatasetError("Use an EvalCase snapshot with a test split.")
    by_id = {m.id: m.family for m in version.members}
    families = defaultdict(list)
    for row in read_lines(Path(root) / "test.jsonl", EvalCase):
        families[by_id[row.id]].append(row)
    chosen = [
        min(families[key], key=lambda r: digest([seed, "audit", r.id])) for key in sorted(families)
    ]
    _write_cases(Path(output), chosen)
    return {
        "dataset_hash": version.fingerprint,
        "seed": seed,
        "families": len(chosen),
        "file_hash": _file_digest(Path(output)),
    }
