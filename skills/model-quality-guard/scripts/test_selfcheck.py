import unittest

from selfcheck import ROOT, audit, compare_release, inspect_python


class ReviewTests(unittest.TestCase):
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
