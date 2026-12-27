import stat
import unittest
from unittest import mock

from selfcheck import ROOT, audit, compare_release, inspect_python, is_local_artifact


class Entry:
    """Small in-memory directory entry with the lstat fields used by the checker."""
    def __init__(self, name, mode=stat.S_IFREG, children=(), attributes=0):
        self.name, self.st_mode = name, mode
        self.children, self.st_file_attributes = children, attributes

    def lstat(self):
        return self

    def iterdir(self):
        return iter(self.children)


class ReviewTests(unittest.TestCase):
    def test_candidate_requires_clean_source(self):
        empty = Entry("__pycache__", stat.S_IFDIR, [Entry(".DS_Store")])
        self.assertTrue(is_local_artifact(empty, "scripts", candidate=True))
        cached = Entry("__pycache__", stat.S_IFDIR, [Entry("route.cpython-314.pyc")])
        self.assertTrue(is_local_artifact(cached, "scripts"))
        with self.assertRaises(ValueError):
            is_local_artifact(cached, "scripts", candidate=True)

    def test_local_metadata_and_python_cache(self):
        self.assertTrue(is_local_artifact(Entry(".DS_Store"), ""))
        self.assertTrue(is_local_artifact(Entry("__pycache__", stat.S_IFDIR), ""))
        files = [Entry("route.cpython-314.pyc"), Entry("test_route.cpython-312.opt-1.pyc")]
        cache = Entry("__pycache__", stat.S_IFDIR, files)
        self.assertTrue(is_local_artifact(cache, "scripts"))
        self.assertFalse(is_local_artifact(cache, "references"))

    def test_unknown_or_disguised_cache_files(self):
        for other in (Entry(".DS_Store", stat.S_IFDIR), Entry("__pycache__"), Entry("extra.py"),
                      Entry("extra.cpython-314.pyc"), Entry("route.cpython-314.pyc", stat.S_IFIFO)):
            self.assertFalse(is_local_artifact(other, "scripts"))
            self.assertFalse(is_local_artifact(Entry("__pycache__", stat.S_IFDIR, [other]), "scripts"))

    def test_cache_links_and_reparse_points(self):
        for entry in (Entry(".DS_Store", stat.S_IFLNK), Entry("__pycache__", stat.S_IFDIR, attributes=0x400),
                      Entry("__pycache__", stat.S_IFDIR, [Entry("route.cpython-314.pyc", stat.S_IFLNK)])):
            with self.assertRaises(ValueError):
                is_local_artifact(entry, "scripts")

    def test_static_side_effect_warning(self):
        for snippet in ("import socket", "from subprocess import run", "p.write_text('a')",
                        "p.open('w')", "eval(user_input)", "import sys, requests"):
            with self.subTest(snippet=snippet):
                self.assertTrue(inspect_python("sample.py", snippet)[0])
        self.assertFalse(inspect_python("sample.py", "p.open('rb')")[0])

    def test_deleted_test_is_not_an_update(self):
        old = ((1, 0, 0), {"a": "before"}, {"T.known"}, [], {"T.known"})
        new = ((1, 0, 1), {"a": "after"}, {"T.extra"}, [], {"T.extra"})
        self.assertTrue(compare_release(old, new)[1])
        new[2].add("T.known")
        self.assertFalse(compare_release(old, new)[1])
        new[4].clear()
        self.assertTrue(compare_release(old, new)[1])
        self.assertTrue(compare_release(old, old)[1])

    def test_static_release_inventory(self):
        _, _, tests, flags, _ = audit(ROOT)
        self.assertFalse(flags)
        self.assertIn("ReviewTests.test_static_release_inventory", tests)

    def test_empty_method_is_not_coverage(self):
        for base in ("object", "unittest.TestCase"):
            snippet = f"class T({base}):\n    def test_new(self): pass"
            self.assertFalse(inspect_python("scripts/test_extra.py", snippet)[1])

    def test_static_alias_warning(self):
        for snippet in ("os.replace(src, dst)", "from os import system as f"):
            self.assertTrue(inspect_python("sample.py", snippet)[0])

    def test_regex_compilation_is_not_code_execution(self):
        self.assertFalse(inspect_python("sample.py", "re.compile('ok')")[0])
        self.assertTrue(inspect_python("sample.py", "compile(source, name, 'exec')")[0])

    def test_stdio_exception_is_local_to_scoped_reader(self):
        for name, snippet in (
                ("scripts/route.py", "import subprocess"),
                ("scripts/test_current_usage.py", "subprocess.Popen(['other'])"),
                ("scripts/current_usage.py", "subprocess.Popen(['other'])"),
                ("scripts/current_usage.py", "proc.stdout.write(data)"),
                ("scripts/route.py", "proc.stdin.write(data)"),
                ("scripts/current_usage.py", "another.terminate()")):
            self.assertTrue(inspect_python(name, snippet)[0])

    def test_duplicate_review_keys_fail_at_any_depth(self):
        for payload in (b'{"version":"1.0.0","version":"2.0.0"}',
                        b'{"sha256":{"SKILL.md":"a","SKILL.md":"b"}}',
                        b'{"fixes":[{"test":"A","test":"B"}]}'):
            with mock.patch("selfcheck.read_tree", return_value={"review.json": payload}):
                with self.assertRaisesRegex(ValueError, "duplicate"):
                    audit(ROOT)
