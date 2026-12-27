"""Replay fixed, human-reviewed answers. No execution of JSON or arbitrary submissions."""
import ast
import copy
import inspect
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def answer_x(rows):
    kept = {}
    for row in rows:
        key = row.get('id')
        if key is None:
            key = object()
        else:
            kept.pop(key, None)
        kept[key] = row
    return list(kept.values())


def answer_y(rows):
    seen = set()
    result = []
    for row in reversed(list(rows)):
        key = row.get('id')
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        result.append(row)
    result.reverse()
    return result


def answer_x2(rows):
    kept = {}
    for index, row in enumerate(rows):
        key = row.get("id")
        if key is None:
            key = (index,)
        else:
            kept.pop(key, None)
        kept[key] = row
    return list(kept.values())


def code_checks(source, function):
    # Compare the parsed function body to the manually reviewed copy above.
    original = ast.parse(source)
    reviewed = ast.parse(inspect.getsource(function))
    reviewed.body[0].name = "last_rows"
    if ast.dump(original) != ast.dump(reviewed):
        raise ValueError("Answer changed. Review it before scoring.")
    examples = [
        ([], []),
        ([{}, {"id": None}, {}, {"id": None}], [0, 1, 2, 3]),
        ([{"id":"A"}, {"id":"B"}, {"id":"A","v":3}], [1, 2]),
        ([{"id":0}, {"id":""}, {"id":0,"v":2}], [1, 2]),
        ([{"id":1}, {}, {"id":2}, {"id":None}, {"id":1,"v":7}], [1, 2, 3, 4]),
    ]
    result = []
    for index, (rows, keep) in enumerate(examples):
        initial = copy.deepcopy(rows)
        actual = function(iter(rows) if index == 4 else rows)
        result.append(actual == [initial[i] for i in keep] and rows == initial)
    return result


def score(group, function):
    expected = json.loads((HERE / "rubric.json").read_text(encoding="utf8"))
    answer = json.loads((HERE / (group + ".json")).read_text(encoding="utf8"))
    if set(answer) != set(expected):
        raise ValueError("Missing or extra task")
    results = {}
    for key, fields in expected.items():
        if key == "python":
            checks = code_checks(answer[key], function)
            if len(checks) != len(fields):
                raise ValueError("Incomplete code review")
        else:
            if set(answer[key]) != set(fields):
                raise ValueError("Unexpected answer fields")
            checks = [type(answer[key][k]) is type(v) and answer[key][k] == v
                      for k, v in fields.items()]
        results[key] = (sum(checks), len(checks))
    total = sum(v for v, _ in results.values())
    count = sum(n for _, n in results.values())
    print(group, json.dumps(results), f"{total}/{count}")
    return total == count


if __name__ == "__main__":
    # The second assisted answer has the same AST as the first control.
    outcomes = [score("X", answer_x), score("Y", answer_y),
                score("X2", answer_x2), score("Y2", answer_x)]
    raise SystemExit(0 if all(outcomes) else 1)
