"""Small shared readers for local, customer-controlled files."""

import json


class RecordError(ValueError):
    pass


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def parse(data, model):
    return model.model_validate(json.loads(data, object_pairs_hook=_unique))


def read(path, model):
    return parse(path.read_bytes(), model)


def read_lines(path, model):
    with path.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            if line.strip():
                try:
                    yield parse(line, model)
                except ValueError:
                    raise RecordError(
                        f"Invalid {model.__name__} on line {number}. Check required fields and duplicate keys."
                    ) from None


def save(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False, sort_keys=True)
        stream.write("\n")
