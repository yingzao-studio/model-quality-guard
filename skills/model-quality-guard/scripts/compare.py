"""Compare recorded outcomes only. This does not run tests or verify evidence."""

import argparse
import json
from pathlib import Path


MAX_BYTES = 1024 * 1024
STATES = ("pass", "fail", "unknown")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def parse_cases(data: bytes, *, allow_empty=False) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError("input exceeds 1 MiB")
    root = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_object)
    if not isinstance(root, dict) or set(root) != {"cases"}:
        raise ValueError("expected only a cases field")
    cases = root["cases"]
    if not isinstance(cases, list) or (not cases and not allow_empty):
        raise ValueError("cases must be a nonempty list")

    records = {}
    for index, row in enumerate(cases, 1):
        if not isinstance(row, dict) or set(row) != {"id", "before", "after", "evidence"}:
            raise ValueError(f"case {index}: expected id, before, after, evidence only")
        for key in ("id", "evidence"):
            if not isinstance(row[key], str) or not row[key].strip():
                raise ValueError(f"case {index}: empty or invalid {key}")
            row[key].encode("utf-8")  # Reject unpaired Unicode surrogates.
        name = row["id"].strip()
        if name in records:
            raise ValueError(f"case {index}: duplicate id")
        before, after = row["before"], row["after"]
        if before not in STATES or after not in STATES:
            raise ValueError(f"case {index}: expected pass, fail or unknown")
        records[name] = (before, after)
    return records


def compare(data: bytes, baseline: bytes | None = None) -> dict:
    prior = parse_cases(baseline) if baseline is not None else {}
    cases = parse_cases(data, allow_empty=bool(prior))
    missing = [name for name in prior if name not in cases]
    changed = [name for name in prior if name in cases and cases[name][0] != prior[name][1]]
    groups = {key: [] for key in ("improved", "regressed", "unverified", "still_failing",
                                  "newly_verified", "newly_failing")}
    if prior:
        groups.update(missing_ids=missing, before_mismatch=changed)
    passed_before = passed_after = 0
    for name, (before, after) in cases.items():
        passed_before += before == "pass"
        passed_after += after == "pass"
        if after == "unknown":
            groups["unverified"].append(name)
        elif after == "fail":
            group = {"pass": "regressed", "fail": "still_failing", "unknown": "newly_failing"}
            groups[group[before]].append(name)
        elif before != "pass":
            groups["improved" if before == "fail" else "newly_verified"].append(name)
    return {
        "scope": "submitted_records_only",
        "ok": passed_after == len(cases) and not missing and not changed,
        "total": len(cases),
        "passed_before": passed_before,
        "passed_after": passed_after,
        **groups,
    }


def read_records(path: Path) -> bytes:
    if not path.is_file():
        raise ValueError("expected a regular file")
    with path.open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("path", type=Path)
    parser.add_argument("--baseline", type=Path, help="prior records to check for continuity")
    args = parser.parse_args()
    try:
        baseline = read_records(args.baseline) if args.baseline else None
        result = compare(read_records(args.path), baseline)
    except (OSError, ValueError, RecursionError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
