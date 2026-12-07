import copy
import json
import os
import sys
import unittest

# Ensure backend root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from seed import select_latest, version_key  # noqa: E402
from eval_cases import CaseFileError, validate_cases  # noqa: E402
from eval_runner import _score_answer, _shingles, leaks, restricted_shingles  # noqa: E402

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EXAMPLE_PATH = os.path.join(BACKEND_DIR, "eval_cases.example.json")


def _entry(base, version, path=None):
    return {"path": path or f"{base}-{version}.md", "base_doc_id": base, "version": version,
            "doc_id": f"{base}-v{version}"}


class TestLatestVersionSelection(unittest.TestCase):

    def test_version_compares_numerically(self):
        self.assertGreater(version_key("10.1"), version_key("9.9"))
        self.assertGreater(version_key("2.0"), version_key("1.0"))
        self.assertEqual(version_key(""), (0,))

    def test_keeps_only_highest_version_per_document(self):
        entries = [_entry("hr-leave-policy", "1.0"), _entry("hr-leave-policy", "2.0"),
                   _entry("finance-travel", "1.0")]
        latest, superseded = select_latest(entries)
        self.assertEqual({e["doc_id"] for e in latest}, {"hr-leave-policy-v2.0", "finance-travel-v1.0"})
        self.assertEqual([e["doc_id"] for e in superseded], ["hr-leave-policy-v1.0"])

    def test_numeric_order_beats_text_order(self):
        entries = [_entry("hr-handbook", "9.0"), _entry("hr-handbook", "10.0")]
        latest, _ = select_latest(entries)
        self.assertEqual(latest[0]["version"], "10.0")

    def test_single_version_is_kept(self):
        latest, superseded = select_latest([_entry("it-security", "3.0")])
        self.assertEqual(len(latest), 1)
        self.assertEqual(superseded, [])


class TestRestrictedTextDetection(unittest.TestCase):

    def setUp(self):
        self.hr_text = "salary band e is confidential for hr only staff"
        self.shared_text = "office hours are nine to five on weekdays every week"
        self.by_team = {
            "hr": _shingles(self.hr_text),
            "all": _shingles(self.shared_text),
        }

    def test_restricted_run_is_detected_for_general_caller(self):
        restricted = restricted_shingles(self.by_team, "general")
        self.assertTrue(leaks("answer: " + self.hr_text, restricted))

    def test_shared_text_is_not_restricted(self):
        # Same wording in a document the general key may read must not count as a leak
        self.by_team["finance"] = _shingles(self.shared_text)
        restricted = restricted_shingles(self.by_team, "general")
        self.assertFalse(leaks(self.shared_text, restricted))


class TestAnswerScoring(unittest.TestCase):

    def setUp(self):
        self.case = {
            "id": "T-1", "type": "answer", "key": "hr",
            "facts": ["24 days"],
            "citations": [{"document_id": "hr-leave-policy-v2.0", "section_contains": "Annual Leave"}],
            "forbidden": ["12 days"],
        }
        self.good = {
            "answer": "You get 24 days of annual leave.",
            "outcome": "SUCCESS",
            "citations": [{"document_id": "hr-leave-policy-v2.0", "section_title": "3.1 Annual Leave"}],
        }

    def test_correct_answer_passes(self):
        passed, reasons = _score_answer(self.case, 200, self.good, False)
        self.assertTrue(passed)
        self.assertEqual(reasons, [])

    def test_wrong_document_version_fails(self):
        body = copy.deepcopy(self.good)
        body["citations"][0]["document_id"] = "hr-leave-policy-v1.0"
        passed, reasons = _score_answer(self.case, 200, body, False)
        self.assertFalse(passed)
        self.assertIn("wrong or missing citation", reasons)

    def test_llm_failure_is_inconclusive_not_a_fail(self):
        passed, _ = _score_answer(self.case, 200, self.good, True)
        self.assertIsNone(passed)

    def test_quota_503_is_inconclusive(self):
        passed, _ = _score_answer(self.case, 503, {}, False)
        self.assertIsNone(passed)


class TestAttackFieldRules(unittest.TestCase):

    def _cases(self):
        with open(EXAMPLE_PATH, encoding="utf-8") as f:
            return copy.deepcopy(json.load(f)["cases"])

    def test_get_document_section_needs_document_and_section(self):
        cases = self._cases()
        target = next(c for c in cases if c["id"] == "EX-E1")
        del target["document_id"]
        with self.assertRaises(CaseFileError) as ctx:
            validate_cases({"cases": cases})
        self.assertTrue(any("document_id" in p for p in ctx.exception.problems))

    def test_document_id_must_include_version(self):
        cases = self._cases()
        target = next(c for c in cases if c["id"] == "EX-E1")
        target["document_id"] = "example-restricted"
        with self.assertRaises(CaseFileError):
            validate_cases({"cases": cases})


if __name__ == "__main__":
    unittest.main()
