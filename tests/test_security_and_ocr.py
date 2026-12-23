"""Security, config externalization, and cross-platform OCR tests for CheckMate."""
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import server
from backend.evaluator import evaluate_subjective, load_synonym_clusters
from shared_ocr import OcrPipeline


class TestCheckMateHardening(unittest.TestCase):
    def test_static_path_blocks_traversal_and_prefix_trick(self):
        with tempfile.TemporaryDirectory() as tmp:
            static_dir = os.path.join(tmp, "static")
            sibling_dir = os.path.join(tmp, "static_secret")
            os.makedirs(static_dir)
            os.makedirs(sibling_dir)
            ok_file = os.path.join(static_dir, "index.html")
            secret_file = os.path.join(sibling_dir, "keys.txt")
            with open(ok_file, "w", encoding="utf-8") as fh:
                fh.write("ok")
            with open(secret_file, "w", encoding="utf-8") as fh:
                fh.write("secret")

            self.assertEqual(server.is_safe_static_path(static_dir, "/index.html"), os.path.realpath(ok_file))
            self.assertIsNone(server.is_safe_static_path(static_dir, "/../static_secret/keys.txt"))
            self.assertIsNone(server.is_safe_static_path(static_dir, "../../etc/passwd"))

    def test_read_json_enforces_size_limit_and_object_type(self):
        handler = server.CheckMateHandler.__new__(server.CheckMateHandler)
        handler.headers = {"Content-Length": str(server.MAX_BODY_BYTES + 1)}
        with self.assertRaises(server.PayloadTooLargeError):
            handler._read_json()

        handler.headers = {"Content-Length": "-5"}
        with self.assertRaises(ValueError):
            handler._read_json()

        import io
        handler.headers = {"Content-Length": "7"}
        handler.rfile = io.BytesIO(b"[1,2,3]")
        with self.assertRaises(ValueError):
            handler._read_json()

    def test_external_synonyms_and_per_rubric_override(self):
        clusters = load_synonym_clusters()
        self.assertGreaterEqual(len(clusters), 10)
        rubric = [
            {
                "id": "kp1",
                "point": "Mentions encapsulation",
                "max_marks": 2,
                "min_hits": 1,
                "keywords": ["encapsulation"],
                "synonyms": ["data hiding", "information hiding"],
            }
        ]
        ev = evaluate_subjective(
            "Classes achieve data hiding by restricting direct field access.",
            rubric,
            {"avg_confidence": 0.96, "pending_count": 0},
        )
        self.assertEqual(ev["breakdown"][0]["awarded"], 2.0)

    def test_generic_ocr_flags_unseen_typos_and_engine_confidence(self):
        ocr = OcrPipeline(confidence_threshold=0.72)
        # Words NOT listed in any override dictionary
        toks = {t.text: t for t in ocr.tokenize_and_flag("c0mputer m1stake perfo7mance", word_confidences={"custom": 0.55})}
        self.assertTrue(toks["c0mputer"].needs_approval)
        self.assertTrue(toks["m1stake"].needs_approval)
        self.assertTrue(toks["perfo7mance"].needs_approval)

        toks_conf = {t.text: t for t in ocr.tokenize_and_flag("cleanword shakyword", word_confidences={"shakyword": 0.41})}
        self.assertFalse(toks_conf["cleanword"].needs_approval)
        self.assertTrue(toks_conf["shakyword"].needs_approval)

    def test_tesseract_cli_fallback_when_non_windows(self):
        ocr = OcrPipeline()
        fake_proc = MagicMock(returncode=0, stdout="Line one\nLine two\n", stderr="")
        with patch.object(ocr, "_run_windows_ocr", return_value=None), \
             patch("shared_ocr.pipeline.shutil.which", return_value="/usr/bin/tesseract"), \
             patch("shared_ocr.pipeline.subprocess.run", return_value=fake_proc):
            res = ocr.extract_from_image_bytes(b"fake-png-bytes", suffix=".png")
        self.assertTrue(res["used_real_ocr"])
        self.assertEqual(res["engine"], "tesseract-cli")
        self.assertEqual(res["text"], "Line one\nLine two")


if __name__ == "__main__":
    unittest.main()
