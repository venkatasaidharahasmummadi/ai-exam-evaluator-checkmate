# Changelog

All notable changes to **CheckMate** are documented here.

## [v2.1.0] — 2026-12-23
### Added
- **Security & API hardening:** 12 MB request body limit (`413`), JSON object validation (`400`), `os.path.commonpath` static path guard, standard security headers (`nosniff`, `DENY`, `no-referrer`), and structured Python `logging`.
- **Cross-platform OCR (`shared_ocr` v2.1.0):** Added zero-Python-dependency `tesseract` CLI fallback for Linux/macOS/Docker, plus externalized `shared_ocr/lexicon.json` with glyph-skeleton + `difflib` matching.
- **Externalized rubric synonyms:** Moved hardcoded `SYNONYM_CLUSTERS` to `backend/data/synonyms.json` and added optional per-rubric `synonyms` lists.
- **CI & Containers:** Added GitHub Actions test workflow (Python 3.10–3.13), `Dockerfile`, `.dockerignore`, `NO_BROWSER` / `HOST` env-var support, and `tests/test_security_and_ocr.py`.

### Fixed
- Fixed startup banner to log `OCR.VERSION` dynamically instead of hardcoded `v1.0`.
- Stopped silently swallowing OCR exceptions in `/api/exam/transcribe`; errors are now logged and surfaced as a structured `warning` field.

## [v2.0.0] — 2026-12-22
### Added
- Upgraded reusable `shared_ocr` to **v2.0.0** with physical bitmap deskew (`TextAngle`), contrast-boost retries for faint scans, and multi-pass row-order verification (`layout.py`) to prevent words from landing on lines above or below.
- Automatic browser launch on startup via daemon `threading.Timer` + `webbrowser.open()`.
- URL query deep-linking (`?tab=queue`, `?tab=ocr`, etc.) for direct tab navigation.
- Multi-tab screenshot gallery and MIT license for GitHub portfolio release.

### Fixed
- Preserved newlines and paragraph breaks in `OcrPipeline.tokens_to_text()`.
- Fixed horizontal-overlap check so slightly touching side-by-side words stay on the same line instead of creating orphan rows.

## [v1.0.0] — 2026-12-21
### Added
- Zero-dependency Python REST API (`server.py`) backed by SQLite3 (`checkmate.db`).
- TF-IDF cosine similarity + synonym expansion partial-credit rubric grader (`backend/evaluator.py`).
- Safe Python `ast` deterministic numerical grader (`backend/math_grader.py`) with decimal-drop detection.
- Multi-section question paper parser and out-of-order Q&A matcher (`backend/exam_matcher.py`).
- Built-in offline Windows Native OCR (`shared_ocr/win_ocr.ps1`) + optional Gemini Vision AI fallback.
- Amber word-level teacher approval workflow, confidence-gated routing, audit log, and CSV/JSON exports.
- 7 automated `unittest` checks (`tests/test_checkmate.py`).
