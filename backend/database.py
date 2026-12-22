"""SQLite3 persistence layer for CheckMate (Python stdlib sqlite3)."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from shared_ocr import OcrPipeline

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "checkmate.db")


class CheckMateDB:
    def __init__(self, db_path: str = DB_PATH) -> None:
        self.db_path = db_path
        self.ocr = OcrPipeline()
        self.init_schema()
        if not self.list_questions():
            self.seed_demo_data()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS questions (
                    id TEXT PRIMARY KEY,
                    q_type TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    max_marks REAL NOT NULL,
                    rubric_json TEXT DEFAULT '[]',
                    formula TEXT DEFAULT '',
                    variables_json TEXT DEFAULT '{}',
                    unit TEXT DEFAULT '',
                    tolerance_pct REAL DEFAULT 1.0,
                    method_hints_json TEXT DEFAULT '[]'
                );
                CREATE TABLE IF NOT EXISTS submissions (
                    id TEXT PRIMARY KEY,
                    student_name TEXT NOT NULL,
                    roll_no TEXT NOT NULL,
                    question_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    raw_text TEXT NOT NULL,
                    tokens_json TEXT NOT NULL,
                    override_score REAL,
                    feedback TEXT DEFAULT '',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (question_id) REFERENCES questions(id)
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action TEXT NOT NULL,
                    details TEXT DEFAULT '',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS exam_batches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    exam_title TEXT NOT NULL,
                    student_name TEXT NOT NULL,
                    roll_no TEXT NOT NULL,
                    total_awarded REAL NOT NULL,
                    total_max REAL NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
            """)

    def seed_demo_data(self) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM submissions")
            conn.execute("DELETE FROM questions")
            conn.execute("DELETE FROM audit_log")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('gate_threshold', '0.80')")

            questions = [
                {
                    "id": "Q1", "q_type": "subjective", "max_marks": 10,
                    "prompt": "Explain database normalization (1NF, 2NF, 3NF) and discuss its primary benefits and trade-offs.",
                    "rubric": [
                        {"id": "kp1", "point": "Reduces redundancy & update anomalies", "max_marks": 3, "min_hits": 2, "keywords": ["redundancy", "duplicate", "anomalies", "organize", "decompose"]},
                        {"id": "kp2", "point": "Explains 1NF (atomic values)", "max_marks": 2, "min_hits": 1, "keywords": ["1nf", "atomic", "single value"]},
                        {"id": "kp3", "point": "Explains 2NF & 3NF dependencies", "max_marks": 3, "min_hits": 2, "keywords": ["2nf", "3nf", "partial dependency", "transitive dependency"]},
                        {"id": "kp4", "point": "Mentions foreign key / join performance trade-off", "max_marks": 2, "min_hits": 1, "keywords": ["foreign key", "integrity", "join", "performance"]},
                    ],
                },
                {
                    "id": "Q2", "q_type": "numerical", "max_marks": 6,
                    "prompt": "A body of mass m = 12 kg accelerates uniformly at a = 3.5 m/s². Calculate the net force F acting on it.",
                    "formula": "m * a", "variables": {"m": 12, "a": 3.5}, "unit": "N", "tolerance_pct": 1.0,
                    "method_hints": ["f=m*a", "f=ma", "12*3.5", "12x3.5"],
                },
                {
                    "id": "Q3", "q_type": "numerical", "max_marks": 8,
                    "prompt": "Calculate the compound interest (CI) on P = 10000 INR at r = 10% p.a. compounded annually for n = 2 years.",
                    "formula": "P * ((1 + r / 100) ^ n - 1)", "variables": {"P": 10000, "r": 10, "n": 2}, "unit": "INR", "tolerance_pct": 1.0,
                    "method_hints": ["p*(1+r/100)", "10000*(1.1)", "12100-10000"],
                },
                {
                    "id": "Q4", "q_type": "subjective", "max_marks": 8,
                    "prompt": "What is overfitting in Machine Learning? Name at least two techniques used to prevent it.",
                    "rubric": [
                        {"id": "kp1", "point": "Defines overfitting (memorizes training noise)", "max_marks": 3, "min_hits": 1, "keywords": ["overfitting", "memorizes", "high variance", "fits noise"]},
                        {"id": "kp2", "point": "Notes poor generalization on unseen test data", "max_marks": 2, "min_hits": 1, "keywords": ["generalization", "unseen data", "test accuracy"]},
                        {"id": "kp3", "point": "States prevention methods (regularization, CV, dropout)", "max_marks": 3, "min_hits": 2, "keywords": ["regularization", "cross-validation", "dropout", "pruning", "more data", "l1", "l2"]},
                    ],
                },
            ]

            for q in questions:
                conn.execute("""
                    INSERT INTO questions (id, q_type, prompt, max_marks, rubric_json, formula, variables_json, unit, tolerance_pct, method_hints_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    q["id"], q["q_type"], q["prompt"], q["max_marks"],
                    json.dumps(q.get("rubric", [])),
                    q.get("formula", ""),
                    json.dumps(q.get("variables", {})),
                    q.get("unit", ""),
                    q.get("tolerance_pct", 1.0),
                    json.dumps(q.get("method_hints", [])),
                ))

            scripts = [
                ("SCR01", "Ananya Reddy", "22CSE01", "Q1", "Normalization decomposes tables to eliminate duplicate rows and update anomalies. In 1NF every cell holds a single value. 2NF removes partial dependency on composite keys and 3NF removes transitive dependency. Linking split tables with a foreign key protects data integrity, though extra joins slightly affect query performance."),
                ("SCR02", "Karthik Varma", "22CSE02", "Q1", "Normaiization helps keep a databa5e clean and removes duplicate entries. First normal form keeps single atomic values. 2NF fixes [unclear] keys and 3NF fixes ?? chains across rnultiple tables."),
                ("SCR03", "Priya Nair", "22CSE03", "Q2", "Given m = 12 kg, a = 3.5 m/s2. Using F = m * a = 12 * 3.5 = 42 N"),
                ("SCR04", "Vikram Rao", "22CSE04", "Q2", "Formula F = ma. F = 12 x 3.5 = 38 N"),
                ("SCR05", "Meghana Devi", "22CSE05", "Q3", "A = P * (1 + r/100)^n = 10000 * (1.1)^2 = 12100. CI = 12100 - 10000 = 2100 INR"),
                ("SCR06", "Rohit Sharma", "22CSE06", "Q3", "CI = P*(1+r/100)^2 - P = 10000 * 1.21 - 10000 = 2100"),
                ("SCR07", "Sneha Kulkarni", "22CSE07", "Q4", "Overfitting happens when a model memorizes training data and noise instead of learning patterns, causing poor test accuracy on unseen data. We prevent it with L2 regularization, dropout, and cross-validation."),
                ("SCR08", "Arjun Mehta", "22CSE08", "Q4", "Overfltting means the model is too complex and fails on new data. Using more training data helps reduce it."),
            ]
            for sid, name, roll, qid, raw in scripts:
                toks = [t.to_dict() for t in self.ocr.tokenize_and_flag(raw)]
                conn.execute("""
                    INSERT INTO submissions (id, student_name, roll_no, question_id, status, raw_text, tokens_json)
                    VALUES (?, ?, ?, ?, 'pending', ?, ?)
                """, (sid, name, roll, qid, raw, json.dumps(toks)))

            conn.execute("INSERT INTO audit_log (action, details) VALUES (?, ?)", ("seed", "Initialized CheckMate SQLite demo database"))

    def get_gate_threshold(self) -> float:
        with self._conn() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key='gate_threshold'").fetchone()
            return float(row["value"]) if row else 0.80

    def set_gate_threshold(self, value: float) -> float:
        clamped = max(0.50, min(0.99, round(float(value), 2)))
        with self._conn() as conn:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('gate_threshold', ?)", (str(clamped),))
            conn.execute("INSERT INTO audit_log (action, details) VALUES (?, ?)", ("gate_update", f"Set threshold to {clamped}"))
        return clamped

    def list_questions(self) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM questions ORDER BY id").fetchall()
            return [
                {
                    "id": r["id"],
                    "q_type": r["q_type"],
                    "prompt": r["prompt"],
                    "max_marks": r["max_marks"],
                    "rubric": json.loads(r["rubric_json"] or "[]"),
                    "formula": r["formula"],
                    "variables": json.loads(r["variables_json"] or "{}"),
                    "unit": r["unit"],
                    "tolerance_pct": r["tolerance_pct"],
                    "method_hints": json.loads(r["method_hints_json"] or "[]"),
                }
                for r in rows
            ]

    def add_question(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        qs = self.list_questions()
        new_id = f"Q{len(qs) + 1}"
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO questions (id, q_type, prompt, max_marks, rubric_json, formula, variables_json, unit, tolerance_pct, method_hints_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                new_id,
                payload["q_type"],
                payload["prompt"],
                float(payload["max_marks"]),
                json.dumps(payload.get("rubric", [])),
                payload.get("formula", ""),
                json.dumps(payload.get("variables", {})),
                payload.get("unit", ""),
                float(payload.get("tolerance_pct", 1.0)),
                json.dumps(payload.get("method_hints", [])),
            ))
            conn.execute("INSERT INTO audit_log (action, details) VALUES (?, ?)", ("question_added", new_id))
        return {"id": new_id}

    def list_submissions(self) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM submissions ORDER BY id").fetchall()
            return [
                {
                    "id": r["id"],
                    "student_name": r["student_name"],
                    "roll_no": r["roll_no"],
                    "question_id": r["question_id"],
                    "status": r["status"],
                    "raw_text": r["raw_text"],
                    "tokens": json.loads(r["tokens_json"]),
                    "override_score": r["override_score"],
                    "feedback": r["feedback"] or "",
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def get_submission(self, sid: str) -> Optional[Dict[str, Any]]:
        for s in self.list_submissions():
            if s["id"] == sid:
                return s
        return None

    def add_submission(self, student_name: str, roll_no: str, question_id: str, raw_text: str, tokens: Optional[List[Dict]] = None) -> Dict[str, Any]:
        subs = self.list_submissions()
        new_id = f"SCR{len(subs) + 1:02d}"
        toks = tokens if tokens is not None else [t.to_dict() for t in self.ocr.tokenize_and_flag(raw_text)]
        clean = self.ocr.tokens_to_text(toks)
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO submissions (id, student_name, roll_no, question_id, status, raw_text, tokens_json)
                VALUES (?, ?, ?, ?, 'pending', ?, ?)
            """, (new_id, student_name, roll_no, question_id, clean, json.dumps(toks)))
            conn.execute("INSERT INTO audit_log (action, details) VALUES (?, ?)", ("script_added", f"{new_id} ({student_name})"))
        return {"id": new_id}

    def update_token(self, sid: str, token_index: int, action: str, new_text: str = "") -> Optional[Dict[str, Any]]:
        sub = self.get_submission(sid)
        if not sub:
            return None
        tokens = sub["tokens"]
        if token_index < 0 or token_index >= len(tokens):
            return None
        tok = tokens[token_index]
        if action == "approve":
            tok["text"] = new_text.strip() or tok["text"]
            tok["status"] = "approved"
            tok["needs_approval"] = False
            tok["flagged"] = False
        elif action == "keep":
            tok["status"] = "approved"
            tok["needs_approval"] = False
            tok["flagged"] = False
        elif action == "illegible":
            tok["status"] = "illegible"
            tok["needs_approval"] = False
            tok["flagged"] = False

        rebuilt = self.ocr.tokens_to_text(tokens)
        with self._conn() as conn:
            conn.execute("UPDATE submissions SET raw_text=?, tokens_json=? WHERE id=?", (rebuilt, json.dumps(tokens), sid))
            conn.execute("INSERT INTO audit_log (action, details) VALUES (?, ?)", ("ocr_token_" + action, f"{sid}[{token_index}] -> {tok['text']}"))
        return self.get_submission(sid)

    def approve_submission(self, sid: str, override_score: Optional[float], feedback: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            conn.execute(
                "UPDATE submissions SET status='approved', override_score=?, feedback=? WHERE id=?",
                (override_score, feedback, sid),
            )
            conn.execute("INSERT INTO audit_log (action, details) VALUES (?, ?)", ("script_approved", sid))
        return self.get_submission(sid)

    def list_audit_log(self, limit: int = 12) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT action, details, created_at FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def upsert_question(self, q: Dict[str, Any]) -> str:
        """Insert or update a parsed question paper question cleanly inside SQLite."""
        qid = q["id"]
        with self._conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO questions
                (id, q_type, prompt, max_marks, rubric_json, formula, variables_json, unit, tolerance_pct, method_hints_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                qid,
                q["q_type"],
                q["prompt"],
                float(q["max_marks"]),
                json.dumps(q.get("rubric", [])),
                q.get("formula", ""),
                json.dumps(q.get("variables", {})),
                q.get("unit", ""),
                float(q.get("tolerance_pct", 1.0)),
                json.dumps(q.get("method_hints", [])),
            ))
        return qid

    def save_exam_batch(
        self,
        exam_title: str,
        student_name: str,
        roll_no: str,
        total_awarded: float,
        total_max: float,
        results: List[Dict[str, Any]],
    ) -> int:
        with self._conn() as conn:
            cur = conn.execute("""
                INSERT INTO exam_batches (exam_title, student_name, roll_no, total_awarded, total_max, result_json)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (exam_title, student_name, roll_no, total_awarded, total_max, json.dumps(results)))
            conn.execute(
                "INSERT INTO audit_log (action, details) VALUES (?, ?)",
                ("exam_batch_evaluated", f"{exam_title} · {student_name} ({total_awarded}/{total_max})"),
            )
            return int(cur.lastrowid)

    def list_exam_batches(self, limit: int = 10) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM exam_batches ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [
                {
                    "id": r["id"],
                    "exam_title": r["exam_title"],
                    "student_name": r["student_name"],
                    "roll_no": r["roll_no"],
                    "total_awarded": r["total_awarded"],
                    "total_max": r["total_max"],
                    "results": json.loads(r["result_json"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
