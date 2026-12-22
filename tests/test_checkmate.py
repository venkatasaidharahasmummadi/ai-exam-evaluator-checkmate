"""Unit tests for CheckMate (run: python -m unittest discover -s tests -v)."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend.database import CheckMateDB
from backend.evaluator import evaluate_script, evaluate_subjective, route_decision, tfidf_cosine_similarity
from backend.exam_matcher import match_answers_to_questions, parse_question_paper
from backend.math_grader import evaluate_numerical, safe_eval_math
from shared_ocr import OcrPipeline


class TestCheckMate(unittest.TestCase):
    def setUp(self):
        self.ocr = OcrPipeline()

    def test_safe_ast_math_parser(self):
        self.assertAlmostEqual(safe_eval_math("m * a", {"m": 12, "a": 3.5}), 42.0)
        self.assertAlmostEqual(safe_eval_math("P * ((1 + r / 100) ^ n - 1)", {"P": 10000, "r": 10, "n": 2}), 2100.0, places=4)
        self.assertAlmostEqual(safe_eval_math("sqrt(144) + 2^3"), 20.0)
        with self.assertRaises(ZeroDivisionError):
            safe_eval_math("10 / 0")
        with self.assertRaises(ValueError):
            safe_eval_math("__import__('os').system('echo hi')")

    def test_numerical_grading_modes(self):
        spec = {"formula": "m * a", "variables": {"m": 12, "a": 3.5}, "unit": "N", "tolerance_pct": 1, "max_marks": 6, "method_hints": ["f=m*a", "f=ma", "12*3.5", "12x3.5"]}
        exact = evaluate_numerical("F = m * a = 12 * 3.5 = 42 N", spec)
        self.assertEqual(exact["score"], 6.0)
        self.assertEqual(exact["status"], "correct")

        slip = evaluate_numerical("Formula F = ma. F = 12 x 3.5 = 38 N", spec)
        self.assertEqual(slip["status"], "partial")
        self.assertAlmostEqual(slip["score"], 2.4)

        no_unit = evaluate_numerical("F = 12 * 3.5 = 42", spec)
        self.assertEqual(no_unit["status"], "partial")
        self.assertEqual(no_unit["score"], 5.0)

    def test_ocr_flags_unclear_words_for_approval(self):
        toks = [t.to_dict() for t in self.ocr.tokenize_and_flag("Normaiization cleans databa5e using [unclear] and ?? keys.")]
        flagged = [t["text"] for t in toks if t["needs_approval"]]
        self.assertIn("Normaiization", flagged)
        self.assertIn("databa5e", flagged)
        self.assertIn("[unclear]", flagged)
        self.assertIn("??", flagged)

    def test_tfidf_semantic_partial_credit(self):
        sim = tfidf_cosine_similarity(
            "Normalization reduces duplicate rows and anomalies",
            "Reduces redundancy and update anomalies",
        )
        self.assertGreater(sim, 0.25)

        rubric = [
            {"id": "kp1", "point": "Reduces redundancy & anomalies", "max_marks": 3, "min_hits": 2, "keywords": ["redundancy", "duplicate", "anomalies"]},
            {"id": "kp2", "point": "Explains 1NF (atomic values)", "max_marks": 2, "min_hits": 1, "keywords": ["1nf", "atomic", "single value"]},
            {"id": "kp3", "point": "Explains 2NF & 3NF", "max_marks": 3, "min_hits": 2, "keywords": ["2nf", "3nf", "partial dependency"]},
        ]
        ev = evaluate_subjective(
            "It prevents repetition and update errors. Every cell stores one value.",
            rubric,
            {"avg_confidence": 0.96, "pending_count": 0},
        )
        self.assertEqual(ev["breakdown"][0]["awarded"], 3.0)
        self.assertEqual(ev["breakdown"][1]["awarded"], 2.0)
        self.assertEqual(ev["breakdown"][2]["awarded"], 0.0)

    def test_confidence_gate_routing(self):
        ev = {"confidence": 0.95, "mode": "numerical", "extracted_value": 42}
        self.assertTrue(route_decision(ev, {"pending_count": 0}, 0.80)["auto_graded"])
        self.assertFalse(route_decision(ev, {"pending_count": 2}, 0.80)["auto_graded"])
        self.assertFalse(route_decision({"confidence": 0.65, "mode": "subjective"}, {"pending_count": 0}, 0.80)["auto_graded"])

    def test_sqlite_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = CheckMateDB(os.path.join(tmp, "test.db"))
            qs = db.list_questions()
            subs = db.list_submissions()
            self.assertEqual(len(qs), 4)
            self.assertEqual(len(subs), 8)
            updated = db.update_token("SCR02", 0, "approve", "Normalization")
            self.assertEqual(updated["tokens"][0]["status"], "approved")
            approved = db.approve_submission("SCR03", None, "Exact match verified")
            self.assertEqual(approved["status"], "approved")
            q_map = {q["id"]: q for q in qs}
            res = evaluate_script(q_map["Q2"], subs[2]["tokens"], 0.8, self.ocr)
            self.assertTrue(res["routing"]["auto_graded"])

    def test_question_paper_parse_and_out_of_order_match(self):
        qp = """
        Q1. Explain database normalization (1NF, 2NF, 3NF) and its benefits. [10 marks]
        Q2. Calculate the net force F acting on mass m = 12 kg with acceleration a = 3.5 m/s². [6 marks]
        Q3. What is overfitting in Machine Learning? Name two techniques to prevent it. [8 marks]
        Q4. Differentiate between TCP and UDP protocols. [6 marks]
        """
        questions = parse_question_paper(qp)
        self.assertEqual(len(questions), 4)
        self.assertEqual(questions[1]["q_type"], "numerical")
        self.assertEqual(questions[1]["formula"], "m * a")
        self.assertEqual(questions[0]["max_marks"], 10.0)

        # Out-of-order, Q3 unlabeled, Q4 unattempted
        script = """
        Overfitting happens when a model memorizes noise and fails on unseen test data. Prevent it with regularization and cross-validation.

        Ans 2: Given m = 12 kg, a = 3.5. F = m * a = 42 N

        Ans 1: Normalization removes duplicate rows and anomalies. 1NF keeps atomic values.
        """
        matches, blocks = match_answers_to_questions(questions, script)
        self.assertGreaterEqual(len(blocks), 3)
        self.assertEqual(matches[0]["match_method"], "explicit_label")
        self.assertEqual(matches[1]["match_method"], "explicit_label")
        self.assertEqual(matches[2]["match_method"], "ai_semantic_search")
        self.assertIn("regularization", matches[2]["answer_text"].lower())
        self.assertEqual(matches[3]["match_method"], "not_found")


if __name__ == "__main__":
    unittest.main()
