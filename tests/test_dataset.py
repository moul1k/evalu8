import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from evalu8 import Allocation, audit_sample, build_dataset, compare_versions, verify_dataset
from evalu8.cli import app
from evalu8.dataset import DatasetError

EXAMPLE = Path(__file__).parents[1] / "examples/refunds/policy.json"


def lines(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def case(i, text=None, **kwargs):
    return {
        "id": f"c{i}",
        "group_id": f"g{i}",
        "input": {"question": text or f"SECRET task {i}"},
        "output": "SECRET output",
        **kwargs,
    }


def src(i, source, **kwargs):
    return {"id": f"c{i}", "source_id": source, **kwargs}


def test_deterministic_order_and_incremental_assignment(tmp_path):
    corpus = [case(i) for i in range(150)]
    policy = Allocation(seed=99, test_percent=20, discovery_percent=20)
    run = lambda name, rows: build_dataset(
        lines(tmp_path / "r.jsonl", rows), tmp_path / name, allocation=policy
    )
    a = run("first", corpus)
    b = run("second", list(reversed(corpus)))
    assert a.fingerprint == b.fingerprint and len(a.files) == 3
    assert verify_dataset(tmp_path / "first", a.fingerprint) == a
    c = run("third", corpus + [case(152)])
    assert compare_versions(a, c)["changed"] == {}
    assert "SECRET" not in (tmp_path / "first" / "manifest.json").read_text()
    assert "SECRET" not in json.dumps(c.summary())


def test_transitive_and_normalized_collisions_are_conservative(tmp_path):
    source = lines(
        tmp_path / "r.jsonl", [case(1), case(2, "rewrite"), case(3, "REWRITE  "), case(4)]
    )
    lineage = lines(
        tmp_path / "lineage.jsonl",
        [
            src(1, "ticket", split="development"),
            src(2, "ticket"),
            src(3, "other"),
            src(4, "other", tags=["vip", "vip"]),
        ],
    )
    a = build_dataset(source, tmp_path / "a", lineage=lineage)
    assert a.summary()["splits"]["development"] == {
        "cases": 4,
        "families": 1,
        "seen_cases": 0,
        "tags": {"vip": 1},
    }
    assert a.warnings == [{"similar_text": ["c2", "c3"]}]
    assert not (tmp_path / "a" / "test.jsonl").exists()
    assert len((tmp_path / "a" / "development.jsonl").read_text().splitlines()) == 4


def test_prior_lineage_survives_deletion_and_renaming(tmp_path):
    a, b, c = (tmp_path / name for name in ("a", "b", "c"))
    origin = lines(tmp_path / "src.jsonl", [src(1, "prior", split="test")])
    first = build_dataset(lines(tmp_path / "r.jsonl", [case(1)]), a, lineage=origin)
    second = build_dataset(lines(tmp_path / "r.jsonl", [case(2)]), b, previous=a, fresh_test=True)
    assert compare_versions(first, second)["removed"] == ["c1"]
    assert compare_versions(first, second)["added"] == ["c2"]
    renamed = lines(tmp_path / "src.jsonl", [src(3, "prior")])
    inputs = lines(tmp_path / "q.jsonl", [case(3, "An entirely different wording")])
    with pytest.raises(DatasetError, match="earlier version"):
        build_dataset(inputs, c, lineage=renamed, previous=b, fresh_test=True)
    assert not c.exists()
    recycled = build_dataset(
        inputs, c, lineage=renamed, previous=b, allocation=Allocation(test_percent=0)
    )
    assert recycled.members[0].split == "test" and recycled.members[0].previously_seen
    assert recycled.parent == second.fingerprint


@pytest.mark.parametrize(
    "changed",
    [
        case(2, "SECRET task 1"),
        case(2, "  SECRET TASK   1 "),
        case(2, group_id="g1"),
        case(1, "other"),
    ],
)
def test_holdout_cannot_move_to_another_split(tmp_path, changed):
    a = tmp_path / "a"
    build_dataset(lines(tmp_path / "r.jsonl", [case(1, split="development")]), a)
    changed = dict(changed, split="test")
    with pytest.raises(DatasetError, match="Split conflict"):
        build_dataset(lines(tmp_path / "r.jsonl", [changed]), tmp_path / "b", previous=a)


def test_conflicting_splits_in_a_single_file(tmp_path):
    source = lines(
        tmp_path / "r.jsonl",
        [case(1, "shared", split="test"), case(2, "shared", split="development")],
    )
    result = CliRunner().invoke(app, ["dataset", "build", str(source), str(tmp_path / "a")])
    assert (
        result.exit_code == 2
        and "Split conflict" in result.output
        and "shared" not in result.output
    )


def test_replay_policy_and_sample_for_human_audit(tmp_path):
    a = tmp_path / "a"
    policy = build_dataset(EXAMPLE, a)
    assert policy.kind == "policy" and verify_dataset(a) == policy
    with pytest.raises(DatasetError):
        audit_sample(a, tmp_path / "no", seed=1)
    bundle = tmp_path / "cases"
    cases = lines(tmp_path / "r.jsonl", [case(1), case(2), case(3), case(4, split="discovery")])
    lineage = lines(
        tmp_path / "i.jsonl", [src(1, "ticket"), src(2, "ticket"), src(3, "other"), src(4, "last")]
    )
    build_dataset(cases, bundle, lineage=lineage)
    sample = audit_sample(bundle, tmp_path / "test.jsonl", seed=20)
    assert sample["families"] == 2
    assert sample == audit_sample(bundle, tmp_path / "test2.jsonl", seed=20)
    chosen = [json.loads(s)["id"] for s in (tmp_path / "test.jsonl").read_text().splitlines()]
    assert "c3" in chosen and "c4" not in chosen


def test_integrity_and_expected_pin(tmp_path):
    a = tmp_path / "set"
    build_dataset(EXAMPLE, a)
    with pytest.raises(FileExistsError):
        build_dataset(EXAMPLE, a)
    with pytest.raises(DatasetError, match="pinned"):
        verify_dataset(a, "wrong")
    file = a / "test.json"
    original = file.read_bytes()
    file.write_bytes(original + b" ")
    with pytest.raises(DatasetError, match="modified"):
        verify_dataset(a)
    file.write_bytes(original)
    raw = json.loads((a / "manifest.json").read_text())
    raw["members"][0]["tags"] = ["changed"]
    (a / "manifest.json").write_text(json.dumps(raw))
    with pytest.raises(DatasetError, match="local dataset digest"):
        verify_dataset(a)


@pytest.mark.parametrize("rows", [[case(1), case(1)], [case(1), case(2, group_id="g1")], []])
def test_bad_datasets_never_publish(tmp_path, rows):
    with pytest.raises(DatasetError):
        build_dataset(lines(tmp_path / "r.jsonl", rows), tmp_path / "a")
    assert not (tmp_path / "a").exists()


def test_cli_versioning_and_redacted_parse_errors(tmp_path):
    runner = CliRunner()

    def cli(*args):
        return runner.invoke(app, ["dataset", *map(str, args)])

    raw = lines(tmp_path / "q.jsonl", [case(1), case(2)])
    a, b = tmp_path / "a", tmp_path / "b"
    assert cli("build", raw, a, "--test-percent", 10, "--discovery-percent", 95).exit_code == 2
    assert cli("build", raw, a, "--test-percent", 100).exit_code == 0
    assert cli("verify", a).exit_code == 0
    assert cli("audit-sample", a, tmp_path / "sample.jsonl", "--seed", 10).exit_code == 0
    assert cli("build", raw, b, "--previous", a, "--fresh-test").exit_code == 2
    assert cli("build", raw, b, "--previous", a).exit_code == 0
    assert json.loads(cli("diff", a, b).stdout)["direct_child"]
    raw.write_text('{"input":"SECRET","input":"secret"}')
    result = cli("build", raw, tmp_path / "bad")
    assert result.exit_code == 2 and "line 1" in result.output and "SECRET" not in result.output
