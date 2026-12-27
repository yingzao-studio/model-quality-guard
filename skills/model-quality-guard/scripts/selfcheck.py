"""Inspect a trusted local release or read a candidate as data, without importing it."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import stat

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "SKILL.md", "agents/openai.yaml", "references/core.md", "references/adapter.md",
    "references/review.md", "scripts/probe.py", "scripts/route.py", "scripts/compare.py",
    "scripts/selfcheck.py", "scripts/test_probe.py", "scripts/test_route.py",
    "scripts/test_compare.py", "scripts/test_selfcheck.py",
    "scripts/recovery.py", "scripts/test_recovery.py",
    "scripts/current_usage.py", "scripts/test_current_usage.py",
)
ALLOWED = set("argparse ast hashlib json os pathlib re shutil stat sys unittest "
              "compare probe route selfcheck recovery".split())
EXTRA_IMPORTS = {
    "scripts/route.py": {"current_usage"},
    "scripts/current_usage.py": {"queue", "subprocess", "threading", "time"},
    "scripts/test_current_usage.py": {"io", "current_usage"},
}
SENSITIVE = set("eval exec compile __import__ system popen Popen terminate startfile spawn run connect "
                "urlopen write_text write_bytes write unlink remove rename replace "
                "rmdir mkdir chmod copy copyfile rmtree move".split())


def inspect_python(name, source):
    tree = ast.parse(source, filename=name)
    findings, tests = [], set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports = [part.name for part in node.names]
        elif isinstance(node, ast.ImportFrom):
            imports = ["." * node.level + (node.module or "")]
            if any(item.name in SENSITIVE or item.name == "*" for item in node.names):
                findings.append(f"{name}:{node.lineno} review imported symbol")
        else:
            imports = []
        for module in imports:
            if module not in ALLOWED and module not in EXTRA_IMPORTS.get(name, ()):
                findings.append(f"{name}:{node.lineno} review import {module}")
        if isinstance(node, ast.Call):
            fn = node.func
            attr = getattr(fn, "id", getattr(fn, "attr", ""))
            if (attr == "compile" and isinstance(fn, ast.Attribute) and
                    isinstance(fn.value, ast.Name) and fn.value.id == "re"):
                continue
            if name == "scripts/current_usage.py" and isinstance(fn, ast.Attribute):
                if ast.unparse(fn) in ("proc.stdin.write", "proc.terminate"):
                    continue
                if (ast.unparse(fn) == "subprocess.Popen" and len(node.args) == 1 and
                        ast.unparse(node.args[0]) == "[str(exe), 'app-server', '--listen', 'stdio://']" and
                        {kw.arg for kw in node.keywords} ==
                        {"env", "stdin", "stdout", "stderr", "creationflags"}):
                    continue
            if attr in SENSITIVE or (attr == "open" and
                    (len(node.args) != 1 or node.keywords or
                     not isinstance(fn, ast.Attribute) or
                     not isinstance(node.args[0], ast.Constant) or node.args[0].value != "rb")):
                findings.append(f"{name}:{node.lineno} review call {attr}")
        if (name.startswith("scripts/test_") and isinstance(node, ast.ClassDef)
                and any(ast.unparse(b) == "unittest.TestCase" for b in node.bases)):
            for method in node.body:
                if (isinstance(method, ast.FunctionDef) and method.name.startswith("test_")
                        and any(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                                and call.func.attr.startswith("assert") for call in ast.walk(method))):
                    tests.add(f"{node.name}.{method.name}")
    return findings, tests


def regular(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"linked path: {path.name}")
    return info


def is_local_artifact(path, folder, *, candidate=False):
    """Check local metadata by name and type only. Never trust or load cached bytecode."""
    mode = regular(path).st_mode
    if path.name == ".DS_Store":
        return stat.S_ISREG(mode)
    if path.name != "__pycache__" or not stat.S_ISDIR(mode):
        return False
    for child in path.iterdir():
        if not stat.S_ISREG(regular(child).st_mode):
            return False
        if child.name == ".DS_Store":
            continue
        match = re.fullmatch(r"([A-Za-z_]\w*)\.[A-Za-z0-9_-]+(?:\.opt-[0-9]+)?\.pyc", child.name)
        if not match or f"{folder}/{match[1]}.py" not in FILES:
            return False
        if candidate:
            raise ValueError("review a clean source copy without cached bytecode")
    return True


def read_tree(root, *, candidate=False):
    regular(root)
    allowed = set(FILES) | {"review.json", "agents", "scripts", "references"}
    for folder in ("", "agents", "scripts", "references"):
        base = root / folder
        regular(base)
        for path in base.iterdir():
            if is_local_artifact(path, folder, candidate=candidate):
                continue
            if path.relative_to(root).as_posix() not in allowed:
                raise ValueError(f"unexpected entry: {path.name}")
    files = {}
    for name in (*FILES, "review.json"):
        path = root / name
        info = regular(path)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 262144:
            raise ValueError(f"unexpected type or size: {name}")
        files[name] = path.read_bytes()
    return files


def unique_fields(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("duplicate review key")
    return record


def audit(root, *, candidate=False):
    files = read_tree(root, candidate=candidate)
    review = json.loads(files.pop("review.json").decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(review, dict) or set(review) != {"version", "fixes", "sha256"}:
        raise ValueError("invalid review record")
    if not re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}", review["version"]):
        raise ValueError("expected x.y.z release version")
    version = tuple(map(int, review["version"].split(".")))
    hashes = {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()}
    findings, tests = [], set()
    for name, raw in files.items():
        text = raw.decode("utf-8")
        if name.endswith(".py"):
            flags, cases = inspect_python(name, text)
            findings.extend(flags)
            tests.update(cases)
    expected = review["sha256"]
    if not isinstance(expected, dict):
        raise ValueError("invalid file inventory")
    drift = sorted(k for k in set(hashes) | set(expected) if hashes.get(k) != expected.get(k))
    if drift:
        findings.append({"changed_or_unrecorded": drift})
    fixes = review["fixes"]
    if not isinstance(fixes, list) or not fixes:
        raise ValueError("missing review evidence")
    for item in fixes:
        if (not isinstance(item, dict) or set(item) != {"change", "test"} or
                not isinstance(item["change"], str) or not item["change"].strip() or
                item["test"] not in tests):
            raise ValueError("each reviewed change needs an existing regression test")
    return version, hashes, tests, findings, {item["test"] for item in fixes}


def compare_release(old, new):
    version, hashes, tests, _, _ = old
    v2, h2, t2, flags, reviewed = new
    changed = sorted(k for k in set(hashes) | set(h2) if hashes.get(k) != h2.get(k))
    findings = list(flags)
    if v2 <= version or not changed:
        findings.append("need a changed release with a higher version")
    if tests - t2:
        findings.append({"missing_tests": sorted(tests - t2)})
    if not (t2 - tests) & reviewed:
        findings.append("link a reviewed improvement to a new regression test")
    return changed, findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--candidate", type=Path, help="inspect changes without running them")
    opts = parser.parse_args()
    try:
        current = audit(ROOT)
        version, hashes, tests, findings, _ = current
        changed = []
        if opts.candidate and not findings:
            proposed = audit(opts.candidate, candidate=True)
            version, hashes, tests, _, _ = proposed
            changed, findings = compare_release(current, proposed)
        print(json.dumps({"ok": not findings, "scope": "static_checks_only",
                          "version": ".".join(map(str, version)), "files": len(hashes),
                          "test_definitions": len(tests), "changed": changed, "findings": findings}))
        return 1 if findings else 0
    except (OSError, ValueError, TypeError, SyntaxError, RecursionError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
