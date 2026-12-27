"""Offline verification for a trusted checkout. Requires Python 3.10+."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "model-quality-guard"


def main():
    with tempfile.TemporaryDirectory(prefix="mqg-") as cache:
        command = [sys.executable, "-I", "-B", "-X", f"pycache_prefix={cache}"]
        report = subprocess.run([*command, "scripts/selfcheck.py"], cwd=SKILL,
                                stdout=subprocess.PIPE, check=False)
        print(report.stdout.decode("utf8").strip(), flush=True)
        if report.returncode:
            return report.returncode
        audit = json.loads(report.stdout)
        if not audit["ok"] or not audit["test_definitions"]:
            return 1
        suite = subprocess.run([*command, "-m", "unittest", "discover", "-s", "scripts",
                                "-p", "test_*.py"], cwd=SKILL, stderr=subprocess.PIPE)
        text = suite.stderr.decode("utf8", errors="replace")
        print(text, end="", flush=True)
        if suite.returncode:
            return suite.returncode
        if f"Ran {audit['test_definitions']} tests" not in text or not text.strip().endswith("OK"):
            print("Check for skipped or missing tests.")
            return 1
        for script in ("tools/route_matrix.py", "tools/usage_matrix.py"):
            matrix = subprocess.run([*command, script], cwd=ROOT)
            if matrix.returncode:
                return matrix.returncode
        return subprocess.run([*command, "evaluation/score.py"], cwd=ROOT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
