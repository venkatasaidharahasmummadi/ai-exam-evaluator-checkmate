"""CheckMate REST API Server (Python stdlib http.server + SQLite3 + TF-IDF NLP + Safe AST Math).

Run in PyCharm / VS Code:
    python server.py

Opens at: http://127.0.0.1:5000
"""
from __future__ import annotations

import csv
import io
import json
import logging
import mimetypes
import os
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict
from urllib.parse import urlparse

from backend.database import CheckMateDB
from backend.evaluator import evaluate_script
from backend.exam_matcher import (
    ai_review_answer,
    match_answers_to_questions,
    parse_question_paper,
    transcribe_image_with_gemini,
)
from backend.math_grader import safe_eval_math
from shared_ocr import OcrPipeline

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.realpath(os.path.join(ROOT, "static"))
PORT = int(os.environ.get("PORT", "5000"))
HOST = os.environ.get("HOST", "127.0.0.1")
MAX_BODY_BYTES = 12 * 1024 * 1024  # 12 MB request cap

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("checkmate")


class PayloadTooLargeError(ValueError):
    """Raised when an HTTP request body exceeds MAX_BODY_BYTES."""


def is_safe_static_path(base_dir: str, rel_path: str) -> str | None:
    """Resolve a static file path safely using os.path.commonpath to block traversal."""
    cleaned = rel_path.lstrip("/\\") or "index.html"
    base_real = os.path.realpath(base_dir)
    candidate = os.path.realpath(os.path.normpath(os.path.join(base_real, cleaned)))
    try:
        if os.path.commonpath([base_real, candidate]) != base_real:
            return None
    except ValueError:
        return None
    return candidate if os.path.isfile(candidate) else None

DB = CheckMateDB()
OCR = OcrPipeline()


def build_state_payload() -> Dict[str, Any]:
    gate = DB.get_gate_threshold()
    questions = DB.list_questions()
    q_map = {q["id"]: q for q in questions}
    subs = DB.list_submissions()
    evaluated_subs = []
    auto_count = 0
    review_pending = 0
    approved_count = 0

    for sub in subs:
        q = q_map.get(sub["question_id"])
        if not q:
            continue
        ev = evaluate_script(q, sub["tokens"], gate, OCR)
        final_score = float(sub["override_score"]) if sub["override_score"] is not None else float(ev["result"]["score"])
        if ev["routing"]["auto_graded"]:
            auto_count += 1
        elif sub["status"] != "approved":
            review_pending += 1
        if sub["status"] == "approved":
            approved_count += 1
        evaluated_subs.append({
            **sub,
            "question": q,
            "evaluation": ev,
            "final_score": round(final_score, 2),
        })

    # Attach exact evaluated answer preview to numerical questions
    for q in questions:
        if q["q_type"] == "numerical":
            try:
                q["exact_answer"] = round(safe_eval_math(q["formula"], q["variables"]), 4)
            except Exception as exc:
                q["exact_answer"] = f"Error: {exc}"

    return {
        "gate_threshold": gate,
        "questions": questions,
        "submissions": evaluated_subs,
        "exam_batches": DB.list_exam_batches(8),
        "audit_log": DB.list_audit_log(12),
        "kpis": {
            "total": len(evaluated_subs),
            "auto_graded": auto_count,
            "review_pending": review_pending,
            "approved": approved_count,
        },
        "ocr_version": OCR.VERSION,
    }


class CheckMateHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _add_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")

    def _send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._add_security_headers()
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> Dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header") from exc
        if length < 0:
            raise ValueError("Negative Content-Length header")
        if length > MAX_BODY_BYTES:
            raise PayloadTooLargeError(f"Request body exceeds {MAX_BODY_BYTES // (1024 * 1024)} MB limit")
        body = self.rfile.read(length).decode("utf-8") if length else "{}"
        parsed = json.loads(body or "{}")
        if not isinstance(parsed, dict):
            raise ValueError("JSON request body must be an object")
        return parsed

    def _serve_static(self, rel_path: str) -> None:
        if rel_path in ("", "/"):
            rel_path = "index.html"
        full = is_safe_static_path(STATIC_DIR, rel_path)
        if not full:
            self._send_json({"error": "Not found"}, 404)
            return
        ctype, _ = mimetypes.guess_type(full)
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self._add_security_headers()
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/health":
            return self._send_json({"status": "ok", "service": "CheckMate Python REST API", "db": "sqlite3"})
        if path == "/api/state":
            return self._send_json(build_state_payload())
        if path == "/api/exam/batches":
            return self._send_json({"batches": DB.list_exam_batches(15)})
        if path == "/api/export/json":
            raw = json.dumps(build_state_payload(), indent=2).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Disposition", 'attachment; filename="checkmate_report.json"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/api/export/csv":
            state = build_state_payload()
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["ID", "Student", "Roll No", "Question", "Type", "Route", "Confidence", "OCR Pending Words", "Final Score", "Max Marks", "Status"])
            for s in state["submissions"]:
                ev = s["evaluation"]
                writer.writerow([
                    s["id"], s["student_name"], s["roll_no"], s["question_id"],
                    s["question"]["q_type"],
                    "auto" if ev["routing"]["auto_graded"] else "review",
                    f"{round(ev['result']['confidence'] * 100)}%",
                    ev["ocr_summary"]["pending_count"],
                    s["final_score"],
                    s["question"]["max_marks"],
                    s["status"],
                ])
            raw = buf.getvalue().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="checkmate_results.csv"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self._serve_static(path)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            body = self._read_json()
        except PayloadTooLargeError as exc:
            return self._send_json({"error": str(exc)}, 413)
        except Exception as exc:
            logger.warning("Rejected invalid JSON body on %s: %s", path, exc)
            return self._send_json({"error": "Invalid JSON body"}, 400)

        if path == "/api/gate":
            try:
                thresh = max(0.0, min(1.0, float(body.get("threshold", 0.80))))
            except (TypeError, ValueError):
                return self._send_json({"error": "threshold must be a number between 0 and 1"}, 400)
            DB.set_gate_threshold(thresh)
            return self._send_json(build_state_payload())

        if path == "/api/reset":
            DB.seed_demo_data()
            return self._send_json(build_state_payload())

        if path == "/api/ocr/analyze":
            raw_text = str(body.get("text", ""))
            toks = [t.to_dict() for t in OCR.tokenize_and_flag(raw_text)]
            summary = OCR.summarize(toks).to_dict()
            return self._send_json({"tokens": toks, "summary": summary})

        # ---- Full Exam Pipeline Endpoints (Upload QP + Written Script -> Transcribe -> Match -> Evaluate) ----
        if path == "/api/exam/parse-questions":
            questions = parse_question_paper(str(body.get("text", "")))
            for q in questions:
                if q["q_type"] == "numerical":
                    try:
                        q["exact_answer"] = round(safe_eval_math(q["formula"], q["variables"]), 4)
                    except Exception:
                        q["exact_answer"] = None
            return self._send_json({"questions": questions, "count": len(questions)})

        if path == "/api/exam/transcribe":
            img_b64 = str(body.get("image_base64", ""))
            mime = str(body.get("mime_type", "image/jpeg"))
            api_key = str(body.get("api_key", "")).strip()
            doc_kind = str(body.get("doc_kind", "written_script"))
            fallback_text = str(body.get("fallback_text", ""))

            if api_key and img_b64:
                ai_res = transcribe_image_with_gemini(img_b64, mime, api_key, doc_kind=doc_kind)
                if ai_res.get("ok"):
                    toks = [t.to_dict() for t in OCR.tokenize_and_flag(ai_res["text"])]
                    return self._send_json({
                        "ok": True,
                        "engine": ai_res["engine"],
                        "text": ai_res["text"],
                        "tokens": toks,
                        "summary": OCR.summarize(toks).to_dict(),
                    })
                # Return clear error while keeping fallback available
                return self._send_json({"ok": False, "error": ai_res.get("error", "AI transcription failed")}, 400)

            # Try native Windows OCR / Tesseract fallback if image provided (offline, free)
            ocr_warning = ""
            if img_b64:
                import base64 as _b64
                try:
                    ext = ".png"
                    if "jpeg" in mime or "jpg" in mime:
                        ext = ".jpg"
                    elif "webp" in mime:
                        ext = ".webp"
                    raw_bytes = _b64.b64decode(img_b64.split(",", 1)[-1])
                    local_res = OCR.extract_from_image_bytes(raw_bytes, suffix=ext)
                    if local_res.get("used_real_ocr"):
                        extracted = local_res.get("text", "")
                        toks = [t.to_dict() for t in OCR.tokenize_and_flag(extracted)]
                        return self._send_json({
                            "ok": True,
                            "engine": local_res["engine"],
                            "text": extracted,
                            "tokens": toks,
                            "summary": OCR.summarize(toks).to_dict(),
                            "note": local_res.get("note", ""),
                        })
                    ocr_warning = local_res.get("note", "Local OCR engine unavailable")
                except Exception as exc:
                    logger.exception("Local OCR failed during /api/exam/transcribe")
                    ocr_warning = f"Local OCR failed: {exc}"

            # Offline fallback: tokenize & flag unclear words from text editor
            toks = [t.to_dict() for t in OCR.tokenize_and_flag(fallback_text)]
            payload: Dict[str, Any] = {
                "ok": True,
                "engine": "shared-ocr-offline",
                "text": fallback_text,
                "tokens": toks,
                "summary": OCR.summarize(toks).to_dict(),
                "note": "Offline text mode active — install Tesseract or add an optional Gemini API key for handwriting images.",
            }
            if ocr_warning:
                payload["warning"] = ocr_warning
            return self._send_json(payload)

        if path == "/api/exam/match":
            questions = body.get("questions") or parse_question_paper(str(body.get("question_paper_text", "")))
            script_text = str(body.get("script_text", ""))
            matches, blocks = match_answers_to_questions(questions, script_text)
            for m in matches:
                toks = [t.to_dict() for t in OCR.tokenize_and_flag(m["answer_text"])]
                m["tokens"] = toks
                m["ocr_summary"] = OCR.summarize(toks).to_dict()
            return self._send_json({"questions": questions, "matches": matches, "blocks": blocks})

        if path == "/api/exam/evaluate":
            exam_title = str(body.get("exam_title", "Uploaded Exam")).strip() or "Uploaded Exam"
            student_name = str(body.get("student_name", "Student")).strip() or "Student"
            roll_no = str(body.get("roll_no", "22CSE00")).strip() or "22CSE00"
            gate = DB.get_gate_threshold()
            matches = body.get("matches", [])
            save_to_queue = bool(body.get("save_to_queue", True))
            api_key = str(body.get("api_key", "")).strip()

            results = []
            total_awarded = 0.0
            total_max = 0.0

            for m in matches:
                q = m["question"]
                toks = m.get("tokens")
                ans_text = str(m.get("answer_text", ""))
                if not toks:
                    toks = [t.to_dict() for t in OCR.tokenize_and_flag(ans_text)]
                if save_to_queue:
                    DB.upsert_question(q)

                if not ans_text.strip():
                    ev = {
                        "ocr_summary": {"total_words": 0, "pending_count": 0, "approved_count": 0, "illegible_count": 0, "avg_confidence": 0.0},
                        "result": {
                            "mode": q["q_type"], "score": 0.0, "max_marks": float(q["max_marks"]),
                            "confidence": 0.99, "highlights": [], "breakdown": [],
                            "steps": ["Answer not found in transcribed script."],
                            "feedback": "No matching answer found in the student's script (Unattempted).",
                        },
                        "routing": {"auto_graded": False, "route": "review", "reasons": ["Answer not found — confirm unattempted"]},
                    }
                else:
                    ev = evaluate_script(q, toks, gate, OCR)

                score = float(ev["result"]["score"])
                mx = float(q["max_marks"])
                total_awarded += score
                total_max += mx

                ai_insight = ai_review_answer(q["prompt"], ans_text, mx, api_key) if (api_key and ans_text.strip()) else None
                if ai_insight:
                    ev["result"]["ai_insight"] = ai_insight
                    ev["result"]["qa_match_pct"] = round((float(ev["result"].get("qa_match_pct", 0)) * 0.4 + ai_insight["match_pct"] * 0.6), 1)

                created_id = None
                if save_to_queue and ans_text.strip():
                    created_id = DB.add_submission(student_name, roll_no, q["id"], ans_text, tokens=toks)["id"]

                results.append({
                    "question": q,
                    "submission_id": created_id,
                    "answer_text": ans_text,
                    "tokens": toks,
                    "match_method": m.get("match_method", "explicit_label"),
                    "match_confidence": m.get("match_confidence", 0.9),
                    "evaluation": ev,
                })

            batch_id = DB.save_exam_batch(
                exam_title, student_name, roll_no,
                round(total_awarded, 2), round(total_max, 2), results,
            )
            return self._send_json({
                "batch_id": batch_id,
                "exam_title": exam_title,
                "student_name": student_name,
                "roll_no": roll_no,
                "total_awarded": round(total_awarded, 2),
                "total_max": round(total_max, 2),
                "percentage": round((total_awarded / total_max) * 100, 1) if total_max else 0.0,
                "results": results,
                "state": build_state_payload(),
            })

        if path == "/api/math/preview":
            try:
                val = safe_eval_math(body.get("formula", ""), body.get("variables", {}))
                return self._send_json({"ok": True, "result": round(val, 4)})
            except Exception as exc:
                return self._send_json({"ok": False, "error": str(exc)}, 400)

        if path == "/api/scripts":
            name = str(body.get("student_name", "Student")).strip() or "Student"
            roll = str(body.get("roll_no", "22CSE99")).strip() or "22CSE99"
            qid = str(body.get("question_id", "Q1"))
            raw_text = str(body.get("raw_text", ""))
            tokens = body.get("tokens")
            res = DB.add_submission(name, roll, qid, raw_text, tokens=tokens)
            return self._send_json({"created": res, "state": build_state_payload()}, 201)

        if path == "/api/questions":
            try:
                if body.get("q_type") == "numerical":
                    safe_eval_math(body.get("formula", ""), body.get("variables", {}))
                res = DB.add_question(body)
                return self._send_json({"created": res, "state": build_state_payload()}, 201)
            except Exception as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_tok = re.fullmatch(r"/api/scripts/([^/]+)/tokens/(\d+)", path)
        if m_tok:
            sid, idx = m_tok.group(1), int(m_tok.group(2))
            updated = DB.update_token(sid, idx, str(body.get("action", "approve")), str(body.get("text", "")))
            if not updated:
                return self._send_json({"error": "Submission or token not found"}, 404)
            return self._send_json(build_state_payload())

        m_app = re.fullmatch(r"/api/scripts/([^/]+)/approve", path)
        if m_app:
            sid = m_app.group(1)
            ov = body.get("override_score")
            ov_val = None if ov in (None, "") else float(ov)
            updated = DB.approve_submission(sid, ov_val, str(body.get("feedback", "")))
            if not updated:
                return self._send_json({"error": "Submission not found"}, 404)
            return self._send_json(build_state_payload())

        self._send_json({"error": "Endpoint not found"}, 404)


def main() -> None:
    url = f"http://{HOST}:{PORT}"
    server = ThreadingHTTPServer((HOST, PORT), CheckMateHandler)
    logger.info("CheckMate running at %s", url)
    logger.info("Database: SQLite3 (checkmate.db) | shared_ocr v%s | Python stdlib REST API", OCR.VERSION)
    timer: threading.Timer | None = None
    if os.environ.get("NO_BROWSER", "").lower() not in ("1", "true", "yes") and HOST in ("127.0.0.1", "localhost"):
        def _open_browser() -> None:
            try:
                webbrowser.open(url)
            except Exception as exc:
                logger.debug("Could not auto-open browser: %s", exc)
        timer = threading.Timer(0.4, _open_browser)
        timer.daemon = True
        timer.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down CheckMate server.")
    finally:
        if timer:
            timer.cancel()
        server.server_close()


if __name__ == "__main__":
    main()
