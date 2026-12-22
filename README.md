# CheckMate — AI-Assisted Exam Answer Evaluator

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20(Stdlib)-059669)
![Database](https://img.shields.io/badge/Database-SQLite3-003B57?logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/Unit%20Tests-7%2F7%20Passing-16a34a)
![License](https://img.shields.io/badge/License-MIT-blue)

An offline-first, **zero-dependency Python** web application that helps teachers grade exam papers faster while keeping the **human in the loop**. It transcribes scanned question papers and answer sheets with a reusable **deskew OCR pipeline (`shared_ocr v2.0`)**, awards partial credit on subjective answers via **TF-IDF + synonym expansion**, evaluates math deterministically with **Python's safe `ast` module**, and highlights unclear OCR words in amber for teacher approval.

![CheckMate Dashboard Preview](docs/preview.png)

---

## Why I Built This
Teachers face heavy paper-correction volume, inconsistent grading due to fatigue, and messy handwriting. Rather than blindly handing grading to an LLM, **CheckMate** separates what computers do reliably from what needs human judgment:

- **Offline Deskew OCR (`shared_ocr v2.0`)** — Upscales small images, physically straightens tilted photos (`TextAngle`), runs a **multi-pass geometric row verifier** so words stay next to their real neighbors, and flags unclear words in amber. *(Reused identically by companion project **PlagGuard**.)*
- **Meaning-Based Subjective Grading** — Uses pure-Python **TF-IDF cosine similarity + stemming + synonym clusters** to award fair **partial credit** per rubric key point.
- **Deterministic Safe Math Grading** — Uses Python's **`ast`** module (zero `eval()`, zero AI arithmetic mistakes) supporting `+ - * / ^ sqrt abs round`, tolerance checks, and decimal-drop alerts.
- **Out-of-Order Q&A Matching** — Parses multi-section papers (inheriting marks like *"2 Marks Each"*), normalizes OCR quirks (`QI.` → `Q1`), and finds answers even when students skip labels or answer out of order.
- **Confidence-Gated Routing** — High-confidence answers with zero pending OCR flags auto-grade; uncertain scripts route directly to the **Teacher Review Queue**.
- **Full Audit Trail & Exports** — SQLite3 persistence with timestamped audit logs, teacher overrides, feedback, and **CSV / JSON / Print** exports.

---

## System Architecture

```mermaid
flowchart LR
    A[Upload QP & Script<br/>JPG / PNG / TXT] --> B[shared_ocr v2.0<br/>Upscale + Deskew +<br/>Multi-Pass Verifier]
    B --> C[Question Parser &<br/>Out-of-Order Matcher]
    C --> D[Theory: TF-IDF +<br/>Synonyms Partial Credit]
    C --> E[Math: Safe Python<br/>AST Grader]
    D --> F[Confidence-Gated<br/>Router]
    E --> F
    F -->|High Conf & Clean| G[Auto-Graded]
    F -->|Low Conf or Flags| H[Teacher Review Queue<br/>Click Amber Words]
    G --> I[(SQLite3<br/>checkmate.db)]
    H --> I
    I --> J[CSV / JSON / Print]
```

---

## Tech Stack

| Layer | Technology | Why |
|---|---|---|
| Backend & API | Python 3.10+ (`http.server`, `ast`, `re`, `csv`) | Zero `pip` setup, runs cleanly offline |
| OCR Pipeline | `shared_ocr v2.0` (Windows Native OCR + `layout.py`) | Free, offline, reusable across projects; optional Gemini Vision key for messy cursive |
| NLP Grading | Pure-Python TF-IDF + Cosine Similarity + Synonyms | Interpretable partial credit without heavy ML installs |
| Math Engine | Python `ast` safe expression walker | Prevents code injection (`eval()`) & eliminates LLM math errors |
| Database | SQLite3 (`checkmate.db`) | Portable single-file relational DB with parameterized queries |
| Frontend | HTML5, CSS3, Vanilla JavaScript | Fast, responsive dashboard with zero build step |
| Testing | Python `unittest` | Automated unit test suite covering core grading & OCR |

---

## Quick Start

```bash
# 1. Clone the repository
git clone https://github.com/venkatasaidharahasmummadi/ai-exam-evaluator-checkmate.git
cd ai-exam-evaluator-checkmate

# 2. Run the server (auto-seeds demo SQLite DB & opens browser!)
python server.py
```

Open **`http://127.0.0.1:5000`** *(opens automatically on launch)*.

### Run Unit Tests
```bash
python -m unittest discover -s tests -v
```
All **7/7** unit tests pass covering AST math safety, numerical modes, TF-IDF partial credit, OCR flagging, out-of-order Q&A matching, confidence routing, and SQLite persistence.

---

## Project Structure

```text
ai-exam-evaluator-checkmate/
├── server.py                  # REST API server (port 5000) & auto-browser launch
├── backend/
│   ├── database.py            # SQLite3 schema, CRUD & audit log
│   ├── evaluator.py           # TF-IDF rubric grader & confidence-gated routing
│   ├── exam_matcher.py        # Multi-section parser & out-of-order Q↔A matcher
│   └── math_grader.py         # Safe Python AST deterministic numerical evaluator
├── shared_ocr/                # Reusable OCR v2.0 package (shared with PlagGuard)
│   ├── pipeline.py            # OcrPipeline, token flagging & newline-safe reconstruction
│   ├── layout.py              # Multi-pass deskew & row-order verifier
│   └── win_ocr.ps1            # Windows Native OCR + bitmap deskew & contrast boost
├── static/                    # Frontend UI (index.html, styles.css, app.js)
├── tests/test_checkmate.py    # 7 automated unit tests
└── docs/preview.png           # Dashboard screenshot
```

---

## REST API Overview

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Health check & DB status |
| `GET` | `/api/state` | Full dashboard state, KPIs & audit log |
| `POST` | `/api/exam/parse-questions` | Parse question paper + compute exact AST math answers |
| `POST` | `/api/exam/transcribe` | Run Gemini Vision AI (optional key) or offline Windows OCR v2.0 |
| `POST` | `/api/ocr/analyze` | Flag unclear/merged words for teacher approval |
| `POST` | `/api/scripts` | Add evaluated student script to SQLite queue |
| `POST` | `/api/scripts/<id>/tokens/<idx>` | Edit/approve/mark illegible an amber OCR word |
| `POST` | `/api/scripts/<id>/approve` | Finalize score & teacher feedback |
| `POST` | `/api/gate` | Update confidence auto-grading threshold |
| `GET` | `/api/export/csv` & `/json` | Download results reports |

---

## Privacy & Limitations
- **Local-First Privacy:** Student images and data stay on `127.0.0.1` unless a teacher explicitly pastes an optional Gemini Vision API key.
- **Limitations:** Offline Windows OCR works best on printed/neat handwriting (cursive benefits from optional Vision AI); SQLite suits single-teacher/local use.

## Roadmap
- Local offline handwriting model support (TrOCR / PaddleOCR)
- FastAPI + PostgreSQL migration for multi-teacher cloud scale
- Student portal for viewing graded rubric breakdowns

---

## Companion Project
Check out **[PlagGuard (`ocr-plagiarism-collusion-detector`)](https://github.com/venkatasaidharahasmummadi/ocr-plagiarism-collusion-detector)**, which **directly reuses CheckMate's `shared_ocr/` v2.0 module** to detect copying across scanned images, `.docx`, text, and MCQ exams.

## Author
**Mummadi Venkata Sai Dharahas** · MIT License
