import json
import unittest

from compare import MAX_BYTES, compare


def record(name="A", before="fail", after="pass"):
    return {"id": name, "before": before, "after": after, "evidence": "fixture 23"}


def encode(*rows):
    return json.dumps({"cases": rows}).encode()


class CompareTests(unittest.TestCase):
    def test_baseline_accepts_new_records_and_reordering(self):
        prior = encode(record("A"), record("B", "pass", "fail"))
        result = compare(encode(record("B"), record("C"), record("A", "pass")), prior)
        self.assertTrue(result["ok"])
        self.assertEqual(result["missing_ids"], [])
        self.assertEqual(result["before_mismatch"], [])

    def test_baseline_reports_omissions_even_if_all_removed(self):
        prior = encode(record("A"), record("B"))
        for data, missing in [(encode(record("B", "pass")), ["A"]), (encode(), ["A", "B"])]:
            result = compare(data, prior)
            self.assertFalse(result["ok"])
            self.assertEqual(result["missing_ids"], missing)

    def test_baseline_reports_rewritten_history(self):
        prior = encode(record(" A "), record("B", "fail", "unknown"))
        result = compare(encode(record("A"), record("B", "pass")), prior)
        self.assertFalse(result["ok"])
        self.assertEqual(result["before_mismatch"], ["A", "B"])
        with self.assertRaises(ValueError):
            compare(encode(record()), encode())

    def test_higher_score_cannot_hide_regression(self):
        result = compare(encode(record("A"), record("B"), record("C", "pass", "fail")))
        self.assertEqual((result["passed_before"], result["passed_after"]), (1, 2))
        self.assertEqual(result["regressed"], ["C"])
        self.assertEqual(result["improved"], ["A", "B"])
        self.assertFalse(result["ok"])

    def test_all_transitions(self):
        for before in ("fail", "pass", "unknown"):
            for after in ("fail", "pass", "unknown"):
                with self.subTest(before=before, after=after):
                    result = compare(encode(record("条件", before, after)))
                    self.assertEqual(result["ok"], after == "pass")
                    self.assertEqual(result["unverified"], ["条件"] if after == "unknown" else [])
                    self.assertEqual(bool(result["still_failing"]), before == after == "fail")
                    self.assertEqual(bool(result["newly_verified"]), (before, after) == ("unknown", "pass"))
                    self.assertEqual(bool(result["newly_failing"]), (before, after) == ("unknown", "fail"))

    def test_invalid_records(self):
        base = record()
        for data in (
            b"", b"[]", b'{"cases":[]}', b'{"cases":[],"cases":[]}',
            b'{"cases":[{"id":"x","id":"y","before":"pass","after":"pass","evidence":"ok"}]}',
            b'{"cases":[],"extra":0}', b"\xff", encode(base, record(" A ")),
            encode(record("  ")), encode(record(after="ok")), encode(record(before=None)),
            encode({**base, "evidence": " "}), encode({**base, "evidence": 42}),
            encode({**base, "extra": 1}), encode({"id": "x", "before": "pass", "after": "pass"}),
            encode(base) + b" " * MAX_BYTES,
        ):
            with self.subTest(prefix=data[:70]), self.assertRaises(ValueError):
                compare(data)

    def test_utf8_bom(self):
        self.assertTrue(compare(b"\xef\xbb\xbf" + encode(record()))["ok"])


if __name__ == "__main__":
    unittest.main()
