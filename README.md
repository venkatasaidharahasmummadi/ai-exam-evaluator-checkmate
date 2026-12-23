# CheckMate — AI-Assisted Exam Answer Evaluator

[![Tests](https://github.com/venkatasaidharahasmummadi/ai-exam-evaluator-checkmate/actions/workflows/tests.yml/badge.svg)](https://github.com/venkatasaidharahasmummadi/ai-exam-evaluator-checkmate/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Database](https://img.shields.io/badge/Database-SQLite3-003B57?logo=sqlite&logoColor=white)
![OCR](https://img.shields.io/badge/OCR-WinRT%20%7C%20Tesseract-059669)
![License](https://img.shields.io/badge/License-MIT-blue)

A local-first Python web application that helps teachers grade exam papers faster while keeping a human in the loop. It transcribes scanned question papers and scripts via a cross-platform OCR pipeline (`shared_ocr` v2.1), awards partial credit on subjective answers using TF-IDF + configurable synonym clusters, evaluates numerical questions deterministically via Python's `ast` module, and routes uncertain answers or flagged OCR words to a teacher review queue.

![CheckMate Dashboard Preview](docs/preview.png)

## Screenshots

| Answer Queue & Rubric Grading | Shared OCR Studio (Amber Flagging) |
|---|---|
| ![Evaluate Queue](docs/queue.png) | ![OCR Studio](docs/ocr.png) |

---

## Core Design Decisions

- **Deterministic math grading (`backend/math_grader.py`)** — Parses formulas with Python's `ast` module instead of `eval()` or LLM arithmetic. Supports `+ - * / ^`, `sqrt`, `abs`, `round`, tolerance checks, unit verification, and OCR decimal-drop alerts.
- **Interpretable partial-credit NLP (`backend/evaluator.py`)** — Pure-Python TF-IDF cosine similarity + stemming + editable synonym clusters loaded from [`backend/data/synonyms.json`](backend/data/synonyms.json) (plus optional per-rubric custom synonyms).
- **Cross-platform OCR with human review (`shared_ocr` v2.1)** — Uses Windows Native OCR (`win_ocr.ps1`) on Windows, falls back to the `tesseract` CLI on Linux/macOS/Docker (or optional `pytesseract`), and runs multi-pass skew/line verification (`layout.py`). Flags unclear glyphs using generic confusion rules, OCR confidence scores, and an editable `lexicon.json`.
- **Confidence-gated routing** — Auto-grades only when confidence exceeds the teacher's threshold and zero flagged OCR tokens remain.
- **Out-of-order Q&A matching (`backend/exam_matcher.py`)** — Parses multi-section papers (inheriting marks such as *"2 Marks Each"*), normalizes OCR quirks, and matches answers even when written out of order.
- **Server hardening (`server.py`)** — Enforces a 12 MB JSON request body limit (`413`), rejects non-object payloads (`400`), resolves static paths with `os.path.commonpath`, adds standard security headers (`nosniff`, `DENY`, `no-referrer`), and uses structured `logging` rather than silently swallowing OCR errors.

---

## Architecture

```mermaid
flowchart LR
    A[Upload QP & Script<br/>JPG / PNG / TXT] --> B[shared_ocr v2.1<br/>WinRT or Tesseract<br/>Deskew + Line Verifier]
    B --> C[Question Parser &<br/>Out-of-Order Matcher]
    C --> D[Theory: TF-IDF +<br/>synonyms.json]
    C --> E[Math: Safe Python<br/>AST Grader]
    D --> F[Confidence-Gated<br/>Router]
    E --> F
    F -->|High Conf & Clean| G[Auto-Graded]
    F -->|Low Conf or Flags| H[Teacher Review Queue]
    G --> I[(SQLite3<br/>checkmate.db)]
    H --> I
    I --> J[CSV / JSON / Print]
```

---

## Quick Start

### Option 1: Local Python (Windows / Linux / macOS)
```bash
git clone https://github.com/venkatasaidharahasmummadi/ai-exam-evaluator-checkmate.git
cd ai-exam-evaluator-checkmate
python server.py
```
Opens **`http://127.0.0.1:5000`**. On Linux/macOS, install `tesseract-ocr` for offline image OCR.

### Option 2: Docker (Cross-Platform with Tesseract included)
```bash
docker build -t checkmate .
docker run --rm -p 5000:5000 checkmate
```

### Run Unit Tests
```bash
python -m unittest discover -s tests -v
```
GitHub Actions runs this suite automatically on Python 3.10–3.13 on every push and pull request.

---

## Project Structure

```text
ai-exam-evaluator-checkmate/
├── .github/workflows/tests.yml   # CI matrix (Python 3.10–3.13)
├── Dockerfile                    # Cross-platform image with tesseract-ocr
├── server.py                     # Hardened stdlib REST API (port 5000)
├── backend/
│   ├── data/synonyms.json        # Editable concept synonym clusters
│   ├── database.py               # SQLite3 schema, CRUD & audit log
│   ├── evaluator.py              # TF-IDF rubric grader & confidence router
│   ├── exam_matcher.py           # Multi-section parser & Q↔A matcher
│   └── math_grader.py            # Safe AST numerical evaluator
├── shared_ocr/                   # Vendored copy of deskew-ocr-pipeline v2.1
│   ├── lexicon.json              # Editable OCR reference lexicon
│   ├── pipeline.py               # WinRT / Tesseract CLI / pytesseract adapters
│   ├── layout.py                 # Multi-pass deskew & row-order verifier
│   └── win_ocr.ps1               # Windows Native OCR + bitmap deskew
├── static/                       # Frontend UI (index.html, styles.css, app.js)
├── tests/
│   ├── test_checkmate.py         # Core grading, matching & SQLite tests
│   └── test_security_and_ocr.py  # Security, external synonyms & OCR adapter tests
├── docs/                         # App screenshots
├── CHANGELOG.md
└── LICENSE
```

---

## REST API Overview

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Health check & DB status |
| `GET` | `/api/state` | Dashboard state, KPIs & audit log |
| `POST` | `/api/exam/parse-questions` | Parse question paper + compute exact AST math answers |
| `POST` | `/api/exam/transcribe` | Run Gemini Vision AI (optional key) or local WinRT/Tesseract OCR |
| `POST` | `/api/ocr/analyze` | Flag unclear/merged words for teacher approval |
| `POST` | `/api/scripts` | Add evaluated student script to SQLite queue |
| `POST` | `/api/scripts/<id>/tokens/<idx>` | Edit/approve/mark illegible a flagged OCR token |
| `POST` | `/api/scripts/<id>/approve` | Finalize score & teacher feedback |
| `POST` | `/api/gate` | Update confidence auto-grading threshold (clamped `0..1`) |
| `GET` | `/api/export/csv` & `/json` | Download results reports |

---

## Limitations & Trade-Offs
- **Authentication:** Designed for single-teacher local evaluation; multi-user deployment should add auth and move SQLite to PostgreSQL.
- **Handwriting:** Offline WinRT/Tesseract works best on printed or neat handwriting; messy cursive benefits from the optional Vision AI key or a local TrOCR model.
- **Word-problem parsing:** Regex math templates cover common structured patterns; teachers can always confirm or edit formulas manually in the UI.
- **Shared OCR packaging:** `shared_ocr/` is vendored here so cloning works zero-setup; the standalone installable upstream package lives in **`deskew-ocr-pipeline`**.

## Companion Projects
- **[PlagGuard (`ocr-plagiarism-collusion-detector`)](https://github.com/venkatasaidharahasmummadi/ocr-plagiarism-collusion-detector)** — Plagiarism & MCQ collusion detector using the same `shared_ocr` v2.1 engine.

## Author
**Mummadi Venkata Sai Dharahas** · MIT License
