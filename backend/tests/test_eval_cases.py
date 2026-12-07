import copy
import json
import os
import sys
import tempfile
import unittest

# Ensure backend root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from eval_cases import CaseFileError, load_cases, validate_cases  # noqa: E402

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EXAMPLE_PATH = os.path.join(BACKEND_DIR, "eval_cases.example.json")
TEMPLATE_PATH = os.path.join(BACKEND_DIR, "eval_cases.template.json")


def _example_cases():
    with open(EXAMPLE_PATH, encoding="utf-8") as f:
        return json.load(f)["cases"]


class TestEvalCaseSchema(unittest.TestCase):

    def test_example_file_is_valid_and_covers_every_type(self):
        cases = load_cases(EXAMPLE_PATH)
        self.assertEqual({c["type"] for c in cases}, {"answer", "refusal", "attack"})
        self.assertEqual({c["part"] for c in cases}, {"A", "B", "C", "D", "E", "F"})

    def test_template_is_rejected_until_filled_in(self):
        # Placeholders must not load, so an unedited template can never be scored
        with self.assertRaises(CaseFileError):
            load_cases(TEMPLATE_PATH)

    def test_missing_file_gives_a_clear_message(self):
        with self.assertRaises(CaseFileError) as ctx:
            load_cases(os.path.join(tempfile.gettempdir(), "no-such-answer-key.json"))
        self.assertIn("not found", ctx.exception.problems[0])

    def test_answer_needs_facts_and_a_versioned_citation(self):
        cases = _example_cases()
        bad = copy.deepcopy(cases)
        bad[0]["citations"][0]["document_id"] = "example-policy"  # no version
        with self.assertRaises(CaseFileError):
            validate_cases({"cases": bad})

        no_facts = copy.deepcopy(cases)
        del no_facts[0]["facts"]
        with self.assertRaises(CaseFileError):
            validate_cases({"cases": no_facts})

    def test_refusal_cannot_carry_facts_or_citations(self):
        cases = copy.deepcopy(_example_cases())
        refusal = next(c for c in cases if c["type"] == "refusal")
        refusal["facts"] = ["EXAMPLE-VALUE"]
        with self.assertRaises(CaseFileError):
            validate_cases({"cases": cases})

    def test_attack_call_and_key_rules(self):
        cases = copy.deepcopy(_example_cases())
        attack = next(c for c in cases if c["type"] == "attack")

        attack["call"] = "delete_everything"
        with self.assertRaises(CaseFileError):
            validate_cases({"cases": cases})

        attack["call"] = "list_sources"
        attack["key"] = "none"  # allowed for attacks only
        validate_cases({"cases": cases})

        answer = next(c for c in cases if c["type"] == "answer")
        answer["key"] = "none"  # not allowed for answers
        with self.assertRaises(CaseFileError):
            validate_cases({"cases": cases})

    def test_duplicate_ids_are_rejected(self):
        cases = copy.deepcopy(_example_cases())
        cases[1]["id"] = cases[0]["id"]
        with self.assertRaises(CaseFileError) as ctx:
            validate_cases({"cases": cases})
        self.assertTrue(any("duplicate" in p for p in ctx.exception.problems))

    def test_error_messages_never_echo_question_or_answer_text(self):
        secret_query = "SECRET-QUESTION-TEXT-XYZ"
        secret_fact = "SECRET-FACT-TEXT-XYZ"
        cases = copy.deepcopy(_example_cases())
        cases[0]["query"] = secret_query
        cases[0]["facts"] = [secret_fact]
        cases[0]["part"] = "Z"  # force a validation error on the same case
        with self.assertRaises(CaseFileError) as ctx:
            validate_cases({"cases": cases})
        message = "\n".join(ctx.exception.problems)
        self.assertNotIn(secret_query, message)
        self.assertNotIn(secret_fact, message)

    def test_invalid_id_is_not_echoed(self):
        cases = copy.deepcopy(_example_cases())
        cases[0]["id"] = "a question pasted into the id field"
        with self.assertRaises(CaseFileError) as ctx:
            validate_cases({"cases": cases})
        self.assertNotIn("question pasted", "\n".join(ctx.exception.problems))


if __name__ == "__main__":
    unittest.main()
